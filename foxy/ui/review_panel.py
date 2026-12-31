"""Interactive Game Review panel: accuracy cards, Foxy Coach card, eval graph, category pills, key moments."""
from __future__ import annotations

import re
from typing import Optional

import chess
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .. import evalutil
from ..i18n import t
from ..review.classify import GameReview, MoveReview
from ..review.criteria import BAD_CLASSES, CLASS_ORDER, MoveClass, class_label
from . import theme
from .badges import badge_icon, badge_pixmap
from .evalgraph import EvalGraph
from .mascot import MascotMood, mascot_mood_for_class, mascot_pixmap
from .move_tree import FlowLayout


def _san_mentioned_in(san: str, text: str) -> bool:
    """Return True if chess SAN already appears as a standalone token in `text`."""
    if not san or not text:
        return False
    escaped = re.escape(san)
    tail = r"(?![A-Za-z0-9])" if san[-1].isalnum() else ""
    return re.search(rf"(?<![A-Za-z0-9]){escaped}{tail}", text) is not None


_TC_I18N_KEYS: dict[str, str] = {
    "bullet": "review.tc_bullet",
    "blitz": "review.tc_blitz",
    "rapid": "review.tc_rapid",
    "classical": "review.tc_classical",
}


def _tc_label(time_control: str) -> str:
    key = _TC_I18N_KEYS.get((time_control or "").lower())
    return t(key) if key else (time_control or t("review.tc_blitz"))


