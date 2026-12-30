"""Tests for blind-retry ("Tentativa às cegas") review flow and Foxy Coach typography."""
from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
import pytest
from PySide6.QtWidgets import QApplication

from foxy import pgn_io
from foxy.config import Settings
from foxy.engine import PVLine, PositionAnalysis
from foxy.i18n import t
from foxy.review.classify import GameReview, MoveReview
from foxy.review.criteria import MoveClass, class_label
from foxy.storage import Storage
from foxy.ui import theme
from foxy.ui.mainwindow import MainWindow

OPERA_SHORT_PGN = (
    '[Event "Opera Game"]\n'
    '[White "Paul Morphy"]\n'
    '[Black "Duke Karl / Count Isouard"]\n'
    '[Result "1-0"]\n\n'
    '1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 1-0\n'
)


@pytest.fixture(scope="module")
def app():
    inst = QApplication.instance() or QApplication([])
    inst.setStyleSheet(theme.STYLE)
    return inst


def _build_opera_fixture(
    tmp_path,
    *,
    blind_explanation: str = "",
) -> tuple[MainWindow, MoveReview]:
    st = Storage(tmp_path / "blind.db")
    w = MainWindow(Settings(live_analysis=False), storage=st)
    game = pgn_io.read_games(OPERA_SHORT_PGN)[0]
    w.load_game(game)

    boards = w.model.boards
    moves = w.model.moves

    # Build lightweight PositionAnalysis entries so arrows and PV lines render deterministically
    b_before_bg4 = boards[5]  # after 3. d4 (Black to move)
    best_move = chess.Move.from_uci("e5d4")
    second_move = chess.Move.from_uci("b8d7")
    weak_move = chess.Move.from_uci("g8f6")
    w._pos_analyses[5] = PositionAnalysis(
        fen=b_before_bg4.fen(),
        target_depth=14,
        multipv=2,
        lines=[
            PVLine(1, 35, None, 14, (best_move, chess.Move.from_uci("f3d4"))),
            PVLine(2, 55, None, 14, (second_move, chess.Move.from_uci("b1c3"))),
            PVLine(3, 180, None, 14, (weak_move, chess.Move.from_uci("d4e5"))),
        ],
        finished=True,
        engine_name="Stockfish",
    )

    b_after_bg4 = boards[6]  # after 3... Bg4
    w._pos_analyses[6] = PositionAnalysis(
        fen=b_after_bg4.fen(),
        target_depth=14,
        multipv=2,
        lines=[
            PVLine(1, 165, None, 14, (chess.Move.from_uci("d4e5"), chess.Move.from_uci("g4f3"))),
            PVLine(2, 90, None, 14, (chess.Move.from_uci("f1c4"), chess.Move.from_uci("e5d4"))),
        ],
        finished=True,
        engine_name="Stockfish",
    )

    review_moves: list[MoveReview] = []
    for idx, mv in enumerate(moves, start=1):
        b_prev = boards[idx - 1]
        san = b_prev.san(mv)
        mover = b_prev.turn
        if idx == 6:
            mr = MoveReview(
                ply=6,
                mover=mover,
                san=san,
                uci=mv.uci(),
                move_class=MoveClass.ERRO,
                wp_before=0.46,
                wp_after=0.31,
                wp_loss=0.15,
                best_move=best_move,
                best_san="exd4",
                best_pv_san="3... exd4 4. Nxd4",
                eval_before_cp=35,
                eval_before_mate=None,
                eval_after_cp=165,
                eval_after_mate=None,
                explanation="Bg4 is a mistake — it concedes the center. Better was exd4.",
            )
            setattr(mr, "blind_explanation", blind_explanation)
        else:
            mr = MoveReview(
                ply=idx,
                mover=mover,
                san=san,
                uci=mv.uci(),
                move_class=MoveClass.MELHOR,
                wp_before=0.50,
                wp_after=0.50,
                wp_loss=0.0,
                best_move=mv,
                best_san=san,
                best_pv_san=san,
                eval_before_cp=20,
                eval_before_mate=None,
                eval_after_cp=20,
                eval_after_mate=None,
                explanation=f"{san} matches Stockfish's top recommendation.",
            )
        review_moves.append(mr)

    review = GameReview(
        moves=review_moves,
        white_accuracy=94.0,
        black_accuracy=76.5,
        white_counts={MoveClass.MELHOR: 5},
        black_counts={MoveClass.MELHOR: 4, MoveClass.ERRO: 1},
        key_moments=[6],
        eval_points=[(i, 0.5, 20, None) for i in range(len(boards))],
    )
    w.game_review = review
    w.review_panel.set_review(review)
    w.show()
    QApplication.processEvents()
    w._rebalance_review_splitter()
    QApplication.processEvents()
    return w, review.move_at(6)


