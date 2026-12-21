"""Board & Pieces Selector dialog with live SVG piece & 2x2 board theme previews."""
from __future__ import annotations

from typing import Dict

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from ..board_themes import DEFAULT_BOARD_THEME, get_board_theme, list_board_themes
from ..i18n import is_rtl, t
from ..pieces import DEFAULT_PIECE_SET, PIECE_SETS, is_valid_piece_set, list_piece_sets
from .board import get_piece_renderer
from .theme import ACCENT, BORDER, BORDER_HOVER, PANEL, PANEL_HOVER, SURFACE, TEXT


def render_piece_preview(
    set_id: str,
    square_size: int = 40,
    board_theme: str = DEFAULT_BOARD_THEME,
) -> QPixmap:
    """Render a crisp 2-square preview: White Knight on light square + Black Queen on dark square."""
    theme = get_board_theme(board_theme)
    w = square_size * 2
    h = square_size
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)

    outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
    clip = QPainterPath()
    clip.addRoundedRect(outer, 6, 6)
    p.save()
    p.setClipPath(clip)

    left_sq = QRectF(0, 0, square_size, square_size)
    right_sq = QRectF(square_size, 0, square_size, square_size)
    p.fillRect(left_sq, QColor(theme.light))
    p.fillRect(right_sq, QColor(theme.dark))

    pad = square_size * 0.06
    wn = get_piece_renderer(set_id, "wN")
    if wn is not None:
        wn.render(p, left_sq.adjusted(pad, pad, -pad, -pad))
    bq = get_piece_renderer(set_id, "bQ")
    if bq is not None:
        bq.render(p, right_sq.adjusted(pad, pad, -pad, -pad))
    p.restore()

    p.setPen(QPen(QColor(BORDER), 1.0))
    p.setBrush(Qt.NoBrush)
    p.drawPath(clip)
    p.end()
    return pm


def render_board_theme_preview(theme_id: str, square_size: int = 20) -> QPixmap:
    """Render a crisp 2x2 chessboard swatch preview for a board theme."""
    theme = get_board_theme(theme_id)
    w = square_size * 2
    h = square_size * 2
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)

    outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
    clip = QPainterPath()
    clip.addRoundedRect(outer, 6, 6)
    p.save()
    p.setClipPath(clip)

    light = QColor(theme.light)
    dark = QColor(theme.dark)
    p.fillRect(QRectF(0, 0, square_size, square_size), light)
    p.fillRect(QRectF(square_size, 0, square_size, square_size), dark)
    p.fillRect(QRectF(0, square_size, square_size, square_size), dark)
    p.fillRect(QRectF(square_size, square_size, square_size, square_size), light)
    # Subtle last-move accent indicator on bottom-right square
    p.fillRect(QRectF(square_size, square_size, square_size, square_size), QColor(*theme.last_move_rgba))
    p.restore()

    p.setPen(QPen(QColor(BORDER), 1.0))
    p.setBrush(Qt.NoBrush)
    p.drawPath(clip)
    p.end()
    return pm


