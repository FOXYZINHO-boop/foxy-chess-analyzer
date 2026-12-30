"""Local SQLite persistence: games, analyses, variation trees, history, settings & caches (Qt-free)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import chess
import chess.pgn

from .analysis_job import GameAnalysis
from .engine import PVLine, PositionAnalysis
from .paths import data_dir
from .review.classify import GameReview

logger = logging.getLogger(__name__)

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_hash TEXT UNIQUE NOT NULL,
    source TEXT NOT NULL DEFAULT 'pgn',
    source_id TEXT NOT NULL DEFAULT '',
    white TEXT NOT NULL DEFAULT '?',
    black TEXT NOT NULL DEFAULT '?',
    white_elo TEXT NOT NULL DEFAULT '',
    black_elo TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '*',
    date TEXT NOT NULL DEFAULT '',
    event TEXT NOT NULL DEFAULT '',
    time_class TEXT NOT NULL DEFAULT '',
    opening TEXT NOT NULL DEFAULT '',
    pgn TEXT NOT NULL,
    variations_pgn TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    engine_name TEXT NOT NULL DEFAULT '',
    target_depth INTEGER NOT NULL,
    multipv INTEGER NOT NULL DEFAULT 1,
    time_limit_s REAL,
    threads INTEGER NOT NULL DEFAULT 0,
    hash_mb INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    elapsed_s REAL NOT NULL DEFAULT 0.0,
    white_accuracy REAL,
    black_accuracy REAL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    analysis_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    ply INTEGER NOT NULL,
    fen TEXT NOT NULL,
    target_depth INTEGER NOT NULL,
    multipv INTEGER NOT NULL DEFAULT 1,
    finished INTEGER NOT NULL DEFAULT 1,
    engine_name TEXT NOT NULL DEFAULT '',
    lines_json TEXT NOT NULL,
    move_class TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (analysis_id, ply)
);

CREATE TABLE IF NOT EXISTS chesscom_cache (
    url TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS lichess_cache (
    username TEXT PRIMARY KEY,
    fetched_at INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mistake_srs (
    puzzle_key TEXT PRIMARY KEY,
    reps INTEGER NOT NULL DEFAULT 0,
    interval_days REAL NOT NULL DEFAULT 0.0,
    ease REAL NOT NULL DEFAULT 2.5,
    due_at REAL NOT NULL DEFAULT 0.0,
    last_reviewed_at REAL NOT NULL DEFAULT 0.0,
    lapses INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def game_canonical_hash(game: chess.pgn.Game) -> str:
    """Stable SHA-256 hash based strictly on starting EPD and mainline UCI moves.

    Adding, promoting, or deleting variations never changes this hash, keeping
    cached Game Review rows linked to the game.
    """
    start_epd = game.board().epd()
    ucis = " ".join(m.uci() for m in game.mainline_moves())
    raw = f"{start_epd}|{ucis}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _game_to_pgn(game: chess.pgn.Game) -> str:
    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
    return game.accept(exporter)


def _game_to_full_pgn(game: chess.pgn.Game) -> str:
    exporter = chess.pgn.StringExporter(headers=True, variations=True, comments=True)
    return game.accept(exporter)


def _has_variations_or_comments(game: chess.pgn.Game) -> bool:
    """Return True if ``game`` contains any side variations, comments, or NAGs."""
    if (game.comment or "").strip():
        return True
    stack: List[chess.pgn.GameNode] = [game]
    while stack:
        node = stack.pop()
        if len(node.variations) > 1:
            return True
        for child in node.variations:
            if (child.comment or "").strip() or child.nags:
                return True
            stack.append(child)
    return False


def _pgn_to_game(pgn_text: str) -> Optional[chess.pgn.Game]:
    if not pgn_text or not pgn_text.strip():
        return None
    try:
        return chess.pgn.read_game(io.StringIO(pgn_text))
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Failed to parse stored PGN: %s", exc)
        return None


class Storage:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else (data_dir() / "foxy.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    @contextlib.contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._session() as conn:
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
            except sqlite3.DatabaseError:
                pass
            conn.executescript(SCHEMA)
            self._migrate_db(conn)

    def _migrate_db(self, conn: sqlite3.Connection) -> None:
        """Additive, non-destructive schema migrations for backwards compatibility."""
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(games)").fetchall()}
        if "variations_pgn" not in cols:
            conn.execute(
                "ALTER TABLE games ADD COLUMN variations_pgn TEXT NOT NULL DEFAULT ''"
            )

    # ---------- settings ----------
    def load_settings_dict(self) -> Optional[Dict[str, Any]]:
        try:
            with self._session() as conn:
                row = conn.execute(
                    "SELECT value FROM settings WHERE key = 'app_settings'"
                ).fetchone()
                if row is None:
                    return None
                try:
                    data = json.loads(row["value"])
                    return data if isinstance(data, dict) else None
                except (ValueError, TypeError):
                    return None
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to load settings from SQLite: %s", exc)
            return None

    def save_settings_dict(self, data: Dict[str, Any]) -> None:
        payload = json.dumps(data, ensure_ascii=False)
        with self._session() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('app_settings', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (payload,),
            )

    # ---------- games, variations & analyses ----------
    def save_variations(
        self,
        game: chess.pgn.Game,
        source: str = "pgn",
        source_id: str = "",
        time_class: str = "",
    ) -> int:
        """Persist the full variation tree for ``game`` without altering mainline hash or review cache."""
        ghash = game_canonical_hash(game)
        h = game.headers
        now = _now_iso()
        var_pgn = _game_to_full_pgn(game) if _has_variations_or_comments(game) else ""

        with self._session() as conn:
            row = conn.execute(
                "SELECT id FROM games WHERE game_hash = ?", (ghash,)
            ).fetchone()
            if row is not None:
                game_id = int(row["id"])
                conn.execute(
                    "UPDATE games SET variations_pgn = ?, updated_at = ? WHERE id = ?",
                    (var_pgn, now, game_id),
                )
                return game_id

            pgn_text = _game_to_pgn(game)
            cur = conn.execute(
                """INSERT INTO games
                   (game_hash, source, source_id, white, black, white_elo, black_elo,
                    result, date, event, time_class, opening, pgn, variations_pgn,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ghash,
                    source,
                    source_id,
                    h.get("White", "?"),
                    h.get("Black", "?"),
                    h.get("WhiteElo", ""),
                    h.get("BlackElo", ""),
                    h.get("Result", "*"),
                    h.get("Date", ""),
                    h.get("Event", ""),
                    time_class,
                    h.get("Opening", ""),
                    pgn_text,
                    var_pgn,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def load_variations_pgn(self, game: chess.pgn.Game) -> Optional[str]:
        """Return stored ``variations_pgn`` matching ``game``'s canonical mainline hash, if any."""
        ghash = game_canonical_hash(game)
        try:
            with self._session() as conn:
                row = conn.execute(
                    "SELECT variations_pgn FROM games WHERE game_hash = ?", (ghash,)
                ).fetchone()
                if row is None:
                    return None
                text = (row["variations_pgn"] or "").strip()
                return text or None
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to load variations_pgn: %s", exc)
            return None

    def load_saved_game_tree(self, game: chess.pgn.Game) -> Optional[chess.pgn.Game]:
        """Load and validate the saved full variation tree matching ``game``'s mainline hash."""
        text = self.load_variations_pgn(game)
        if not text:
            return None
        parsed = _pgn_to_game(text)
        if parsed is None:
            return None
        if game_canonical_hash(parsed) != game_canonical_hash(game):
            logger.warning("Ignoring saved variations_pgn due to mainline hash mismatch")
            return None
        return parsed

    def save_game_analysis(
        self,
        game: chess.pgn.Game,
        analysis: GameAnalysis,
        review: Optional[GameReview] = None,
        source: str = "pgn",
        source_id: str = "",
        time_class: str = "",
    ) -> int:
        ghash = game_canonical_hash(game)
        h = game.headers
        opening_txt = ""
        if review and review.opening:
            opening_txt = f"{review.opening.eco} {review.opening.name}"
        elif h.get("Opening"):
            opening_txt = h.get("Opening", "")
        now = _now_iso()
        pgn_text = _game_to_pgn(game)
        var_pgn = _game_to_full_pgn(game) if _has_variations_or_comments(game) else ""

        with self._session() as conn:
            row = conn.execute(
                "SELECT id FROM games WHERE game_hash = ?", (ghash,)
            ).fetchone()
            if row is None:
                cur = conn.execute(
                    """INSERT INTO games
                       (game_hash, source, source_id, white, black, white_elo, black_elo,
                        result, date, event, time_class, opening, pgn, variations_pgn,
                        created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        ghash,
                        source,
                        source_id,
                        h.get("White", "?"),
                        h.get("Black", "?"),
                        h.get("WhiteElo", ""),
                        h.get("BlackElo", ""),
                        h.get("Result", "*"),
                        h.get("Date", ""),
                        h.get("Event", ""),
                        time_class,
                        opening_txt,
                        pgn_text,
                        var_pgn,
                        now,
                        now,
                    ),
                )
                game_id = int(cur.lastrowid)
            else:
                game_id = int(row["id"])
                conn.execute(
                    """UPDATE games
                       SET opening = COALESCE(NULLIF(?, ''), opening),
                           variations_pgn = COALESCE(NULLIF(?, ''), variations_pgn),
                           updated_at = ?
                       WHERE id = ?""",
                    (opening_txt, var_pgn, now, game_id),
                )

            cur = conn.execute(
                """INSERT INTO analyses
                   (game_id, engine_name, target_depth, multipv, time_limit_s,
                    threads, hash_mb, completed, elapsed_s, white_accuracy, black_accuracy, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    game_id,
                    analysis.engine_name,
                    analysis.target_depth,
                    analysis.multipv,
                    analysis.time_limit_s,
                    analysis.threads,
                    analysis.hash_mb,
                    1 if analysis.completed else 0,
                    round(analysis.elapsed_s, 3),
                    review.white_accuracy if review else None,
                    review.black_accuracy if review else None,
                    now,
                ),
            )
            analysis_id = int(cur.lastrowid)

            rows = []
            for ply, pos in analysis.positions.items():
                lines_json = json.dumps(
                    [
                        {
                            "multipv": ln.multipv,
                            "cp": ln.cp,
                            "mate": ln.mate,
                            "depth": ln.depth,
                            "pv": [m.uci() for m in ln.pv],
                        }
                        for ln in pos.lines
                    ]
                )
                mclass = ""
                expl = ""
                if review is not None and ply >= 1:
                    mr = review.move_at(ply)
                    if mr is not None:
                        mclass = mr.move_class.value
                        expl = mr.explanation
                rows.append(
                    (
                        analysis_id,
                        ply,
                        pos.fen,
                        pos.target_depth,
                        pos.multipv,
                        1 if pos.finished else 0,
                        pos.engine_name,
                        lines_json,
                        mclass,
                        expl,
                    )
                )
            conn.executemany(
                """INSERT INTO positions
                   (analysis_id, ply, fen, target_depth, multipv, finished,
                    engine_name, lines_json, move_class, explanation)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            return game_id

    def _load_analysis_by_id(
        self, conn: sqlite3.Connection, analysis_row: sqlite3.Row
    ) -> GameAnalysis:
        pos_rows = conn.execute(
            "SELECT * FROM positions WHERE analysis_id = ? ORDER BY ply ASC",
            (analysis_row["id"],),
        ).fetchall()
        positions: Dict[int, PositionAnalysis] = {}
        for pr in pos_rows:
            try:
                raw_lines = json.loads(pr["lines_json"])
            except (ValueError, TypeError) as exc:
                logger.warning("Skipping corrupted lines_json at ply %s: %s", pr["ply"], exc)
                continue
            if not isinstance(raw_lines, list):
                continue

            lines: List[PVLine] = []
            for ln in raw_lines:
                if not isinstance(ln, dict):
                    continue
                try:
                    raw_pv = ln.get("pv", [])
                    if not isinstance(raw_pv, list):
                        raw_pv = []
                    pv_moves: List[chess.Move] = []
                    for u in raw_pv:
                        if not isinstance(u, str):
                            raise ValueError("non-string uci move")
                        pv_moves.append(chess.Move.from_uci(u))
                    lines.append(
                        PVLine(
                            multipv=int(ln["multipv"]),
                            cp=int(ln["cp"]) if ln.get("cp") is not None else None,
                            mate=int(ln["mate"]) if ln.get("mate") is not None else None,
                            depth=int(ln["depth"]),
                            pv=tuple(pv_moves),
                        )
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    logger.warning("Skipping malformed PVLine at ply %s: %s", pr["ply"], exc)
                    continue

            try:
                ply_idx = int(pr["ply"])
                positions[ply_idx] = PositionAnalysis(
                    fen=str(pr["fen"]),
                    target_depth=int(pr["target_depth"]),
                    multipv=int(pr["multipv"]),
                    lines=lines,
                    finished=bool(pr["finished"]),
                    from_cache=True,
                    engine_name=str(pr["engine_name"] or ""),
                )
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("Skipping malformed position row: %s", exc)
                continue

        return GameAnalysis(
            target_depth=int(analysis_row["target_depth"]),
            multipv=int(analysis_row["multipv"]),
            time_limit_s=analysis_row["time_limit_s"],
            threads=int(analysis_row["threads"]),
            hash_mb=int(analysis_row["hash_mb"]),
            engine_name=str(analysis_row["engine_name"] or ""),
            positions=positions,
            completed=bool(analysis_row["completed"]),
            elapsed_s=float(analysis_row["elapsed_s"] or 0.0),
        )

    def find_saved_analysis(self, game: chess.pgn.Game) -> Optional[GameAnalysis]:
        """Find the latest (preferably completed) saved analysis matching ``game``'s mainline hash."""
        ghash = game_canonical_hash(game)
        try:
            with self._session() as conn:
                grow = conn.execute(
                    "SELECT id FROM games WHERE game_hash = ?", (ghash,)
                ).fetchone()
                if grow is None:
                    return None
                arow = conn.execute(
                    """SELECT * FROM analyses
                       WHERE game_id = ?
                       ORDER BY completed DESC, target_depth DESC, id DESC
                       LIMIT 1""",
                    (grow["id"],),
                ).fetchone()
                if arow is None:
                    return None
                return self._load_analysis_by_id(conn, arow)
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to query saved analysis: %s", exc)
            return None

    def list_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        try:
            with self._session() as conn:
                rows = conn.execute(
                    """SELECT g.id, g.source, g.white, g.black, g.white_elo, g.black_elo,
                              g.result, g.date, g.opening, g.time_class, g.updated_at,
                              (COALESCE(g.variations_pgn, '') != '') AS has_variations,
                              a.engine_name, a.target_depth, a.multipv, a.completed,
                              a.white_accuracy, a.black_accuracy, a.created_at AS analyzed_at
                       FROM games g
                       LEFT JOIN analyses a ON a.id = (
                           SELECT id FROM analyses
                           WHERE game_id = g.id
                           ORDER BY completed DESC, id DESC LIMIT 1
                       )
                       ORDER BY g.updated_at DESC, g.id DESC
                       LIMIT ?""",
                    (limit,),
                ).fetchall()
                out: List[Dict[str, Any]] = []
                for r in rows:
                    item = dict(r)
                    item["has_variations"] = bool(item.get("has_variations"))
                    out.append(item)
                return out
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to list game history: %s", exc)
            return []

    def load_game_with_analysis(
        self, game_id: int
    ) -> Optional[Tuple[chess.pgn.Game, Optional[GameAnalysis]]]:
        try:
            with self._session() as conn:
                grow = conn.execute(
                    "SELECT * FROM games WHERE id = ?", (game_id,)
                ).fetchone()
                if grow is None:
                    return None
                game: Optional[chess.pgn.Game] = None
                var_pgn = (grow["variations_pgn"] or "").strip() if "variations_pgn" in grow.keys() else ""
                if var_pgn:
                    game = _pgn_to_game(var_pgn)
                if game is None:
                    game = _pgn_to_game(grow["pgn"])
                if game is None:
                    return None
                arow = conn.execute(
                    """SELECT * FROM analyses
                       WHERE game_id = ?
                       ORDER BY completed DESC, target_depth DESC, id DESC
                       LIMIT 1""",
                    (game_id,),
                ).fetchone()
                an: Optional[GameAnalysis] = None
                if arow is not None:
                    try:
                        an = self._load_analysis_by_id(conn, arow)
                    except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
                        logger.warning("Corrupted analysis for game_id=%s: %s", game_id, exc)
                        an = None
                return game, an
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to load game_id=%s: %s", game_id, exc)
            return None

    def delete_game(self, game_id: int) -> None:
        with self._session() as conn:
            conn.execute("DELETE FROM games WHERE id = ?", (game_id,))

    # ---------- Chess.com cache ----------
    def get_cache(self, url: str, max_age_s: float) -> Optional[str]:
        try:
            with self._session() as conn:
                row = conn.execute(
                    "SELECT payload, fetched_at FROM chesscom_cache WHERE url = ?", (url,)
                ).fetchone()
                if row is None:
                    return None
                if (time.time() - float(row["fetched_at"])) > max_age_s:
                    return None
                return str(row["payload"])
        except sqlite3.DatabaseError as exc:
            logger.warning("Chess.com cache read error: %s", exc)
            return None

    def set_cache(self, url: str, payload: str) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO chesscom_cache(url, payload, fetched_at) VALUES(?, ?, ?) "
                "ON CONFLICT(url) DO UPDATE SET payload = excluded.payload, fetched_at = excluded.fetched_at",
                (url, payload, time.time()),
            )

    # ---------- Lichess cache ----------
    def load_lichess_cache(self, username: str, max_age_s: float = 600.0) -> Optional[str]:
        key = username.strip().lower()
        if not key:
            return None
        try:
            with self._session() as conn:
                row = conn.execute(
                    "SELECT payload_json, fetched_at FROM lichess_cache WHERE username = ?",
                    (key,),
                ).fetchone()
                if row is None:
                    return None
                if (time.time() - int(row["fetched_at"])) > max_age_s:
                    return None
                return str(row["payload_json"])
        except sqlite3.DatabaseError as exc:
            logger.warning("Lichess cache read error: %s", exc)
            return None

    def save_lichess_cache(self, username: str, payload_json: str) -> None:
        key = username.strip().lower()
        if not key:
            return
        with self._session() as conn:
            conn.execute(
                "INSERT INTO lichess_cache(username, fetched_at, payload_json) VALUES(?, ?, ?) "
                "ON CONFLICT(username) DO UPDATE SET fetched_at = excluded.fetched_at, "
                "payload_json = excluded.payload_json",
                (key, int(time.time()), payload_json),
            )

    # ---------- mistake spaced repetition (SRS) ----------
    def get_srs_map(self) -> Dict[str, Dict[str, Any]]:
        """Return all persisted SRS states keyed by ``puzzle_key``."""
        try:
            with self._session() as conn:
                rows = conn.execute(
                    """SELECT puzzle_key, reps, interval_days, ease, due_at,
                              last_reviewed_at, lapses, streak
                       FROM mistake_srs"""
                ).fetchall()
                out: Dict[str, Dict[str, Any]] = {}
                for row in rows:
                    out[str(row["puzzle_key"])] = {
                        "reps": int(row["reps"]),
                        "interval_days": float(row["interval_days"]),
                        "ease": float(row["ease"]),
                        "due_at": float(row["due_at"]),
                        "last_reviewed_at": float(row["last_reviewed_at"]),
                        "lapses": int(row["lapses"]),
                        "streak": int(row["streak"]),
                    }
                return out
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to load mistake_srs map: %s", exc)
            return {}

    def record_srs_review(
        self,
        puzzle_key: str,
        outcome: str,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record a Mistake Trainer SRS review using SM-2-style scheduling."""
        key = str(puzzle_key or "").strip()
        if not key:
            raise ValueError("puzzle_key must be non-empty")
        norm_outcome = str(outcome or "").strip().lower()
        if norm_outcome not in ("solved", "hint", "failed"):
            raise ValueError(f"Invalid SRS outcome: {outcome!r}")

        now = time.time() if now_ts is None else float(now_ts)

        with self._session() as conn:
            row = conn.execute(
                """SELECT reps, interval_days, ease, due_at, last_reviewed_at, lapses, streak
                   FROM mistake_srs
                   WHERE puzzle_key = ?""",
                (key,),
            ).fetchone()

            if row is None:
                reps = 0
                interval_days = 0.0
                ease = 2.5
                lapses = 0
                streak = 0
            else:
                reps = int(row["reps"])
                interval_days = float(row["interval_days"])
                ease = float(row["ease"])
                lapses = int(row["lapses"])
                streak = int(row["streak"])

            if norm_outcome == "solved":
                streak += 1
                reps += 1
                if reps == 1:
                    interval_days = 1.0
                elif reps == 2:
                    interval_days = 3.0
                else:
                    interval_days = min(90.0, round(max(1.0, interval_days) * ease, 1))
                ease = min(2.8, round(ease + 0.1, 2))
                due_at = now + interval_days * 86400.0
            elif norm_outcome == "hint":
                streak += 1
                reps = max(1, reps)
                if interval_days >= 1.0:
                    interval_days = max(1.0, round(interval_days * 0.8, 1))
                else:
                    interval_days = 1.0
                ease = max(1.5, round(ease - 0.1, 2))
                due_at = now + interval_days * 86400.0
            else:  # "failed"
                streak = 0
                reps = 0
                lapses += 1
                interval_days = 0.0
                ease = max(1.3, round(ease - 0.2, 2))
                due_at = now

            last_reviewed_at = now
            conn.execute(
                """INSERT INTO mistake_srs
                   (puzzle_key, reps, interval_days, ease, due_at, last_reviewed_at, lapses, streak)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(puzzle_key) DO UPDATE SET
                       reps = excluded.reps,
                       interval_days = excluded.interval_days,
                       ease = excluded.ease,
                       due_at = excluded.due_at,
                       last_reviewed_at = excluded.last_reviewed_at,
                       lapses = excluded.lapses,
                       streak = excluded.streak""",
                (key, reps, interval_days, ease, due_at, last_reviewed_at, lapses, streak),
            )

        return {
            "reps": reps,
            "interval_days": interval_days,
            "ease": ease,
            "due_at": due_at,
            "last_reviewed_at": last_reviewed_at,
            "lapses": lapses,
            "streak": streak,
        }

    # ---------- aggregated queries (stats / mistake trainer) ----------
    def list_all_analyzed_games(self, limit: int = 500) -> List[Dict[str, Any]]:
        """Return games that have saved analyses along with their latest analysis positions."""
        try:
            with self._session() as conn:
                game_rows = conn.execute(
                    """SELECT g.id AS game_id, g.source, g.source_id, g.white, g.black,
                              g.white_elo, g.black_elo, g.result, g.date, g.event,
                              g.time_class, g.opening, g.pgn, g.created_at,
                              g.created_at AS game_created_at, g.updated_at,
                              a.id AS analysis_id, a.engine_name, a.target_depth, a.multipv,
                              a.completed, a.white_accuracy, a.black_accuracy,
                              a.created_at AS analyzed_at,
                              a.created_at AS analysis_created_at
                       FROM games g
                       INNER JOIN analyses a ON a.id = (
                           SELECT id FROM analyses
                           WHERE game_id = g.id
                           ORDER BY completed DESC, target_depth DESC, id DESC
                           LIMIT 1
                       )
                       ORDER BY g.updated_at DESC, g.id DESC
                       LIMIT ?""",
                    (limit,),
                ).fetchall()

                if not game_rows:
                    return []

                analysis_ids = [int(row["analysis_id"]) for row in game_rows]
                pos_by_aid: Dict[int, List[Dict[str, Any]]] = {aid: [] for aid in analysis_ids}

                # Batch position lookup in chunks (avoids N+1 queries and SQLite param limit)
                chunk_size = 400
                for start in range(0, len(analysis_ids), chunk_size):
                    chunk = analysis_ids[start : start + chunk_size]
                    placeholders = ",".join("?" for _ in chunk)
                    pos_rows = conn.execute(
                        f"""SELECT analysis_id, ply, fen, lines_json, move_class, explanation
                            FROM positions
                            WHERE analysis_id IN ({placeholders})
                            ORDER BY analysis_id ASC, ply ASC""",
                        chunk,
                    ).fetchall()
                    for pr in pos_rows:
                        try:
                            lines = json.loads(pr["lines_json"])
                        except (ValueError, TypeError):
                            lines = []
                        pos_by_aid[int(pr["analysis_id"])].append(
                            {
                                "ply": int(pr["ply"]),
                                "fen": str(pr["fen"]),
                                "lines": lines if isinstance(lines, list) else [],
                                "move_class": str(pr["move_class"] or ""),
                                "explanation": str(pr["explanation"] or ""),
                            }
                        )

                results: List[Dict[str, Any]] = []
                for row in game_rows:
                    item = dict(row)
                    item["positions"] = pos_by_aid.get(int(row["analysis_id"]), [])
                    results.append(item)
                return results
        except sqlite3.DatabaseError as exc:
            logger.warning("Failed to list analyzed games: %s", exc)
            return []
