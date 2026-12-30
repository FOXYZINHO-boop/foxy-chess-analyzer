"""Aggregated game statistics & Mistake Trainer puzzle extraction from SQLite (Qt-free)."""
from __future__ import annotations

import io
import math
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple
import chess
import chess.pgn

from . import evalutil
from .review.criteria import CLASS_ORDER, MoveClass
from .review.phase import GamePhase, detect_game_phase
from .review.sacrifice import (
    PIECE_VAL,
    captured_value,
    is_sacrifice,
    static_exchange_eval,
)
from .storage import Storage

PUZZLE_THEMES: Tuple[str, ...] = (
    "hanging",
    "fork",
    "pin",
    "skewer",
    "discovered",
    "mate",
    "sacrifice",
    "other",
)

_MISTAKE_CLASSES = frozenset({
    MoveClass.ERRO_GRAVE.value,
    MoveClass.ERRO.value,
    MoveClass.PERDIDO.value,
    "blunder",
    "mistake",
    "miss",
})

_ECO_PREFIX_RE = re.compile(r"^([A-E]\d{2})\s*(.*)$")
_PGN_DATE_RE = re.compile(r"^(\d{4})[.\-/](\d{2})[.\-/](\d{2})$")
_ISO_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?")

_THEME_TEXT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("mate", re.compile(r"\b(?:checkmate|mate)\b|xeque-mate|jaque mate|\bмат\b|将杀|كش مات", re.IGNORECASE)),
    ("fork", re.compile(r"\bfork(?:s|ed|ing)?\b|garfo|ataque duplo|ataque doble|horquilla|вилк|捉双|شوكة", re.IGNORECASE)),
    ("pin", re.compile(r"\bpin(?:s|ned|ning)?\b|cravad|clavad|связк|牵制|تثبيت", re.IGNORECASE)),
    ("skewer", re.compile(r"\bskewer(?:s|ed|ing)?\b|espeto|enfilada|rayos x|сквозн|串击|سيخ", re.IGNORECASE)),
    ("discovered", re.compile(r"\bdiscovered\b|descobert|descubiert|вскрыт|闪击|闪将|كشف", re.IGNORECASE)),
    ("hanging", re.compile(r"\b(?:hanging|undefended)\b|pendurad|en el aire|indefens|висит|悬空|معلقة", re.IGNORECASE)),
    ("sacrifice", re.compile(r"\bsacrif\w*|жертв|弃子|تضحية", re.IGNORECASE)),
)


@dataclass(frozen=True)
class MistakePuzzle:
    game_id: int
    game_label: str
    ply: int
    fen_before: str
    played_uci: str
    played_san: str
    best_uci: str
    best_san: str
    pv_uci: List[str]
    move_class: str
    eval_drop_cp: int
    side_to_move: str      # "white" | "black"
    explanation: str
    puzzle_key: str = ""
    themes: Tuple[str, ...] = ()
    srs_due: bool = True
    srs_streak: int = 0
    srs_interval_days: float = 0.0
    srs_due_at: float = 0.0


@dataclass(frozen=True)
class AccuracyPoint:
    date_label: str        # e.g. "2026-12-20"
    sort_key: str          # ISO sortable key "YYYY-MM-DD HH:MM:SS"
    game_label: str
    accuracy: float
    result: str            # "win" | "draw" | "loss" | "other"
    game_id: int


@dataclass(frozen=True)
class PhaseStats:
    phase: str             # "abertura" | "meio_jogo" | "final"
    moves_count: int = 0
    avg_accuracy: float = 0.0
    blunders: int = 0
    mistakes: int = 0
    inaccuracies: int = 0


@dataclass(frozen=True)
class OpeningStats:
    eco: str
    name: str
    games: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    avg_accuracy: float = 0.0


@dataclass
class OverallStats:
    total_games: int = 0
    white_games: int = 0
    black_games: int = 0
    avg_white_accuracy: float = 0.0
    avg_black_accuracy: float = 0.0
    avg_user_accuracy: float = 0.0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    phase_stats: Dict[str, PhaseStats] = field(default_factory=dict)
    move_class_counts: Dict[str, int] = field(default_factory=dict)
    top_openings: List[OpeningStats] = field(default_factory=list)
    accuracy_trend: List[AccuracyPoint] = field(default_factory=list)