class _WrappingLabel(QLabel):
    """Word-wrapping QLabel that never clips vertically or forces horizontal overflow."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(0, sh.height())

    def _sync_min_height(self) -> None:
        w = self.width()
        if w > 20 and self.hasHeightForWidth():
            h = self.heightForWidth(w)
            if h > 0 and self.minimumHeight() != h:
                self.setMinimumHeight(h)
                self.updateGeometry()

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_min_height()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._sync_min_height()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.StyleChange, QEvent.FontChange):
            self._sync_min_height()


class _VisibleFlowLayout(FlowLayout):
    """FlowLayout variant that ignores hidden child widgets when computing size and rows."""

    def _visible_items(self):
        return [
            it for it in self._items
            if it.widget() is None or not it.widget().isHidden()
        ]

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._visible_items():
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        parent_w = self.parentWidget()
        rtl = parent_w is not None and parent_w.layoutDirection() == Qt.RightToLeft

        lines = []
        cur_line = []
        for item in self._visible_items():
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            next_x = x + w + self._h_spacing
            if cur_line and next_x - self._h_spacing > eff.right() + 1:
                lines.append(cur_line)
                cur_line = []
                x = eff.x()
                y += line_h + self._v_spacing
                line_h = 0
                next_x = x + w + self._h_spacing
            cur_line.append((item, w, h))
            x = next_x
            line_h = max(line_h, h)
        if cur_line:
            lines.append(cur_line)

        cur_y = eff.y()
        for row_items in lines:
            row_h = max((h for _, _, h in row_items), default=0)
            if not test_only:
                if rtl:
                    cx = eff.right() + 1
                    for item, w, h in row_items:
                        cx -= w
                        iy = cur_y + (row_h - h) // 2
                        item.setGeometry(QRect(QPoint(cx, iy), QSize(w, h)))
                        cx -= self._h_spacing
                else:
                    cx = eff.x()
                    for item, w, h in row_items:
                        iy = cur_y + (row_h - h) // 2
                        item.setGeometry(QRect(QPoint(cx, iy), QSize(w, h)))
                        cx += w + self._h_spacing
            cur_y += row_h + self._v_spacing

        total_h = (cur_y - self._v_spacing) - eff.y() if lines else 0
        return total_h + m.top() + m.bottom()


class _CompactPairLayout(FlowLayout):
    """Single-line spread pair (leading/trailing) that wraps onto 2 lines when narrow."""

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        items = [
            (it, it.sizeHint().width(), it.sizeHint().height())
            for it in self._items
            if it.widget() is None or not it.widget().isHidden()
        ]
        if not items:
            return m.top() + m.bottom()

        parent_w = self.parentWidget()
        rtl = parent_w is not None and parent_w.layoutDirection() == Qt.RightToLeft

        if len(items) == 2:
            (it0, w0, h0), (it1, w1, h1) = items
            if w0 + self._h_spacing + w1 <= eff.width():
                row_h = max(h0, h1)
                if not test_only:
                    y0 = eff.y() + (row_h - h0) // 2
                    y1 = eff.y() + (row_h - h1) // 2
                    if rtl:
                        it0.setGeometry(QRect(QPoint(eff.right() + 1 - w0, y0), QSize(w0, h0)))
                        it1.setGeometry(QRect(QPoint(eff.x(), y1), QSize(w1, h1)))
                    else:
                        it0.setGeometry(QRect(QPoint(eff.x(), y0), QSize(w0, h0)))
                        it1.setGeometry(QRect(QPoint(eff.right() + 1 - w1, y1), QSize(w1, h1)))
                return row_h + m.top() + m.bottom()

            total_h = h0 + self._v_spacing + h1
            if not test_only:
                if rtl:
                    it0.setGeometry(QRect(QPoint(eff.right() + 1 - w0, eff.y()), QSize(w0, h0)))
                    it1.setGeometry(QRect(QPoint(eff.x(), eff.y() + h0 + self._v_spacing), QSize(w1, h1)))
                else:
                    it0.setGeometry(QRect(QPoint(eff.x(), eff.y()), QSize(w0, h0)))
                    it1.setGeometry(QRect(QPoint(eff.x(), eff.y() + h0 + self._v_spacing), QSize(w1, h1)))
            return total_h + m.top() + m.bottom()

        return super()._do_layout(rect, test_only)


class _CategoryPill(QFrame):
    clicked = Signal(object)  # MoveClass

    def __init__(self, mc: MoveClass, white_count: int, black_count: int, parent=None):
        super().__init__(parent)
        self._mc = mc
        label = class_label(mc)
        self.setObjectName("category_pill")
        self.setProperty("moveClass", mc.value)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(
            t("review.pill_tip_fmt", label=label, white=white_count, black=black_count)
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(5)

        ic = QLabel()
        ic.setPixmap(badge_pixmap(mc, 15))
        ic.setFixedSize(15, 15)
        nm = QLabel(label)
        nm.setObjectName("pill_name")

        w_lbl = QLabel(str(white_count))
        w_lbl.setAlignment(Qt.AlignCenter)
        w_lbl.setFixedSize(22, 18)
        w_lbl.setObjectName("pill_w_on" if white_count > 0 else "pill_w_off")

        b_lbl = QLabel(str(black_count))
        b_lbl.setAlignment(Qt.AlignCenter)
        b_lbl.setFixedSize(22, 18)
        b_lbl.setObjectName("pill_b_on" if black_count > 0 else "pill_b_off")

        lay.addWidget(ic)
        lay.addWidget(nm, 1)
        lay.addWidget(w_lbl)
        lay.addWidget(b_lbl)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self._mc)
        super().mousePressEvent(e)


class ReviewPanel(QFrame):
    plySelected = Signal(int)
    retryRequested = Signal(int)
    retryCancelled = Signal()
    revealRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._review: Optional[GameReview] = None
        self._current_ply: int = 0
        self._coach_mode: str = "idle"
        self._coach_ply: int = 0
        self._blind_mode: bool = True
        self._revealed_plies: set[int] = set()
        self._moment_buttons: dict[int, QPushButton] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 8, 9, 8)
        lay.setSpacing(6)

        # Accuracy + Foxy Game Rating cards (White / Black)
        acc_row = QHBoxLayout()
        acc_row.setSpacing(8)

        self.white_card = QFrame()
        self.white_card.setObjectName("white_acc_card")
        wl = QVBoxLayout(self.white_card)
        wl.setContentsMargins(9, 4, 9, 4)
        wl.setSpacing(1)

        w_top = QHBoxLayout()
        w_top.setContentsMargins(0, 0, 0, 0)
        w_top.setSpacing(6)
        self.white_lbl = QLabel()
        self.white_lbl.setObjectName("white_acc_lbl")
        w_top.addWidget(self.white_lbl)
        w_top.addStretch(1)
        self.white_acc = QLabel("—")
        self.white_acc.setObjectName("white_acc_val")
        w_top.addWidget(self.white_acc)
        wl.addLayout(w_top)

        w_bot_w = QWidget()
        w_bot_w.setStyleSheet("background: transparent;")
        w_bot = _CompactPairLayout(w_bot_w, margin=0, h_spacing=6, v_spacing=1)
        self.white_rating_lbl = QLabel()
        self.white_rating_lbl.setObjectName("white_rating_lbl")
        self.white_rating_val = QLabel("—")
        self.white_rating_val.setObjectName("white_rating_val")
        self.white_rating_val.setLayoutDirection(Qt.LeftToRight)
        w_bot.addWidget(self.white_rating_lbl)
        w_bot.addWidget(self.white_rating_val)
        wl.addWidget(w_bot_w)

        self.black_card = QFrame()
        self.black_card.setObjectName("black_acc_card")
        bl = QVBoxLayout(self.black_card)
        bl.setContentsMargins(9, 4, 9, 4)
        bl.setSpacing(1)

        b_top = QHBoxLayout()
        b_top.setContentsMargins(0, 0, 0, 0)
        b_top.setSpacing(6)
        self.black_lbl = QLabel()
        self.black_lbl.setObjectName("black_acc_lbl")
        b_top.addWidget(self.black_lbl)
        b_top.addStretch(1)
        self.black_acc = QLabel("—")
        self.black_acc.setObjectName("black_acc_val")
        b_top.addWidget(self.black_acc)
        bl.addLayout(b_top)

        b_bot_w = QWidget()
        b_bot_w.setStyleSheet("background: transparent;")
        b_bot = _CompactPairLayout(b_bot_w, margin=0, h_spacing=6, v_spacing=1)
        self.black_rating_lbl = QLabel()
        self.black_rating_lbl.setObjectName("black_rating_lbl")
        self.black_rating_val = QLabel("—")
        self.black_rating_val.setObjectName("black_rating_val")
        self.black_rating_val.setLayoutDirection(Qt.LeftToRight)
        b_bot.addWidget(self.black_rating_lbl)
        b_bot.addWidget(self.black_rating_val)
        bl.addWidget(b_bot_w)

        acc_row.addWidget(self.white_card, 1)
        acc_row.addWidget(self.black_card, 1)
        lay.addLayout(acc_row)

        # Foxy Coach speech-bubble card (mirrors naturally in Arabic RTL)
        self.coach_card = QFrame()
        self.coach_card.setObjectName("coach_card")
        cc_lay = QHBoxLayout(self.coach_card)
        cc_lay.setContentsMargins(7, 6, 7, 6)
        cc_lay.setSpacing(8)

        self.coach_avatar = QLabel()
        self.coach_avatar.setObjectName("coach_avatar")
        self.coach_avatar.setFixedSize(52, 52)
        self.coach_avatar.setAlignment(Qt.AlignCenter)
        cc_lay.addWidget(self.coach_avatar, 0, Qt.AlignTop)

        self.coach_bubble = QFrame()
        self.coach_bubble.setObjectName("coach_bubble")
        self.coach_bubble.setProperty("mood", MascotMood.CALM.value)
        cb_lay = QVBoxLayout(self.coach_bubble)
        cb_lay.setContentsMargins(9, 6, 9, 6)
        cb_lay.setSpacing(4)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(5)

        self.coach_badge = QLabel()
        self.coach_badge.setObjectName("coach_badge")
        self.coach_badge.setFixedSize(18, 18)
        self.coach_badge.setAlignment(Qt.AlignCenter)

        self.coach_title = QLabel()
        self.coach_title.setObjectName("coach_title")
        self.coach_title.setWordWrap(True)

        self.coach_eval = QLabel()
        self.coach_eval.setObjectName("coach_eval")
        self.coach_eval.setLayoutDirection(Qt.LeftToRight)
        self.coach_eval.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

        meta_row.addWidget(self.coach_badge, 0, Qt.AlignVCenter)
        meta_row.addWidget(self.coach_title, 1, Qt.AlignVCenter)
        meta_row.addWidget(self.coach_eval, 0, Qt.AlignVCenter)
        cb_lay.addLayout(meta_row)

        self.coach_text = _WrappingLabel()
        self.coach_text.setObjectName("coach_text")
        cb_lay.addWidget(self.coach_text)

        self.coach_footer = QWidget()
        self.coach_footer.setStyleSheet("background: transparent;")
        cf_lay = _VisibleFlowLayout(self.coach_footer, margin=0, h_spacing=6, v_spacing=4)
        cf_lay.setContentsMargins(0, 2, 0, 0)

        self.coach_best = QLabel()
        self.coach_best.setObjectName("coach_best")
        self.coach_best.setWordWrap(True)

        self.coach_retry_btn = QPushButton()
        self.coach_retry_btn.setObjectName("coach_retry_btn")
        self.coach_retry_btn.setCursor(Qt.PointingHandCursor)
        self.coach_retry_btn.setFocusPolicy(Qt.NoFocus)
        self.coach_retry_btn.clicked.connect(self._on_coach_retry_clicked)

        self.coach_reveal_btn = QPushButton()
        self.coach_reveal_btn.setObjectName("coach_reveal_btn")
        self.coach_reveal_btn.setCursor(Qt.PointingHandCursor)
        self.coach_reveal_btn.setFocusPolicy(Qt.NoFocus)
        self.coach_reveal_btn.clicked.connect(self._on_coach_reveal_clicked)

        cf_lay.addWidget(self.coach_best)
        cf_lay.addWidget(self.coach_retry_btn)
        cf_lay.addWidget(self.coach_reveal_btn)
        self.coach_footer.setVisible(False)
        cb_lay.addWidget(self.coach_footer)

        cc_lay.addWidget(self.coach_bubble, 1)
        lay.addWidget(self.coach_card)

        # Retry mode banner (placed directly under Foxy Coach so it stays visible above the fold)
        self.retry_banner = QFrame()
        self.retry_banner.setObjectName("retry_banner")
        rl = QHBoxLayout(self.retry_banner)
        rl.setContentsMargins(8, 5, 8, 5)
        self.move_expl = QLabel("")
        self.move_expl.setWordWrap(True)
        self.exit_retry_btn = QPushButton()
        self.exit_retry_btn.setCursor(Qt.PointingHandCursor)
        self.exit_retry_btn.clicked.connect(self.retryCancelled)
        rl.addWidget(self.move_expl, 1)
        rl.addWidget(self.exit_retry_btn)
        self.retry_banner.setVisible(False)
        lay.addWidget(self.retry_banner)

        # Interactive evaluation graph (always LTR inside EvalGraph)
        self.graph = EvalGraph()
        self.graph.plySelected.connect(self.plySelected)
        lay.addWidget(self.graph)

        # Clickable category pills grid
        self.counts_box = QWidget()
        self.counts_grid = QGridLayout(self.counts_box)
        self.counts_grid.setContentsMargins(0, 0, 0, 0)
        self.counts_grid.setHorizontalSpacing(6)
        self.counts_grid.setVerticalSpacing(4)
        lay.addWidget(self.counts_box)

        # Key moments row (wrapping FlowLayout — never overflows narrow panels)
        self.moments_row_w = QWidget()
        self.moments_lay = FlowLayout(self.moments_row_w, margin=0, h_spacing=5, v_spacing=4)
        lay.addWidget(self.moments_row_w)

        self.retranslate_ui()
        self.setVisible(False)

    def _set_coach_mood(self, mood: MascotMood) -> None:
        self.coach_avatar.setPixmap(mascot_pixmap(mood, 52))
        if self.coach_bubble.property("mood") != mood.value:
            self.coach_bubble.setProperty("mood", mood.value)
            st = self.coach_bubble.style()
            if st is not None:
                st.unpolish(self.coach_bubble)
                st.polish(self.coach_bubble)

    def is_ply_blind(self, ply: int) -> bool:
        if not self._blind_mode or self._review is None or ply <= 0:
            return False
        mr = self._review.move_at(ply)
        if mr is None:
            return False
        return (
            mr.move_class in BAD_CLASSES
            and bool(mr.best_san)
            and mr.best_san != mr.san
            and ply not in self._revealed_plies
        )

    def set_blind_mode(self, enabled: bool) -> None:
        self._blind_mode = bool(enabled)
        self._update_moment_tooltips()
        self._render_coach()

    def reveal_ply(self, ply: int) -> None:
        if ply <= 0:
            return
        self._revealed_plies.add(ply)
        self._update_moment_tooltip(ply)
        self._render_coach()

    def _on_coach_reveal_clicked(self) -> None:
        if self._coach_mode == "move" and self._coach_ply > 0:
            ply = self._coach_ply
            self.reveal_ply(ply)
            self.revealRequested.emit(ply)

    def _on_coach_retry_clicked(self) -> None:
        if self._coach_mode == "move" and self._coach_ply > 0:
            self.retryRequested.emit(self._coach_ply)

    def _refresh_coach_geometry(self) -> None:
        self.coach_text._sync_min_height()
        self.coach_text.updateGeometry()
        self.coach_footer.updateGeometry()
        self.coach_bubble.updateGeometry()
        self.coach_card.updateGeometry()
        self.updateGeometry()

    def _render_coach(self) -> None:
        self.coach_retry_btn.setText(t("coach.try_again"))
        self.coach_reveal_btn.setText(t("coach.reveal_best"))

        if self._coach_mode == "variation":
            self._set_coach_mood(MascotMood.CALM)
            self.coach_badge.setVisible(False)
            self.coach_title.setText(t("coach.name"))
            self.coach_eval.setVisible(False)
            self.coach_text.setText(t("coach.variation_hint"))
            self.coach_best.setVisible(False)
            self.coach_reveal_btn.setVisible(False)
            self.coach_retry_btn.setVisible(False)
            self.coach_footer.setVisible(False)
            self._refresh_coach_geometry()
            return

        mr: Optional[MoveReview] = None
        if self._coach_mode == "move" and self._review is not None and self._coach_ply > 0:
            mr = self._review.move_at(self._coach_ply)

        if mr is None:
            self._set_coach_mood(MascotMood.CALM)
            self.coach_badge.setVisible(False)
            self.coach_title.setText(t("coach.name"))
            self.coach_eval.setVisible(False)
            self.coach_text.setText(t("coach.idle_hint"))
            self.coach_best.setVisible(False)
            self.coach_reveal_btn.setVisible(False)
            self.coach_retry_btn.setVisible(False)
            self.coach_footer.setVisible(False)
            self._refresh_coach_geometry()
            return

        mood = mascot_mood_for_class(mr.move_class)
        self._set_coach_mood(mood)

        self.coach_badge.setPixmap(badge_pixmap(mr.move_class, 18))
        self.coach_badge.setVisible(True)

        num = (mr.ply + 1) // 2
        move_tag = f"{num}. {mr.san}" if mr.mover == chess.WHITE else f"{num}… {mr.san}"
        self.coach_title.setText(f"\u2066{move_tag}\u2069 — {class_label(mr.move_class)}")

        has_before = mr.eval_before_cp is not None or mr.eval_before_mate is not None
        has_after = mr.eval_after_cp is not None or mr.eval_after_mate is not None
        if has_before and has_after:
            before_s = evalutil.format_score(mr.eval_before_cp, mr.eval_before_mate)
            after_s = evalutil.format_score(mr.eval_after_cp, mr.eval_after_mate)
            self.coach_eval.setText(
                f"\u2066{t('coach.eval_change_fmt', before=before_s, after=after_s)}\u2069"
            )
            self.coach_eval.setVisible(True)
        else:
            self.coach_eval.setVisible(False)

        is_bad = mr.move_class in BAD_CLASSES
        if self.is_ply_blind(mr.ply):
            blind_expl = (getattr(mr, "blind_explanation", "") or "").strip()
            best_bare = mr.best_san.rstrip("+#")
            san_bare = mr.san.rstrip("+#")
            leaks_best = _san_mentioned_in(mr.best_san, blind_expl) or (
                bool(best_bare)
                and best_bare != san_bare
                and _san_mentioned_in(best_bare, blind_expl)
            )
            if blind_expl and not leaks_best:
                self.coach_text.setText(blind_expl)
            else:
                self.coach_text.setText(
                    t("coach.blind_prompt", san=f"\u2066{mr.san}\u2069")
                )
            self.coach_best.setVisible(False)
            self.coach_reveal_btn.setVisible(True)
            self.coach_retry_btn.setVisible(True)
            self.coach_footer.setVisible(True)
            self._refresh_coach_geometry()
            return

        expl = (mr.explanation or "").strip()
        self.coach_text.setText(expl or class_label(mr.move_class))

        show_best = (
            is_bad
            and bool(mr.best_san)
            and mr.best_san != mr.san
            and not _san_mentioned_in(mr.best_san, expl)
        )
        if show_best:
            self.coach_best.setText(
                t("coach.best_was_fmt", best=f"\u2066{mr.best_san}\u2069")
            )
        self.coach_best.setVisible(show_best)
        self.coach_reveal_btn.setVisible(False)
        self.coach_retry_btn.setVisible(is_bad)
        self.coach_footer.setVisible(show_best or is_bad)
        self._refresh_coach_geometry()

    def _set_label_muted(self, label: QLabel, muted: bool) -> None:
        val = "true" if muted else "false"
        if label.property("muted") != val:
            label.setProperty("muted", val)
            st = label.style()
            if st is not None:
                st.unpolish(label)
                st.polish(label)

    def _format_rating_value(self, estimate, *, is_white: bool) -> str:
        range_color = theme.WHITE_CARD_MUTED if is_white else theme.MUTED
        range_str = f"\u2066{estimate.lower}\u2013{estimate.upper}\u2069"
        return (
            f"{estimate.rating} "
            f"<span style='color:{range_color}; font-size:10px; font-weight:500;'>({range_str})</span>"
        )

    def _rating_tooltip(self, estimate) -> str:
        if estimate is None:
            return t("review.foxy_rating_na_tip")
        range_str = f"\u2066{estimate.lower}\u2013{estimate.upper}\u2069"
        confidence = int(round(getattr(estimate, "confidence_level", 0.80) * 100))
        tc_name = _tc_label(getattr(estimate, "time_control", "blitz"))
        key = (
            "review.foxy_rating_tip_assumed"
            if getattr(estimate, "time_control_assumed", False)
            else "review.foxy_rating_tip"
        )
        return t(
            key,
            rating=estimate.rating,
            range=range_str,
            confidence=confidence,
            moves=estimate.informative_moves,
            tc=tc_name,
        )

    def _apply_side_rating(
        self,
        estimate,
        *,
        is_white: bool,
        card: QFrame,
        acc_tip_key: str,
        lbl: QLabel,
        val: QLabel,
    ) -> None:
        if self._review is None:
            val.setText("—")
            self._set_label_muted(val, True)
            tip = t("review.foxy_rating_na_tip")
        elif estimate is None:
            val.setText(t("review.foxy_rating_na"))
            self._set_label_muted(val, True)
            tip = t("review.foxy_rating_na_tip")
        else:
            val.setText(self._format_rating_value(estimate, is_white=is_white))
            self._set_label_muted(val, False)
            tip = self._rating_tooltip(estimate)
        lbl.setToolTip(tip)
        val.setToolTip(tip)
        card.setToolTip(f"{t(acc_tip_key)}\n\n{tip}")

    def _update_rating_display(self) -> None:
        white_est = getattr(self._review, "white_game_rating", None) if self._review is not None else None
        black_est = getattr(self._review, "black_game_rating", None) if self._review is not None else None
        self._apply_side_rating(
            white_est,
            is_white=True,
            card=self.white_card,
            acc_tip_key="review.white_acc_tip",
            lbl=self.white_rating_lbl,
            val=self.white_rating_val,
        )
        self._apply_side_rating(
            black_est,
            is_white=False,
            card=self.black_card,
            acc_tip_key="review.black_acc_tip",
            lbl=self.black_rating_lbl,
            val=self.black_rating_val,
        )

    def retranslate_ui(self) -> None:
        self.white_lbl.setText(t("app.white"))
        self.black_lbl.setText(t("app.black"))
        self.white_rating_lbl.setText(t("review.foxy_rating"))
        self.black_rating_lbl.setText(t("review.foxy_rating"))
        self._update_rating_display()
        self.exit_retry_btn.setText(t("app.exit"))
        self.graph.retranslate_ui()
        if self._review is not None:
            self._fill_counts(self._review)
            self._fill_moments(self._review)
        self._render_coach()

    def clear_review(self) -> None:
        self._review = None
        self._current_ply = 0
        self._coach_mode = "idle"
        self._coach_ply = 0
        self._revealed_plies.clear()
        self._moment_buttons.clear()
        self.white_acc.setText("—")
        self.black_acc.setText("—")
        self._update_rating_display()
        self.graph.clear()
        self.retry_banner.setVisible(False)
        self._render_coach()
        self.setVisible(False)

    def set_review(self, review: GameReview) -> None:
        self._review = review
        self._revealed_plies.clear()
        self.white_acc.setText(f"{review.white_accuracy:.1f}%")
        self.black_acc.setText(f"{review.black_accuracy:.1f}%")
        self._update_rating_display()

        markers = {m.ply: m.move_class for m in review.moves}
        labels = {}
        for m in review.moves:
            num = (m.ply + 1) // 2
            labels[m.ply] = f"{num}.{m.san}" if m.mover == chess.WHITE else f"{num}…{m.san}"
        self.graph.set_data(review.eval_points, markers, labels)
        self._fill_counts(review)
        self._fill_moments(review)
        self.retry_banner.setVisible(False)
        self.setVisible(True)
        self.show_ply(self._current_ply)

    def _fill_counts(self, review: GameReview) -> None:
        while self.counts_grid.count():
            item = self.counts_grid.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()

        active = [
            c for c in CLASS_ORDER
            if review.white_counts.get(c, 0) > 0 or review.black_counts.get(c, 0) > 0
        ]
        if not active:
            self.counts_box.setVisible(False)
            return
        self.counts_box.setVisible(True)
        for idx, mc in enumerate(active):
            r, c = divmod(idx, 2)
            pill = _CategoryPill(mc, review.white_counts.get(mc, 0), review.black_counts.get(mc, 0))
            pill.clicked.connect(self._jump_to_class)
            self.counts_grid.addWidget(pill, r, c)

    def _jump_to_class(self, mc: MoveClass) -> None:
        if not self._review:
            return
        plies = [m.ply for m in self._review.moves if m.move_class == mc]
        if not plies:
            return
        nxt = next((p for p in plies if p > self._current_ply), plies[0])
        self.plySelected.emit(nxt)

    def _moment_tooltip_text(self, mr: MoveReview) -> str:
        if self.is_ply_blind(mr.ply):
            return class_label(mr.move_class)
        return f"{class_label(mr.move_class)}: {mr.explanation}"

    def _update_moment_tooltip(self, ply: int) -> None:
        btn = self._moment_buttons.get(ply)
        if btn is None or self._review is None:
            return
        mr = self._review.move_at(ply)
        if mr is not None:
            btn.setToolTip(self._moment_tooltip_text(mr))

    def _update_moment_tooltips(self) -> None:
        for ply in list(self._moment_buttons):
            self._update_moment_tooltip(ply)

    def _fill_moments(self, review: GameReview) -> None:
        self._moment_buttons.clear()
        while self.moments_lay.count():
            item = self.moments_lay.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if not review.key_moments:
            self.moments_row_w.setVisible(False)
            return
        self.moments_row_w.setVisible(True)
        lbl = QLabel(t("review.key_moments"))
        lbl.setObjectName("muted")
        self.moments_lay.addWidget(lbl)
        for ply in review.key_moments[:5]:
            mr = review.move_at(ply)
            if mr is None:
                continue
            num = (ply + 1) // 2
            tag = f"{num}.{mr.san}" if mr.mover == chess.WHITE else f"{num}…{mr.san}"
            btn = QPushButton(tag)
            btn.setObjectName("key_moment_btn")
            btn.setLayoutDirection(Qt.LeftToRight)
            btn.setIcon(badge_icon(mr.move_class, 13))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setToolTip(self._moment_tooltip_text(mr))
            btn.clicked.connect(lambda _=False, p=ply: self.plySelected.emit(p))
            self.moments_lay.addWidget(btn)
            self._moment_buttons[ply] = btn

    def show_ply(self, ply: int) -> None:
        self._current_ply = ply
        self._coach_ply = ply
        self._coach_mode = (
            "move"
            if (self._review is not None and ply > 0 and self._review.move_at(ply) is not None)
            else "idle"
        )
        self.graph.set_current_ply(ply)
        self.retry_banner.setVisible(False)
        self._render_coach()

    def show_variation_state(self) -> None:
        self._coach_mode = "variation"
        self.retry_banner.setVisible(False)
        self._render_coach()

    def show_retry_prompt(self, mr: MoveReview, feedback: str = "") -> None:
        side = t("app.white") if mr.mover == chess.WHITE else t("app.black")
        self.move_expl.setText(
            feedback or t("review.retry_prompt_fmt", side=side, san=mr.san)
        )
        self.retry_banner.setVisible(True)
