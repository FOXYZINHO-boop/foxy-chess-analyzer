"""Offline calibration library for Foxy Game Rating (100% Qt-free, pure Python).

Note: Foxy Game Rating is Foxy Chess Analyzer's own independent statistical
estimate calibrated from Stockfish evaluations and public rated games. It does
NOT implement or approximate Chess.com's proprietary Game Rating formula.
"""
from __future__ import annotations

import atexit
from collections import defaultdict, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import multiprocessing
import multiprocessing.util as _mp_util
import os
from pathlib import Path
import random
import re
import shutil
import sys
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import chess
import chess.pgn
import requests

from foxy.engine import PVLine, PositionAnalysis, StockfishEngine
from foxy.paths import find_stockfish
from foxy.review.classify import _line_win_prob
from foxy.review.criteria import ReviewCriteria
from foxy.review.openings import OpeningBook, default_opening_book

SUPPORTED_TIME_CONTROLS: Tuple[str, ...] = ("bullet", "blitz", "rapid", "classical")
REFERENCE_TIME_CONTROL: str = "blitz"
NON_REF_TIME_CONTROLS: Tuple[str, ...] = tuple(
    tc for tc in SUPPORTED_TIME_CONTROLS if tc != REFERENCE_TIME_CONTROL
)

FEATURE_NAMES: Tuple[str, ...] = (
    "mean_loss",
    "log_mean_loss",
    "difficulty_weighted_loss",
    "mean_difficulty",
    "severe_error_rate",
    "blunder_rate",
    "exact_best_rate",
)

N_REF: float = 25.0
DEFAULT_MIN_HALF_WIDTH: int = 60
DEFAULT_MAX_HALF_WIDTH: int = 450
DEFAULT_MIN_RATING: int = 100
DEFAULT_MAX_RATING: int = 3500
MODEL_SCHEMA_VERSION: int = 1
CALIBRATION_USER_AGENT: str = "FoxyChessAnalyzer-Calibrator/1.0"
DEFAULT_L2_GRID: Tuple[float, ...] = (
    0.5,
    1.0,
    2.0,
    5.0,
    10.0,
    20.0,
    35.0,
    50.0,
    75.0,
    100.0,
    150.0,
    200.0,
)
ELO_BAND_NAMES: Tuple[str, ...] = ("beginner", "intermediate", "advanced")
ELO_BAND_BEGINNER_MAX: int = 1200
ELO_BAND_INTERMEDIATE_MAX: int = 1800

DEFAULT_DISCLAIMER: str = (
    "Foxy Game Rating is Foxy Chess Analyzer's own independent statistical estimate "
    "calibrated from Stockfish evaluations and public rated games. It is NOT "
    "Chess.com's proprietary Game Rating formula and is not affiliated with "
    "Chess.com or Lichess."
)