def test_coach_text_and_reveal_btn_theme():
    m = re.search(r"QLabel#coach_text\s*\{([^}]*)\}", theme.STYLE)
    assert m is not None, "QLabel#coach_text rule missing from theme.STYLE"
    body = m.group(1)
    assert "font-size: 15px;" in body
    assert "font-weight: 400;" in body
    assert "color: #f1f5f9;" in body

    m_btn = re.search(r"QPushButton#coach_reveal_btn\s*\{([^}]*)\}", theme.STYLE)
    assert m_btn is not None, "QPushButton#coach_reveal_btn rule missing from theme.STYLE"
    btn_body = m_btn.group(1)
    assert "padding: 2px 9px;" in btn_body
    assert "font-size: 11.5px;" in btn_body


def test_bad_move_starts_blind_without_leaks(app, tmp_path):
    w, mr = _build_opera_fixture(tmp_path)
    try:
        w._goto(6)
        QApplication.processEvents()

        assert w.review_panel.is_ply_blind(6) is True
        assert w._is_blind_hidden() is True

        # Footer widgets: coach_best hidden, reveal & retry visible
        assert w.review_panel.coach_best.isHidden() is True
        assert w.review_panel.coach_reveal_btn.isVisible() is True
        assert w.review_panel.coach_retry_btn.isVisible() is True

        # Zero spoiler leaks in coach text, engine lines, board green arrows, or key-moment tooltip
        assert mr.best_san not in w.review_panel.coach_text.text()
        assert mr.best_san not in w.engine_lines.text()
        assert "dxe5" not in w.engine_lines.text()
        assert t("coach.blind_hidden_engine") in w.engine_lines.text()
        green_arrows = [a for a in w.board.arrows if a[2] == "#6aa84f"]
        assert green_arrows == []
        assert any(a[2] == "#e6912c" for a in w.board.arrows)

        km_btn = w.review_panel._moment_buttons.get(6)
        assert km_btn is not None
        assert mr.best_san not in km_btn.toolTip()
        assert km_btn.toolTip() == class_label(mr.move_class)
    finally:
        w.close()


def test_blind_explanation_used_and_sanitized(app, tmp_path):
    safe_hint = "Bg4 misses a stronger central option and lets White seize the initiative."
    w1, mr1 = _build_opera_fixture(tmp_path / "safe", blind_explanation=safe_hint)
    try:
        w1._goto(6)
        QApplication.processEvents()
        assert w1.review_panel.coach_text.text() == safe_hint
        assert mr1.best_san not in w1.review_panel.coach_text.text()
    finally:
        w1.close()

    leaky_hint = "Bg4 misses exd4 in the center."
    w2, mr2 = _build_opera_fixture(tmp_path / "leaky", blind_explanation=leaky_hint)
    try:
        w2._goto(6)
        QApplication.processEvents()
        assert mr2.best_san not in w2.review_panel.coach_text.text()
        assert w2.review_panel.coach_text.text() == t(
            "coach.blind_prompt", san=f"\u2066{mr2.san}\u2069"
        )
    finally:
        w2.close()


def test_reveal_button_shows_explanation_arrow_and_lines(app, tmp_path):
    w, mr = _build_opera_fixture(tmp_path)
    try:
        w._goto(6)
        QApplication.processEvents()
        assert w.review_panel.is_ply_blind(6) is True

        w.review_panel.coach_reveal_btn.click()
        QApplication.processEvents()

        assert w.review_panel.is_ply_blind(6) is False
        assert w._is_blind_hidden() is False
        assert w.review_panel.coach_text.text() == mr.explanation
        assert w.review_panel.coach_reveal_btn.isHidden() is True
        assert w.review_panel.coach_retry_btn.isVisible() is True

        # Green best-move arrow and Stockfish PV lines appear immediately
        assert (mr.best_move.from_square, mr.best_move.to_square, "#6aa84f") in w.board.arrows
        assert "<b" in w.engine_lines.text()
        assert "dxe5" in w.engine_lines.text()

        km_btn = w.review_panel._moment_buttons.get(6)
        assert km_btn is not None and mr.explanation in km_btn.toolTip()

        # Re-setting review clears revealed state
        w.review_panel.set_review(w.game_review)
        assert w.review_panel.is_ply_blind(6) is True
    finally:
        w.close()