def _move_accuracy(wp_loss: float) -> float:
    loss_pct = max(0.0, wp_loss * 100.0)
    raw = 103.1668 * math.exp(-0.04354 * loss_pct) - 3.1669
    return max(0.0, min(100.0, raw))


def _line_wp(line: Optional[dict], mover: chess.Color) -> Optional[float]:
    if not line:
        return None
    white_wp = evalutil.bar_fraction(line.get("cp"), line.get("mate"))
    return white_wp if mover == chess.WHITE else (1.0 - white_wp)


def _line_cp(line: Optional[dict], mover: chess.Color) -> Optional[int]:
    if not line:
        return None
    sign = 1 if mover == chess.WHITE else -1
    return evalutil.to_cp(line.get("cp"), line.get("mate")) * sign


def _parse_pgn_moves(pgn_text: str) -> List[chess.Move]:
    if not pgn_text:
        return []
    try:
        g = chess.pgn.read_game(io.StringIO(pgn_text))
    except Exception:
        return []
    if g is None:
        return []
    return list(g.mainline_moves())


def _matching_sides(white: str, black: str, player_filter: str) -> Tuple[bool, bool]:
    pf = player_filter.strip().lower()
    if not pf:
        return True, True
    return pf in (white or "").lower(), pf in (black or "").lower()


def _parse_opening(opening_raw: str) -> Tuple[str, str]:
    s = (opening_raw or "").strip()
    if not s:
        return "", "Unknown"
    m = _ECO_PREFIX_RE.match(s)
    if m:
        eco = m.group(1)
        name = m.group(2).strip() or eco
        return eco, name
    return "", s


def _game_label(row: dict) -> str:
    w = row.get("white") or "?"
    b = row.get("black") or "?"
    dt = (row.get("date") or "").strip()
    if dt and dt != "????.??.??":
        return f"{w} vs {b} ({dt})"
    return f"{w} vs {b}"


def _ray_squares_beyond(origin: int, through: int) -> List[int]:
    """Squares strictly beyond ``through`` along the ray from ``origin``."""
    of, or_ = chess.square_file(origin), chess.square_rank(origin)
    tf, tr = chess.square_file(through), chess.square_rank(through)
    df, dr = tf - of, tr - or_
    step_f = (1 if df > 0 else -1) if df != 0 else 0
    step_r = (1 if dr > 0 else -1) if dr != 0 else 0
    if df != 0 and dr != 0 and abs(df) != abs(dr):
        return []
    res: List[int] = []
    f, r = tf + step_f, tr + step_r
    while 0 <= f <= 7 and 0 <= r <= 7:
        res.append(chess.square(f, r))
        f += step_f
        r += step_r
    return res


def _move_creates_fork(after: chess.Board, to_sq: int, mover: chess.Color) -> bool:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None:
        return False
    att_val = PIECE_VAL[piece.piece_type]
    checkers = list(after.checkers())
    if len(checkers) < 2 and static_exchange_eval(after, to_sq) >= att_val and att_val >= 300:
        return False
    targets = 0
    for sq in after.attacks(to_sq):
        p = after.piece_at(sq)
        if p is None or p.color != opp:
            continue
        pval = PIECE_VAL[p.piece_type]
        if p.piece_type == chess.KING:
            targets += 1
        elif pval >= 300 and (pval > att_val or not after.is_attacked_by(opp, sq)):
            targets += 1
    return targets >= 2


