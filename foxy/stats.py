"""Aggregated game statistics & Mistake Trainer puzzle extraction from SQLite (Qt-free)."""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import chess
import chess.pgn

from . import evalutil
from .review.criteria import CLASS_ORDER, MoveClass
from .review.phase import GamePhase, detect_game_phase
from .storage import Storage

_MISTAKE_CLASSES = frozenset({
    MoveClass.ERRO_GRAVE.value,
    MoveClass.ERRO.value,
    MoveClass.PERDIDO.value,
    "blunder",
    "mistake",
    "miss",
})

_ECO_PREFIX_RE = re.compile(r"^([A-E]\d{2})\s*(.*)$")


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


def extract_mistake_puzzles(
    storage: Storage,
    max_items: int = 50,
    player_filter: str = "",
) -> List[MistakePuzzle]:
    """Extract BLUNDER / MISTAKE / MISS positions from analyzed games in SQLite.

    Sorted by severity (`eval_drop_cp` descending), with newer games breaking ties.
    """
    rows = storage.list_all_analyzed_games()
    scored: List[Tuple[int, int, MistakePuzzle]] = []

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
                explanation=str(pos_after.get("explanation") or ""),
            )
            scored.append((eval_drop_cp, -recency_idx, puzzle))

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [t[2] for t in scored[: max(0, int(max_items))]]


def compute_stats(storage: Storage, player_filter: str = "") -> OverallStats:
    """Compute aggregated accuracy, phase breakdown, move classes, and top openings."""
    rows = storage.list_all_analyzed_games()
    pf = player_filter.strip().lower()

    total_games = 0
    white_games = 0
    black_games = 0
    white_accs: List[float] = []
    black_accs: List[float] = []
    user_accs: List[float] = []
    wins = 0
    draws = 0
    losses = 0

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
    )
