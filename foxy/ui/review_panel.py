"""Interactive Game Review panel: eval graph, aligned 4-column header, Foxy Coach, classification list, key moments."""
from __future__ import annotations

import re
from typing import Optional

import chess
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .. import evalutil
from ..i18n import t
from ..paths import app_root
from ..review.classify import GameReview, MoveReview
from ..review.criteria import BAD_CLASSES, CLASS_META, CLASS_ORDER, MoveClass, class_label
from . import theme
from .badges import badge_icon, badge_pixmap
from .evalgraph import EvalGraph
from .mascot import MascotMood, mascot_mood_for_class, mascot_pixmap
from .move_tree import FlowLayout


_AVATAR_CACHE: dict[tuple[bool, int], QPixmap] = {}
_COL_SIDE_W = 102
_COL_CENTER_W = 24


def _pawn_avatar_pixmap(is_white: bool, size: int = 18) -> QPixmap:
    """Render a crisp white or black pawn icon from assets/pieces/cburnett with QPainter fallback."""
    key = (is_white, size)
    cached = _AVATAR_CACHE.get(key)
    if cached is not None:
        return cached

    svg_name = "wP.svg" if is_white else "bP.svg"
    svg_path = app_root() / "assets" / "pieces" / "cburnett" / svg_name
    pm: Optional[QPixmap] = None
    if svg_path.is_file():
        renderer = QSvgRenderer(str(svg_path))
        if renderer.isValid():
            hi = max(size * 2, 40)
            img = QImage(hi, hi, QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            hp = QPainter(img)
            hp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            renderer.render(hp, QRectF(0.0, 0.0, float(hi), float(hi)))
            hp.end()

            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(0.0, 0.0, float(size), float(size)), img)
            p.end()

    if pm is None:
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing)
        fill = QColor("#ffffff") if is_white else QColor("#111827")
        stroke = QColor("#1e293b") if is_white else QColor("#e2e8f0")
        p.setPen(QPen(stroke, max(1.2, size * 0.06)))
        p.setBrush(fill)
        cx = size * 0.5
        p.drawEllipse(QPointF(cx, size * 0.28), size * 0.16, size * 0.16)
        body = QPainterPath()
        body.moveTo(cx - size * 0.26, size * 0.84)
        body.quadTo(cx - size * 0.16, size * 0.56, cx - size * 0.10, size * 0.44)
        body.lineTo(cx + size * 0.10, size * 0.44)
        body.quadTo(cx + size * 0.16, size * 0.56, cx + size * 0.26, size * 0.84)
        body.closeSubpath()
        p.drawPath(body)
        p.end()

    _AVATAR_CACHE[key] = pm
    return pm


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