def _move_creates_pin(
    before: chess.Board,
    after: chess.Board,
    to_sq: int,
    mover: chess.Color,
) -> bool:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return False
    att_val = PIECE_VAL[piece.piece_type]

    for sq in after.attacks(to_sq):
        p = after.piece_at(sq)
        if p and p.color == opp and PIECE_VAL[p.piece_type] >= 300:
            if after.is_pinned(opp, sq) and not before.is_pinned(opp, sq):
                opp_king = after.king(opp)
                if opp_king is not None and opp_king in _ray_squares_beyond(to_sq, sq):
                    return True

    for sq in after.attacks(to_sq):
        front = after.piece_at(sq)
        if front is None or front.color != opp or front.piece_type not in (chess.KNIGHT, chess.BISHOP, chess.ROOK):
            continue
        fval = PIECE_VAL[front.piece_type]
        for bsq in _ray_squares_beyond(to_sq, sq):
            behind = after.piece_at(bsq)
            if behind is None:
                continue
            if (
                behind.color == opp
                and behind.piece_type in (chess.QUEEN, chess.ROOK)
                and PIECE_VAL[behind.piece_type] > fval
                and (PIECE_VAL[behind.piece_type] > att_val or not after.is_attacked_by(opp, bsq))
            ):
                was_same = before.piece_at(to_sq) == piece and before.piece_at(sq) == front
                if not was_same:
                    return True
            break
    return False


def _move_creates_skewer(after: chess.Board, to_sq: int, mover: chess.Color) -> bool:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return False
    att_val = PIECE_VAL[piece.piece_type]
    if len(list(after.checkers())) < 2 and static_exchange_eval(after, to_sq) >= att_val:
        return False
    for sq in after.attacks(to_sq):
        front = after.piece_at(sq)
        if front is None or front.color != opp:
            continue
        if front.piece_type not in (chess.KING, chess.QUEEN, chess.ROOK):
            continue
        front_val = 10000 if front.piece_type == chess.KING else PIECE_VAL[front.piece_type]
        if front.piece_type != chess.KING and att_val > front_val and after.is_attacked_by(opp, sq):
            continue
        for bsq in _ray_squares_beyond(to_sq, sq):
            behind = after.piece_at(bsq)
            if behind is None:
                continue
            if (
                behind.color == opp
                and PIECE_VAL[behind.piece_type] >= 300
                and PIECE_VAL[behind.piece_type] < front_val
            ):
                if (
                    front.piece_type == chess.KING
                    or not after.is_attacked_by(opp, bsq)
                    or PIECE_VAL[behind.piece_type] >= att_val
                ):
                    return True
            break
    return False


def _move_creates_discovered(
    before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    mover: chess.Color,
) -> bool:
    opp = not mover
    if after.is_check() and after.king(opp) is not None:
        checkers = list(after.checkers())
        if len(checkers) >= 2 or any(sq != move.to_square for sq in checkers):
            return True
    for pt in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        for sq in after.pieces(pt, mover):
            if sq == move.to_square:
                continue
            new_attacks = after.attacks(sq) & ~before.attacks(sq)
            for tsq in new_attacks:
                tp = after.piece_at(tsq)
                if tp and tp.color == opp:
                    tval = PIECE_VAL[tp.piece_type]
                    if tval >= 500 or (tval >= 300 and not after.is_attacked_by(opp, tsq)):
                        return True
    return False


def _collect_move_tactics(
    before: chess.Board,
    move: chess.Move,
    found: Set[str],
) -> chess.Board:
    mover = before.turn
    after = before.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        found.add("mate")
    if _move_creates_fork(after, move.to_square, mover):
        found.add("fork")
    if _move_creates_pin(before, after, move.to_square, mover):
        found.add("pin")
    if _move_creates_skewer(after, move.to_square, mover):
        found.add("skewer")
    if _move_creates_discovered(before, after, move, mover):
        found.add("discovered")
    return after


