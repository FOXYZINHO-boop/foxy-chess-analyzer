"""Offscreen PySide6 tests for AccuracyChart, StatsDialog date/trend, and MistakesDialog SRS/themes."""
from __future__ import annotations

import io
import os
import time
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
import chess.pgn
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from foxy.analysis_job import GameAnalysis
from foxy.engine import PVLine, PositionAnalysis
from foxy.i18n import set_language, t
from foxy.review.classify import review_game
from foxy.stats import AccuracyPoint, PUZZLE_THEMES
from foxy.storage import Storage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reset_language():
    set_language("en")
    yield
    set_language("en")
    inst = QApplication.instance()
    if inst is not None:
        inst.setLayoutDirection(Qt.LeftToRight)


def _seed_game(
    st: Storage,
    *,
    white: str = "Alice",
    black: str = "Bob",
    result: str = "0-1",
    game_date: str = "2026.04.01",
    opening: str = "C50 Italian Game",
    moves_pgn: str = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Ng5 Qxg5 0-1",
    evals: list[tuple[int, list[str]]] | None = None,
) -> int:
    pgn = (
        '[Event "Roadmap Test"]\n'
        '[Site "Local"]\n'
        f'[Date "{game_date}"]\n'
        f'[White "{white}"]\n'
        f'[Black "{black}"]\n'
        f'[Result "{result}"]\n'
        f'[Opening "{opening}"]\n\n'
        f"{moves_pgn}\n"
    )
    game = chess.pgn.read_game(io.StringIO(pgn))
    assert game is not None
    moves = list(game.mainline_moves())

    if evals is None:
        evals = [
            (20, ["e2e4"]),
            (20, ["e7e5"]),
            (25, ["g1f3"]),
            (20, ["b8c6"]),
            (25, ["f1c4"]),
            (20, ["f8c5"]),
            (25, ["d2d3", "g8f6"]),
            (-360, ["d8g5"]),
            (-370, ["d2d4"]),
        ]

    boards = []
    analyses: dict[int, PositionAnalysis] = {}
    b = game.board()
    for ply in range(len(moves) + 1):
        boards.append(b.copy())
        cp, pv_ucis = evals[ply]
        pv_moves = tuple(chess.Move.from_uci(u) for u in pv_ucis)
        analyses[ply] = PositionAnalysis(
            fen=b.fen(),
            target_depth=12,
            multipv=1,
            lines=[PVLine(multipv=1, depth=12, cp=cp, mate=None, pv=pv_moves)],
            finished=True,
            engine_name="TestEngine",
        )
        if ply < len(moves):
            b.push(moves[ply])

    ga = GameAnalysis(
        positions=analyses,
        target_depth=12,
        multipv=1,
        elapsed_s=0.1,
        completed=True,
        engine_name="TestEngine",
    )
    review = review_game(boards, moves, analyses)
    return st.save_game_analysis(game, ga, review=review, source="pgn")