_TC_BASE_INC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:\+\s*(\d+(?:\.\d+)?))?\s*$")
_TC_MOVES_PER_TIME_RE = re.compile(
    r"^\s*(\d+)\s*/\s*(\d+(?:\.\d+)?)(?:\s*\+\s*(\d+(?:\.\d+)?))?(?::.*)?\s*$"
)
_HOST_RE = re.compile(r"https?://(?:www\.)?([^/\s:]+)", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GameRecord:
    """Normalized rated standard-chess game parsed from a PGN file."""

    game_id: str
    site: str
    event: str
    time_control_raw: str
    time_control: str          # "bullet" | "blitz" | "rapid" | "classical"
    white: str
    black: str
    white_id: str              # normalized "<site_prefix>:<username_lower>"
    black_id: str              # normalized "<site_prefix>:<username_lower>"
    white_elo: int
    black_elo: int
    result: str
    moves_uci: Tuple[str, ...]


@dataclass(frozen=True)
class PlayerGameFeatures:
    """Aggregated per-side numeric features extracted with production parity."""

    mean_loss: float
    log_mean_loss: float
    difficulty_weighted_loss: float
    mean_difficulty: float
    severe_error_rate: float
    blunder_rate: float
    exact_best_rate: float
    informative_moves: int

    def to_dict(self) -> Dict[str, float | int]:
        return asdict(self)

    def feature_vector(self, names: Sequence[str] = FEATURE_NAMES) -> List[float]:
        return [float(getattr(self, name)) for name in names]


@dataclass(frozen=True)
class RatingObservation:
    """One player-side observation used for model fitting and evaluation."""

    game_id: str
    player_id: str
    opponent_id: str
    color: str                 # "white" | "black"
    time_control: str          # "bullet" | "blitz" | "rapid" | "classical"
    elo: float
    features: PlayerGameFeatures


# ---------------------------------------------------------------------------
# Time-control classification & PGN loading
# ---------------------------------------------------------------------------

def classify_time_control(time_control: str, event: str = "") -> Optional[str]:
    """Map PGN TimeControl/Event headers to bullet/blitz/rapid/classical or None.

    Uses standard estimated game duration ``base + 40 * inc`` (seconds):
      - ``< 180``   -> ``"bullet"``
      - ``< 600``   -> ``"blitz"``
      - ``< 1800``  -> ``"rapid"``
      - ``>= 1800`` -> ``"classical"``

    Falls back to ``event`` when ``time_control`` is missing/symbolic.
    Returns ``None`` for unknown, unlimited, or correspondence/daily games.
    """
    tc_raw = (time_control or "").strip()
    ev_low = (event or "").strip().lower()

    # Explicitly reject correspondence / daily games
    if "correspondence" in ev_low or "daily" in ev_low:
        return None
    if tc_raw.lower() in {"correspondence", "daily"}:
        return None

    # Standard "<base>" or "<base>+<inc>" format (Lichess & Chess.com live)
    m = _TC_BASE_INC_RE.match(tc_raw)
    if m:
        base = float(m.group(1))
        inc = float(m.group(2) or 0.0)
        est = base + 40.0 * inc
        if est > 0.0:
            if est < 180.0:
                return "bullet"
            if est < 600.0:
                return "blitz"
            if est < 1800.0:
                return "rapid"
            return "classical"

    # Ratio format "<moves>/<seconds>[+<inc>][:...]"
    # Chess.com daily uses "1/86400", "1/259200", etc. (correspondence -> None).
    # OTB classical uses e.g. "40/5400+30:1800+30" (>=20 moves, >=1800s -> classical).
    m_ratio = _TC_MOVES_PER_TIME_RE.match(tc_raw)
    if m_ratio:
        moves_n = int(m_ratio.group(1))
        secs = float(m_ratio.group(2))
        if moves_n <= 1 and secs >= 14400.0:
            return None
        if moves_n >= 20 and secs >= 1800.0:
            return "classical"
        return None

    # Fallback to Event header when TimeControl is "-", "?", "", "*", etc.
    if tc_raw in {"", "-", "?", "*"} or not tc_raw:
        if "ultrabullet" in ev_low or "ultra bullet" in ev_low or "hyperbullet" in ev_low or "bullet" in ev_low:
            return "bullet"
        if "blitz" in ev_low:
            return "blitz"
        if "rapid" in ev_low:
            return "rapid"
        if "classical" in ev_low:
            return "classical"

    return None


def classify_elo_band(elo: float) -> str:
    """Bucket a rating into ``beginner`` (<1200), ``intermediate`` (1200-1799), or ``advanced`` (>=1800)."""
    val = float(elo)
    if val < ELO_BAND_BEGINNER_MAX:
        return "beginner"
    if val < ELO_BAND_INTERMEDIATE_MAX:
        return "intermediate"
    return "advanced"


def _site_prefix(site: str) -> str:
    s = (site or "").strip().lower()
    if not s or s == "?":
        return "pgn"
    if "lichess" in s:
        return "lichess"
    if "chess.com" in s or "chesscom" in s:
        return "chesscom"
    m = _HOST_RE.search(s)
    if m:
        host = re.sub(r"[^a-z0-9]+", "", m.group(1).lower())
        return host or "pgn"
    cleaned = re.sub(r"[^a-z0-9]+", "", s)
    return cleaned[:24] or "pgn"


def normalize_player_id(username: str, site: str = "") -> str:
    """Return a canonical player identifier ``<site_prefix>:<username_lower>``."""
    user = (username or "").strip().lower()
    return f"{_site_prefix(site)}:{user}"


def _parse_valid_elo(raw: Optional[str]) -> Optional[int]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or not s.isdigit():
        return None
    val = int(s)
    if 100 <= val <= 4000:
        return val
    return None


def _compute_game_id(
    site_prefix: str,
    white_id: str,
    black_id: str,
    white_elo: int,
    black_elo: int,
    time_control: str,
    moves_uci: Sequence[str],
) -> str:
    payload = "|".join([
        site_prefix,
        white_id,
        black_id,
        str(white_elo),
        str(black_elo),
        time_control,
        " ".join(moves_uci),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _decode_pgn_bytes(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16", "utf-8-sig", "latin-1")
    elif b"\x00" in data[:256]:
        encodings = ("utf-16-le", "utf-16-be", "utf-8-sig", "latin-1")
    else:
        encodings = ("utf-8-sig", "latin-1")
    for enc in encodings:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def load_rated_games(pgn_paths: Sequence[Path | str]) -> List[GameRecord]:
    """Load rated standard-chess games from one or more PGN files.

    Skips games missing valid ``WhiteElo``/``BlackElo``, missing player names,
    non-standard variants/start positions, unsupported/unknown time controls,
    zero-move stubs, or exact duplicates.
    """
    if isinstance(pgn_paths, (str, Path)):
        paths: List[Path] = [Path(pgn_paths)]
    else:
        paths = [Path(p) for p in pgn_paths]

    start_epd = chess.Board().epd()
    records: List[GameRecord] = []
    seen_ids: set[str] = set()

    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"PGN file not found: {path}")
        text = _decode_pgn_bytes(path.read_bytes())
        stream = io.StringIO(text)
        while True:
            try:
                game = chess.pgn.read_game(stream)
            except (ValueError, KeyError):
                break
            if game is None:
                break

            headers = game.headers
            variant = (headers.get("Variant") or "").strip().lower()
            if variant and variant not in {"standard", "chess"}:
                continue

            white = (headers.get("White") or "").strip()
            black = (headers.get("Black") or "").strip()
            if not white or not black or white == "?" or black == "?":
                continue

            w_elo = _parse_valid_elo(headers.get("WhiteElo"))
            b_elo = _parse_valid_elo(headers.get("BlackElo"))
            if w_elo is None or b_elo is None:
                continue

            tc_raw = (headers.get("TimeControl") or "").strip()
            event = (headers.get("Event") or "").strip()
            tc = classify_time_control(tc_raw, event)
            if tc is None:
                continue

            try:
                start_board = game.board()
            except ValueError:
                continue
            if start_board.epd() != start_epd:
                continue

            moves_uci: List[str] = []
            board = start_board.copy(stack=False)
            illegal = False
            for mv in game.mainline_moves():
                if mv not in board.legal_moves:
                    illegal = True
                    break
                moves_uci.append(mv.uci())
                board.push(mv)
            if illegal or not moves_uci:
                continue

            site = (headers.get("Site") or "").strip()
            white_id = normalize_player_id(white, site)
            black_id = normalize_player_id(black, site)
            gid = _compute_game_id(
                _site_prefix(site),
                white_id,
                black_id,
                w_elo,
                b_elo,
                tc,
                moves_uci,
            )
            if gid in seen_ids:
                continue
            seen_ids.add(gid)

            records.append(
                GameRecord(
                    game_id=gid,
                    site=site,
                    event=event,
                    time_control_raw=tc_raw,
                    time_control=tc,
                    white=white,
                    black=black,
                    white_id=white_id,
                    black_id=black_id,
                    white_elo=w_elo,
                    black_elo=b_elo,
                    result=(headers.get("Result") or "*").strip(),
                    moves_uci=tuple(moves_uci),
                )
            )

    return records


def game_boards_and_moves(record: GameRecord) -> Tuple[List[chess.Board], List[chess.Move]]:
    """Reconstruct ``(boards, moves)`` for a ``GameRecord``."""
    board = chess.Board()
    boards: List[chess.Board] = [board.copy(stack=False)]
    moves: List[chess.Move] = []
    for uci in record.moves_uci:
        mv = chess.Move.from_uci(uci)
        moves.append(mv)
        board.push(mv)
        boards.append(board.copy(stack=False))
    return boards, moves


# ---------------------------------------------------------------------------
# Incremental JSONL eval cache & parallel Stockfish evaluation runner
# ---------------------------------------------------------------------------

def eval_cache_key(game_id: str, depth: int, multipv: int) -> str:
    return f"{game_id}:d{int(depth)}:mpv{int(multipv)}"


def _serialize_analyses(
    analyses: Mapping[int, PositionAnalysis],
) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for ply, an in sorted(analyses.items()):
        out[str(ply)] = [
            {
                "m": int(ln.multipv),
                "cp": ln.cp,
                "mate": ln.mate,
                "d": int(ln.depth),
                "pv": [mv.uci() for mv in ln.pv[:8]],
            }
            for ln in an.lines
        ]
    return out


def _deserialize_analyses(
    positions: Mapping[str, Any],
    depth: int,
    multipv: int,
    engine_name: str = "",
) -> Dict[int, PositionAnalysis]:
    out: Dict[int, PositionAnalysis] = {}
    for ply_str, raw_lines in positions.items():
        ply = int(ply_str)
        lines: List[PVLine] = []
        for item in raw_lines:
            pv_moves: List[chess.Move] = []
            for uci in item.get("pv") or ():
                try:
                    pv_moves.append(chess.Move.from_uci(uci))
                except ValueError:
                    break
            lines.append(
                PVLine(
                    multipv=int(item.get("m", len(lines) + 1)),
                    cp=item.get("cp"),
                    mate=item.get("mate"),
                    depth=int(item.get("d", depth)),
                    pv=tuple(pv_moves),
                )
            )
        lines.sort(key=lambda ln: ln.multipv)
        out[ply] = PositionAnalysis(
            fen="",
            target_depth=int(depth),
            multipv=int(multipv),
            lines=lines,
            finished=True,
            from_cache=True,
            engine_name=engine_name,
        )
    return out


def load_eval_cache(
    cache_path: Path | str,
    depth: int,
    multipv: int,
) -> Tuple[Dict[str, Dict[int, PositionAnalysis]], Dict[str, str]]:
    """Load cached Stockfish game analyses matching ``(depth, multipv)`` from JSONL."""
    p = Path(cache_path)
    cached: Dict[str, Dict[int, PositionAnalysis]] = {}
    engine_names: Dict[str, str] = {}
    if not p.is_file():
        return cached, engine_names

    target_d = int(depth)
    target_m = int(multipv)
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            if int(rec.get("depth", -1)) != target_d or int(rec.get("multipv", -1)) != target_m:
                continue
            gid = str(rec.get("game_id") or "")
            positions = rec.get("positions")
            if not gid or not isinstance(positions, dict):
                continue
            eng_name = str(rec.get("engine_name") or "")
            cached[gid] = _deserialize_analyses(positions, target_d, target_m, eng_name)
            if eng_name:
                engine_names[gid] = eng_name
    return cached, engine_names


def append_eval_cache(
    cache_path: Path | str,
    game_id: str,
    depth: int,
    multipv: int,
    analyses: Mapping[int, PositionAnalysis],
    engine_name: str = "",
) -> None:
    """Append one evaluated game to the incremental JSONL evaluation cache."""
    p = Path(cache_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "key": eval_cache_key(game_id, depth, multipv),
        "game_id": game_id,
        "depth": int(depth),
        "multipv": int(multipv),
        "engine_name": engine_name,
        "positions": _serialize_analyses(analyses),
    }
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")
        fh.flush()


# Worker state for ProcessPoolExecutor (module-level for Windows spawn)
_WORKER_ENGINE: Optional[StockfishEngine] = None


def _close_worker_engine() -> None:
    global _WORKER_ENGINE
    if _WORKER_ENGINE is not None:
        try:
            _WORKER_ENGINE.close(force=True)
        except Exception:
            pass
        _WORKER_ENGINE = None


def _is_stockfish_binary(path: Path) -> bool:
    if not path.is_file():
        return False
    name_low = path.name.lower()
    if not name_low.startswith("stockfish"):
        return False
    if sys.platform == "win32":
        return path.suffix.lower() == ".exe"
    if path.suffix.lower() in {".txt", ".md", ".json", ".py", ".sh", ".tar", ".gz", ".zip"}:
        return False
    return os.access(path, os.X_OK)


def resolve_stockfish_path(stockfish_path: str = "") -> str:
    """Resolve and validate a Stockfish binary path across Windows and Linux/Kaggle."""
    raw = (stockfish_path or "").strip()
    if raw:
        candidate = Path(raw).expanduser()
        if candidate.is_file():
            if sys.platform != "win32" and not os.access(candidate, os.X_OK):
                raise PermissionError(
                    f"Stockfish binary is not executable: {candidate}. Run: chmod +x {candidate}"
                )
            return str(candidate)
        if candidate.is_dir():
            found = sorted(p for p in candidate.rglob("stockfish*") if _is_stockfish_binary(p))
            if found:
                return str(found[0])
            raise FileNotFoundError(
                f"No executable Stockfish binary found inside directory: {candidate}"
            )
        which_hit = shutil.which(raw)
        if which_hit:
            return which_hit
        raise FileNotFoundError(f"Stockfish executable not found at: {raw}")

    sf_path = find_stockfish("")
    if sf_path:
        p = Path(sf_path)
        if sys.platform != "win32" and p.is_file() and not os.access(p, os.X_OK):
            raise PermissionError(
                f"Stockfish binary is not executable: {p}. Run: chmod +x {p}"
            )
        return str(p)

    which_default = shutil.which("stockfish")
    if which_default:
        return which_default

    raise FileNotFoundError(
        "Stockfish executable not found. Provide --stockfish, set FOXY_STOCKFISH, "
        "or place Stockfish in engine/ or PATH."
    )


def _init_eval_worker(stockfish_path: str, threads: int, hash_mb: int) -> None:
    global _WORKER_ENGINE
    # Defensive reset so no parent engine handle is ever reused under any start method.
    _WORKER_ENGINE = None
    _WORKER_ENGINE = StockfishEngine(
        stockfish_path,
        threads=int(threads),
        hash_mb=int(hash_mb),
    )
    _WORKER_ENGINE.start()
    # Register multiprocessing Finalize so the engine and python-chess's
    # background event-loop thread shut down BEFORE CPython joins non-daemon
    # threads at worker exit (avoids ProcessPoolExecutor.shutdown hangs on Windows & Linux).
    _mp_util.Finalize(None, _close_worker_engine, exitpriority=10)
    atexit.register(_close_worker_engine)


def _evaluate_one_with_engine(
    engine: StockfishEngine,
    game_id: str,
    moves_uci: Tuple[str, ...],
    depth: int,
    multipv: int,
    time_limit: Optional[float],
) -> Tuple[str, str, Dict[str, List[Dict[str, Any]]]]:
    board = chess.Board()
    boards: List[chess.Board] = [board.copy(stack=False)]
    for uci in moves_uci:
        board.push(chess.Move.from_uci(uci))
        boards.append(board.copy(stack=False))

    analyses: Dict[int, PositionAnalysis] = {}
    for ply, b in enumerate(boards):
        if b.is_game_over():
            continue
        an = engine.analyse(b, depth=depth, multipv=multipv, time_limit=time_limit)
        analyses[ply] = an

    return game_id, engine.name, _serialize_analyses(analyses)


def _worker_evaluate_game(
    task: Tuple[str, Tuple[str, ...], int, int, Optional[float]],
) -> Tuple[str, str, Dict[str, List[Dict[str, Any]]]]:
    if _WORKER_ENGINE is None:
        raise RuntimeError("Stockfish worker engine not initialized.")
    game_id, moves_uci, depth, multipv, time_limit = task
    return _evaluate_one_with_engine(
        _WORKER_ENGINE,
        game_id,
        moves_uci,
        depth,
        multipv,
        time_limit,
    )


def evaluate_games(
    games: Sequence[GameRecord],
    *,
    depth: int = 14,
    multipv: int = 3,
    workers: int = 4,
    threads: int = 2,
    hash_mb: int = 64,
    time_limit: Optional[float] = 20.0,
    stockfish_path: str = "",
    cache_path: Optional[Path | str] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> Tuple[Dict[str, Dict[int, PositionAnalysis]], str]:
    """Evaluate games with parallel Stockfish workers and incremental JSONL cache.

    Returns ``(analyses_by_game_id, engine_name)``.
    """
    eff_limit = float(time_limit) if (time_limit is not None and float(time_limit) > 0.0) else None
    results: Dict[str, Dict[int, PositionAnalysis]] = {}
    engine_name = ""

    if cache_path is not None:
        cached, eng_names = load_eval_cache(cache_path, depth, multipv)
        for g in games:
            if g.game_id in cached:
                results[g.game_id] = cached[g.game_id]
                if not engine_name and g.game_id in eng_names:
                    engine_name = eng_names[g.game_id]

    pending = [g for g in games if g.game_id not in results]
    total = len(games)
    done = len(results)
    if progress_cb and done:
        progress_cb(done, total, f"Loaded {done}/{total} games from eval cache")

    if not pending:
        return results, engine_name

    sf_path = resolve_stockfish_path(stockfish_path)

    tasks = [
        (g.game_id, g.moves_uci, int(depth), int(multipv), eff_limit)
        for g in pending
    ]

    num_workers = max(1, min(int(workers), len(tasks)))
    if num_workers == 1:
        eng = StockfishEngine(sf_path, threads=int(threads), hash_mb=int(hash_mb))
        try:
            eng.start()
            for task in tasks:
                gid, ename, serialized = _evaluate_one_with_engine(eng, *task)
                if ename and not engine_name:
                    engine_name = ename
                an_map = _deserialize_analyses(serialized, depth, multipv, ename)
                results[gid] = an_map
                if cache_path is not None:
                    append_eval_cache(cache_path, gid, depth, multipv, an_map, ename)
                done += 1
                if progress_cb:
                    progress_cb(done, total, f"Evaluated {gid[:8]}")
        finally:
            eng.close(force=True)
    else:
        # Always use "spawn" context so Linux/Kaggle notebooks (which run multi-threaded
        # kernels) never hit fork-with-threads deadlocks or inherit open engine pipes.
        mp_ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=num_workers,
            mp_context=mp_ctx,
            initializer=_init_eval_worker,
            initargs=(sf_path, int(threads), int(hash_mb)),
        ) as pool:
            futures = {pool.submit(_worker_evaluate_game, task): task[0] for task in tasks}
            for fut in as_completed(futures):
                gid, ename, serialized = fut.result()
                if ename and not engine_name:
                    engine_name = ename
                an_map = _deserialize_analyses(serialized, depth, multipv, ename)
                results[gid] = an_map
                if cache_path is not None:
                    append_eval_cache(cache_path, gid, depth, multipv, an_map, ename)
                done += 1
                if progress_cb:
                    progress_cb(done, total, f"Evaluated {gid[:8]}")

    return results, engine_name


# ---------------------------------------------------------------------------
# Production-parity feature extraction
# ---------------------------------------------------------------------------

def extract_side_features(
    boards: Sequence[chess.Board],
    moves: Sequence[chess.Move],
    analyses: Mapping[int, PositionAnalysis],
    *,
    opening_book: Optional[OpeningBook] = None,
    criteria: Optional[ReviewCriteria] = None,
    min_informative_moves: int = 10,
) -> Dict[chess.Color, Optional[PlayerGameFeatures]]:
    """Extract per-side game rating features with exact production parity.

    Mirrors ``foxy.review.classify._classify_single`` for:
      - ``_line_win_prob`` (using ``foxy.evalutil.bar_fraction``)
      - ECO opening book exclusion (``last_book_ply``, ``max_book_ply``, ``book_max_wp_loss``)
      - horizon-noise guard (``is_best_move`` and played move present in MultiPV)
      - exclusion of forced single-legal moves
    """
    if len(boards) < len(moves):
        raise ValueError("boards must have at least len(moves) entries")

    crit = criteria or ReviewCriteria()
    book = opening_book if opening_book is not None else default_opening_book()
    opening = book.identify(list(boards)) if book is not None else None
    last_book_ply = opening.last_book_ply if opening is not None else 0

    per_side: Dict[chess.Color, List[Tuple[float, float, float]]] = {
        chess.WHITE: [],
        chess.BLACK: [],
    }
    # Each tuple: (wp_loss, gap, difficulty_weight)

    for idx, move in enumerate(moves):
        ply = idx + 1
        board_before = boards[idx]
        mover = board_before.turn
        if ply < len(boards):
            after = boards[ply]
        else:
            after = board_before.copy(stack=False)
            after.push(move)

        an_before = analyses.get(idx)
        an_after = analyses.get(ply)
        if an_before is None or (an_before.top is None and not board_before.is_game_over()):
            continue
        if (an_after is None or an_after.top is None) and not after.is_game_over():
            continue

        best_line = an_before.top
        second_line = an_before.lines[1] if len(an_before.lines) >= 2 else None
        after_line = an_after.top if an_after else None

        wp_before = _line_win_prob(best_line, mover, board_before)
        wp_after = _line_win_prob(after_line, mover, after)
        wp_loss_after = max(0.0, wp_before - wp_after)

        best_move = best_line.best if best_line else None
        is_best_move = (best_move == move) or after.is_checkmate()

        # Exact horizon-noise guard from foxy.review.classify._classify_single
        if is_best_move:
            wp_loss = 0.0
            wp_after = max(wp_after, wp_before)
        else:
            wp_loss = wp_loss_after
            for ln in an_before.lines:
                if ln.best == move:
                    wp_pv = _line_win_prob(ln, mover, board_before)
                    wp_loss = min(wp_loss_after, max(0.0, wp_before - wp_pv))
                    wp_after = max(wp_after, wp_pv)
                    break

        # Exact book exclusion from foxy.review.classify._classify_single
        in_book = ply <= last_book_ply
        if in_book and ply <= crit.max_book_ply and wp_loss <= crit.book_max_wp_loss:
            continue

        # Exclude single-legal moves (forced recaptures / only legal king move)
        if board_before.legal_moves.count() <= 1:
            continue

        if second_line is not None and best_line is not None:
            wp_second = _line_win_prob(second_line, mover, board_before)
            gap = max(0.0, wp_before - wp_second)
        else:
            gap = 0.0

        comp = 1.0 - abs(2.0 * wp_before - 1.0)
        weight = 0.5 + comp + 2.0 * gap
        per_side[mover].append((wp_loss, gap, weight))

    out: Dict[chess.Color, Optional[PlayerGameFeatures]] = {}
    min_n = max(1, int(min_informative_moves))
    for color in (chess.WHITE, chess.BLACK):
        rows = per_side[color]
        n = len(rows)
        if n < min_n:
            out[color] = None
            continue
        losses = [r[0] for r in rows]
        gaps = [r[1] for r in rows]
        weights = [r[2] for r in rows]

        mean_loss = sum(losses) / n
        log_mean_loss = math.log1p(mean_loss * 100.0)
        total_w = sum(weights)
        diff_weighted_loss = (
            sum(w * l for w, l in zip(weights, losses)) / total_w
            if total_w > 0.0
            else mean_loss
        )
        mean_diff = sum(gaps) / n
        severe_rate = sum(1 for l in losses if l >= 0.10) / n
        blunder_rate = sum(1 for l in losses if l >= 0.20) / n
        exact_best_rate = sum(1 for l in losses if l <= 0.002) / n

        out[color] = PlayerGameFeatures(
            mean_loss=mean_loss,
            log_mean_loss=log_mean_loss,
            difficulty_weighted_loss=diff_weighted_loss,
            mean_difficulty=mean_diff,
            severe_error_rate=severe_rate,
            blunder_rate=blunder_rate,
            exact_best_rate=exact_best_rate,
            informative_moves=n,
        )

    return out


def build_observations(
    games: Sequence[GameRecord],
    analyses_by_game: Mapping[str, Mapping[int, PositionAnalysis]],
    *,
    opening_book: Optional[OpeningBook] = None,
    criteria: Optional[ReviewCriteria] = None,
    min_informative_moves: int = 10,
) -> List[RatingObservation]:
    """Build player-side ``RatingObservation`` records from evaluated games."""
    book = opening_book if opening_book is not None else default_opening_book()
    crit = criteria or ReviewCriteria()
    observations: List[RatingObservation] = []

    for g in games:
        an = analyses_by_game.get(g.game_id)
        if not an:
            continue
        boards, moves = game_boards_and_moves(g)
        side_feats = extract_side_features(
            boards,
            moves,
            an,
            opening_book=book,
            criteria=crit,
            min_informative_moves=min_informative_moves,
        )
        w_feat = side_feats.get(chess.WHITE)
        if w_feat is not None:
            observations.append(
                RatingObservation(
                    game_id=g.game_id,
                    player_id=g.white_id,
                    opponent_id=g.black_id,
                    color="white",
                    time_control=g.time_control,
                    elo=float(g.white_elo),
                    features=w_feat,
                )
            )
        b_feat = side_feats.get(chess.BLACK)
        if b_feat is not None:
            observations.append(
                RatingObservation(
                    game_id=g.game_id,
                    player_id=g.black_id,
                    opponent_id=g.white_id,
                    color="black",
                    time_control=g.time_control,
                    elo=float(g.black_elo),
                    features=b_feat,
                )
            )

    return observations


# ---------------------------------------------------------------------------
# Player-grouped connected-component splitting (zero player & zero game leakage)
# ---------------------------------------------------------------------------

def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _connected_components(observations: Sequence[Any]) -> List[List[Any]]:
    """Group observations into connected components of the player-game graph."""
    parent: Dict[Tuple[str, str], Tuple[str, str]] = {}

    def find(x: Tuple[str, str]) -> Tuple[str, str]:
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        curr = x
        while parent[curr] != root:
            nxt = parent[curr]
            parent[curr] = root
            curr = nxt
        return root

    def union(a: Tuple[str, str], b: Tuple[str, str]) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    obs_keys: List[Tuple[str, str]] = []
    for idx, obs in enumerate(observations):
        pid = _get_field(obs, "player_id")
        oid = _get_field(obs, "opponent_id")
        gid = _get_field(obs, "game_id")

        p_node = ("p", str(pid)) if pid else ("i", str(idx))
        find(p_node)
        if oid:
            union(p_node, ("p", str(oid)))
        if gid:
            union(p_node, ("g", str(gid)))
        obs_keys.append(p_node)

    grouped: Dict[Tuple[str, str], List[Any]] = defaultdict(list)
    for obs, key in zip(observations, obs_keys):
        grouped[find(key)].append(obs)
    return list(grouped.values())


def _dominant_time_control(comp: Sequence[Any]) -> str:
    """Return the dominant time control of a connected component (deterministic tie-break)."""
    counts: Dict[str, int] = defaultdict(int)
    for obs in comp:
        tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
        counts[tc] += 1
    tc_order = {tc: idx for idx, tc in enumerate(SUPPORTED_TIME_CONTROLS)}
    return min(
        counts.keys(),
        key=lambda tc: (-counts[tc], tc_order.get(tc, len(tc_order)), tc),
    )


def _ordered_tc_buckets(
    components: Sequence[List[Any]],
) -> List[Tuple[str, List[List[Any]]]]:
    by_tc: Dict[str, List[List[Any]]] = defaultdict(list)
    for comp in components:
        by_tc[_dominant_time_control(comp)].append(comp)
    ordered_keys = [tc for tc in SUPPORTED_TIME_CONTROLS if tc in by_tc]
    extra_keys = sorted(tc for tc in by_tc if tc not in SUPPORTED_TIME_CONTROLS)
    return [(tc, by_tc[tc]) for tc in ordered_keys + extra_keys]


def split_by_player(
    observations: Sequence[Any],
    test_fraction: float = 0.25,
    seed: int = 42,
) -> Tuple[List[Any], List[Any]]:
    """Split observations into ``(train, test)`` with zero player and zero game leakage.

    Groups observations by connected components of the player-game graph (two
    players who played each other belong to the same component) and assigns
    whole components to train or test, stratified by BOTH dominant time control
    and mean rating while balancing component sizes.
    """
    obs_list = list(observations)
    n_total = len(obs_list)
    if n_total == 0 or test_fraction <= 0.0:
        return obs_list, []
    if test_fraction >= 1.0:
        return [], obs_list

    components = _connected_components(obs_list)
    if len(components) < 2:
        return obs_list, []

    rng = random.Random(seed)
    tf = float(test_fraction)
    train: List[Any] = []
    test: List[Any] = []
    all_comp_meta: List[Tuple[float, int, float, List[Any]]] = []

    for _, tc_comps in _ordered_tc_buckets(components):
        comp_meta: List[Tuple[float, int, float, List[Any]]] = []
        for comp in tc_comps:
            elos = [float(_get_field(o, "elo", 1500.0)) for o in comp]
            mean_elo = sum(elos) / len(elos)
            item = (mean_elo, len(comp), rng.random(), comp)
            comp_meta.append(item)
            all_comp_meta.append(item)

        # Sort by mean rating (seeded tie-break) so strata span the full Elo range per TC
        comp_meta.sort(key=lambda item: (item[0], item[2]))

        n_comps = len(comp_meta)
        tc_total = sum(item[1] for item in comp_meta)
        tc_target = tc_total * tf
        n_strata = max(1, min(n_comps, int(round(n_comps * tf))))
        strata: List[List[Tuple[float, int, float, List[Any]]]] = [[] for _ in range(n_strata)]
        for idx, item in enumerate(comp_meta):
            s_idx = min(n_strata - 1, (idx * n_strata) // n_comps)
            strata[s_idx].append(item)

        tc_test_count = 0
        tc_seen_count = 0

        for stratum in strata:
            rng.shuffle(stratum)
            for _, size, _, comp in stratum:
                tc_seen_count += size
                cum_target = tc_seen_count * tf
                would_leave_train = n_total - (len(test) + size)
                if would_leave_train < 1:
                    train.extend(comp)
                    continue

                err_if_skip = abs(tc_test_count - cum_target)
                err_if_take = abs((tc_test_count + size) - cum_target)
                tc_ok = (tc_test_count + size) <= max(tc_target * 1.35, tc_target + size * 0.5)
                if tc_test_count < cum_target and err_if_take <= err_if_skip and tc_ok:
                    test.extend(comp)
                    tc_test_count += size
                else:
                    train.extend(comp)

    # Guarantee non-empty test split when >= 2 components exist
    if not test and len(components) >= 2:
        smallest = min(all_comp_meta, key=lambda item: (item[1], item[2]))[3]
        smallest_ids = {id(o) for o in smallest}
        test = list(smallest)
        train = [o for o in obs_list if id(o) not in smallest_ids]

    return train, test


def kfold_by_player(
    observations: Sequence[Any],
    n_folds: int = 5,
    seed: int = 42,
) -> List[Tuple[List[Any], List[Any]]]:
    """Build player-grouped K-fold splits balanced by time control & Elo with zero leakage."""
    obs_list = list(observations)
    components = _connected_components(obs_list)
    k = min(max(2, int(n_folds)), len(components))
    if len(components) < 2:
        return []

    rng = random.Random(seed)
    folds: List[List[Any]] = [[] for _ in range(k)]
    fold_sizes = [0] * k
    fold_tc_sizes: List[Dict[str, int]] = [defaultdict(int) for _ in range(k)]

    for tc, tc_comps in _ordered_tc_buckets(components):
        comp_meta = []
        for comp in tc_comps:
            elos = [float(_get_field(o, "elo", 1500.0)) for o in comp]
            comp_meta.append((sum(elos) / len(elos), len(comp), rng.random(), comp))
        comp_meta.sort(key=lambda item: (item[0], item[2]))

        # Assign components in blocks of k (shuffled per rating band), balancing TC & total fold size
        for start in range(0, len(comp_meta), k):
            block = comp_meta[start : start + k]
            rng.shuffle(block)
            for _, size, _, comp in block:
                target_fold = min(
                    range(k),
                    key=lambda f: (fold_tc_sizes[f][tc], fold_sizes[f], rng.random()),
                )
                folds[target_fold].extend(comp)
                fold_sizes[target_fold] += size
                fold_tc_sizes[target_fold][tc] += size

    splits: List[Tuple[List[Any], List[Any]]] = []
    for val_idx in range(k):
        val_obs = folds[val_idx]
        if not val_obs:
            continue
        tr_obs = [o for f_idx, f_obs in enumerate(folds) if f_idx != val_idx for o in f_obs]
        if not tr_obs:
            continue
        splits.append((tr_obs, val_obs))
    return splits


# ---------------------------------------------------------------------------
# Pure-Python Ridge regression & uncertainty calibration
# ---------------------------------------------------------------------------

def _solve_linear_system(a_mat: List[List[float]], b_vec: List[float]) -> List[float]:
    """Solve ``A x = b`` via Gaussian elimination with partial pivoting."""
    n = len(b_vec)
    aug = [list(a_mat[i]) + [float(b_vec[i])] for i in range(n)]

    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        pivot_val = aug[pivot_row][col]
        if abs(pivot_val) < 1e-12:
            raise ValueError("Singular matrix encountered while solving Ridge system.")
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]

        inv_pivot = 1.0 / aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] *= inv_pivot

        for r in range(col + 1, n):
            factor = aug[r][col]
            if factor == 0.0:
                continue
            for j in range(col, n + 1):
                aug[r][j] -= factor * aug[col][j]

    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = aug[i][n]
        for j in range(i + 1, n):
            s -= aug[i][j] * x[j]
        x[i] = s
    return x


def _extract_numeric_features(obs: Any) -> Dict[str, float]:
    feats = _get_field(obs, "features", obs)
    return {name: float(_get_field(feats, name, 0.0)) for name in FEATURE_NAMES}


def _fit_ridge_core(
    train_obs: Sequence[Any],
    l2_alpha: float,
) -> Tuple[Dict[str, float], Dict[str, float], float, Dict[str, float], Dict[str, float]]:
    """Fit standardized Ridge linear regression with explicit time-control offsets."""
    n = len(train_obs)
    if n == 0:
        raise ValueError("Cannot fit rating model on empty training data.")

    raw_rows = [_extract_numeric_features(obs) for obs in train_obs]
    tcs = [str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL)) for obs in train_obs]
    ys = [float(_get_field(obs, "elo")) for obs in train_obs]

    means: Dict[str, float] = {}
    stds: Dict[str, float] = {}
    for name in FEATURE_NAMES:
        vals = [r[name] for r in raw_rows]
        mu = sum(vals) / n
        var = sum((v - mu) ** 2 for v in vals) / n
        sd = math.sqrt(var) if var > 1e-12 else 1.0
        means[name] = mu
        stds[name] = sd

    # Design columns: [1.0, z_1..z_7, is_bullet, is_rapid, is_classical]
    p = 1 + len(FEATURE_NAMES) + len(NON_REF_TIME_CONTROLS)
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p

    for row, tc, y in zip(raw_rows, tcs, ys):
        x = [1.0]
        for name in FEATURE_NAMES:
            x.append((row[name] - means[name]) / stds[name])
        for tc_name in NON_REF_TIME_CONTROLS:
            x.append(1.0 if tc == tc_name else 0.0)

        for i in range(p):
            xi = x[i]
            if xi == 0.0:
                continue
            xty[i] += xi * y
            for j in range(i, p):
                xtx[i][j] += xi * x[j]

    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]

    alpha = max(1e-8, float(l2_alpha))
    for i in range(1, p):  # intercept (index 0) is unpenalized
        xtx[i][i] += alpha

    beta = _solve_linear_system(xtx, xty)
    intercept = beta[0]
    weights = {
        name: beta[1 + idx]
        for idx, name in enumerate(FEATURE_NAMES)
    }
    tc_offsets: Dict[str, float] = {REFERENCE_TIME_CONTROL: 0.0}
    offset_start = 1 + len(FEATURE_NAMES)
    for idx, tc_name in enumerate(NON_REF_TIME_CONTROLS):
        tc_offsets[tc_name] = beta[offset_start + idx]

    return means, stds, intercept, weights, tc_offsets