def test_blind_retry_wrong_then_best_move(app, tmp_path):
    w, mr = _build_opera_fixture(tmp_path)
    try:
        w._goto(6)
        QApplication.processEvents()

        # Click Try again from blind state
        w.review_panel.coach_retry_btn.click()
        QApplication.processEvents()

        assert w._retry_ply == 6
        assert w.model.ply == 5
        assert w._is_blind_hidden() is True
        assert mr.best_san not in w.review_panel.coach_text.text()
        assert mr.best_san not in w.review_panel.move_expl.text()
        assert mr.best_san not in w.engine_lines.text()
        assert w.board.arrows == []

        # Wrong move keeps best_san hidden
        w._on_user_move(chess.Move.from_uci("g8f6"))
        QApplication.processEvents()
        assert w.review_panel.is_ply_blind(6) is True
        assert mr.best_san not in w.review_panel.move_expl.text()
        assert mr.best_san not in w.review_panel.coach_text.text()
        assert mr.best_san not in w.engine_lines.text()
        assert not any(a[2] == "#6aa84f" for a in w.board.arrows)

        # Playing the same blunder keeps best_san hidden
        w._on_user_move(chess.Move.from_uci("c8g4"))
        QApplication.processEvents()
        assert w.review_panel.is_ply_blind(6) is True
        assert mr.best_san not in w.review_panel.move_expl.text()

        # Playing the best move reveals the explanation & draws the green arrow
        w._on_user_move(mr.best_move)
        QApplication.processEvents()
        assert w.review_panel.is_ply_blind(6) is False
        assert w.review_panel.coach_text.text() == mr.explanation
        assert w.review_panel.coach_reveal_btn.isHidden() is True
        assert (mr.best_move.from_square, mr.best_move.to_square, "#6aa84f") in w.board.arrows

        # Exiting retry returns to ply 6 with full revealed state
        w._exit_retry()
        QApplication.processEvents()
        assert w._retry_ply is None
        assert w.model.ply == 6
        assert w._is_blind_hidden() is False
        assert w.review_panel.coach_text.text() == mr.explanation
        assert (mr.best_move.from_square, mr.best_move.to_square, "#6aa84f") in w.board.arrows
        assert "<b" in w.engine_lines.text()
    finally:
        w.close()


def test_exit_retry_without_solving_stays_blind(app, tmp_path):
    w, mr = _build_opera_fixture(tmp_path)
    try:
        w._goto(6)
        w.review_panel.coach_retry_btn.click()
        w._on_user_move(chess.Move.from_uci("g8f6"))
        w.review_panel.exit_retry_btn.click()
        QApplication.processEvents()

        assert w._retry_ply is None
        assert w.model.ply == 6
        assert w.review_panel.is_ply_blind(6) is True
        assert w._is_blind_hidden() is True
        assert w.review_panel.coach_reveal_btn.isVisible() is True
        assert mr.best_san not in w.review_panel.coach_text.text()
        assert mr.best_san not in w.engine_lines.text()
    finally:
        w.close()


def test_coach_card_fits_above_fold_at_1280x720(app, tmp_path):
    w, _mr = _build_opera_fixture(tmp_path)
    try:
        w.resize(1280, 720)
        QApplication.processEvents()
        w._rebalance_review_splitter()
        w._goto(6)
        for _ in range(3):
            QApplication.processEvents()

        vp = w.top_scroll.viewport()
        card = w.review_panel.coach_card
        txt = w.review_panel.coach_text

        assert card.isVisible()
        assert card.width() <= vp.width()
        assert card.y() + card.height() <= vp.height()
        if txt.hasHeightForWidth():
            assert txt.height() >= txt.heightForWidth(txt.width())

        # Also verify 3+ line explanation with coach_footer hidden never clips vertically
        mr_long = w.game_review.move_at(1)
        assert mr_long is not None
        mr_long.explanation = (
            "Stunning idea — Nxb5 sacrifices the knight with an advantageous "
            "tactical recovery in Stockfish's line!"
        )
        w._goto(1)
        for _ in range(3):
            QApplication.processEvents()

        assert w.review_panel.coach_footer.isHidden() is True
        assert card.width() <= vp.width()
        assert card.y() + card.height() <= vp.height()
        if txt.hasHeightForWidth():
            assert txt.height() >= txt.heightForWidth(txt.width())
    finally:
        w.close()