# ---------------------------------------------------------------------------
# 1. AccuracyChart rendering (0, 1, and 6 points) + hover + RTL pinning
# ---------------------------------------------------------------------------
def test_accuracy_chart_renders_0_1_and_6_points_and_rtl_pinned(app):
    from foxy.ui.accuracy_chart import AccuracyChart

    chart = AccuracyChart()
    try:
        chart.resize(560, 185)
        chart.show()
        app.processEvents()

        assert chart.minimumHeight() >= 175
        assert chart.layoutDirection() == Qt.LeftToRight

        # 0 points -> empty state
        chart.set_points([], avg_acc=None)
        app.processEvents()
        pm0 = chart.grab()
        assert not pm0.isNull() and pm0.width() > 0 and pm0.height() >= 175

        # 1 point -> empty message (< 2 points)
        one_pt = [
            AccuracyPoint(
                date_label="2026-04-01",
                sort_key="2026-04-01 10:00:00",
                game_label="Alice vs Bob",
                accuracy=82.5,
                result="win",
                game_id=1,
            )
        ]
        chart.set_points(one_pt, avg_acc=82.5)
        app.processEvents()
        pm1 = chart.grab()
        assert not pm1.isNull() and pm1.width() > 0

        # 6 points covering win / draw / loss / other
        six_pts = [
            AccuracyPoint("2026-04-01", "2026-04-01 10:00:00", "Alice vs B1", 72.4, "loss", 1),
            AccuracyPoint("2026-04-03", "2026-04-03 10:00:00", "Alice vs B2", 81.0, "draw", 2),
            AccuracyPoint("2026-04-05", "2026-04-05 10:00:00", "Alice vs B3", 89.2, "win", 3),
            AccuracyPoint("2026-04-08", "2026-04-08 10:00:00", "Alice vs B4", 76.5, "other", 4),
            AccuracyPoint("2026-04-12", "2026-04-12 10:00:00", "Alice vs B5", 91.8, "win", 5),
            AccuracyPoint("2026-04-15", "2026-04-15 10:00:00", "Alice vs B6", 85.0, "win", 6),
        ]
        chart.set_points(six_pts, avg_acc=82.6)
        app.processEvents()
        pm6 = chart.grab()
        assert not pm6.isNull() and pm6.width() > 0 and pm6.height() >= 175

        # Hover hit-testing & tooltip formatting
        coords = chart._point_coords(chart._plot_rect(chart._card_rect()))
        assert len(coords) == 6
        hit = chart._hit_test(QPointF(coords[2].x(), coords[2].y()))
        assert hit == 2
        tip = chart._format_tooltip(six_pts[2])
        assert "2026-04-05" in tip
        assert "89.2" in tip

        # Arabic RTL still pins chart LTR
        set_language("ar")
        chart_ar = AccuracyChart()
        try:
            chart_ar.resize(520, 180)
            chart_ar.set_points(six_pts, avg_acc=82.6)
            chart_ar.show()
            app.processEvents()
            assert chart_ar.layoutDirection() == Qt.LeftToRight
            pm_ar = chart_ar.grab()
            assert not pm_ar.isNull() and pm_ar.width() > 0
        finally:
            chart_ar.close()
    finally:
        chart.close()


# ---------------------------------------------------------------------------
# 2. StatsDialog: Date filter switches + AccuracyChart integration + RTL
# ---------------------------------------------------------------------------
def test_stats_dialog_date_filter_and_accuracy_chart(app, tmp_path):
    from foxy.ui.stats_dialog import StatsDialog

    st = Storage(tmp_path / "stats_dates.db")
    today = date.today()
    d_2d = (today - timedelta(days=2)).strftime("%Y.%m.%d")
    d_15d = (today - timedelta(days=15)).strftime("%Y.%m.%d")
    d_120d = (today - timedelta(days=120)).strftime("%Y.%m.%d")

    _seed_game(
        st,
        white="Alice",
        black="Rival1",
        result="1-0",
        game_date=d_2d,
        moves_pgn="1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0",
        evals=[
            (20, ["e2e4"]),
            (20, ["e7e5"]),
            (25, ["g1f3"]),
            (20, ["b8c6"]),
            (30, ["f1b5"]),
            (25, ["a7a6"]),
            (30, ["b5a4"]),
        ],
    )
    _seed_game(
        st,
        white="Alice",
        black="Rival2",
        result="1/2-1/2",
        game_date=d_15d,
        moves_pgn="1. d4 d5 2. c4 e6 3. Nc3 Nf6 1/2-1/2",
        evals=[
            (20, ["d2d4"]),
            (20, ["d7d5"]),
            (25, ["c2c4"]),
            (20, ["e7e6"]),
            (25, ["b1c3"]),
            (20, ["g8f6"]),
            (25, ["c4d5"]),
        ],
    )
    _seed_game(
        st,
        white="Alice",
        black="Rival3",
        result="0-1",
        game_date=d_120d,
        moves_pgn="1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Ng5 Qxg5 0-1",
    )

    dlg = StatsDialog(st)
    try:
        dlg.show()
        app.processEvents()

        # Verify all date filter options exist
        date_values = [dlg.date_cb.itemData(i) for i in range(dlg.date_cb.count())]
        assert date_values == [None, 7, 30, 90, 365]

        # Default (All time): 3 games
        assert dlg.stack.currentIndex() == 1
        assert dlg.val_games.text() == "3"
        assert len(dlg.accuracy_chart.points()) == 3

        # Switch to 30 days: 2 games
        idx_30 = dlg.date_cb.findData(30)
        assert idx_30 >= 0
        dlg.date_cb.setCurrentIndex(idx_30)
        app.processEvents()
        assert dlg.val_games.text() == "2"
        assert len(dlg.accuracy_chart.points()) == 2

        # Switch to 7 days: 1 game
        idx_7 = dlg.date_cb.findData(7)
        assert idx_7 >= 0
        dlg.date_cb.setCurrentIndex(idx_7)
        app.processEvents()
        assert dlg.val_games.text() == "1"
        assert len(dlg.accuracy_chart.points()) == 1

        # Back to All time and test compact 700x500 resize
        dlg.date_cb.setCurrentIndex(dlg.date_cb.findData(None))
        dlg.resize(700, 500)
        app.processEvents()
        assert dlg.val_games.text() == "3"
        pm = dlg.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        dlg.close()

    # Arabic RTL rendering check
    set_language("ar")
    dlg_ar = StatsDialog(st)
    try:
        dlg_ar.resize(860, 640)
        dlg_ar.show()
        app.processEvents()
        assert dlg_ar.layoutDirection() == Qt.RightToLeft
        assert dlg_ar.accuracy_chart.layoutDirection() == Qt.LeftToRight
        pm_ar = dlg_ar.grab()
        assert not pm_ar.isNull() and pm_ar.width() > 0
    finally:
        dlg_ar.close()


