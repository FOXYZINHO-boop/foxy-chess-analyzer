"""Mistake Flashcard Trainer dialog: interactive puzzles with SRS & tactical theme filters."""
from __future__ import annotations

from typing import Dict, List, Optional, Set

import chess
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from ..board_themes import DEFAULT_BOARD_THEME
from ..i18n import is_rtl, t
from ..pieces import DEFAULT_PIECE_SET
from ..review.criteria import MoveClass, class_label
from ..sound import SoundPlayer
from ..stats import PUZZLE_THEMES, MistakePuzzle, extract_mistake_puzzles
from ..storage import Storage
from .badges import badge_pixmap
from .board import BoardWidget
from .theme import ACCENT, BORDER, SURFACE, TEXT, TEXT_DIM, TEXT_SECONDARY

_STR_TO_MOVE_CLASS = {
    MoveClass.ERRO_GRAVE.value: MoveClass.ERRO_GRAVE,
    MoveClass.ERRO.value: MoveClass.ERRO,
    MoveClass.PERDIDO.value: MoveClass.PERDIDO,
    "blunder": MoveClass.ERRO_GRAVE,
    "mistake": MoveClass.ERRO,
    "miss": MoveClass.PERDIDO,
}


def _format_srs_interval(interval_days: float) -> str:
    days = float(interval_days or 0.0)
    if days <= 0.0:
        return t("mistakes.srs_interval_now")
    days_str = str(int(days)) if days == int(days) else f"{days:.1f}"
    return t("mistakes.srs_interval_days_fmt", days=days_str)


