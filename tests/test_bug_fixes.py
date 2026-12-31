"""Regression tests for board drag/cache, analysis cancel, variation move,
retry mode, evalgraph drag, dialog timer cleanup, and engine option race fixes.
"""
from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from foxy import pgn_io
from foxy.analysis_job import GameAnalysis
from foxy.analysis_service import AnalysisService
from foxy.config import Settings
from foxy.engine import StockfishEngine
from foxy.review.classify import GameReview, MoveReview
from foxy.review.criteria import MoveClass
from foxy.storage import Storage
from foxy.ui.board import BoardWidget
from foxy.ui.evalgraph import EvalGraph
from foxy.ui.mainwindow import MainWindow
from foxy.ui.mistakes_dialog import MistakesDialog
from foxy.ui.stats_dialog import StatsDialog


SAMPLE_PGN = (
    '[Event "Test"]\n'
    '[White "Alice"]\n'
    '[Black "Bob"]\n'
    '[Result "*"]\n\n'
    "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *\n"
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(app, cond, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


def _mouse_event(event_type, pos: QPointF, button, buttons) -> QMouseEvent:
    return QMouseEvent(event_type, pos, pos, button, buttons, Qt.NoModifier)


def _start_piece_drag(board: BoardWidget, sq: int) -> QPointF:
    """Press on `sq` and move past the 6px drag threshold to enter active drag."""
    center = board._sq_rect(sq).center()
    board.mousePressEvent(
        _mouse_event(QEvent.MouseButtonPress, center, Qt.LeftButton, Qt.LeftButton)
    )
    drag_pos = QPointF(center.x() + 12.0, center.y() - 12.0)
    board.mouseMoveEvent(
        _mouse_event(QEvent.MouseMove, drag_pos, Qt.NoButton, Qt.LeftButton)
    )
    return drag_pos


# ---------------------------------------------------------------------------
# 1. BoardWidget: cache invalidation & steady-state reuse, drag cancel,
#    deduplicated promotions, en-passant capture target
# ---------------------------------------------------------------------------


def test_board_static_cache_invalidation_and_steady_state_drag_reuse(app):
    board = BoardWidget()
    board.resize(480, 480)
    board.show()
    app.processEvents()
    board.set_position(chess.Board(), None, animate=False)

    paint_calls = 0
    orig_paint_static = board._paint_static_board

    def counted_paint_static(p):
        nonlocal paint_calls
        paint_calls += 1
        return orig_paint_static(p)

    board._paint_static_board = counted_paint_static

    # Initial render populates cache once
    board.grab()
    assert paint_calls == 1
    assert not board._board_cache_dirty

    # Second render without state change reuses cache
    board.grab()
    assert paint_calls == 1

    # State changes invalidate cache
    board.set_flipped(True)
    assert board._board_cache_dirty
    board.grab()
    assert paint_calls == 2

    board.set_arrows([(chess.E2, chess.E4, "#3b82f6")])
    assert board._board_cache_dirty
    board.grab()
    assert paint_calls == 3

    board.set_badge(chess.E4, MoveClass.MELHOR)
    assert board._board_cache_dirty
    board.grab()
    assert paint_calls == 4

    board.set_flipped(False)
    board.grab()
    assert paint_calls == 5

    # Starting a drag invalidates once (hides source piece on static cache),
    # then steady-state mouse moves reuse the static backing cache.
    drag_pos = _start_piece_drag(board, chess.E2)
    assert board._dragging_piece
    board.grab()
    calls_at_drag_start = paint_calls
    assert calls_at_drag_start == 6

    for step in range(1, 8):
        pos = QPointF(drag_pos.x() + step * 5.0, drag_pos.y() - step * 5.0)
        board.mouseMoveEvent(
            _mouse_event(QEvent.MouseMove, pos, Qt.NoButton, Qt.LeftButton)
        )
        board.grab()

    assert paint_calls == calls_at_drag_start
    board.close()


def test_board_drag_cancellation_paths(app):
    board = BoardWidget()
    board.resize(480, 480)
    board.show()
    app.processEvents()
    board.set_position(chess.Board(), None, animate=False)

    moves_emitted: list[chess.Move] = []
    board.moveMade.connect(moves_emitted.append)

    # 1) Escape key cancels active drag
    _start_piece_drag(board, chess.E2)
    assert board._dragging_piece and board._drag_sq == chess.E2
    esc = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    board.keyPressEvent(esc)
    assert not board._dragging_piece
    assert board._drag_sq is None
    assert board._drag_piece_key is None
    assert esc.isAccepted()

    # Releasing left button after Escape must not emit moveMade
    e4_center = board._sq_rect(chess.E4).center()
    board.mouseReleaseEvent(
        _mouse_event(QEvent.MouseButtonRelease, e4_center, Qt.LeftButton, Qt.NoButton)
    )
    assert moves_emitted == []

    # 2) Right-click while left-dragging cancels drag instead of starting right-drag
    pos = _start_piece_drag(board, chess.E2)
    assert board._dragging_piece
    board.mousePressEvent(
        _mouse_event(QEvent.MouseButtonPress, pos, Qt.RightButton, Qt.LeftButton | Qt.RightButton)
    )
    assert not board._dragging_piece
    assert board._drag_sq is None
    assert board._rdrag_from is None

    # 3) focusOutEvent cancels active drag
    _start_piece_drag(board, chess.E2)
    assert board._dragging_piece
    board.focusOutEvent(QFocusEvent(QEvent.FocusOut, Qt.ActiveWindowFocusReason))
    assert not board._dragging_piece
    assert board._drag_sq is None

    # 4) set_position cancels active drag & clears right-drag / target cache
    _start_piece_drag(board, chess.E2)
    assert board._dragging_piece
    board.set_position(chess.Board(), None, animate=False)
    assert not board._dragging_piece
    assert board._drag_sq is None
    assert board._drag_start is None
    assert board._drag_pos is None
    assert board._drag_piece_key is None
    assert board._rdrag_from is None
    assert board._rdrag_to is None
    assert board._legal_targets_sq is None
    assert board._legal_targets == []

    board.close()


def test_board_deduplicated_promotion_targets_and_en_passant_capture(app):
    board = BoardWidget()
    board.resize(400, 400)

    # White pawn on a7 can promote to a8 (4 legal moves: Q, R, B, N) -> deduplicated to 1 target
    promo_pos = chess.Board("8/P6k/8/8/8/8/8/4K3 w - - 0 1")
    board.set_position(promo_pos, None, animate=False)
    targets = board._get_legal_targets(chess.A7)
    assert targets == [(chess.A8, False)]

    # En-passant capture: White pawn on e5, Black pawn just played d7-d5 (ep square d6)
    ep_pos = chess.Board("rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3")
    board.set_position(ep_pos, None, animate=False)
    ep_targets = dict(board._get_legal_targets(chess.E5))
    assert ep_targets[chess.E6] is False
    assert ep_targets[chess.D6] is True

    board.close()


# ---------------------------------------------------------------------------
# 2. AnalysisService & MainWindow: cancel_job(bump_id=False) & job_bar hiding
# ---------------------------------------------------------------------------


def test_analysis_service_cancel_job_bump_id_and_no_engine_failure(app):
    svc = AnalysisService(engine=None)
    failed: list[tuple[int, str]] = []
    svc.job_failed.connect(lambda jid, msg: failed.append((jid, msg)))

    # Default bump_id=True increments _job_id
    id0 = svc._job_id
    id_bumped = svc.cancel_job(bump_id=True)
    assert id_bumped == id0 + 1
    assert svc._job_id == id0 + 1

    # bump_id=False preserves _job_id
    id_same = svc.cancel_job(bump_id=False)
    assert id_same == id_bumped
    assert svc._job_id == id_bumped

    # Queuing a job when engine is None must emit job_failed instead of hanging silently
    jid = svc.start_job([chess.Board()], depth=8, multipv=1, time_limit=1.0)
    assert _wait(app, lambda: len(failed) == 1, timeout=3.0)
    assert failed[0][0] == jid
    assert "No engine" in failed[0][1]

    svc.shutdown()


def test_mainwindow_cancel_job_keeps_id_and_hides_job_bar_on_cancel_and_fail(app, tmp_path):
    st = Storage(tmp_path / "cancel.db")
    w = MainWindow(Settings(live_analysis=False), storage=st)
    w.show()
    w.load_game(pgn_io.read_games(SAMPLE_PGN)[0])

    # Simulate an active in-flight job on the same game
    w._job_id = 7
    w.service._job_id = 7
    w.job_bar.setVisible(True)

    dummy_active = MagicMock()
    w.service._active_job = dummy_active
    try:
        # User clicks Cancel Analysis -> invalidate_signals=False
        w._cancel_active_job(invalidate_signals=False)
        assert w._job_id == 7
        assert w.service._job_id == 7
        dummy_active.cancel.assert_called_once()

        # Worker emits job_cancelled with matching job_id=7 -> must NOT be dropped & hides job_bar
        res = GameAnalysis(target_depth=10, multipv=2, positions={}, completed=False)
        w._on_job_cancelled(7, res)
        assert w._job_info_kind == "cancelled"
        assert not w.job_bar.isVisible()
    finally:
        w.service._active_job = None

    # _on_job_failed must also hide job_bar
    w._job_id = 8
    w.job_bar.setVisible(True)
    with patch.object(w, "_show_engine_error") as mock_err:
        w._on_job_failed(8, "engine crashed")
        mock_err.assert_called_once_with("engine crashed")
    assert w._job_info_kind == "failed"
    assert not w.job_bar.isVisible()

    w.close()


# ---------------------------------------------------------------------------
# 3. MainWindow._on_user_move: existing move skips _persist_variations & _fill_moves
# ---------------------------------------------------------------------------


def test_on_user_move_existing_child_skips_persist_and_rebuild(app, tmp_path):
    st = Storage(tmp_path / "moves.db")
    w = MainWindow(Settings(live_analysis=False), storage=st)
    w.load_game(pgn_io.read_games(SAMPLE_PGN)[0])
    assert w._has_loaded_game and w.model.ply == 0

    with patch.object(w, "_persist_variations", wraps=w._persist_variations) as m_persist, \
         patch.object(w, "_fill_moves", wraps=w._fill_moves) as m_fill:
        # Playing existing mainline move 1. e4 must NOT persist or rebuild move tree
        w._on_user_move(chess.Move.from_uci("e2e4"))
        assert w.model.ply == 1
        assert m_persist.call_count == 0
        assert m_fill.call_count == 0

        # Playing a brand-new variation move 1... c5 MUST persist and rebuild move tree
        w._on_user_move(chess.Move.from_uci("c7c5"))
        assert m_persist.call_count == 1
        assert m_fill.call_count == 1

        # Going back to ply 1 and replaying the now-existing variation move 1... c5
        # must NOT persist or rebuild again
        w._goto(1)
        m_persist.reset_mock()
        m_fill.reset_mock()
        w._on_user_move(chess.Move.from_uci("c7c5"))
        assert m_persist.call_count == 0
        assert m_fill.call_count == 0

    w.close()


# ---------------------------------------------------------------------------
# 4. MainWindow._refresh_position: retry mode preserved on retry ply, cleared away
# ---------------------------------------------------------------------------


def test_refresh_position_preserves_and_clears_retry_mode(app, tmp_path):
    st = Storage(tmp_path / "retry.db")
    w = MainWindow(Settings(live_analysis=False), storage=st)
    w.load_game(pgn_io.read_games(SAMPLE_PGN)[0])

    boards = w.model.boards
    moves = w.model.moves
    review_moves = [
        MoveReview(
            ply=i,
            mover=boards[i - 1].turn,
            san=boards[i - 1].san(mv),
            uci=mv.uci(),
            move_class=MoveClass.ERRO if i == 4 else MoveClass.MELHOR,
            wp_before=0.50,
            wp_after=0.35 if i == 4 else 0.50,
            wp_loss=0.15 if i == 4 else 0.0,
            best_move=mv,
            best_san=boards[i - 1].san(mv),
            best_pv_san=boards[i - 1].san(mv),
            eval_before_cp=20,
            eval_before_mate=None,
            eval_after_cp=150 if i == 4 else 20,
            eval_after_mate=None,
            explanation="",
        )
        for i, mv in enumerate(moves, start=1)
    ]
    w.game_review = GameReview(
        moves=review_moves,
        white_accuracy=85.0,
        black_accuracy=70.0,
        white_counts={},
        black_counts={},
    )
    w.review_panel.set_review(w.game_review)

    # Start retry for ply 4 -> positions board at ply 3
    w._start_retry(4)
    assert w._retry_ply == 4
    assert w.model.ply == 3

    # Refreshing while still on retry_ply - 1 preserves retry mode and re-shows retry prompt
    with patch.object(
        w.review_panel, "show_retry_prompt", wraps=w.review_panel.show_retry_prompt
    ) as m_prompt:
        w._refresh_position(animate=False)
        assert w._retry_ply == 4
        m_prompt.assert_called_once()

    # Navigating away to another ply clears _retry_ply cleanly (no ghost retry)
    w._goto(2)
    assert w._retry_ply is None

    # Re-enter retry mode and branch into a variation -> clears _retry_ply cleanly
    w._start_retry(4)
    assert w._retry_ply == 4
    w.model.play_move(chess.Move.from_uci("g8f6"))
    w._refresh_position(animate=False)
    assert w._retry_ply is None

    w.close()


# ---------------------------------------------------------------------------
# 5. EvalGraph: drag across pixels mapping to same ply emits plySelected once
# ---------------------------------------------------------------------------


def test_evalgraph_drag_emits_ply_selected_once_per_ply_change(app):
    g = EvalGraph()
    g.resize(400, 100)
    g.set_data(
        [
            (0, 0.50, 0, None),
            (1, 0.55, 40, None),
            (2, 0.45, -40, None),
            (3, 0.60, 80, None),
        ],
        {},
    )

    emitted: list[int] = []
    g.plySelected.connect(emitted.append)

    # Find several x coordinates that map to ply index 1 and several for ply index 2
    xs_by_idx: dict[int, list[float]] = {}
    for x in range(10, 390, 4):
        idx = g._idx_at_x(float(x))
        if idx is not None:
            xs_by_idx.setdefault(idx, []).append(float(x))

    assert len(xs_by_idx[1]) >= 3
    assert len(xs_by_idx[2]) >= 3

    # Press on ply 1 -> emits 1 once
    p0 = QPointF(xs_by_idx[1][0], 50.0)
    g.mousePressEvent(
        _mouse_event(QEvent.MouseButtonPress, p0, Qt.LeftButton, Qt.LeftButton)
    )
    assert emitted == [1]

    # Drag across other pixels still mapping to ply 1 -> must NOT re-emit
    for x in xs_by_idx[1][1:4]:
        g.mouseMoveEvent(
            _mouse_event(QEvent.MouseMove, QPointF(x, 50.0), Qt.NoButton, Qt.LeftButton)
        )
    assert emitted == [1]

    # Drag into ply 2 and move across multiple pixels in ply 2 -> emits 2 exactly once
    for x in xs_by_idx[2][:4]:
        g.mouseMoveEvent(
            _mouse_event(QEvent.MouseMove, QPointF(x, 50.0), Qt.NoButton, Qt.LeftButton)
        )
    assert emitted == [1, 2]

    g.mouseReleaseEvent(
        _mouse_event(QEvent.MouseButtonRelease, QPointF(xs_by_idx[2][0], 50.0), Qt.LeftButton, Qt.NoButton)
    )
    g.close()


# ---------------------------------------------------------------------------
# 6. MistakesDialog & StatsDialog: _filter_timer stopped on done() / closeEvent()
# ---------------------------------------------------------------------------


def test_mistakes_and_stats_dialogs_stop_filter_timer_on_close_and_done(app, tmp_path):
    st = Storage(tmp_path / "dialogs.db")

    # MistakesDialog: done() stops _filter_timer
    md1 = MistakesDialog(st)
    md1._filter_timer.start()
    assert md1._filter_timer.isActive()
    md1.done(0)
    assert not md1._filter_timer.isActive()

    # MistakesDialog: closeEvent() stops _filter_timer
    md2 = MistakesDialog(st)
    md2._filter_timer.start()
    assert md2._filter_timer.isActive()
    md2.close()
    assert not md2._filter_timer.isActive()

    # StatsDialog: done() stops _filter_timer
    sd1 = StatsDialog(st)
    sd1._filter_timer.start()
    assert sd1._filter_timer.isActive()
    sd1.done(0)
    assert not sd1._filter_timer.isActive()

    # StatsDialog: closeEvent() stops _filter_timer
    sd2 = StatsDialog(st)
    sd2._filter_timer.start()
    assert sd2._filter_timer.isActive()
    sd2.close()
    assert not sd2._filter_timer.isActive()


# ---------------------------------------------------------------------------
# 7. StockfishEngine._apply_options: concurrent set_options preserves _dirty
# ---------------------------------------------------------------------------


def test_stockfish_apply_options_preserves_dirty_on_concurrent_set_options():
    eng = StockfishEngine(path="fake", threads=2, hash_mb=64)
    configured_calls: list[dict] = []

    class FakeUCIEngine:
        def configure(self, opts: dict) -> None:
            configured_calls.append(dict(opts))
            # Simulate concurrent UI thread calling set_options during first configure()
            if len(configured_calls) == 1:
                eng.set_options(threads=4, hash_mb=256)

    eng._engine = FakeUCIEngine()
    eng._dirty = True

    eng._apply_options()
    assert configured_calls == [{"Threads": 2, "Hash": 64}]
    # Because set_options changed threads/hash during configure(), _dirty must remain True
    assert eng._dirty is True

    # Next _apply_options applies the updated values and clears _dirty
    eng._apply_options()
    assert configured_calls == [
        {"Threads": 2, "Hash": 64},
        {"Threads": 4, "Hash": 256},
    ]
    assert eng._dirty is False
