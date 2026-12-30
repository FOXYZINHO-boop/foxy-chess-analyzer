"""Tests for Spaced Repetition (SRS) storage, tactical puzzle themes, date filtering, and accuracy trend."""
from __future__ import annotations

import ast
import io
import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import chess
import chess.pgn
import pytest

from foxy.analysis_job import GameAnalysis
from foxy.engine import PVLine, PositionAnalysis
from foxy.paths import app_root
from foxy.review.classify import GameReview, MoveReview, review_game
from foxy.review.criteria import MoveClass
from foxy.stats import (
    PUZZLE_THEMES,
    AccuracyPoint,
    MistakePuzzle,
    compute_stats,
    extract_mistake_puzzles,
)
from foxy.storage import Storage


def _seed_single_puzzle_game(
    storage: Storage,
    *,
    fen_start: str,
    played_uci: str,
    best_pv_ucis: List[str],
    cp_before: Optional[int] = 100,
    mate_before: Optional[int] = None,
    cp_after: Optional[int] = -350,
    mate_after: Optional[int] = None,
    ref_pv_ucis: Optional[List[str]] = None,
    move_class: MoveClass = MoveClass.ERRO_GRAVE,
    explanation: str = "",
    white: str = "Alice",
    black: str = "Bob",
    pgn_date: str = "2026.12.20",
    result: str = "0-1",
    white_acc: float = 75.0,
    black_acc: float = 88.0,
    opening: str = "C50 Italian Game",
) -> int:
    """Persist a 1-move custom-FEN game with controlled analysis & review."""
    board0 = chess.Board(fen_start)
    played_move = chess.Move.from_uci(played_uci)
    assert played_move in board0.legal_moves, f"{played_uci} illegal in {fen_start}"
    board1 = board0.copy()
    board1.push(played_move)

    game = chess.pgn.Game()
    game.headers["Event"] = "Test Puzzle"
    game.headers["Date"] = pgn_date
    game.headers["White"] = white
    game.headers["Black"] = black
    game.headers["Result"] = result
    game.headers["Opening"] = opening
    if fen_start != chess.STARTING_FEN:
        game.setup(board0)
    game.add_variation(played_move)

    best_pv = tuple(chess.Move.from_uci(u) for u in best_pv_ucis)
    if ref_pv_ucis is None:
        first_legal = next(iter(board1.legal_moves), None)
        ref_pv = (first_legal,) if first_legal is not None else ()
    else:
        ref_pv = tuple(chess.Move.from_uci(u) for u in ref_pv_ucis)

    pos0 = PositionAnalysis(
        fen=board0.fen(),
        target_depth=14,
        multipv=1,
        lines=[PVLine(multipv=1, depth=14, cp=cp_before, mate=mate_before, pv=best_pv)],
        finished=True,
        engine_name="TestEngine",
    )
    pos1 = PositionAnalysis(
        fen=board1.fen(),
        target_depth=14,
        multipv=1,
        lines=[PVLine(multipv=1, depth=14, cp=cp_after, mate=mate_after, pv=ref_pv)],
        finished=True,
        engine_name="TestEngine",
    )
    ga = GameAnalysis(
        positions={0: pos0, 1: pos1},
        target_depth=14,
        multipv=1,
        elapsed_s=0.1,
        completed=True,
        engine_name="TestEngine",
    )
    mr = MoveReview(
        ply=1,
        mover=board0.turn,
        san=board0.san(played_move),
        uci=played_move.uci(),
        move_class=move_class,
        wp_before=0.6,
        wp_after=0.15,
        wp_loss=0.45,
        best_move=best_pv[0] if best_pv else None,
        best_san=board0.san(best_pv[0]) if best_pv else "",
        best_pv_san=board0.san(best_pv[0]) if best_pv else "",
        eval_before_cp=cp_before,
        eval_before_mate=mate_before,
        eval_after_cp=cp_after,
        eval_after_mate=mate_after,
        explanation=explanation,
    )
    rev = GameReview(
        moves=[mr],
        white_accuracy=white_acc,
        black_accuracy=black_acc,
        opening=None,
    )
    return storage.save_game_analysis(game, ga, review=rev, source="pgn")