class MistakesDialog(QDialog):
    """Interactive flashcard trainer built from blunders/mistakes/misses in local SQLite."""

    def __init__(
        self,
        storage: Storage,
        piece_set: str = DEFAULT_PIECE_SET,
        board_theme: str = DEFAULT_BOARD_THEME,
        sound_player: Optional[SoundPlayer] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("mistakes.title"))
        self.resize(900, 620)
        self.setMinimumSize(740, 520)

        self._storage = storage
        self._sound = sound_player
        self._puzzles: List[MistakePuzzle] = []
        self._idx: int = 0
        self._solved_ids: Set[int] = set()
        self._attempted_ids: Set[int] = set()
        self._current_done: bool = False
        self._used_hint: bool = False
        self._srs_recorded: Dict[str, dict] = {}
        self._total_matching: int = 0
        self._due_matching: int = 0

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(220)
        self._filter_timer.timeout.connect(self._reload_puzzles)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header title + subtitle
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(t("mistakes.title"))
        title_lbl.setObjectName("title")
        sub_lbl = QLabel(t("mistakes.subtitle"))
        sub_lbl.setObjectName("muted")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        root.addLayout(title_col)

        # Clean filter bar: Player filter + Theme filter + Due-only toggle
        filter_bar = QFrame()
        filter_bar.setObjectName("card_subtle")
        fbl = QHBoxLayout(filter_bar)
        fbl.setContentsMargins(10, 7, 10, 7)
        fbl.setSpacing(10)

        filter_lbl = QLabel(t("mistakes.filter_player"))
        filter_lbl.setObjectName("muted")
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(t("mistakes.filter_placeholder"))
        self.filter_edit.setMinimumWidth(130)
        self.filter_edit.setMaximumWidth(200)
        self.filter_edit.textChanged.connect(self._schedule_reload)
        self.filter_edit.returnPressed.connect(self._reload_puzzles)
        fbl.addWidget(filter_lbl)
        fbl.addWidget(self.filter_edit, 1)

        theme_lbl = QLabel(t("mistakes.filter_theme"))
        theme_lbl.setObjectName("muted")
        self.theme_cb = QComboBox()
        self.theme_cb.setMinimumWidth(130)
        self.theme_cb.addItem(t("mistakes.theme_all"), "")
        for code in PUZZLE_THEMES:
            self.theme_cb.addItem(t(f"mistakes.theme_{code}"), code)
        self.theme_cb.currentIndexChanged.connect(self._reload_puzzles)
        fbl.addWidget(theme_lbl)
        fbl.addWidget(self.theme_cb)

        self.due_only_chk = QCheckBox(t("mistakes.srs_due_only"))
        self.due_only_chk.setChecked(False)
        self.due_only_chk.toggled.connect(self._reload_puzzles)
        fbl.addWidget(self.due_only_chk)
        fbl.addStretch(1)
        root.addWidget(filter_bar)

        # Stacked content: 0 = empty state, 1 = trainer
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # Page 0: Empty state
        empty_page = QWidget()
        el = QVBoxLayout(empty_page)
        el.addStretch(1)
        empty_card = QFrame()
        empty_card.setObjectName("card")
        ecl = QVBoxLayout(empty_card)
        ecl.setContentsMargins(28, 28, 28, 28)
        self.empty_lbl = QLabel(t("mistakes.empty"))
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 14px;")
        ecl.addWidget(self.empty_lbl)
        el.addWidget(empty_card)
        el.addStretch(1)
        self.stack.addWidget(empty_page)

        # Page 1: Interactive trainer
        trainer_page = QWidget()
        tl = QHBoxLayout(trainer_page)
        tl.setContentsMargins(0, 4, 0, 0)
        tl.setSpacing(14)

        # Left: Interactive BoardWidget (pinned LTR inside BoardWidget)
        self.board = BoardWidget(piece_set=piece_set, board_theme=board_theme)
        self.board.setLayoutDirection(Qt.LeftToRight)
        self.board.setMinimumSize(420, 420)
        self.board.moveMade.connect(self._on_move_made)
        tl.addWidget(self.board, 3)

        # Right: Info & Controls
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        # Progress, Score & SRS due summary card
        stat_card = QFrame()
        stat_card.setObjectName("card_subtle")
        sc_lay = QVBoxLayout(stat_card)
        sc_lay.setContentsMargins(12, 8, 12, 8)
        sc_lay.setSpacing(4)

        sl = QHBoxLayout()
        sl.setContentsMargins(0, 0, 0, 0)
        self.progress_lbl = QLabel("")
        self.progress_lbl.setStyleSheet(f"color: {TEXT}; font-weight: 700;")
        self.score_lbl = QLabel("")
        self.score_lbl.setStyleSheet(f"color: {ACCENT}; font-weight: 700;")
        sl.addWidget(self.progress_lbl)
        sl.addStretch(1)
        sl.addWidget(self.score_lbl)
        sc_lay.addLayout(sl)

        self.srs_summary_lbl = QLabel("")
        self.srs_summary_lbl.setObjectName("muted")
        self.srs_summary_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11.5px;")
        sc_lay.addWidget(self.srs_summary_lbl)
        right_col.addWidget(stat_card)

        # Puzzle details card
        info_card = QFrame()
        info_card.setObjectName("card")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(14, 14, 14, 14)
        il.setSpacing(10)

        game_row = QHBoxLayout()
        game_row.setSpacing(8)
        self.badge_lbl = QLabel()
        self.badge_lbl.setFixedSize(24, 24)
        self.game_lbl = QLabel("")
        self.game_lbl.setObjectName("muted")
        self.game_lbl.setWordWrap(True)
        game_row.addWidget(self.badge_lbl)
        game_row.addWidget(self.game_lbl, 1)
        il.addLayout(game_row)

        # Theme tags & SRS streak pill row
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)
        self._theme_tags_layout = QHBoxLayout()
        self._theme_tags_layout.setContentsMargins(0, 0, 0, 0)
        self._theme_tags_layout.setSpacing(5)
        meta_row.addLayout(self._theme_tags_layout)
        meta_row.addStretch(1)
        self.streak_lbl = QLabel("")
        meta_row.addWidget(self.streak_lbl)
        il.addLayout(meta_row)

        self.prompt_lbl = QLabel("")
        self.prompt_lbl.setWordWrap(True)
        self.prompt_lbl.setStyleSheet(f"color: {TEXT}; font-size: 14px; font-weight: 600;")
        il.addWidget(self.prompt_lbl)

        self.feedback_frame = QFrame()
        self.feedback_frame.setVisible(False)
        fl = QVBoxLayout(self.feedback_frame)
        fl.setContentsMargins(10, 8, 10, 8)
        fl.setSpacing(4)
        self.feedback_lbl = QLabel("")
        self.feedback_lbl.setWordWrap(True)
        self.expl_lbl = QLabel("")
        self.expl_lbl.setWordWrap(True)
        self.expl_lbl.setObjectName("muted")
        fl.addWidget(self.feedback_lbl)
        fl.addWidget(self.expl_lbl)
        il.addWidget(self.feedback_frame)

        # Action buttons: Hint / Show Solution / Try Again
        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self.hint_btn = QPushButton(t("mistakes.btn_hint"))
        self.hint_btn.setCursor(Qt.PointingHandCursor)
        self.hint_btn.clicked.connect(self._show_hint)

        self.solution_btn = QPushButton(t("mistakes.btn_solution"))
        self.solution_btn.setCursor(Qt.PointingHandCursor)
        self.solution_btn.clicked.connect(self._show_solution)

        self.retry_btn = QPushButton(t("mistakes.btn_retry"))
        self.retry_btn.setCursor(Qt.PointingHandCursor)
        self.retry_btn.clicked.connect(self._reset_current)

        act_row.addWidget(self.hint_btn)
        act_row.addWidget(self.solution_btn)
        act_row.addWidget(self.retry_btn)
        il.addLayout(act_row)
        right_col.addWidget(info_card)

        right_col.addStretch(1)

        # Navigation buttons: Prev / Next
        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        self.prev_btn = QPushButton(t("mistakes.btn_prev"))
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(self._prev_puzzle)

        self.next_btn = QPushButton(t("mistakes.btn_next"))
        self.next_btn.setObjectName("primary")
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(self._next_puzzle)

        nav_row.addWidget(self.prev_btn, 1)
        nav_row.addWidget(self.next_btn, 1)
        right_col.addLayout(nav_row)

        tl.addLayout(right_col, 2)
        self.stack.addWidget(trainer_page)

        # Footer close button
        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton(t("app.close"))
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        root.addLayout(foot)

        self._reload_puzzles()

    def _schedule_reload(self) -> None:
        self._filter_timer.start()

    def _puzzle_key(self, pz: MistakePuzzle) -> str:
        return pz.puzzle_key or f"{pz.game_id}:{pz.ply}"

    def _reload_puzzles(self) -> None:
        if self._filter_timer.isActive():
            self._filter_timer.stop()

        pf = self.filter_edit.text().strip()
        tf = str(self.theme_cb.currentData() or "")
        due_only = self.due_only_chk.isChecked()

        all_matching = extract_mistake_puzzles(
            self._storage,
            max_items=50,
            player_filter=pf,
            theme_filter=tf,
            due_only=False,
        )
        self._total_matching = len(all_matching)
        self._due_matching = sum(1 for p in all_matching if p.srs_due)

        if due_only:
            self._puzzles = extract_mistake_puzzles(
                self._storage,
                max_items=50,
                player_filter=pf,
                theme_filter=tf,
                due_only=True,
            )
        else:
            self._puzzles = all_matching

        self._idx = 0
        self._solved_ids.clear()
        self._attempted_ids.clear()
        self._srs_recorded.clear()

        if not self._puzzles:
            if due_only and self._total_matching > 0:
                self.empty_lbl.setText(t("mistakes.srs_all_caught_up"))
            else:
                self.empty_lbl.setText(t("mistakes.empty"))
            self.stack.setCurrentIndex(0)
            return

        self.stack.setCurrentIndex(1)
        self._load_puzzle(0)

    def _current_puzzle(self) -> Optional[MistakePuzzle]:
        if 0 <= self._idx < len(self._puzzles):
            return self._puzzles[self._idx]
        return None

    def _update_counters(self) -> None:
        total = len(self._puzzles)
        self.progress_lbl.setText(t("mistakes.progress_fmt", idx=self._idx + 1, total=total))
        self.score_lbl.setText(
            t("mistakes.score_fmt", solved=len(self._solved_ids), attempted=len(self._attempted_ids))
        )
        self.srs_summary_lbl.setText(
            t("mistakes.srs_due_fmt", due=self._due_matching, total=self._total_matching)
        )
        self.prev_btn.setEnabled(self._idx > 0)
        self.next_btn.setEnabled(self._idx < total - 1)

    def _update_streak_pill(self, streak: int) -> None:
        self.streak_lbl.setText(t("mistakes.srs_streak_fmt", streak=streak))
        if streak > 0:
            self.streak_lbl.setStyleSheet(
                "background: rgba(245, 158, 11, 0.14);"
                "border: 1px solid rgba(245, 158, 11, 0.45);"
                "border-radius: 5px; padding: 2px 7px;"
                "color: #fcd34d; font-size: 11px; font-weight: 700;"
            )
        else:
            self.streak_lbl.setStyleSheet(
                f"background: {SURFACE}; border: 1px solid {BORDER};"
                f"border-radius: 5px; padding: 2px 7px;"
                f"color: {TEXT_DIM}; font-size: 11px; font-weight: 600;"
            )

    def _render_theme_tags(self, themes: tuple[str, ...]) -> None:
        while self._theme_tags_layout.count():
            item = self._theme_tags_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        codes = themes if themes else ("other",)
        for code in codes:
            tag = QLabel(t(f"mistakes.theme_{code}"))
            tag.setStyleSheet(
                f"background: {SURFACE}; border: 1px solid {BORDER};"
                f"border-radius: 5px; padding: 2px 7px;"
                f"color: {TEXT_SECONDARY}; font-size: 11px; font-weight: 600;"
            )
            self._theme_tags_layout.addWidget(tag)

    def _record_first_srs(self, pz: MistakePuzzle, outcome: str) -> Optional[dict]:
        key = self._puzzle_key(pz)
        if key in self._srs_recorded:
            return None
        res = self._storage.record_srs_review(key, outcome)
        self._srs_recorded[key] = res
        if outcome in ("solved", "hint") and pz.srs_due:
            self._due_matching = max(0, self._due_matching - 1)
        elif outcome == "failed" and not pz.srs_due:
            self._due_matching = min(self._total_matching, self._due_matching + 1)
        self._update_streak_pill(int(res.get("streak", 0)))
        return res

    def _set_feedback(self, text: str, kind: str = "neutral", explanation: str = "") -> None:
        styles = {
            "success": ("rgba(34, 197, 94, 0.16)", "#22c55e", "#86efac"),
            "warn": ("rgba(245, 158, 11, 0.16)", "#f59e0b", "#fcd34d"),
            "error": ("rgba(239, 68, 68, 0.16)", "#ef4444", "#fca5a5"),
            "neutral": (SURFACE, BORDER, TEXT),
        }
        bg, border, fg = styles.get(kind, styles["neutral"])
        self.feedback_frame.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 8px; }}"
            f"QLabel {{ background: transparent; border: none; }}"
        )
        self.feedback_lbl.setStyleSheet(f"color: {fg}; font-weight: 600;")
        self.feedback_lbl.setText(text)
        self.expl_lbl.setText(explanation)
        self.expl_lbl.setVisible(bool(explanation))
        self.feedback_frame.setVisible(True)

    def _load_puzzle(self, idx: int) -> None:
        if not self._puzzles:
            return
        self._idx = max(0, min(len(self._puzzles) - 1, idx))
        pz = self._puzzles[self._idx]
        self._current_done = False
        self._used_hint = False

        board = chess.Board(pz.fen_before)
        self.board.set_flipped(pz.side_to_move == "black")
        self.board.interactive = True
        self.board.set_position(board, last_move=None, animate=False)
        self.board.set_arrows([])
        self.board.set_badge(None, None)

        mc = _STR_TO_MOVE_CLASS.get(pz.move_class.lower(), MoveClass.ERRO)
        self.badge_lbl.setPixmap(badge_pixmap(mc, 22))
        self.game_lbl.setText(pz.game_label)

        self._render_theme_tags(pz.themes)
        key = self._puzzle_key(pz)
        recorded = self._srs_recorded.get(key)
        streak = int(recorded["streak"]) if recorded is not None else int(pz.srs_streak)
        self._update_streak_pill(streak)

        side_txt = t("app.white") if pz.side_to_move == "white" else t("app.black")
        cls_txt = class_label(mc)
        self.prompt_lbl.setText(
            t("mistakes.prompt_fmt", side=side_txt, played=pz.played_san, cls=cls_txt)
        )
        self.feedback_frame.setVisible(False)
        self._update_counters()

    def _on_move_made(self, move: chess.Move) -> None:
        pz = self._current_puzzle()
        if pz is None or self._current_done:
            return
        b_before = chess.Board(pz.fen_before)
        if move not in b_before.legal_moves:
            return
        tried_san = b_before.san(move)
        self._attempted_ids.add(self._idx)

        if move.uci() == pz.best_uci:
            self._solved_ids.add(self._idx)
            self._current_done = True
            outcome = "hint" if self._used_hint else "solved"
            res = self._record_first_srs(pz, outcome)

            b_after = b_before.copy()
            b_after.push(move)
            if self._sound is not None:
                self._sound.play_move(b_before, move, b_after)
            self.board.set_position(b_after, last_move=move, animate=True)
            self.board.set_arrows([(move.from_square, move.to_square, "#22c55e")])
            self.board.interactive = False

            fb_text = t("mistakes.solved")
            if res is not None:
                next_txt = t(
                    "mistakes.srs_next_fmt",
                    interval=_format_srs_interval(res.get("interval_days", 0.0)),
                )
                fb_text = f"{fb_text}\n{next_txt}"
            self._set_feedback(fb_text, kind="success", explanation=pz.explanation)
        else:
            res = self._record_first_srs(pz, "failed")
            if self._sound is not None:
                self._sound.play("move")
            self.board.set_arrows([(move.from_square, move.to_square, "#ef4444")])
            fb_text = t("mistakes.wrong_fmt", move=tried_san)
            if res is not None:
                next_txt = t(
                    "mistakes.srs_next_fmt",
                    interval=_format_srs_interval(res.get("interval_days", 0.0)),
                )
                fb_text = f"{fb_text}\n{next_txt}"
            self._set_feedback(fb_text, kind="error")
        self._update_counters()

    def _show_hint(self) -> None:
        pz = self._current_puzzle()
        if pz is None or self._current_done:
            return
        try:
            best_move = chess.Move.from_uci(pz.best_uci)
        except ValueError:
            return
        self._used_hint = True
        self.board.user_highlights[best_move.from_square] = "#f59e0b"
        self.board.update()
        sq_name = chess.square_name(best_move.from_square)
        self._set_feedback(t("mistakes.hint_fmt", square=sq_name), kind="warn")

    def _show_solution(self) -> None:
        pz = self._current_puzzle()
        if pz is None:
            return
        try:
            best_move = chess.Move.from_uci(pz.best_uci)
        except ValueError:
            return
        b_before = chess.Board(pz.fen_before)
        if best_move not in b_before.legal_moves:
            return
        self._attempted_ids.add(self._idx)
        self._current_done = True
        res = self._record_first_srs(pz, "failed")

        b_after = b_before.copy()
        b_after.push(best_move)
        if self._sound is not None:
            self._sound.play_move(b_before, best_move, b_after)
        self.board.set_position(b_after, last_move=best_move, animate=True)
        self.board.set_arrows([(best_move.from_square, best_move.to_square, "#22c55e")])
        self.board.interactive = False

        fb_text = t("mistakes.solution_fmt", best=pz.best_san)
        if res is not None:
            next_txt = t(
                "mistakes.srs_next_fmt",
                interval=_format_srs_interval(res.get("interval_days", 0.0)),
            )
            fb_text = f"{fb_text}\n{next_txt}"
        self._set_feedback(
            fb_text,
            kind="success",
            explanation=pz.explanation,
        )
        self._update_counters()

    def _reset_current(self) -> None:
        self._load_puzzle(self._idx)

    def _prev_puzzle(self) -> None:
        if self._idx > 0:
            self._load_puzzle(self._idx - 1)

    def _next_puzzle(self) -> None:
        if self._idx < len(self._puzzles) - 1:
            self._load_puzzle(self._idx + 1)

    def _stop_pending(self) -> None:
        if self._filter_timer.isActive():
            self._filter_timer.stop()
        if hasattr(self, "board") and hasattr(self.board, "_anim"):
            self.board._anim.stop()

    def done(self, result: int) -> None:
        self._stop_pending()
        super().done(result)

    def closeEvent(self, e) -> None:
        self._stop_pending()
        super().closeEvent(e)