# ---------------------------------------------------------------------------
# 3. MistakesDialog: Theme filter, due_only toggle, and SQLite SRS persistence
# ---------------------------------------------------------------------------
def test_mistakes_dialog_themes_due_only_and_srs_persistence(app, tmp_path):
    from foxy.ui.mistakes_dialog import MistakesDialog

    st = Storage(tmp_path / "mistakes_srs.db")
    # Game 1: White blunders knight with 4. Ng5 Qxg5 (best d2d3)
    _seed_game(
        st,
        white="Alice",
        black="Bob",
        result="0-1",
        game_date="2026.04.02",
        moves_pgn="1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Ng5 Qxg5 0-1",
    )
    # Game 2: White blunders queen with 4. Qh5 Nxh5 (best d2d3)
    _seed_game(
        st,
        white="Alice",
        black="Carol",
        result="0-1",
        game_date="2026.04.03",
        moves_pgn="1. e4 e5 2. Bc4 Nf6 3. Nc3 Nc6 4. Qh5 Nxh5 0-1",
        evals=[
            (20, ["e2e4"]),
            (20, ["e7e5"]),
            (25, ["f1c4"]),
            (20, ["g8f6"]),
            (25, ["b1c3"]),
            (20, ["b8c6"]),
            (25, ["d2d3", "f8c5"]),
            (-750, ["f6h5"]),
            (-760, ["d2d4"]),
        ],
    )
    # Game 3: White blunders bishop with 4. Bg5 Qxg5 (best Nxd4)
    _seed_game(
        st,
        white="Alice",
        black="Dave",
        result="0-1",
        game_date="2026.04.04",
        moves_pgn="1. d4 e5 2. Nf3 Nc6 3. Nc3 exd4 4. Bg5 Qxg5 0-1",
        evals=[
            (20, ["d2d4"]),
            (20, ["e7e5"]),
            (25, ["g1f3"]),
            (20, ["b8c6"]),
            (25, ["b1c3"]),
            (20, ["e5d4"]),
            (25, ["f3d4", "f8b4"]),
            (-350, ["d8g5"]),
            (-360, ["f3g5"]),
        ],
    )

    dlg = MistakesDialog(st)
    try:
        dlg.show()
        app.processEvents()

        assert dlg.stack.currentIndex() == 1
        assert dlg.due_only_chk.isChecked() is False
        assert len(dlg._puzzles) >= 3

        # Theme combobox contains "" + every code in PUZZLE_THEMES
        combo_codes = [dlg.theme_cb.itemData(i) for i in range(dlg.theme_cb.count())]
        assert combo_codes == [""] + list(PUZZLE_THEMES)
        assert dlg.srs_summary_lbl.text() != ""
        assert dlg.streak_lbl.text() != ""

        # Filter to first puzzle's theme -> keeps >= 1 puzzle
        first_theme = dlg._puzzles[0].themes[0]
        dlg.theme_cb.setCurrentIndex(dlg.theme_cb.findData(first_theme))
        app.processEvents()
        assert dlg.stack.currentIndex() == 1
        assert all(first_theme in p.themes for p in dlg._puzzles)

        # Reset theme filter to All
        dlg.theme_cb.setCurrentIndex(0)
        app.processEvents()
        assert len(dlg._puzzles) >= 2

        # Solve puzzle 0 cleanly -> persisted in SQLite SRS table
        pz0 = dlg._puzzles[0]
        best0 = chess.Move.from_uci(pz0.best_uci)
        dlg._on_move_made(best0)
        app.processEvents()

        srs_map = st.get_srs_map()
        assert pz0.puzzle_key in srs_map
        assert srs_map[pz0.puzzle_key]["reps"] == 1
        assert srs_map[pz0.puzzle_key]["streak"] == 1
        assert srs_map[pz0.puzzle_key]["interval_days"] == pytest.approx(1.0)
        assert srs_map[pz0.puzzle_key]["due_at"] > time.time()

        # Retrying and solving the same puzzle again must NOT duplicate SRS write
        dlg._reset_current()
        dlg._on_move_made(best0)
        app.processEvents()
        srs_after_retry = st.get_srs_map()
        assert srs_after_retry[pz0.puzzle_key]["reps"] == 1
        assert srs_after_retry[pz0.puzzle_key]["streak"] == 1

        # Move to puzzle 1 and fail it (Show Solution) -> lapses=1, streak=0, due immediately
        dlg._next_puzzle()
        pz1 = dlg._puzzles[1]
        dlg._show_solution()
        app.processEvents()

        srs_map2 = st.get_srs_map()
        assert pz1.puzzle_key in srs_map2
        assert srs_map2[pz1.puzzle_key]["lapses"] == 1
        assert srs_map2[pz1.puzzle_key]["streak"] == 0
        assert srs_map2[pz1.puzzle_key]["interval_days"] == pytest.approx(0.0)

        # Move to puzzle 2, request Hint, then solve -> recorded as "hint" outcome
        dlg._next_puzzle()
        pz2 = dlg._puzzles[2]
        dlg._show_hint()
        dlg._on_move_made(chess.Move.from_uci(pz2.best_uci))
        app.processEvents()

        srs_map3 = st.get_srs_map()
        assert pz2.puzzle_key in srs_map3
        assert srs_map3[pz2.puzzle_key]["streak"] == 1
        assert srs_map3[pz2.puzzle_key]["ease"] < 2.5
        assert srs_map3[pz2.puzzle_key]["due_at"] > time.time()

        # Toggle due_only_chk: pz0 is scheduled in the future, pz1 is still due!
        dlg.due_only_chk.setChecked(True)
        app.processEvents()
        assert dlg.stack.currentIndex() == 1
        assert all(p.srs_due for p in dlg._puzzles)
        assert all(p.puzzle_key != pz0.puzzle_key for p in dlg._puzzles)
        assert any(p.puzzle_key == pz1.puzzle_key for p in dlg._puzzles)

        # Now solve all remaining due puzzles -> toggling due_only shows "all caught up"
        for p in list(dlg._puzzles):
            st.record_srs_review(p.puzzle_key, "solved")
        dlg._reload_puzzles()
        app.processEvents()
        assert dlg.stack.currentIndex() == 0
        assert dlg.empty_lbl.text() == t("mistakes.srs_all_caught_up")

        # Unchecking due_only_chk brings puzzles back immediately
        dlg.due_only_chk.setChecked(False)
        app.processEvents()
        assert dlg.stack.currentIndex() == 1
        pm = dlg.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        dlg.close()

    # Arabic RTL check
    set_language("ar")
    dlg_ar = MistakesDialog(st)
    try:
        dlg_ar.show()
        app.processEvents()
        assert dlg_ar.layoutDirection() == Qt.RightToLeft
        assert dlg_ar.board.layoutDirection() == Qt.LeftToRight
        pm_ar = dlg_ar.grab()
        assert not pm_ar.isNull() and pm_ar.width() > 0
    finally:
        dlg_ar.close()