def _has_hanging_theme(
    board_before: chess.Board,
    played_move: chess.Move,
    best_move: chess.Move,
    after_played: chess.Board,
    after_best: chess.Board,
) -> bool:
    mover = board_before.turn
    opp = not mover

    # 1) Played move left a friendly piece (>= 300 cp) hanging/losing material via SEE
    cap_val = captured_value(board_before, played_move)
    for sq, pc in after_played.piece_map().items():
        if pc.color != mover or PIECE_VAL[pc.piece_type] < 300:
            continue
        see_after = static_exchange_eval(after_played, sq)
        if see_after - cap_val < 220:
            continue
        if sq == best_move.from_square:
            best_see = static_exchange_eval(after_best, best_move.to_square)
        elif after_best.piece_at(sq) == pc:
            best_see = static_exchange_eval(after_best, sq)
        else:
            best_see = 0
        if see_after - best_see >= 150:
            return True

    # 2) Best move captured an undefended enemy piece (>= 300 cp) cleanly
    cap = board_before.piece_at(best_move.to_square)
    if cap is not None and cap.color == opp and PIECE_VAL[cap.piece_type] >= 300:
        if not board_before.is_attacked_by(opp, best_move.to_square):
            if static_exchange_eval(after_best, best_move.to_square) == 0:
                return True

    return False


def _classify_puzzle_themes(
    board_before: chess.Board,
    played_move: chess.Move,
    best_move: chess.Move,
    pos_before: Optional[dict],
    pos_after: Optional[dict],
    explanation: str = "",
) -> Tuple[str, ...]:
    """Deterministically tag a mistake puzzle with canonical theme codes from ``PUZZLE_THEMES``."""
    found: Set[str] = set()
    mover = board_before.turn
    sign = 1 if mover == chess.WHITE else -1

    # Inspect missed best move
    after_best = _collect_move_tactics(board_before, best_move, found)

    # Check if best move is a tactical sacrifice
    try:
        if is_sacrifice(board_before, best_move, min_sac_cp=180):
            found.add("sacrifice")
    except Exception:
        pass

    # Inspect played move & opponent's best refutation from pos_after
    after_played = board_before.copy(stack=False)
    after_played.push(played_move)

    if _has_hanging_theme(board_before, played_move, best_move, after_played, after_best):
        found.add("hanging")

    lines_before = (pos_before.get("lines") if pos_before else None) or []
    if lines_before:
        m_before = lines_before[0].get("mate")
        if m_before is not None and (int(m_before) * sign) > 0:
            found.add("mate")

    lines_after = (pos_after.get("lines") if pos_after else None) or []
    if lines_after:
        top_after = lines_after[0]
        m_after = top_after.get("mate")
        if m_after is not None and (int(m_after) * sign) < 0:
            found.add("mate")
        ref_pv = top_after.get("pv") or []
        if ref_pv:
            try:
                ref_move = chess.Move.from_uci(str(ref_pv[0]))
                if ref_move in after_played.legal_moves:
                    _collect_move_tactics(after_played, ref_move, found)
            except ValueError:
                pass

    # Multilingual explanation cues as secondary signal (e.g. deeper PV motifs)
    expl = (explanation or "").strip()
    if expl:
        for code, pattern in _THEME_TEXT_PATTERNS:
            if pattern.search(expl):
                found.add(code)

    ordered = tuple(code for code in PUZZLE_THEMES if code != "other" and code in found)
    return ordered if ordered else ("other",)


def _parse_iso_timestamp(raw: str) -> Tuple[Optional[date], str]:
    s = (raw or "").strip()
    if not s:
        return None, ""
    m = _ISO_TS_RE.match(s)
    if not m:
        return None, ""
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None, ""
    return d, m.group(4) or "00:00:00"


def _parse_game_timestamp(row: dict) -> Tuple[Optional[date], str, str]:
    """Parse game date from PGN ``Date`` header with fallback to SQLite ``created_at``."""
    fallback_date: Optional[date] = None
    fallback_time = "00:00:00"
    for key in ("game_created_at", "created_at", "analysis_created_at", "analyzed_at", "updated_at"):
        d_fb, t_fb = _parse_iso_timestamp(str(row.get(key) or ""))
        if d_fb is not None:
            fallback_date = d_fb
            fallback_time = t_fb
            break

    raw_pgn_date = str(row.get("date") or "").strip()
    if raw_pgn_date and "?" not in raw_pgn_date:
        m = _PGN_DATE_RE.match(raw_pgn_date)
        if m:
            try:
                d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                d_label = d.isoformat()
                t_part = fallback_time if fallback_date == d else "00:00:00"
                return d, d_label, f"{d_label} {t_part}"
            except ValueError:
                pass

    if fallback_date is not None:
        d_label = fallback_date.isoformat()
        return fallback_date, d_label, f"{d_label} {fallback_time}"

    return None, "", ""