def _seed_standard_game(
    storage: Storage,
    *,
    white: str,
    black: str,
    pgn_date: str,
    result: str,
    white_acc: float,
    black_acc: float,
    moves_uci: Tuple[str, ...] = ("e2e4", "e7e5", "g1f3", "b8c6"),
    opening: str = "C44 King's Knight",
    override_created_at: Optional[str] = None,
) -> int:
    game = chess.pgn.Game()
    game.headers["Event"] = "Trend Test"
    game.headers["Date"] = pgn_date
    game.headers["White"] = white
    game.headers["Black"] = black
    game.headers["Result"] = result
    game.headers["Opening"] = opening

    node = game
    b = game.board()
    positions: Dict[int, PositionAnalysis] = {}
    moves: List[chess.Move] = []
    for idx, uci in enumerate(moves_uci):
        m = chess.Move.from_uci(uci)
        moves.append(m)
        positions[idx] = PositionAnalysis(
            fen=b.fen(),
            target_depth=12,
            multipv=1,
            lines=[PVLine(multipv=1, depth=12, cp=20, mate=None, pv=(m,))],
            finished=True,
            engine_name="TestEngine",
        )
        node = node.add_variation(m)
        b.push(m)
    positions[len(moves)] = PositionAnalysis(
        fen=b.fen(),
        target_depth=12,
        multipv=1,
        lines=[PVLine(multipv=1, depth=12, cp=20, mate=None, pv=())],
        finished=True,
        engine_name="TestEngine",
    )

    ga = GameAnalysis(
        positions=positions,
        target_depth=12,
        multipv=1,
        elapsed_s=0.1,
        completed=True,
        engine_name="TestEngine",
    )
    rev = GameReview(
        moves=[],
        white_accuracy=white_acc,
        black_accuracy=black_acc,
        opening=None,
    )
    gid = storage.save_game_analysis(game, ga, review=rev, source="pgn")
    if override_created_at is not None:
        with sqlite3.connect(str(storage.db_path)) as conn:
            conn.execute(
                "UPDATE games SET created_at = ?, updated_at = ? WHERE id = ?",
                (override_created_at, override_created_at, gid),
            )
            conn.execute(
                "UPDATE analyses SET created_at = ? WHERE game_id = ?",
                (override_created_at, gid),
            )
    return gid