class _ElidedLabel(QLabel):
    """Single-line QLabel that cleanly elides long names without pushing column width."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__("", parent)
        self._full_text = ""
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setText(text)

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(0, sh.height())

    def fullText(self) -> str:
        return self._full_text

    def setText(self, text: str) -> None:
        self._full_text = text or ""
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(24, self.width() - 2) if self.width() > 0 else (_COL_SIDE_W - 4)
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, avail)
        super().setText(elided)
        self.setToolTip(self._full_text if elided != self._full_text else "")

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._update_elided()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.StyleChange, QEvent.FontChange):
            self._update_elided()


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


class _CategoryRowBg(QFrame):
    """Full-width transparent clickable/hoverable backdrop for a classification grid row."""
    clicked = Signal(object)  # MoveClass

    def __init__(self, mc: MoveClass, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._mc = mc
        self.setObjectName("category_row")
        self.setProperty("moveClass", mc.value)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(22)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self._mc)
        super().mousePressEvent(e)


def _count_style(mc: MoveClass, count: int) -> str:
    _, _, hex_col = CLASS_META[mc]
    if count > 0:
        return f"color: {hex_col}; font-size: 12.5px; font-weight: 700; background: transparent; border: none;"
    qc = QColor(hex_col)
    return (
        f"color: rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.36); "
        f"font-size: 12px; font-weight: 600; background: transparent; border: none;"
    )


def _configure_4col_grid(grid: QGridLayout, v_spacing: int) -> None:
    """Apply strictly identical 4-column sizing so Header and Classification rows align pixel-for-pixel."""
    grid.setContentsMargins(4, 0, 4, 0)
    grid.setHorizontalSpacing(6)
    grid.setVerticalSpacing(v_spacing)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 0)
    grid.setColumnStretch(2, 0)
    grid.setColumnStretch(3, 0)
    grid.setColumnMinimumWidth(1, _COL_SIDE_W)
    grid.setColumnMinimumWidth(2, _COL_CENTER_W)
    grid.setColumnMinimumWidth(3, _COL_SIDE_W)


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
        self._white_name: str = ""
        self._black_name: str = ""
        self._class_rows: dict[MoveClass, tuple[_CategoryRowBg, QLabel, QLabel, QLabel]] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 5, 9, 6)
        lay.setSpacing(4)

        # 1. Interactive evaluation graph at the very top (compact ~42px, always LTR)
        self.graph = EvalGraph()
        self.graph.setMinimumHeight(42)
        self.graph.setMaximumHeight(44)
        self.graph.plySelected.connect(self.plySelected)
        lay.addWidget(self.graph)

        # 2. Header 4-column aligned grid:
        #    Col 0: Label | Col 1: White (102px) | Col 2: Center (24px) | Col 3: Black (102px)
        self.header_frame = QFrame()
        self.header_frame.setObjectName("review_summary_grid")
        self.white_card = self.header_frame
        self.black_card = self.header_frame

        hgrid = QGridLayout(self.header_frame)
        _configure_4col_grid(hgrid, v_spacing=2)
        self.header_grid = hgrid

        # Row 0: Players (name centered above compact avatar tile)
        self.players_lbl = QLabel()
        self.players_lbl.setObjectName("review_row_lbl")
        self.players_lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeading)
        hgrid.addWidget(self.players_lbl, 0, 0, Qt.AlignVCenter | Qt.AlignLeading)

        w_player_box = QWidget()
        w_player_box.setObjectName("review_player_box")
        w_player_box.setFixedWidth(_COL_SIDE_W)
        wp_lay = QVBoxLayout(w_player_box)
        wp_lay.setContentsMargins(0, 0, 0, 0)
        wp_lay.setSpacing(1)
        self.white_player_lbl = _ElidedLabel()
        self.white_player_lbl.setObjectName("review_player_name")
        self.white_player_lbl.setAlignment(Qt.AlignCenter)
        self.white_lbl = self.white_player_lbl
        self.white_avatar_lbl = QLabel()
        self.white_avatar_lbl.setObjectName("review_avatar_white")
        self.white_avatar_lbl.setFixedSize(24, 24)
        self.white_avatar_lbl.setAlignment(Qt.AlignCenter)
        self.white_avatar_lbl.setPixmap(_pawn_avatar_pixmap(True, 17))
        wp_lay.addWidget(self.white_player_lbl)
        wp_lay.addWidget(self.white_avatar_lbl, 0, Qt.AlignHCenter)
        hgrid.addWidget(w_player_box, 0, 1, Qt.AlignCenter)

        center_spacer = QWidget()
        center_spacer.setFixedWidth(_COL_CENTER_W)
        center_spacer.setStyleSheet("background: transparent;")
        hgrid.addWidget(center_spacer, 0, 2, Qt.AlignCenter)

        b_player_box = QWidget()
        b_player_box.setObjectName("review_player_box")
        b_player_box.setFixedWidth(_COL_SIDE_W)
        bp_lay = QVBoxLayout(b_player_box)
        bp_lay.setContentsMargins(0, 0, 0, 0)
        bp_lay.setSpacing(1)
        self.black_player_lbl = _ElidedLabel()
        self.black_player_lbl.setObjectName("review_player_name")
        self.black_player_lbl.setAlignment(Qt.AlignCenter)
        self.black_lbl = self.black_player_lbl
        self.black_avatar_lbl = QLabel()
        self.black_avatar_lbl.setObjectName("review_avatar_black")
        self.black_avatar_lbl.setFixedSize(24, 24)
        self.black_avatar_lbl.setAlignment(Qt.AlignCenter)
        self.black_avatar_lbl.setPixmap(_pawn_avatar_pixmap(False, 17))
        bp_lay.addWidget(self.black_player_lbl)
        bp_lay.addWidget(self.black_avatar_lbl, 0, Qt.AlignHCenter)
        hgrid.addWidget(b_player_box, 0, 3, Qt.AlignCenter)

        # Row 1: Accuracy (high-contrast light pill for White, dark pill for Black)
        self.accuracy_lbl = QLabel()
        self.accuracy_lbl.setObjectName("review_row_lbl")
        self.accuracy_lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeading)
        hgrid.addWidget(self.accuracy_lbl, 1, 0, Qt.AlignVCenter | Qt.AlignLeading)

        self.white_acc = QLabel("—")
        self.white_acc.setObjectName("white_acc_pill")
        self.white_acc.setAlignment(Qt.AlignCenter)
        self.white_acc.setLayoutDirection(Qt.LeftToRight)
        self.white_acc.setFixedSize(70, 22)
        hgrid.addWidget(self.white_acc, 1, 1, Qt.AlignCenter)

        self.black_acc = QLabel("—")
        self.black_acc.setObjectName("black_acc_pill")
        self.black_acc.setAlignment(Qt.AlignCenter)
        self.black_acc.setLayoutDirection(Qt.LeftToRight)
        self.black_acc.setFixedSize(70, 22)
        hgrid.addWidget(self.black_acc, 1, 3, Qt.AlignCenter)

        # Row 2: Foxy Rating (bold rating + discreet LTR-isolated uncertainty range)
        self.rating_row_lbl = QLabel()
        self.rating_row_lbl.setObjectName("review_row_lbl")
        self.rating_row_lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeading)
        self.white_rating_lbl = self.rating_row_lbl
        self.black_rating_lbl = self.rating_row_lbl
        hgrid.addWidget(self.rating_row_lbl, 2, 0, Qt.AlignVCenter | Qt.AlignLeading)

        self.white_rating_val = QLabel("—")
        self.white_rating_val.setObjectName("white_rating_val")
        self.white_rating_val.setAlignment(Qt.AlignCenter)
        self.white_rating_val.setLayoutDirection(Qt.LeftToRight)
        self.white_rating_val.setFixedWidth(_COL_SIDE_W)
        hgrid.addWidget(self.white_rating_val, 2, 1, Qt.AlignCenter)

        self.black_rating_val = QLabel("—")
        self.black_rating_val.setObjectName("black_rating_val")
        self.black_rating_val.setAlignment(Qt.AlignCenter)
        self.black_rating_val.setLayoutDirection(Qt.LeftToRight)
        self.black_rating_val.setFixedWidth(_COL_SIDE_W)
        hgrid.addWidget(self.black_rating_val, 2, 3, Qt.AlignCenter)

        lay.addWidget(self.header_frame)

        # 3. Compact Foxy Coach speech-bubble card (fits cleanly above the 306px fold at 1280x720)
        self.coach_card = QFrame()
        self.coach_card.setObjectName("coach_card")
        cc_lay = QHBoxLayout(self.coach_card)
        cc_lay.setContentsMargins(6, 5, 6, 5)
        cc_lay.setSpacing(7)

        self.coach_avatar = QLabel()
        self.coach_avatar.setObjectName("coach_avatar")
        self.coach_avatar.setFixedSize(44, 44)
        self.coach_avatar.setAlignment(Qt.AlignCenter)
        cc_lay.addWidget(self.coach_avatar, 0, Qt.AlignTop)

        self.coach_bubble = QFrame()
        self.coach_bubble.setObjectName("coach_bubble")
        self.coach_bubble.setProperty("mood", MascotMood.CALM.value)
        cb_lay = QVBoxLayout(self.coach_bubble)
        cb_lay.setContentsMargins(8, 5, 8, 5)
        cb_lay.setSpacing(3)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(5)

        self.coach_badge = QLabel()
        self.coach_badge.setObjectName("coach_badge")
        self.coach_badge.setFixedSize(17, 17)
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
        cf_lay = _VisibleFlowLayout(self.coach_footer, margin=0, h_spacing=6, v_spacing=3)
        cf_lay.setContentsMargins(0, 1, 0, 0)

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

        # Retry mode banner (directly under Foxy Coach)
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

        # 4. Thin 1px horizontal separator + 10-row vertical classification list
        #    aligned to the exact same 4 column widths as the header above
        divider = QFrame()
        divider.setObjectName("review_divider")
        divider.setFixedHeight(1)
        lay.addWidget(divider)

        self.counts_box = QFrame()
        self.counts_box.setObjectName("review_summary_grid")
        cgrid = QGridLayout(self.counts_box)
        _configure_4col_grid(cgrid, v_spacing=1)
        self.counts_grid = cgrid

        for idx, mc in enumerate(CLASS_ORDER):
            row_bg = _CategoryRowBg(mc)
            row_bg.clicked.connect(self._jump_to_class)
            cgrid.addWidget(row_bg, idx, 0, 1, 4)

            name_lbl = QLabel(class_label(mc))
            name_lbl.setObjectName("cat_row_name")
            name_lbl.setAlignment(Qt.AlignVCenter | Qt.AlignLeading)
            name_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            cgrid.addWidget(name_lbl, idx, 0, Qt.AlignVCenter | Qt.AlignLeading)

            w_cnt = QLabel("0")
            w_cnt.setObjectName("cat_row_count")
            w_cnt.setFixedWidth(_COL_SIDE_W)
            w_cnt.setAlignment(Qt.AlignCenter)
            w_cnt.setLayoutDirection(Qt.LeftToRight)
            w_cnt.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            w_cnt.setStyleSheet(_count_style(mc, 0))
            cgrid.addWidget(w_cnt, idx, 1, Qt.AlignCenter)

            badge_lbl = QLabel()
            badge_lbl.setFixedSize(_COL_CENTER_W, 19)
            badge_lbl.setAlignment(Qt.AlignCenter)
            badge_lbl.setPixmap(badge_pixmap(mc, 18))
            badge_lbl.setStyleSheet("background: transparent; border: none;")
            badge_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            cgrid.addWidget(badge_lbl, idx, 2, Qt.AlignCenter)

            b_cnt = QLabel("0")
            b_cnt.setObjectName("cat_row_count")
            b_cnt.setFixedWidth(_COL_SIDE_W)
            b_cnt.setAlignment(Qt.AlignCenter)
            b_cnt.setLayoutDirection(Qt.LeftToRight)
            b_cnt.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            b_cnt.setStyleSheet(_count_style(mc, 0))
            cgrid.addWidget(b_cnt, idx, 3, Qt.AlignCenter)

            self._class_rows[mc] = (row_bg, name_lbl, w_cnt, b_cnt)

        lay.addWidget(self.counts_box)

        # 5. Key moments row (wrapping FlowLayout — never overflows narrow panels)
        self.moments_row_w = QWidget()
        self.moments_lay = FlowLayout(self.moments_row_w, margin=0, h_spacing=5, v_spacing=4)
        lay.addWidget(self.moments_row_w)

        self.retranslate_ui()
        self.setVisible(False)

    def _clean_player_name(self, name: str) -> str:
        s = (name or "").strip()
        return "" if s in ("", "?", "-") else s

    def set_players(self, white: str = "", black: str = "") -> None:
        self._white_name = self._clean_player_name(white)
        self._black_name = self._clean_player_name(black)
        self._update_player_labels()

    def _update_player_labels(self) -> None:
        self.white_player_lbl.setText(self._white_name or t("app.white"))
        self.black_player_lbl.setText(self._black_name or t("app.black"))

    def _set_coach_mood(self, mood: MascotMood) -> None:
        self.coach_avatar.setPixmap(mascot_pixmap(mood, 44))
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

        self.coach_badge.setPixmap(badge_pixmap(mr.move_class, 17))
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

    def _format_rating_value(self, estimate) -> str:
        range_str = f"\u2066{estimate.lower}\u2013{estimate.upper}\u2069"
        return (
            f"<span style='font-size:12px; font-weight:800; color:{theme.TEXT};'>{estimate.rating}</span> "
            f"<span style='color:{theme.MUTED}; font-size:9.5px; font-weight:500;'>{range_str}</span>"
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

    def _apply_side_rating(self, estimate, val: QLabel) -> str:
        if self._review is None:
            val.setText("—")
            self._set_label_muted(val, True)
            tip = t("review.foxy_rating_na_tip")
        elif estimate is None:
            val.setText(t("review.foxy_rating_na"))
            self._set_label_muted(val, True)
            tip = t("review.foxy_rating_na_tip")
        else:
            val.setText(self._format_rating_value(estimate))
            self._set_label_muted(val, False)
            tip = self._rating_tooltip(estimate)
        val.setToolTip(tip)
        return tip

    def _update_rating_display(self) -> None:
        white_est = getattr(self._review, "white_game_rating", None) if self._review is not None else None
        black_est = getattr(self._review, "black_game_rating", None) if self._review is not None else None
        w_tip = self._apply_side_rating(white_est, self.white_rating_val)
        b_tip = self._apply_side_rating(black_est, self.black_rating_val)
        self.rating_row_lbl.setToolTip(w_tip if white_est is not None else b_tip)

    def retranslate_ui(self) -> None:
        self.players_lbl.setText(t("review.players"))
        self.accuracy_lbl.setText(t("review.accuracy"))
        self.rating_row_lbl.setText(t("review.foxy_rating"))
        self.white_acc.setToolTip(t("review.white_acc_tip"))
        self.black_acc.setToolTip(t("review.black_acc_tip"))
        self._update_player_labels()
        self._update_rating_display()
        self.exit_retry_btn.setText(t("app.exit"))
        self.graph.retranslate_ui()
        if self._review is not None:
            self._fill_counts(self._review)
            self._fill_moments(self._review)
        else:
            for mc, (_, name_lbl, _, _) in self._class_rows.items():
                name_lbl.setText(class_label(mc))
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
        for mc, (row_bg, _, w_cnt, b_cnt) in self._class_rows.items():
            w_cnt.setText("0")
            b_cnt.setText("0")
            w_cnt.setStyleSheet(_count_style(mc, 0))
            b_cnt.setStyleSheet(_count_style(mc, 0))
            row_bg.setToolTip("")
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
        for mc in CLASS_ORDER:
            row_bg, name_lbl, w_cnt, b_cnt = self._class_rows[mc]
            label = class_label(mc)
            wc = review.white_counts.get(mc, 0)
            bc = review.black_counts.get(mc, 0)
            name_lbl.setText(label)
            w_cnt.setText(str(wc))
            b_cnt.setText(str(bc))
            w_cnt.setStyleSheet(_count_style(mc, wc))
            b_cnt.setStyleSheet(_count_style(mc, bc))
            row_bg.setToolTip(
                t("review.pill_tip_fmt", label=label, white=wc, black=bc)
            )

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