def piece_set_mini_icon(set_id: str, size: int = 20) -> QIcon:
    """Tiny White Knight icon for combo boxes."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    ren = get_piece_renderer(set_id, "wN")
    if ren is not None:
        ren.render(p, QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QIcon(pm)


def board_theme_mini_icon(theme_id: str, size: int = 18) -> QIcon:
    """Tiny 2x2 board swatch icon for combo boxes."""
    sq = max(4, size // 2)
    return QIcon(render_board_theme_preview(theme_id, square_size=sq))


class _SelectableCard(QFrame):
    selected = Signal(str)
    activated = Signal(str)

    def __init__(self, item_id: str, label: str, preview_pm: QPixmap, active: bool = False, parent=None):
        super().__init__(parent)
        self.item_id = item_id
        self._active = active
        self.setCursor(Qt.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 12, 8)
        lay.setSpacing(12)

        self._preview = QLabel()
        self._preview.setPixmap(preview_pm)
        self._preview.setFixedSize(preview_pm.width(), preview_pm.height())
        self._preview.setLayoutDirection(Qt.LeftToRight)
        lay.addWidget(self._preview)

        name_lbl = QLabel(label)
        name_lbl.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 600;")
        lay.addWidget(name_lbl, 1)

        self._check_dot = QLabel("●")
        self._check_dot.setAlignment(Qt.AlignCenter)
        self._check_dot.setFixedWidth(18)
        lay.addWidget(self._check_dot)

        self.set_active(active)

    def set_preview(self, pm: QPixmap) -> None:
        self._preview.setPixmap(pm)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self.setStyleSheet(
                f"QFrame {{ background: {PANEL_HOVER}; border: 1.5px solid {ACCENT}; border-radius: 9px; }}"
                f"QLabel {{ background: transparent; border: none; }}"
            )
            self._check_dot.setStyleSheet(f"color: {ACCENT}; font-size: 12px;")
            self._check_dot.setVisible(True)
        else:
            self.setStyleSheet(
                f"QFrame {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 9px; }}"
                f"QFrame:hover {{ background: {PANEL}; border-color: {BORDER_HOVER}; }}"
                f"QLabel {{ background: transparent; border: none; }}"
            )
            self._check_dot.setVisible(False)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.selected.emit(self.item_id)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.activated.emit(self.item_id)
        super().mouseDoubleClickEvent(e)


class PieceSelectorDialog(QDialog):
    """Board & Pieces picker for all 5 SVG piece sets and 5 board color themes with live preview."""

    pieceSetSelected = Signal(str)
    piece_set_selected = Signal(str)
    theme_selected = Signal(str)

    def __init__(
        self,
        current_set: str = DEFAULT_PIECE_SET,
        current_theme: str = DEFAULT_BOARD_THEME,
        parent=None,
    ):
        # Backwards compatibility if called positionally as PieceSelectorDialog(current_set, parent_widget)
        if isinstance(current_theme, QWidget) and parent is None:
            parent = current_theme
            current_theme = DEFAULT_BOARD_THEME
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("appearance.title"))
        self.setMinimumWidth(400)

        self.selected_set: str = current_set if is_valid_piece_set(current_set) else DEFAULT_PIECE_SET
        self.selected_theme: str = get_board_theme(current_theme).id
        self._cards: Dict[str, _SelectableCard] = {}
        self._theme_cards: Dict[str, _SelectableCard] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Tab 1: Pieces ----
        tab_pieces = QWidget()
        pl = QVBoxLayout(tab_pieces)
        pl.setContentsMargins(2, 8, 2, 4)
        pl.setSpacing(8)
        for sid in list_piece_sets():
            pm = render_piece_preview(sid, 40, board_theme=self.selected_theme)
            card = _SelectableCard(sid, t(PIECE_SETS[sid]), pm, active=(sid == self.selected_set), parent=tab_pieces)
            card.selected.connect(self._on_select)
            card.activated.connect(self._on_activate)
            self._cards[sid] = card
            pl.addWidget(card)
        pl.addStretch(1)
        self.tabs.addTab(tab_pieces, t("appearance.pieces_tab"))

        # ---- Tab 2: Board Theme ----
        tab_board = QWidget()
        bl = QVBoxLayout(tab_board)
        bl.setContentsMargins(2, 8, 2, 4)
        bl.setSpacing(8)
        for th in list_board_themes():
            pm = render_board_theme_preview(th.id, square_size=20)
            card = _SelectableCard(th.id, t(th.label_key), pm, active=(th.id == self.selected_theme), parent=tab_board)
            card.selected.connect(self._on_select_theme)
            card.activated.connect(self._on_activate_theme)
            self._theme_cards[th.id] = card
            bl.addWidget(card)
        bl.addStretch(1)
        self.tabs.addTab(tab_board, t("appearance.board_tab"))

        # Footer
        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton(t("app.close"))
        close_btn.setObjectName("primary")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        root.addLayout(foot)

    def _on_select(self, set_id: str) -> None:
        self.selected_set = set_id
        for sid, card in self._cards.items():
            card.set_active(sid == set_id)
        self.pieceSetSelected.emit(set_id)
        self.piece_set_selected.emit(set_id)

    def _on_activate(self, set_id: str) -> None:
        self._on_select(set_id)
        self.accept()

    def _on_select_theme(self, theme_id: str) -> None:
        norm = get_board_theme(theme_id).id
        self.selected_theme = norm
        for tid, card in self._theme_cards.items():
            card.set_active(tid == norm)
        # Refresh piece previews to use the newly selected board theme
        for sid, card in self._cards.items():
            card.set_preview(render_piece_preview(sid, 40, board_theme=norm))
        self.theme_selected.emit(norm)

    def _on_activate_theme(self, theme_id: str) -> None:
        self._on_select_theme(theme_id)
        self.accept()