def _predict_raw(
    obs: Any,
    means: Mapping[str, float],
    stds: Mapping[str, float],
    intercept: float,
    weights: Mapping[str, float],
    tc_offsets: Mapping[str, float],
) -> float:
    feats = _extract_numeric_features(obs)
    pred = float(intercept)
    for name in FEATURE_NAMES:
        sd = float(stds[name]) or 1.0
        pred += float(weights[name]) * ((feats[name] - float(means[name])) / sd)
    tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
    pred += float(tc_offsets.get(tc, 0.0))
    return pred


def _conformal_quantile(values: Sequence[float], coverage: float) -> float:
    sv = sorted(float(v) for v in values)
    m = len(sv)
    if m == 0:
        return 1.28155
    q_idx = min(m - 1, max(0, math.ceil((m + 1) * coverage) - 1))
    return float(sv[q_idx])


def select_l2_alpha_cv(
    train_obs: Sequence[Any],
    l2_grid: Sequence[float] = DEFAULT_L2_GRID,
    *,
    n_folds: int = 5,
    seed: int = 42,
    metric: str = "rmse",
) -> Tuple[float, List[Dict[str, Any]]]:
    """Select Ridge ``l2_alpha`` via player-grouped inner K-fold CV on ``train_obs`` ONLY.

    Guarantees zero leakage from any held-out test set and zero player/game leakage
    between inner folds. Returns ``(best_alpha, cv_results)``.
    """
    obs_list = list(train_obs)
    if not obs_list:
        raise ValueError("train_obs must be non-empty.")

    candidates = sorted({
        float(a)
        for a in l2_grid
        if isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(float(a)) and float(a) > 0.0
    })
    if not candidates:
        raise ValueError("l2_grid must contain at least one positive finite float.")

    if metric not in {"rmse", "mae"}:
        raise ValueError("metric must be 'rmse' or 'mae'.")

    folds = kfold_by_player(obs_list, n_folds=n_folds, seed=seed)
    if not folds:
        fallback = candidates[len(candidates) // 2]
        return fallback, []

    cv_results: List[Dict[str, Any]] = []
    best_alpha = candidates[0]
    best_score = float("inf")

    for alpha in candidates:
        errs: List[float] = []
        actuals: List[float] = []
        for fold_train, fold_val in folds:
            f_means, f_stds, f_int, f_w, f_tc = _fit_ridge_core(fold_train, alpha)
            for obs in fold_val:
                pred = _predict_raw(obs, f_means, f_stds, f_int, f_w, f_tc)
                actual = float(_get_field(obs, "elo"))
                errs.append(pred - actual)
                actuals.append(actual)

        cnt = len(errs)
        mae = sum(abs(e) for e in errs) / cnt
        rmse = math.sqrt(sum(e * e for e in errs) / cnt)
        mean_a = sum(actuals) / cnt
        ss_tot = sum((a - mean_a) ** 2 for a in actuals)
        ss_res = sum(e * e for e in errs)
        r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else None

        cv_results.append({
            "l2_alpha": float(alpha),
            "oof_mae": round(mae, 2),
            "oof_rmse": round(rmse, 2),
            "oof_r2": round(r2, 4) if r2 is not None else None,
            "oof_count": cnt,
        })

        score = rmse if metric == "rmse" else mae
        # Prefer slightly stronger regularization on exact numerical ties
        if score < best_score - 1e-9 or (abs(score - best_score) <= 1e-9 and alpha > best_alpha):
            best_score = score
            best_alpha = alpha

    return best_alpha, cv_results


def fit_rating_model(
    train_obs: Sequence[Any],
    *,
    l2_alpha: float = 1.0,
    l2_grid: Optional[Sequence[float]] = None,
    target_coverage: float = 0.80,
    min_informative_moves: int = 10,
    n_ref: float = N_REF,
    min_half_width: int = DEFAULT_MIN_HALF_WIDTH,
    max_half_width: int = DEFAULT_MAX_HALF_WIDTH,
    oof_folds: int = 5,
    seed: int = 42,
) -> Dict[str, Any]:
    """Fit pure-Python Ridge rating model and calibrate OOF uncertainty intervals.

    When ``l2_grid`` is provided, performs player-grouped inner K-fold CV strictly
    on ``train_obs`` to pick ``l2_alpha`` (zero test leakage) and records
    ``l2_cv_results`` on the returned model dictionary.
    """
    obs_list = list(train_obs)
    if not obs_list:
        raise ValueError("train_obs must be non-empty.")

    l2_cv_results: Optional[List[Dict[str, Any]]] = None
    chosen_l2 = float(l2_alpha)
    if l2_grid is not None:
        chosen_l2, l2_cv_results = select_l2_alpha_cv(
            obs_list,
            l2_grid,
            n_folds=oof_folds,
            seed=seed,
        )

    means, stds, intercept, weights, tc_offsets = _fit_ridge_core(obs_list, chosen_l2)

    # Out-of-fold (player-grouped K-fold) residuals for uncertainty calibration
    oof_records: List[Tuple[str, float, int]] = []  # (time_control, residual, informative_moves)
    folds = kfold_by_player(obs_list, n_folds=oof_folds, seed=seed)
    if folds:
        for fold_train, fold_val in folds:
            f_means, f_stds, f_int, f_w, f_tc = _fit_ridge_core(fold_train, chosen_l2)
            for obs in fold_val:
                pred = _predict_raw(obs, f_means, f_stds, f_int, f_w, f_tc)
                actual = float(_get_field(obs, "elo"))
                tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
                feats = _get_field(obs, "features", obs)
                n_inf = int(_get_field(feats, "informative_moves", int(n_ref)))
                oof_records.append((tc, actual - pred, max(1, n_inf)))
    else:
        for obs in obs_list:
            pred = _predict_raw(obs, means, stds, intercept, weights, tc_offsets)
            actual = float(_get_field(obs, "elo"))
            tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
            feats = _get_field(obs, "features", obs)
            n_inf = int(_get_field(feats, "informative_moves", int(n_ref)))
            oof_records.append((tc, actual - pred, max(1, n_inf)))

    # Residual scale & per-TC conformal quantiles removing sample-size factor sqrt(1 + n_ref / N)
    cov = max(0.05, min(0.99, float(target_coverage)))
    norm_sq_all: List[float] = []
    norm_sq_by_tc: Dict[str, List[float]] = defaultdict(list)
    norm_abs_all: List[float] = []
    norm_abs_by_tc: Dict[str, List[float]] = defaultdict(list)
    for tc, resid, n_inf in oof_records:
        sf = math.sqrt(1.0 + float(n_ref) / max(1, n_inf))
        norm_abs = abs(resid) / sf
        norm_sq = norm_abs * norm_abs
        norm_sq_all.append(norm_sq)
        norm_sq_by_tc[tc].append(norm_sq)
        norm_abs_all.append(norm_abs)
        norm_abs_by_tc[tc].append(norm_abs)

    global_scale = max(1.0, math.sqrt(sum(norm_sq_all) / max(1, len(norm_sq_all))))
    q_global = _conformal_quantile(norm_abs_all, cov) if norm_abs_all else (1.28155 * global_scale)
    quantile_factor = max(0.1, q_global / max(global_scale, 1e-6))

    # Calibrate per-TC scales so runtime `quantile_factor * tc_scales[tc] * sqrt(1 + n_ref/N)`
    # matches the Empirical-Bayes shrunk per-TC conformal quantile while staying 100% compatible
    # with foxy/review/game_rating.py.
    tc_scales: Dict[str, float] = {}
    for tc in SUPPORTED_TIME_CONTROLS:
        abs_vals = norm_abs_by_tc.get(tc) or []
        cnt = len(abs_vals)
        if cnt >= 10:
            q_tc = _conformal_quantile(abs_vals, cov)
            shrink = cnt / (cnt + 15.0)
            eff_q_tc = shrink * q_tc + (1.0 - shrink) * q_global
            tc_scales[tc] = max(1.0, eff_q_tc / quantile_factor)
        elif cnt >= 5:
            raw_tc = max(1.0, math.sqrt(sum(norm_sq_by_tc[tc]) / cnt))
            shrink = cnt / (cnt + 10.0)
            tc_scales[tc] = max(1.0, shrink * raw_tc + (1.0 - shrink) * global_scale)
        else:
            tc_scales[tc] = global_scale

    by_tc_counts: Dict[str, int] = {tc: 0 for tc in SUPPORTED_TIME_CONTROLS}
    players: set[str] = set()
    games_set: set[str] = set()
    for obs in obs_list:
        tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
        if tc in by_tc_counts:
            by_tc_counts[tc] += 1
        pid = _get_field(obs, "player_id")
        if pid:
            players.add(str(pid))
        gid = _get_field(obs, "game_id")
        if gid:
            games_set.add(str(gid))

    model_dict: Dict[str, Any] = {
        "schema_version": MODEL_SCHEMA_VERSION,
        "model_name": "foxy_game_rating_ridge_v1",
        "disclaimer": DEFAULT_DISCLAIMER,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "min_informative_moves": int(min_informative_moves),
        "l2_alpha": float(chosen_l2),
        "reference_time_control": REFERENCE_TIME_CONTROL,
        "supported_time_controls": list(SUPPORTED_TIME_CONTROLS),
        "feature_names": list(FEATURE_NAMES),
        "scaler": {
            "mean": {k: round(v, 10) for k, v in means.items()},
            "std": {k: round(v, 10) for k, v in stds.items()},
        },
        "intercept": round(intercept, 6),
        "weights": {k: round(v, 6) for k, v in weights.items()},
        "time_control_offsets": {
            tc: round(float(tc_offsets.get(tc, 0.0)), 6)
            for tc in SUPPORTED_TIME_CONTROLS
        },
        "rating_bounds": {
            "min": int(DEFAULT_MIN_RATING),
            "max": int(DEFAULT_MAX_RATING),
        },
        "uncertainty": {
            "target_coverage": cov,
            "n_ref": float(n_ref),
            "quantile_factor": round(quantile_factor, 6),
            "global_scale": round(global_scale, 6),
            "time_control_scales": {
                tc: round(float(tc_scales[tc]), 6)
                for tc in SUPPORTED_TIME_CONTROLS
            },
            "min_half_width": int(min_half_width),
            "max_half_width": int(max_half_width),
            "oof_folds": len(folds),
            "oof_count": len(oof_records),
        },
        "training_summary": {
            "observations": len(obs_list),
            "unique_players": len(players),
            "unique_games": len(games_set),
            "by_time_control": by_tc_counts,
        },
    }
    if l2_cv_results is not None:
        model_dict["l2_cv_results"] = l2_cv_results
    return model_dict


# ---------------------------------------------------------------------------
# Runtime prediction & evaluation
# ---------------------------------------------------------------------------

def _resolve_time_control(time_control: Optional[str], model_dict: Mapping[str, Any]) -> str:
    ref = str(model_dict.get("reference_time_control", REFERENCE_TIME_CONTROL))
    supported = set(model_dict.get("supported_time_controls") or SUPPORTED_TIME_CONTROLS)
    if time_control:
        low = str(time_control).strip().lower()
        if low in supported:
            return low
        classified = classify_time_control(str(time_control))
        if classified in supported:
            return classified
    return ref


def estimate_game_rating(
    features: Optional[PlayerGameFeatures | Mapping[str, Any]],
    time_control: Optional[str],
    model_dict: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """Estimate Foxy Game Rating and uncertainty interval for one player side.

    Returns ``None`` if ``features`` is ``None`` or ``informative_moves`` is
    below ``model_dict["min_informative_moves"]``.
    """
    if features is None:
        return None

    min_moves = int(model_dict.get("min_informative_moves", 10))
    n_inf = int(_get_field(features, "informative_moves", 0))
    if n_inf < min_moves:
        return None

    tc = _resolve_time_control(time_control, model_dict)
    feature_names = model_dict.get("feature_names") or FEATURE_NAMES
    scaler = model_dict["scaler"]
    means = scaler["mean"]
    stds = scaler["std"]
    weights = model_dict["weights"]
    tc_offsets = model_dict.get("time_control_offsets") or {}

    pred = float(model_dict["intercept"])
    for name in feature_names:
        val = float(_get_field(features, name, 0.0))
        mu = float(means[name])
        sd = float(stds[name]) or 1.0
        pred += float(weights[name]) * ((val - mu) / sd)
    pred += float(tc_offsets.get(tc, 0.0))

    unc = model_dict["uncertainty"]
    n_ref = float(unc.get("n_ref", N_REF))
    q_factor = float(unc.get("quantile_factor", 1.28155))
    tc_scales = unc.get("time_control_scales") or {}
    scale = float(tc_scales.get(tc, unc.get("global_scale", 150.0)))
    raw_hw = q_factor * scale * math.sqrt(1.0 + n_ref / max(1, n_inf))

    min_hw = int(unc.get("min_half_width", DEFAULT_MIN_HALF_WIDTH))
    max_hw = int(unc.get("max_half_width", DEFAULT_MAX_HALF_WIDTH))
    half_width = int(round(max(min_hw, min(max_hw, raw_hw))))

    bounds = model_dict.get("rating_bounds") or {}
    min_r = int(bounds.get("min", DEFAULT_MIN_RATING))
    max_r = int(bounds.get("max", DEFAULT_MAX_RATING))

    rating = int(round(max(min_r, min(max_r, pred))))
    lower = max(min_r, rating - half_width)
    upper = min(max_r, rating + half_width)

    return {
        "rating": rating,
        "lower": lower,
        "upper": upper,
        "half_width": half_width,
        "informative_moves": n_inf,
        "time_control": tc,
    }


def _compute_metrics_slice(
    rows: Sequence[Tuple[float, Dict[str, Any], str]],
) -> Dict[str, Any]:
    count = len(rows)
    if count == 0:
        return {
            "count": 0,
            "unique_players": 0,
            "mae": None,
            "rmse": None,
            "bias": None,
            "r2": None,
            "pearson_r": None,
            "coverage": None,
            "mean_half_width": None,
        }

    actuals = [r[0] for r in rows]
    preds = [float(r[1]["rating"]) for r in rows]
    lowers = [float(r[1]["lower"]) for r in rows]
    uppers = [float(r[1]["upper"]) for r in rows]
    hws = [float(r[1]["half_width"]) for r in rows]
    players = {r[2] for r in rows if r[2]}

    diffs = [p - a for a, p in zip(actuals, preds)]
    mae = sum(abs(d) for d in diffs) / count
    rmse = math.sqrt(sum(d * d for d in diffs) / count)
    bias = sum(diffs) / count
    coverage = sum(1 for a, lo, hi in zip(actuals, lowers, uppers) if lo <= a <= hi) / count
    mean_hw = sum(hws) / count

    r2: Optional[float] = None
    pearson_r: Optional[float] = None
    if count >= 2:
        mean_a = sum(actuals) / count
        mean_p = sum(preds) / count
        ss_res = sum((a - p) ** 2 for a, p in zip(actuals, preds))
        ss_tot = sum((a - mean_a) ** 2 for a in actuals)
        if ss_tot > 1e-12:
            r2 = 1.0 - (ss_res / ss_tot)

        var_p = sum((p - mean_p) ** 2 for p in preds)
        if ss_tot > 1e-12 and var_p > 1e-12:
            cov_ap = sum((a - mean_a) * (p - mean_p) for a, p in zip(actuals, preds))
            pearson_r = cov_ap / math.sqrt(ss_tot * var_p)

    return {
        "count": count,
        "unique_players": len(players),
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "bias": round(bias, 2),
        "r2": round(r2, 4) if r2 is not None else None,
        "pearson_r": round(pearson_r, 4) if pearson_r is not None else None,
        "coverage": round(coverage, 4),
        "mean_half_width": round(mean_hw, 2),
    }


def evaluate_model(
    test_obs: Sequence[Any],
    model_dict: Mapping[str, Any],
) -> Dict[str, Any]:
    """Evaluate a calibrated model overall and per time control."""
    all_rows: List[Tuple[float, Dict[str, Any], str]] = []
    by_tc_rows: Dict[str, List[Tuple[float, Dict[str, Any], str]]] = {
        tc: [] for tc in SUPPORTED_TIME_CONTROLS
    }
    skipped = 0

    for obs in test_obs:
        feats = _get_field(obs, "features", obs)
        tc = str(_get_field(obs, "time_control", REFERENCE_TIME_CONTROL))
        est = estimate_game_rating(feats, tc, model_dict)
        if est is None:
            skipped += 1
            continue
        actual = float(_get_field(obs, "elo"))
        pid = str(_get_field(obs, "player_id", ""))
        row = (actual, est, pid)
        all_rows.append(row)
        by_tc_rows.setdefault(est["time_control"], []).append(row)

    return {
        "overall": _compute_metrics_slice(all_rows),
        "by_time_control": {
            tc: _compute_metrics_slice(by_tc_rows.get(tc, []))
            for tc in SUPPORTED_TIME_CONTROLS
        },
        "skipped": skipped,
    }


def _extract_test_metrics(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    if "overall" in payload:
        return payload
    meta = payload.get("calibration_metadata")
    if isinstance(meta, Mapping) and isinstance(meta.get("test_metrics"), Mapping):
        return meta["test_metrics"]
    raise ValueError("Expected evaluate_model metrics dict or calibrated model with test_metrics.")


def _diff_metric(new_val: Optional[float], base_val: Optional[float], digits: int = 2) -> Optional[float]:
    if new_val is None or base_val is None:
        return None
    return round(float(new_val) - float(base_val), digits)


def compare_with_baseline(
    new_metrics: Mapping[str, Any],
    baseline_metrics: Mapping[str, Any],
    *,
    target_coverage: float = 0.80,
) -> Dict[str, Any]:
    """Compare candidate held-out test metrics against a baseline model or metrics dict."""
    new_m = _extract_test_metrics(new_metrics)
    base_m = _extract_test_metrics(baseline_metrics)

    def _compare_slice(n_s: Mapping[str, Any], b_s: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "baseline": dict(b_s),
            "new": dict(n_s),
            "delta": {
                "mae": _diff_metric(n_s.get("mae"), b_s.get("mae"), 2),
                "rmse": _diff_metric(n_s.get("rmse"), b_s.get("rmse"), 2),
                "bias": _diff_metric(n_s.get("bias"), b_s.get("bias"), 2),
                "r2": _diff_metric(n_s.get("r2"), b_s.get("r2"), 4),
                "pearson_r": _diff_metric(n_s.get("pearson_r"), b_s.get("pearson_r"), 4),
                "coverage": _diff_metric(n_s.get("coverage"), b_s.get("coverage"), 4),
                "mean_half_width": _diff_metric(
                    n_s.get("mean_half_width"), b_s.get("mean_half_width"), 2
                ),
            },
        }

    overall_cmp = _compare_slice(new_m.get("overall") or {}, base_m.get("overall") or {})
    new_by_tc = new_m.get("by_time_control") or {}
    base_by_tc = base_m.get("by_time_control") or {}
    by_tc_cmp = {
        tc: _compare_slice(new_by_tc.get(tc) or {}, base_by_tc.get(tc) or {})
        for tc in SUPPORTED_TIME_CONTROLS
    }

    d_overall = overall_cmp["delta"]
    reasons: List[str] = []
    mae_d = d_overall.get("mae")
    rmse_d = d_overall.get("rmse")
    r2_d = d_overall.get("r2")
    r_d = d_overall.get("pearson_r")
    new_cov = (overall_cmp["new"] or {}).get("coverage")
    base_cov = (overall_cmp["baseline"] or {}).get("coverage")

    mae_ok = mae_d is not None and mae_d <= 0.0
    rmse_ok = rmse_d is not None and rmse_d <= 0.0
    if mae_d is not None:
        reasons.append(f"Overall MAE delta: {mae_d:+.2f}")
    if rmse_d is not None:
        reasons.append(f"Overall RMSE delta: {rmse_d:+.2f}")
    if r2_d is not None:
        reasons.append(f"Overall R2 delta: {r2_d:+.4f}")
    if r_d is not None:
        reasons.append(f"Overall r delta: {r_d:+.4f}")
    if new_cov is not None and base_cov is not None:
        new_err = abs(float(new_cov) - float(target_coverage))
        base_err = abs(float(base_cov) - float(target_coverage))
        reasons.append(
            f"Overall Coverage: {base_cov * 100.0:.1f}% -> {new_cov * 100.0:.1f}% "
            f"(target {target_coverage * 100.0:.0f}%, |err| {base_err * 100.0:.1f}pp -> {new_err * 100.0:.1f}pp)"
        )

    recommend_update = bool(mae_ok and rmse_ok)
    return {
        "overall": overall_cmp,
        "by_time_control": by_tc_cmp,
        "recommendation": "update" if recommend_update else "keep_baseline",
        "reasons": reasons,
    }


def format_baseline_comparison(comparison: Mapping[str, Any]) -> str:
    """Format a baseline vs. new model comparison report for terminal/notebook output."""

    def _f(v: Optional[float], d: int = 1, pct: bool = False, signed: bool = False) -> str:
        if v is None:
            return "n/a"
        if pct:
            fmt = f"{{:{'+' if signed else ''}.1f}}%"
            return fmt.format(float(v) * 100.0)
        fmt = f"{{:{'+' if signed else ''}.{d}f}}"
        return fmt.format(float(v))

    lines = [
        "\n=== Baseline vs. New Model Comparison (Held-Out Test Split) ===",
        (
            f"{'Slice':<10} {'N(b/n)':>9} "
            f"{'MAE(b->n)':>15} {'dMAE':>7} "
            f"{'RMSE(b->n)':>15} {'dRMSE':>7} "
            f"{'r(b->n)':>13} {'Cov(b->n)':>15}"
        ),
    ]
    lines.append("-" * len(lines[-1]))

    rows = [("overall", comparison["overall"])] + [
        (tc, comparison["by_time_control"][tc]) for tc in SUPPORTED_TIME_CONTROLS
    ]
    for label, sl in rows:
        b = sl["baseline"]
        n = sl["new"]
        d = sl["delta"]
        n_pair = f"{b.get('count', 0)}/{n.get('count', 0)}"
        mae_pair = f"{_f(b.get('mae'), 1)}->{_f(n.get('mae'), 1)}"
        rmse_pair = f"{_f(b.get('rmse'), 1)}->{_f(n.get('rmse'), 1)}"
        r_pair = f"{_f(b.get('pearson_r'), 3)}->{_f(n.get('pearson_r'), 3)}"
        cov_pair = f"{_f(b.get('coverage'), pct=True)}->{_f(n.get('coverage'), pct=True)}"
        lines.append(
            f"{label:<10} {n_pair:>9} "
            f"{mae_pair:>15} {_f(d.get('mae'), 1, signed=True):>7} "
            f"{rmse_pair:>15} {_f(d.get('rmse'), 1, signed=True):>7} "
            f"{r_pair:>13} {cov_pair:>15}"
        )

    rec = str(comparison.get("recommendation", "keep_baseline")).upper()
    lines.append(f"\nRecommendation: {rec}")
    for reason in comparison.get("reasons") or ():
        lines.append(f"  - {reason}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# JSON serialization / deserialization
# ---------------------------------------------------------------------------

_REQUIRED_MODEL_KEYS = (
    "disclaimer",
    "min_informative_moves",
    "feature_names",
    "scaler",
    "intercept",
    "weights",
    "time_control_offsets",
    "uncertainty",
)


def save_rating_model(path: Path | str, model_dict: Mapping[str, Any]) -> Path:
    """Persist a calibrated rating model dictionary as formatted JSON."""
    payload = dict(model_dict)
    if not str(payload.get("disclaimer") or "").strip():
        payload["disclaimer"] = DEFAULT_DISCLAIMER
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return out_path


def load_rating_model(path: Path | str) -> Dict[str, Any]:
    """Load and validate a calibrated rating model JSON file."""
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in rating model file: {p}")
    missing = [k for k in _REQUIRED_MODEL_KEYS if k not in raw]
    if missing:
        raise ValueError(f"Rating model missing required keys: {', '.join(missing)}")
    if not isinstance(raw["scaler"], dict) or "mean" not in raw["scaler"] or "std" not in raw["scaler"]:
        raise ValueError("Rating model 'scaler' must contain 'mean' and 'std'.")
    return raw


# ---------------------------------------------------------------------------
# Optional reproducible public PGN sampler (no auth, polite rate-limiting)
# ---------------------------------------------------------------------------

def _split_pgn_blocks(text: str) -> List[str]:
    blocks: List[str] = []
    stream = io.StringIO(text)
    while True:
        try:
            g = chess.pgn.read_game(stream)
        except (ValueError, KeyError):
            break
        if g is None:
            break
        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
        blocks.append(g.accept(exporter))
    return blocks


def _map_lichess_perf_to_tc(perf_key: str) -> Optional[str]:
    key = (perf_key or "").strip().lower()
    if key in {"ultrabullet", "bullet"}:
        return "bullet"
    if key in {"blitz", "rapid", "classical"}:
        return key
    return None


def _band_quotas(target_per_tc: int) -> Dict[str, int]:
    total = max(0, int(target_per_tc))
    base = total // len(ELO_BAND_NAMES)
    rem = total - base * len(ELO_BAND_NAMES)
    quotas = {b: base for b in ELO_BAND_NAMES}
    # Distribute remainder to intermediate first, then advanced
    for b in ("intermediate", "advanced", "beginner"):
        if rem <= 0:
            break
        quotas[b] += 1
        rem -= 1
    return quotas


def _seed_from_lichess_tournaments(
    session: Any,
    queues: Dict[str, Dict[str, deque[str]]],
    seen_users: Dict[str, set[str]],
    fallback_queues: Dict[str, deque[str]],
    fallback_seen: Dict[str, set[str]],
    rng: random.Random,
    *,
    timeout: float,
    delay_s: float,
    max_tournaments_per_tc_band: int = 3,
    results_per_tournament: int = 60,
) -> None:
    """Seed beginner/intermediate/advanced players from public Lichess rated arena tournaments."""
    try:
        resp = session.get(
            "https://lichess.org/api/tournament",
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
    except requests.RequestException:
        return
    if getattr(resp, "status_code", 0) != 200:
        return
    try:
        data = resp.json()
    except ValueError:
        return
    if not isinstance(data, dict):
        return

    # Collect standard rated arenas across finished -> started -> created
    candidates_by_tc_band: Dict[Tuple[str, str], List[Tuple[int, str]]] = defaultdict(list)
    seen_tids: set[str] = set()
    for status_key in ("finished", "started", "created"):
        for item in data.get(status_key) or []:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "").strip()
            if not tid or tid in seen_tids:
                continue
            if not item.get("rated"):
                continue
            variant = (item.get("variant") or {}).get("key")
            if variant and str(variant).lower() != "standard":
                continue
            tc = _map_lichess_perf_to_tc(str((item.get("perf") or {}).get("key") or ""))
            if tc is None:
                continue
            nb_players = int(item.get("nbPlayers") or 0)
            if status_key == "created" and nb_players < 5:
                continue

            seen_tids.add(tid)
            max_rating_obj = item.get("maxRating")
            max_r = int(max_rating_obj.get("rating")) if isinstance(max_rating_obj, dict) and max_rating_obj.get("rating") else None
            if max_r is not None and max_r <= 1300:
                bucket = "beginner"
            elif max_r is not None and max_r <= 1800:
                bucket = "intermediate"
            else:
                bucket = "advanced"
            candidates_by_tc_band[(tc, bucket)].append((nb_players, tid))

    selected_tournaments: List[Tuple[str, str]] = []
    for tc in SUPPORTED_TIME_CONTROLS:
        for band in ELO_BAND_NAMES:
            pool = candidates_by_tc_band.get((tc, band)) or []
            # Prefer fuller tournaments (more diverse player rosters)
            pool.sort(key=lambda x: -x[0])
            for _, tid in pool[:max_tournaments_per_tc_band]:
                selected_tournaments.append((tc, tid))

    for tc, tid in selected_tournaments:
        try:
            r = session.get(
                f"https://lichess.org/api/tournament/{tid}/results?nb={int(results_per_tournament)}",
                headers={"Accept": "application/x-ndjson"},
                timeout=timeout,
            )
        except requests.RequestException:
            time.sleep(delay_s)
            continue

        status = getattr(r, "status_code", 0)
        if status == 429:
            time.sleep(max(2.0, delay_s * 4))
            continue
        if status != 200:
            time.sleep(delay_s)
            continue

        parsed_rows: List[Tuple[str, str]] = []
        for raw_line in (getattr(r, "text", "") or "").splitlines():
            s = raw_line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            uname = str(rec.get("username") or rec.get("name") or rec.get("id") or "").strip().lower()
            rating = rec.get("rating")
            if not uname or not isinstance(rating, (int, float)):
                continue
            parsed_rows.append((uname, classify_elo_band(float(rating))))

        rng.shuffle(parsed_rows)
        for uname, band in parsed_rows:
            if uname not in seen_users[tc]:
                seen_users[tc].add(uname)
                queues[tc][band].append(uname)
            if band in {"beginner", "intermediate"} and uname not in fallback_seen[band]:
                fallback_seen[band].add(uname)
                fallback_queues[band].append(uname)

        time.sleep(delay_s)


def fetch_public_calibration_pgn(
    output_path: Path | str,
    *,
    target_per_tc: int = 40,
    min_plies: int = 40,
    max_per_player: int = 2,
    seed: int = 42,
    timeout: float = 15.0,
    delay_s: float = 0.25,
    resume: bool = False,
    session: Optional[Any] = None,
) -> Dict[str, Any]:
    """Fetch a reproducible, Elo-stratified, balanced multi-TC public rated PGN sample from Lichess.

    Uses only unauthenticated public endpoints with ``User-Agent: FoxyChessAnalyzer-Calibrator/1.0``:
      - Public rated arena tournaments (``/api/tournament`` + ``/api/tournament/{id}/results`` NDJSON)
        including U1300/U1500/U1700/U2000/open arenas to seed beginner (<1200), intermediate
        (1200-1799), and advanced (>=1800) players across all 4 time controls.
      - TV channels & top-10 leaderboards as backup seeds.
      - Rating-aware opponent BFS with ``max_per_player`` cap (default 2) to keep player-game
        connected components small for clean train/test splits.
      - Optional ``resume=True`` to load and preserve existing games in ``output_path`` and
        top up only the remaining per-TC / per-Elo-band quotas.
    """
    sess = session if session is not None else requests.Session()
    if hasattr(sess, "headers") and isinstance(sess.headers, dict):
        sess.headers.setdefault("User-Agent", CALIBRATION_USER_AGENT)
    elif hasattr(sess, "headers"):
        sess.headers.update({"User-Agent": CALIBRATION_USER_AGENT})
    rng = random.Random(seed)

    queues: Dict[str, Dict[str, deque[str]]] = {
        tc: {band: deque() for band in ELO_BAND_NAMES}
        for tc in SUPPORTED_TIME_CONTROLS
    }
    seen_users: Dict[str, set[str]] = {tc: set() for tc in SUPPORTED_TIME_CONTROLS}
    fallback_queues: Dict[str, deque[str]] = {band: deque() for band in ELO_BAND_NAMES}
    fallback_seen: Dict[str, set[str]] = {band: set() for band in ELO_BAND_NAMES}

    collected_pgns: List[str] = []
    counts_by_tc: Dict[str, int] = {tc: 0 for tc in SUPPORTED_TIME_CONTROLS}
    counts_by_tc_band: Dict[str, Dict[str, int]] = {
        tc: {band: 0 for band in ELO_BAND_NAMES}
        for tc in SUPPORTED_TIME_CONTROLS
    }
    player_counts: Dict[str, int] = defaultdict(int)
    seen_game_ids: set[str] = set()
    start_epd = chess.Board().epd()
    out_path = Path(output_path)
    resumed_count = 0

    # Optional resume: keep valid existing games & reuse their players as Elo-banded BFS seeds
    if resume and out_path.is_file():
        existing_text = _decode_pgn_bytes(out_path.read_bytes())
        for pgn_block in _split_pgn_blocks(existing_text):
            g = chess.pgn.read_game(io.StringIO(pgn_block))
            if g is None:
                continue
            h = g.headers
            w_name = (h.get("White") or "").strip()
            b_name = (h.get("Black") or "").strip()
            w_elo = _parse_valid_elo(h.get("WhiteElo"))
            b_elo = _parse_valid_elo(h.get("BlackElo"))
            tc = classify_time_control(h.get("TimeControl", ""), h.get("Event", ""))
            if not w_name or not b_name or w_elo is None or b_elo is None or tc not in SUPPORTED_TIME_CONTROLS:
                continue
            if g.board().epd() != start_epd:
                continue
            moves = [m.uci() for m in g.mainline_moves()]
            if not moves:
                continue
            site = h.get("Site", "https://lichess.org")
            w_id = normalize_player_id(w_name, site)
            b_id = normalize_player_id(b_name, site)
            gid = _compute_game_id(_site_prefix(site), w_id, b_id, w_elo, b_elo, tc, moves)
            if gid in seen_game_ids:
                continue
            seen_game_ids.add(gid)
            player_counts[w_id] += 1
            player_counts[b_id] += 1
            counts_by_tc[tc] += 1
            band = classify_elo_band((w_elo + b_elo) / 2.0)
            counts_by_tc_band[tc][band] += 1
            collected_pgns.append(pgn_block.strip())
            resumed_count += 1

            for uname, uelo in ((w_name.lower(), w_elo), (b_name.lower(), b_elo)):
                uband = classify_elo_band(float(uelo))
                if uname not in seen_users[tc]:
                    seen_users[tc].add(uname)
                    queues[tc][uband].append(uname)
                if uband in {"beginner", "intermediate"} and uname not in fallback_seen[uband]:
                    fallback_seen[uband].add(uname)
                    fallback_queues[uband].append(uname)

    band_targets = _band_quotas(target_per_tc)
    needs_more = any(counts_by_tc[tc] < target_per_tc for tc in SUPPORTED_TIME_CONTROLS)

    if needs_more:
        # 1. Seed beginner/intermediate/advanced rosters from public rated Lichess arenas
        _seed_from_lichess_tournaments(
            sess,
            queues,
            seen_users,
            fallback_queues,
            fallback_seen,
            rng,
            timeout=timeout,
            delay_s=delay_s,
        )

        # 2. Seed backup players from Lichess TV channels (no auth)
        try:
            resp = sess.get(
                "https://lichess.org/api/tv/channels",
                headers={"Accept": "application/json"},
                timeout=timeout,
            )
            if getattr(resp, "status_code", 0) == 200:
                channels = resp.json()
                if isinstance(channels, dict):
                    for tc in SUPPORTED_TIME_CONTROLS:
                        ch = channels.get(tc) or {}
                        user = (ch.get("user") or {}).get("id") or (ch.get("user") or {}).get("name")
                        rating = ch.get("rating")
                        if user:
                            u = str(user).strip().lower()
                            band = classify_elo_band(float(rating)) if isinstance(rating, (int, float)) else "advanced"
                            if u not in seen_users[tc]:
                                queues[tc][band].append(u)
                                seen_users[tc].add(u)
        except (requests.RequestException, ValueError):
            pass

        # 3. Public Lichess top-leaderboard seeds per perfType as advanced backup
        for tc in SUPPORTED_TIME_CONTROLS:
            if counts_by_tc[tc] >= target_per_tc:
                continue
            try:
                resp = sess.get(
                    f"https://lichess.org/api/player/top/10/{tc}",
                    headers={"Accept": "application/vnd.lichess.v3+json"},
                    timeout=timeout,
                )
                if getattr(resp, "status_code", 0) == 200:
                    users = [
                        str(u.get("id", "")).lower()
                        for u in (resp.json().get("users") or [])
                        if isinstance(u, dict) and u.get("id")
                    ]
                    rng.shuffle(users)
                    for u in users:
                        if u not in seen_users[tc]:
                            queues[tc]["advanced"].append(u)
                            seen_users[tc].add(u)
                time.sleep(delay_s)
            except (requests.RequestException, ValueError):
                continue

        # 4. Deficit-first Elo-stratified opponent BFS per time control
        for tc in SUPPORTED_TIME_CONTROLS:
            attempts = 0
            max_attempts = max(40, int(target_per_tc) * 5)
            while counts_by_tc[tc] < target_per_tc and attempts < max_attempts:
                # Top up empty under-filled band queues from cross-TC tournament seeds
                for band in ("beginner", "intermediate"):
                    if counts_by_tc_band[tc][band] < band_targets[band] and not queues[tc][band]:
                        pulled = 0
                        for _ in range(len(fallback_queues[band])):
                            if pulled >= 15:
                                break
                            cand = fallback_queues[band].popleft()
                            # Re-append at tail so later TCs (e.g., classical) can also reuse seeds
                            fallback_queues[band].append(cand)
                            if cand not in seen_users[tc]:
                                seen_users[tc].add(cand)
                                queues[tc][band].append(cand)
                                pulled += 1

                # Pick band with largest positive deficit that has queued seeds
                underfilled_ready = [
                    (band_targets[b] - counts_by_tc_band[tc][b], b)
                    for b in ELO_BAND_NAMES
                    if counts_by_tc_band[tc][b] < band_targets[b] and queues[tc][b]
                ]
                if underfilled_ready:
                    underfilled_ready.sort(key=lambda x: -x[0])
                    chosen_band = underfilled_ready[0][1]
                else:
                    any_ready = [b for b in ELO_BAND_NAMES if queues[tc][b]]
                    if not any_ready:
                        break
                    chosen_band = any_ready[0]

                username = queues[tc][chosen_band].popleft()
                attempts += 1
                url = (
                    f"https://lichess.org/api/games/user/{username}"
                    f"?max=8&rated=true&perfType={tc}&clocks=false&evals=false"
                )
                try:
                    resp = sess.get(
                        url,
                        headers={"Accept": "application/x-chess-pgn"},
                        timeout=timeout,
                    )
                except requests.RequestException:
                    time.sleep(delay_s)
                    continue

                status = getattr(resp, "status_code", 0)
                if status == 429:
                    time.sleep(max(2.0, delay_s * 4))
                    queues[tc][chosen_band].append(username)
                    continue
                if status != 200:
                    time.sleep(delay_s)
                    continue

                opponents: List[Tuple[str, str]] = []
                other_underfilled_have_seeds = any(
                    counts_by_tc_band[tc][b] < band_targets[b] and (queues[tc][b] or b == chosen_band)
                    for b in ELO_BAND_NAMES
                )

                for pgn_block in _split_pgn_blocks(getattr(resp, "text", "") or ""):
                    if counts_by_tc[tc] >= target_per_tc:
                        break
                    g = chess.pgn.read_game(io.StringIO(pgn_block))
                    if g is None:
                        continue
                    h = g.headers
                    w_name = (h.get("White") or "").strip()
                    b_name = (h.get("Black") or "").strip()
                    w_elo = _parse_valid_elo(h.get("WhiteElo"))
                    b_elo = _parse_valid_elo(h.get("BlackElo"))
                    if not w_name or not b_name or w_elo is None or b_elo is None:
                        continue
                    if classify_time_control(h.get("TimeControl", ""), h.get("Event", "")) != tc:
                        continue
                    if g.board().epd() != start_epd:
                        continue
                    moves = [m.uci() for m in g.mainline_moves()]
                    if len(moves) < min_plies:
                        continue

                    site = h.get("Site", "https://lichess.org")
                    w_id = normalize_player_id(w_name, site)
                    b_id = normalize_player_id(b_name, site)
                    gid = _compute_game_id(_site_prefix(site), w_id, b_id, w_elo, b_elo, tc, moves)
                    if gid in seen_game_ids:
                        continue

                    if w_name.lower() == username:
                        opp_name, opp_elo = b_name.lower(), b_elo
                    else:
                        opp_name, opp_elo = w_name.lower(), w_elo
                    opp_band = classify_elo_band(opp_elo)
                    if opp_name and opp_name not in seen_users[tc]:
                        opponents.append((opp_name, opp_band))

                    if player_counts[w_id] >= max_per_player or player_counts[b_id] >= max_per_player:
                        continue

                    game_band = classify_elo_band((w_elo + b_elo) / 2.0)
                    band_under_quota = counts_by_tc_band[tc][game_band] < band_targets[game_band]
                    if not band_under_quota and other_underfilled_have_seeds:
                        continue

                    seen_game_ids.add(gid)
                    player_counts[w_id] += 1
                    player_counts[b_id] += 1
                    counts_by_tc[tc] += 1
                    counts_by_tc_band[tc][game_band] += 1
                    collected_pgns.append(pgn_block.strip())

                rng.shuffle(opponents)
                for opp_name, opp_band in opponents:
                    if opp_name not in seen_users[tc]:
                        seen_users[tc].add(opp_name)
                        queues[tc][opp_band].append(opp_name)
                    if opp_band in {"beginner", "intermediate"} and opp_name not in fallback_seen[opp_band]:
                        fallback_seen[opp_band].add(opp_name)
                        fallback_queues[opp_band].append(opp_name)

                time.sleep(delay_s)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n\n".join(collected_pgns) + ("\n" if collected_pgns else ""), encoding="utf-8")

    totals_by_band = {
        band: sum(counts_by_tc_band[tc][band] for tc in SUPPORTED_TIME_CONTROLS)
        for band in ELO_BAND_NAMES
    }
    return {
        "output_path": str(out_path),
        "total_games": len(collected_pgns),
        "by_time_control": counts_by_tc,
        "by_elo_band": totals_by_band,
        "by_time_control_and_band": counts_by_tc_band,
        "unique_players": len(player_counts),
        "resumed_games": resumed_count,
    }


__all__ = [
    "CALIBRATION_USER_AGENT",
    "DEFAULT_DISCLAIMER",
    "DEFAULT_L2_GRID",
    "DEFAULT_MAX_HALF_WIDTH",
    "DEFAULT_MAX_RATING",
    "DEFAULT_MIN_HALF_WIDTH",
    "DEFAULT_MIN_RATING",
    "ELO_BAND_BEGINNER_MAX",
    "ELO_BAND_INTERMEDIATE_MAX",
    "ELO_BAND_NAMES",
    "FEATURE_NAMES",
    "GameRecord",
    "MODEL_SCHEMA_VERSION",
    "N_REF",
    "PlayerGameFeatures",
    "REFERENCE_TIME_CONTROL",
    "RatingObservation",
    "SUPPORTED_TIME_CONTROLS",
    "append_eval_cache",
    "build_observations",
    "classify_elo_band",
    "classify_time_control",
    "compare_with_baseline",
    "estimate_game_rating",
    "eval_cache_key",
    "evaluate_games",
    "evaluate_model",
    "extract_side_features",
    "fetch_public_calibration_pgn",
    "fit_rating_model",
    "format_baseline_comparison",
    "game_boards_and_moves",
    "kfold_by_player",
    "load_eval_cache",
    "load_rated_games",
    "load_rating_model",
    "normalize_player_id",
    "resolve_stockfish_path",
    "save_rating_model",
    "select_l2_alpha_cv",
    "split_by_player",
]