def extract_mistake_puzzles(
    storage: Storage,
    max_items: int = 50,
    player_filter: str = "",
    theme_filter: str = "",
    due_only: bool = False,
    now_ts: Optional[float] = None,
) -> List[MistakePuzzle]:
    """Extract BLUNDER / MISTAKE / MISS positions from analyzed games in SQLite.

    Sorted by SRS due status first, then severity (`eval_drop_cp` descending),
    with newer games breaking ties.
    """
    rows = storage.list_all_analyzed_games()
    srs_map = storage.get_srs_map()
    now = time.time() if now_ts is None else float(now_ts)
    tf = (theme_filter or "").strip().lower()
    scored: List[Tuple[int, int, int, MistakePuzzle]] = []

    for recency_idx, row in enumerate(rows):
        match_w, match_b = _matching_sides(row.get("white", ""), row.get("black", ""), player_filter)
        if not match_w and not match_b:
            continue

        moves = _parse_pgn_moves(row.get("pgn", ""))
        if not moves:
            continue

        pos_by_ply = {int(p["ply"]): p for p in row.get("positions") or []}
        label = _game_label(row)
        gid = int(row["game_id"])

        for ply, pos_after in pos_by_ply.items():
            if ply < 1 or ply > len(moves):
                continue
            mclass = (pos_after.get("move_class") or "").strip().lower()
            if mclass not in _MISTAKE_CLASSES:
                continue

            pos_before = pos_by_ply.get(ply - 1)
            if pos_before is None:
                continue
            lines_before = pos_before.get("lines") or []
            if not lines_before:
                continue
            best_line = lines_before[0]
            pv_uci = [str(u) for u in (best_line.get("pv") or []) if u]
            if not pv_uci:
                continue

            fen_before = pos_before.get("fen") or ""
            if not fen_before:
                continue
            try:
                board_before = chess.Board(fen_before)
            except ValueError:
                continue

            mover = board_before.turn
            if mover == chess.WHITE and not match_w:
                continue
            if mover == chess.BLACK and not match_b:
                continue

            played_move = moves[ply - 1]
            if played_move not in board_before.legal_moves:
                continue

            best_uci = pv_uci[0]
            if best_uci == played_move.uci():
                continue
            try:
                best_move = chess.Move.from_uci(best_uci)
            except ValueError:
                continue
            if best_move not in board_before.legal_moves:
                continue

            played_san = board_before.san(played_move)
            best_san = board_before.san(best_move)

            cp_before = _line_cp(best_line, mover)
            lines_after = pos_after.get("lines") or []
            cp_after = _line_cp(lines_after[0], mover) if lines_after else None
            if cp_before is not None and cp_after is not None:
                eval_drop_cp = max(0, int(cp_before - cp_after))
            else:
                eval_drop_cp = 0

            explanation = str(pos_after.get("explanation") or "")
            themes = _classify_puzzle_themes(
                board_before,
                played_move,
                best_move,
                pos_before,
                pos_after,
                explanation,
            )
            if tf and tf not in themes:
                continue

            puzzle_key = f"{gid}:{ply}"
            srs = srs_map.get(puzzle_key)
            srs_due = (srs is None) or (float(srs.get("due_at", 0.0)) <= now)
            if due_only and not srs_due:
                continue
            srs_streak = int(srs.get("streak", 0)) if srs is not None else 0
            srs_interval_days = float(srs.get("interval_days", 0.0)) if srs is not None else 0.0
            srs_due_at = float(srs.get("due_at", 0.0)) if srs is not None else 0.0

            puzzle = MistakePuzzle(
                game_id=gid,
                game_label=label,
                ply=ply,
                fen_before=fen_before,
                played_uci=played_move.uci(),
                played_san=played_san,
                best_uci=best_uci,
                best_san=best_san,
                pv_uci=pv_uci,
                move_class=mclass,
                eval_drop_cp=eval_drop_cp,
                side_to_move="white" if mover == chess.WHITE else "black",
                explanation=explanation,
                puzzle_key=puzzle_key,
                themes=themes,
                srs_due=srs_due,
                srs_streak=srs_streak,
                srs_interval_days=srs_interval_days,
                srs_due_at=srs_due_at,
            )
            scored.append((1 if srs_due else 0, eval_drop_cp, -recency_idx, puzzle))

    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    return [t[3] for t in scored[: max(0, int(max_items))]]