# ---------------------------------------------------------------------------
# GOAL 1: SRS SQLite Schema, Legacy DB Migration & SM-2 Scheduling
# ---------------------------------------------------------------------------
def test_srs_fresh_db_and_legacy_db_migration(tmp_path):
    # 1) Fresh DB has mistake_srs table and empty map
    fresh = Storage(tmp_path / "fresh.db")
    assert fresh.get_srs_map() == {}
    with sqlite3.connect(str(fresh.db_path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "mistake_srs" in tables

    # 2) Legacy DB without mistake_srs or variations_pgn migrates cleanly without data loss
    legacy_path = tmp_path / "legacy.db"
    with sqlite3.connect(str(legacy_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE games (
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
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE analyses (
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
            CREATE TABLE positions (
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
            """
        )
        conn.execute(
            """INSERT INTO games
               (game_hash, white, black, result, date, pgn, created_at, updated_at)
               VALUES ('abc123', 'LegacyW', 'LegacyB', '1-0', '2025.01.10',
                       '1. e4 e5 1-0', '2025-01-10 12:00:00', '2025-01-10 12:00:00')"""
        )
        conn.execute(
            """INSERT INTO analyses
               (game_id, engine_name, target_depth, multipv, completed, white_accuracy, black_accuracy, created_at)
               VALUES (1, 'Stockfish', 12, 1, 1, 82.5, 71.0, '2025-01-10 12:05:00')"""
        )
        conn.execute(
            """INSERT INTO positions
               (analysis_id, ply, fen, target_depth, multipv, finished, engine_name, lines_json, move_class, explanation)
               VALUES (1, 0, ?, 12, 1, 1, 'Stockfish', '[]', '', '')""",
            (chess.STARTING_FEN,),
        )

    st = Storage(legacy_path)
    with sqlite3.connect(str(legacy_path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "mistake_srs" in tables

    analyzed = st.list_all_analyzed_games()
    assert len(analyzed) == 1
    assert analyzed[0]["white"] == "LegacyW"
    assert analyzed[0]["game_created_at"] == "2025-01-10 12:00:00"
    assert analyzed[0]["analysis_created_at"] == "2025-01-10 12:05:00"
    assert analyzed[0]["created_at"] == "2025-01-10 12:00:00"
    assert len(analyzed[0]["positions"]) == 1

    # Can record SRS on migrated DB
    res = st.record_srs_review("1:1", "solved", now_ts=1_000_000.0)
    assert res["reps"] == 1
    assert st.get_srs_map()["1:1"]["interval_days"] == 1.0


def test_srs_sm2_scheduling_solved_hint_failed(tmp_path):
    st = Storage(tmp_path / "srs.db")
    t0 = 1_700_000_000.0

    # Solved progression: 1.0d -> 3.0d -> round(3.0 * 2.7, 1) = 8.1d -> capped at 90.0d
    s1 = st.record_srs_review("10:4", "solved", now_ts=t0)
    assert s1["reps"] == 1
    assert s1["streak"] == 1
    assert s1["lapses"] == 0
    assert s1["interval_days"] == pytest.approx(1.0)
    assert s1["ease"] == pytest.approx(2.6)
    assert s1["due_at"] == pytest.approx(t0 + 86400.0)
    assert s1["last_reviewed_at"] == pytest.approx(t0)

    t1 = t0 + 86400.0
    s2 = st.record_srs_review("10:4", "solved", now_ts=t1)
    assert s2["reps"] == 2
    assert s2["streak"] == 2
    assert s2["interval_days"] == pytest.approx(3.0)
    assert s2["ease"] == pytest.approx(2.7)
    assert s2["due_at"] == pytest.approx(t1 + 3.0 * 86400.0)

    t2 = t1 + 3.0 * 86400.0
    s3 = st.record_srs_review("10:4", "solved", now_ts=t2)
    assert s3["reps"] == 3
    assert s3["streak"] == 3
    assert s3["interval_days"] == pytest.approx(8.1)
    assert s3["ease"] == pytest.approx(2.8)
    assert s3["due_at"] == pytest.approx(t2 + 8.1 * 86400.0)

    # Ease caps at 2.8 and interval caps at 90.0
    s_cap = s3
    t_cur = t2
    for _ in range(4):
        t_cur += s_cap["interval_days"] * 86400.0
        s_cap = st.record_srs_review("10:4", "solved", now_ts=t_cur)
    assert s_cap["ease"] == pytest.approx(2.8)
    assert s_cap["interval_days"] == pytest.approx(90.0)

    # Hint outcome: shrinks interval * 0.8 (min 1.0), reduces ease by 0.1 (min 1.5), keeps streak growing
    t_hint = t_cur + 90.0 * 86400.0
    sh = st.record_srs_review("10:4", "hint", now_ts=t_hint)
    assert sh["streak"] == s_cap["streak"] + 1
    assert sh["reps"] == s_cap["reps"]
    assert sh["interval_days"] == pytest.approx(72.0)
    assert sh["ease"] == pytest.approx(2.7)
    assert sh["due_at"] == pytest.approx(t_hint + 72.0 * 86400.0)

    # Hint on a brand new puzzle starts at interval 1.0, reps 1, streak 1, ease 2.4
    sh_new = st.record_srs_review("99:2", "hint", now_ts=t0)
    assert sh_new["reps"] == 1
    assert sh_new["streak"] == 1
    assert sh_new["interval_days"] == pytest.approx(1.0)
    assert sh_new["ease"] == pytest.approx(2.4)
    assert sh_new["due_at"] == pytest.approx(t0 + 86400.0)

    # Failed outcome: resets streak & reps to 0, increments lapses, interval 0.0, immediately due
    t_fail = t_hint + 100.0
    sf = st.record_srs_review("10:4", "failed", now_ts=t_fail)
    assert sf["streak"] == 0
    assert sf["reps"] == 0
    assert sf["lapses"] == 1
    assert sf["interval_days"] == pytest.approx(0.0)
    assert sf["ease"] == pytest.approx(2.5)
    assert sf["due_at"] == pytest.approx(t_fail)

    # Ease floors at 1.3 after repeated failures
    for i in range(10):
        sf = st.record_srs_review("10:4", "failed", now_ts=t_fail + i + 1)
    assert sf["ease"] == pytest.approx(1.3)
    assert sf["lapses"] == 11

    # Persisted state matches get_srs_map
    smap = st.get_srs_map()
    assert set(smap.keys()) == {"10:4", "99:2"}
    assert smap["10:4"]["lapses"] == 11
    assert smap["10:4"]["ease"] == pytest.approx(1.3)

    # Validation
    with pytest.raises(ValueError):
        st.record_srs_review("10:4", "unknown")


# ---------------------------------------------------------------------------
# GOAL 2: Theme Tagging & SRS Ordering in extract_mistake_puzzles
# ---------------------------------------------------------------------------
def test_extract_mistake_puzzles_themes_and_srs_ordering(tmp_path):
    assert PUZZLE_THEMES == (
        "hanging",
        "fork",
        "pin",
        "skewer",
        "discovered",
        "mate",
        "sacrifice",
        "other",
    )

    st = Storage(tmp_path / "puzzles.db")

    # 1) HANGING: White hangs knight on g5 to Black's queen on d8 (best was d2d3)
    gid_hang = _seed_single_puzzle_game(
        st,
        fen_start="r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
        played_uci="f3g5",
        best_pv_ucis=["d2d3"],
        cp_before=25,
        cp_after=-350,
        ref_pv_ucis=["d8g5"],
    )

    # 2) MATE: White misses back-rank mate Ra8# (plays Kh1 instead)
    gid_mate = _seed_single_puzzle_game(
        st,
        fen_start="6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
        played_uci="g1h1",
        best_pv_ucis=["a1a8"],
        cp_before=None,
        mate_before=1,
        cp_after=0,
        ref_pv_ucis=["g7g6"],
    )

    # 3) FORK: White misses knight fork Nc7+ (King e8 + Rook a8) by playing Kf1
    gid_fork = _seed_single_puzzle_game(
        st,
        fen_start="r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1",
        played_uci="e1f1",
        best_pv_ucis=["b5c7"],
        cp_before=520,
        cp_after=10,
        ref_pv_ucis=["a8b8"],
    )

    # 4) PIN: White misses Bb5 pinning Black's rook on d7 to King on e8
    gid_pin = _seed_single_puzzle_game(
        st,
        fen_start="4k3/3r4/8/8/2B5/8/8/4K3 w - - 0 1",
        played_uci="e1f1",
        best_pv_ucis=["c4b5"],
        cp_before=480,
        cp_after=0,
        ref_pv_ucis=["d7d2"],
    )

    # 5) SKEWER: White misses Ra8+ skewering Black King e8 and Rook h8
    gid_skewer = _seed_single_puzzle_game(
        st,
        fen_start="4k2r/8/8/8/8/8/8/R3K3 w - - 0 1",
        played_uci="e1d1",
        best_pv_ucis=["a1a8"],
        cp_before=550,
        cp_after=0,
        ref_pv_ucis=["h8h1"],
    )

    # 6) DISCOVERED: White misses discovered check Bb5+ revealing rook on e1 against King e8
    gid_disc = _seed_single_puzzle_game(
        st,
        fen_start="4k3/8/8/8/4B3/8/8/4R1K1 w - - 0 1",
        played_uci="g1f1",
        best_pv_ucis=["e4c6"],
        cp_before=420,
        cp_after=10,
        ref_pv_ucis=["e8d7"],
    )

    # 7) SACRIFICE: White misses Bxf7+! deflecting King from d8 Queen (plays a2a3 instead)
    gid_sac = _seed_single_puzzle_game(
        st,
        fen_start="r1bqk2r/ppp2ppp/2n5/4p3/2B1P3/5N2/PPP2PPP/RNBQK2R w KQkq - 0 1",
        played_uci="a2a3",
        best_pv_ucis=["c4f7", "e8f7", "d1d8"],
        cp_before=600,
        cp_after=20,
        ref_pv_ucis=["d8d1"],
    )

    # 8) OTHER: quiet positional blunder with no tactical motif
    gid_other = _seed_single_puzzle_game(
        st,
        fen_start="4k3/p7/8/8/8/8/P7/4K3 w - - 0 1",
        played_uci="a2a3",
        best_pv_ucis=["e1e2"],
        cp_before=80,
        cp_after=-180,
        ref_pv_ucis=["e8e7"],
        move_class=MoveClass.ERRO,
    )

    now = 1_750_000_000.0
    all_puzzles = extract_mistake_puzzles(st, now_ts=now)
    by_gid = {p.game_id: p for p in all_puzzles}
    assert set(by_gid.keys()) == {
        gid_hang,
        gid_mate,
        gid_fork,
        gid_pin,
        gid_skewer,
        gid_disc,
        gid_sac,
        gid_other,
    }

    for pz in all_puzzles:
        assert pz.puzzle_key == f"{pz.game_id}:{pz.ply}"
        assert len(pz.themes) >= 1
        assert all(code in PUZZLE_THEMES for code in pz.themes)
        assert pz.srs_due is True
        assert pz.srs_streak == 0

    assert "hanging" in by_gid[gid_hang].themes
    assert "mate" in by_gid[gid_mate].themes
    assert "fork" in by_gid[gid_fork].themes
    assert "pin" in by_gid[gid_pin].themes
    assert "skewer" in by_gid[gid_skewer].themes
    assert "discovered" in by_gid[gid_disc].themes
    assert "sacrifice" in by_gid[gid_sac].themes
    assert by_gid[gid_other].themes == ("other",)

    # Theme filtering
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="hanging", now_ts=now)} >= {gid_hang}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="mate", now_ts=now)} == {gid_mate}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="fork", now_ts=now)} == {gid_fork}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="pin", now_ts=now)} == {gid_pin}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="skewer", now_ts=now)} == {gid_skewer}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="discovered", now_ts=now)} == {gid_disc}
    assert {p.game_id for p in extract_mistake_puzzles(st, theme_filter="sacrifice", now_ts=now)} == {gid_sac}

    # SRS prioritization: mark the highest-drop puzzle (mate) as solved -> scheduled +1 day
    mate_key = by_gid[gid_mate].puzzle_key
    hang_key = by_gid[gid_hang].puzzle_key
    st.record_srs_review(mate_key, "solved", now_ts=now)
    # Mark hanging puzzle as failed -> immediately due
    st.record_srs_review(hang_key, "failed", now_ts=now)

    ordered = extract_mistake_puzzles(st, now_ts=now + 60.0)
    # Scheduled mate puzzle MUST appear AFTER all due puzzles despite huge eval_drop_cp
    assert ordered[-1].game_id == gid_mate
    assert ordered[-1].srs_due is False
    assert ordered[-1].srs_streak == 1
    assert ordered[-1].srs_interval_days == pytest.approx(1.0)
    assert all(p.srs_due is True for p in ordered[:-1])

    # due_only=True excludes scheduled mate puzzle, keeps failed hanging puzzle
    due_puzzles = extract_mistake_puzzles(st, due_only=True, now_ts=now + 60.0)
    due_gids = {p.game_id for p in due_puzzles}
    assert gid_mate not in due_gids
    assert gid_hang in due_gids

    # Once time advances past due_at (+1 day + 1s), mate puzzle is due again and returns to top
    later = extract_mistake_puzzles(st, due_only=True, now_ts=now + 86401.0)
    assert later[0].game_id == gid_mate
    assert later[0].srs_due is True


# ---------------------------------------------------------------------------
# GOAL 3: compute_stats Date Filter & Chronological Accuracy Trend
# ---------------------------------------------------------------------------
def test_compute_stats_date_filter_and_accuracy_trend(tmp_path):
    st = Storage(tmp_path / "trend.db")
    ref_today = date(2026, 12, 30)

    # Game 1: 45 days ago (outside 30d & 7d), Hero plays White and wins
    g_old = _seed_standard_game(
        st,
        white="Hero",
        black="Opp1",
        pgn_date="2026.11.15",
        result="1-0",
        white_acc=72.0,
        black_acc=65.0,
        moves_uci=("e2e4", "e7e5", "g1f3", "b8c6"),
    )

    # Game 2: 15 days ago (inside 30d, outside 7d), Hero plays Black and draws
    g_mid = _seed_standard_game(
        st,
        white="Opp2",
        black="Hero",
        pgn_date="2026-12-15",
        result="1/2-1/2",
        white_acc=80.0,
        black_acc=81.5,
        moves_uci=("d2d4", "d7d5", "c2c4", "e7e6"),
    )

    # Game 3: missing/unknown PGN date ("????.??.??"), fallback created_at = 3 days ago (inside 7d!)
    # Hero plays Black and loses (1-0)
    g_fallback = _seed_standard_game(
        st,
        white="Opp3",
        black="Hero",
        pgn_date="????.??.??",
        result="1-0",
        white_acc=91.0,
        black_acc=68.5,
        moves_uci=("c2c4", "e7e5", "b1c3", "g8f6"),
        override_created_at="2026-12-27 10:30:00",
    )

    # Game 4: 1 day ago (inside 7d), Hero plays White, result "*" ("other")
    g_recent = _seed_standard_game(
        st,
        white="Hero",
        black="Opp4",
        pgn_date="2026.12.29",
        result="*",
        white_acc=93.2,
        black_acc=84.0,
        moves_uci=("g1f3", "d7d5", "d2d4", "g8f6"),
    )

    # All-time (days=None) filtered for Hero
    all_stats = compute_stats(st, player_filter="Hero", days=None, today=ref_today)
    assert all_stats.total_games == 4
    assert all_stats.wins == 1
    assert all_stats.draws == 1
    assert all_stats.losses == 1
    assert len(all_stats.accuracy_trend) == 4

    # Strictly chronological oldest -> newest
    assert [p.game_id for p in all_stats.accuracy_trend] == [g_old, g_mid, g_fallback, g_recent]
    assert [p.date_label for p in all_stats.accuracy_trend] == [
        "2026-11-15",
        "2026-12-15",
        "2026-12-27",
        "2026-12-29",
    ]
    assert [p.result for p in all_stats.accuracy_trend] == ["win", "draw", "loss", "other"]
    assert [p.accuracy for p in all_stats.accuracy_trend] == [72.0, 81.5, 68.5, 93.2]
    assert all(isinstance(p, AccuracyPoint) for p in all_stats.accuracy_trend)

    # 30-day filter excludes g_old (45 days ago)
    d30 = compute_stats(st, player_filter="Hero", days=30, today=ref_today)
    assert d30.total_games == 3
    assert [p.game_id for p in d30.accuracy_trend] == [g_mid, g_fallback, g_recent]

    # 7-day filter keeps only g_fallback (via created_at fallback!) and g_recent
    d7 = compute_stats(st, player_filter="Hero", days=7, today=ref_today)
    assert d7.total_games == 2
    assert [p.game_id for p in d7.accuracy_trend] == [g_fallback, g_recent]
    assert d7.losses == 1
    assert d7.wins == 0
    assert d7.draws == 0


# ---------------------------------------------------------------------------
# GOAL 4: Verify foxy/storage.py and foxy/stats.py are 100% Qt-free
# ---------------------------------------------------------------------------
def test_storage_and_stats_are_qt_free():
    root = app_root()
    for rel in ("foxy/storage.py", "foxy/stats.py"):
        path = root / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt")), (
                        f"Qt import {alias.name!r} in {rel}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(("PySide6", "PyQt")), (
                    f"Qt import from {mod!r} in {rel}"
                )

    code = (
        "import sys, foxy.storage, foxy.stats; "
        "qt = [m for m in sys.modules if m.startswith(('PySide6', 'PyQt'))]; "
        "assert not qt, f'Unexpected Qt modules loaded: {qt}'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Runtime Qt-free check failed: {res.stderr or res.stdout}"