def compute_stats(
    storage: Storage,
    player_filter: str = "",
    days: Optional[int] = None,
    today: Optional[date] = None,
) -> OverallStats:
    """Compute aggregated accuracy, trend, phase breakdown, move classes, and top openings."""
    rows = storage.list_all_analyzed_games()
    pf = player_filter.strip().lower()
    ref_today = today if today is not None else datetime.now(timezone.utc).date()
    cutoff: Optional[date] = None
    if days is not None and int(days) > 0:
        cutoff = ref_today - timedelta(days=int(days))

    total_games = 0
    white_games = 0
    black_games = 0
    white_accs: List[float] = []
    black_accs: List[float] = []
    user_accs: List[float] = []
    wins = 0
    draws = 0
    losses = 0
    accuracy_trend: List[AccuracyPoint] = []

    class_counts: Dict[str, int] = {mc.value: 0 for mc in CLASS_ORDER}

    # phase -> [acc_sum, count, blunders, mistakes, inaccuracies]
    phase_acc: Dict[str, List[float]] = {
        GamePhase.ABERTURA.value: [0.0, 0, 0, 0, 0],
        GamePhase.MEIO_JOGO.value: [0.0, 0, 0, 0, 0],
        GamePhase.FINAL.value: [0.0, 0, 0, 0, 0],
    }

    # (eco, name) -> {"games", "wins", "draws", "losses", "accs"}
    openings_map: Dict[Tuple[str, str], dict] = {}

    for row in rows:
        match_w, match_b = _matching_sides(row.get("white", ""), row.get("black", ""), pf)
        if not match_w and not match_b:
            continue

        game_date, date_label, sort_key = _parse_game_timestamp(row)
        if cutoff is not None:
            if game_date is None or game_date < cutoff:
                continue

        total_games += 1
        w_acc = row.get("white_accuracy")
        b_acc = row.get("black_accuracy")
        res = (row.get("result") or "*").strip()

        game_user_accs: List[float] = []
        if match_w:
            white_games += 1
            if w_acc is not None:
                white_accs.append(float(w_acc))
                game_user_accs.append(float(w_acc))
        if match_b:
            black_games += 1
            if b_acc is not None:
                black_accs.append(float(b_acc))
                game_user_accs.append(float(b_acc))

        if game_user_accs:
            user_accs.extend(game_user_accs)

        # W/D/L accounting
        g_win = g_draw = g_loss = 0
        if res == "1/2-1/2":
            g_draw = 1
        elif pf:
            if match_w and not match_b:
                if res == "1-0":
                    g_win = 1
                elif res == "0-1":
                    g_loss = 1
            elif match_b and not match_w:
                if res == "0-1":
                    g_win = 1
                elif res == "1-0":
                    g_loss = 1
        else:
            if res == "1-0":
                g_win = 1
            elif res == "0-1":
                g_loss = 1

        wins += g_win
        draws += g_draw
        losses += g_loss

        if game_user_accs:
            if g_win:
                res_tag = "win"
            elif g_draw:
                res_tag = "draw"
            elif g_loss:
                res_tag = "loss"
            else:
                res_tag = "other"
            accuracy_trend.append(
                AccuracyPoint(
                    date_label=date_label or "?",
                    sort_key=sort_key,
                    game_label=_game_label(row),
                    accuracy=round(sum(game_user_accs) / len(game_user_accs), 1),
                    result=res_tag,
                    game_id=int(row["game_id"]),
                )
            )

        # Opening aggregation
        op_key = _parse_opening(row.get("opening", ""))
        op_entry = openings_map.setdefault(
            op_key, {"games": 0, "wins": 0, "draws": 0, "losses": 0, "accs": []}
        )
        op_entry["games"] += 1
        op_entry["wins"] += g_win
        op_entry["draws"] += g_draw
        op_entry["losses"] += g_loss
        if game_user_accs:
            op_entry["accs"].append(sum(game_user_accs) / len(game_user_accs))

        # Per-move phase & move class stats
        pos_by_ply = {int(p["ply"]): p for p in row.get("positions") or []}
        for ply, pos_after in pos_by_ply.items():
            if ply < 1:
                continue
            pos_before = pos_by_ply.get(ply - 1)
            if pos_before is None:
                continue
            fen_before = pos_before.get("fen") or ""
            if not fen_before:
                continue
            try:
                board_before = chess.Board(fen_before)
            except ValueError:
                continue

            mover = board_before.turn
            if mover == chess.WHITE and not match_w:
                continue
            if mover == chess.BLACK and not match_b:
                continue

            mclass = (pos_after.get("move_class") or "").strip().lower()
            if mclass:
                class_counts[mclass] = class_counts.get(mclass, 0) + 1

            phase = detect_game_phase(
                board_before, ply, in_book=(mclass == MoveClass.LIVRO.value)
            ).value
            bucket = phase_acc[phase]

            lines_before = pos_before.get("lines") or []
            lines_after = pos_after.get("lines") or []
            wp_before = _line_wp(lines_before[0], mover) if lines_before else None
            wp_after = _line_wp(lines_after[0], mover) if lines_after else None
            if wp_before is not None and wp_after is not None:
                wp_loss = max(0.0, wp_before - wp_after)
                bucket[0] += _move_accuracy(wp_loss)
                bucket[1] += 1

            if mclass == MoveClass.ERRO_GRAVE.value:
                bucket[2] += 1
            elif mclass in (MoveClass.ERRO.value, MoveClass.PERDIDO.value):
                bucket[3] += 1
            elif mclass == MoveClass.IMPRECISAO.value:
                bucket[4] += 1

    phase_stats: Dict[str, PhaseStats] = {}
    for phase_key, bucket in phase_acc.items():
        cnt = int(bucket[1])
        avg_a = round(bucket[0] / cnt, 1) if cnt > 0 else 0.0
        phase_stats[phase_key] = PhaseStats(
            phase=phase_key,
            moves_count=cnt,
            avg_accuracy=avg_a,
            blunders=int(bucket[2]),
            mistakes=int(bucket[3]),
            inaccuracies=int(bucket[4]),
        )

    top_openings: List[OpeningStats] = []
    for (eco, name), entry in openings_map.items():
        accs = entry["accs"]
        avg_op = round(sum(accs) / len(accs), 1) if accs else 0.0
        top_openings.append(
            OpeningStats(
                eco=eco,
                name=name,
                games=entry["games"],
                wins=entry["wins"],
                draws=entry["draws"],
                losses=entry["losses"],
                avg_accuracy=avg_op,
            )
        )
    top_openings.sort(key=lambda o: (o.games, o.avg_accuracy), reverse=True)
    accuracy_trend.sort(key=lambda pt: (pt.sort_key, pt.game_id))

    avg_w = round(sum(white_accs) / len(white_accs), 1) if white_accs else 0.0
    avg_b = round(sum(black_accs) / len(black_accs), 1) if black_accs else 0.0
    avg_u = round(sum(user_accs) / len(user_accs), 1) if user_accs else 0.0

    return OverallStats(
        total_games=total_games,
        white_games=white_games,
        black_games=black_games,
        avg_white_accuracy=avg_w,
        avg_black_accuracy=avg_b,
        avg_user_accuracy=avg_u,
        wins=wins,
        draws=draws,
        losses=losses,
        phase_stats=phase_stats,
        move_class_counts=class_counts,
        top_openings=top_openings[:15],
        accuracy_trend=accuracy_trend,
    )
