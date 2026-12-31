"""2D Chessboard widget: multi-set cached SVG pieces, animations, drag-and-drop, arrows, always LTR."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import chess
from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from ..board_themes import DEFAULT_BOARD_THEME, get_board_theme
from ..i18n import t
from ..pieces import DEFAULT_PIECE_SET, is_valid_piece_set, piece_set_dir
from .theme import ACCENT, BORDER, MUTED

Arrow = Tuple[int, int, str]  # (from_sq, to_sq, color)
_PROMO_KEYS = (
    (chess.QUEEN, "piece.queen_cap"),
    (chess.ROOK, "piece.rook_cap"),
    (chess.BISHOP, "piece.bishop_cap"),
    (chess.KNIGHT, "piece.knight_cap"),
)

# Shared SVG renderer cache keyed by (piece_set, symbol) e.g. ("cburnett", "wN")
_SVG_RENDERER_CACHE: Dict[Tuple[str, str], QSvgRenderer] = {}


def get_piece_renderer(piece_set: str, symbol: str) -> Optional[QSvgRenderer]:
    """Return a cached QSvgRenderer for (piece_set, symbol), loading on first use."""
    norm_set = piece_set if is_valid_piece_set(piece_set) else DEFAULT_PIECE_SET
    key = (norm_set, symbol)
    ren = _SVG_RENDERER_CACHE.get(key)
    if ren is not None:
        return ren
    svg_path = piece_set_dir(norm_set) / f"{symbol}.svg"
    if not svg_path.is_file():
        return None
    ren = QSvgRenderer(str(svg_path))
    if ren.isValid():
        _SVG_RENDERER_CACHE[key] = ren
        return ren
    return None


def is_knight_delta(frm: int, to: int) -> bool:
    df = abs(chess.square_file(to) - chess.square_file(frm))
    dr = abs(chess.square_rank(to) - chess.square_rank(frm))
    return (df == 2 and dr == 1) or (df == 1 and dr == 2)


class BoardWidget(QWidget):
    moveMade = Signal(object)  # chess.Move

    def __init__(
        self,
        parent=None,
        piece_set: str = DEFAULT_PIECE_SET,
        board_theme: str = DEFAULT_BOARD_THEME,
    ):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(300, 300)
        self._theme = get_board_theme(board_theme)
        self.board_theme: str = self._theme.id
        self.board = chess.Board()
        self.last_move: Optional[chess.Move] = None
        self.flipped = False
        self.interactive = True
        self.arrows: List[Arrow] = []             # engine / Game Review arrows
        self.user_arrows: List[Arrow] = []        # manual study arrows (right-click drag)
        self.user_highlights: dict[int, str] = {} # right-click highlighted squares
        self._badge: Optional[Tuple[int, object]] = None  # (sq, MoveClass)
        self._selected: Optional[int] = None

        # Drag-and-drop (left button)
        self._drag_sq: Optional[int] = None
        self._drag_start: Optional[QPointF] = None
        self._drag_pos: Optional[QPointF] = None
        self._dragging_piece = False
        self._drag_piece_key: Optional[str] = None

        # Manual arrow draw (right button)
        self._rdrag_from: Optional[int] = None
        self._rdrag_to: Optional[int] = None

        # Smooth piece move animation
        self._skip_next_anim = False
        self._anim_piece_key: Optional[str] = None
        self._anim_from: Optional[int] = None
        self._anim_to: Optional[int] = None
        self._anim_t: float = 1.0
        self._anim_last_rect: Optional[QRect] = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(130)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)
        self._anim.finished.connect(self._on_anim_done)

        self.piece_set: str = piece_set if is_valid_piece_set(piece_set) else DEFAULT_PIECE_SET
        self._renderers: Dict[Tuple[str, str], QSvgRenderer] = _SVG_RENDERER_CACHE
        self._pix_cache: Dict[Tuple[str, str, int, float], QPixmap] = {}
        self._board_cache: Optional[QPixmap] = None
        self._board_cache_size: Optional[Tuple[int, int, float]] = None
        self._board_cache_key: Optional[tuple] = None
        self._board_cache_dirty = True
        self._legal_targets_sq: Optional[int] = None
        self._legal_targets: List[Tuple[int, bool]] = []
        self._preload_set(self.piece_set)
        self.retranslate_ui()

    def _preload_set(self, set_id: str) -> None:
        for color in "wb":
            for pc in "PNBRQK":
                get_piece_renderer(set_id, f"{color}{pc}")

    def retranslate_ui(self) -> None:
        self.setAccessibleName(t("board.accessible_name"))
        self.setToolTip(t("board.tooltip"))

    def _invalidate_board_cache(self) -> None:
        self._board_cache_dirty = True
        self._board_cache_key = None

    def set_piece_set(self, set_id: str) -> None:
        norm = set_id if is_valid_piece_set(set_id) else DEFAULT_PIECE_SET
        if norm == self.piece_set:
            return
        self.piece_set = norm
        self._preload_set(norm)
        self._invalidate_board_cache()
        self.update()

    def set_board_theme(self, theme_id: str) -> None:
        theme = get_board_theme(theme_id)
        if theme.id == self.board_theme:
            return
        self._theme = theme
        self.board_theme = theme.id
        self._invalidate_board_cache()
        self.update()

    # ---- API ----
    def set_position(
        self,
        board: chess.Board,
        last_move: Optional[chess.Move] = None,
        animate: bool = True,
    ) -> None:
        if self._skip_next_anim:
            self._skip_next_anim = False
            animate = False
        prev = self.board
        self._anim.stop()
        self._anim_piece_key = None
        self._anim_t = 1.0
        self._anim_last_rect = None

        # Smoothly animate when a single move moved a piece to last_move.to_square
        if animate and last_move is not None and prev.epd() != board.epd():
            pc = board.piece_at(last_move.to_square)
            prev_pc = prev.piece_at(last_move.from_square)
            if pc is not None and prev_pc is not None and pc.color == prev_pc.color:
                self._anim_piece_key = ("w" if pc.color else "b") + pc.symbol().upper()
                self._anim_from = last_move.from_square
                self._anim_to = last_move.to_square
                self._anim_t = 0.0
                self._anim.setStartValue(0.0)
                self._anim.setEndValue(1.0)
                self._anim.start()

        self.board, self.last_move = board.copy(), last_move
        self._selected = None
        self._drag_sq = None
        self._drag_start = None
        self._drag_pos = None
        self._dragging_piece = False
        self._drag_piece_key = None
        self._rdrag_from = None
        self._rdrag_to = None
        self._legal_targets_sq = None
        self._legal_targets.clear()
        self.user_arrows.clear()
        self.user_highlights.clear()
        self._invalidate_board_cache()
        self.update()

    def _on_anim_step(self, val) -> None:
        self._anim_t = float(val)
        if self._anim_from is not None and self._anim_to is not None:
            _, _, s = self._geom()
            ra = self._sq_rect(self._anim_from)
            rb = self._sq_rect(self._anim_to)
            x = ra.x() + (rb.x() - ra.x()) * self._anim_t
            y = ra.y() + (rb.y() - ra.y()) * self._anim_t
            new_rect = self._piece_rect_from_topleft(x, y, s)
            dirty = (
                self._anim_last_rect.united(new_rect)
                if self._anim_last_rect is not None
                else new_rect
            )
            self._anim_last_rect = new_rect
            self.update(dirty)
            return
        self.update()

    def _on_anim_done(self) -> None:
        self._anim_piece_key = None
        self._anim_t = 1.0
        self._anim_last_rect = None
        self._invalidate_board_cache()
        self.update()

    def set_flipped(self, f: bool) -> None:
        if f != self.flipped:
            self.flipped = f
            self._invalidate_board_cache()
            self.update()

    def set_arrows(self, arrows: List[Arrow]) -> None:
        new_arrows = list(arrows)
        if new_arrows != self.arrows:
            self.arrows = new_arrows
            self._invalidate_board_cache()
            self.update()

    def set_badge(self, sq: Optional[int], move_class=None) -> None:
        new_badge = (sq, move_class) if (sq is not None and move_class is not None) else None
        if new_badge != self._badge:
            self._badge = new_badge
            self._invalidate_board_cache()
            self.update()

    # ---- geometry ----
    def _geom_with_gutters(self) -> Tuple[float, float, float, int, int]:
        w, h = self.width(), self.height()
        top, right = 4, 4
        min_g = 16
        sq_est = max(
            1.0,
            min(
                (w - right) / 8.28,
                (h - top) / 8.26,
                (w - min_g - right) / 8.0,
                (h - top - min_g) / 8.0,
            ),
        )
        left = max(min_g, int(round(sq_est * 0.28)))
        bottom = max(min_g, int(round(sq_est * 0.26)))
        avail_w = max(8, w - left - right)
        avail_h = max(8, h - top - bottom)
        side = max(8, min(avail_w, avail_h))
        s = side / 8.0
        total_w = left + side + right
        total_h = top + side + bottom
        ox = (w - total_w) / 2.0 + left
        oy = (h - total_h) / 2.0 + top
        return ox, oy, s, left, bottom

    def _geom(self) -> Tuple[float, float, float]:
        ox, oy, s, _, _ = self._geom_with_gutters()
        return ox, oy, s

    def board_rect(self) -> QRectF:
        """Return the 8x8 square area rectangle in widget coordinates."""
        ox, oy, s = self._geom()
        side = s * 8.0
        return QRectF(ox, oy, side, side)

    def square_area_size(self) -> float:
        """Return the pixel side length of the 8x8 square area."""
        return self._geom()[2] * 8.0

    def _sq_rect(self, sq: int) -> QRectF:
        ox, oy, s = self._geom()
        f, r = chess.square_file(sq), chess.square_rank(sq)
        col = 7 - f if self.flipped else f
        row = r if self.flipped else 7 - r
        return QRectF(ox + col * s, oy + row * s, s, s)

    def _sq_at(self, pos) -> Optional[int]:
        ox, oy, s = self._geom()
        if s <= 0:
            return None
        col, row = int((pos.x() - ox) // s), int((pos.y() - oy) // s)
        if not (0 <= col < 8 and 0 <= row < 8):
            return None
        f = 7 - col if self.flipped else col
        r = row if self.flipped else 7 - row
        return chess.square(f, r)

    def _piece_rect_from_topleft(self, x: float, y: float, s: float) -> QRect:
        pad = 4
        left = int(math.floor(x)) - pad
        top = int(math.floor(y)) - pad
        side = int(math.ceil(s)) + pad * 2 + 1
        return QRect(left, top, side, side).intersected(self.rect())

    def _piece_rect_at(self, center: QPointF, s: float) -> QRect:
        return self._piece_rect_from_topleft(center.x() - s / 2.0, center.y() - s / 2.0, s)

    def _get_legal_targets(self, sq: int) -> List[Tuple[int, bool]]:
        if self._legal_targets_sq == sq:
            return self._legal_targets
        seen: set[int] = set()
        targets: List[Tuple[int, bool]] = []
        for m in self.board.legal_moves:
            if m.from_square == sq and m.to_square not in seen:
                seen.add(m.to_square)
                targets.append((m.to_square, self.board.is_capture(m)))
        self._legal_targets_sq = sq
        self._legal_targets = targets
        return targets

    def _piece_pix(self, symbol: str, size: int) -> Optional[QPixmap]:
        dpr = self.devicePixelRatioF()
        k = (self.piece_set, symbol, size, dpr)
        pm = self._pix_cache.get(k)
        if pm is not None:
            return pm
        ren = get_piece_renderer(self.piece_set, symbol)
        if ren is None:
            return None
        px = max(1, round(size * dpr))
        pm = QPixmap(px, px)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        ren.render(p, QRectF(0, 0, size, size))
        p.end()
        if len(self._pix_cache) > 120:
            stale = [
                ck for ck in self._pix_cache
                if ck[0] != self.piece_set or ck[2] != size or ck[3] != dpr
            ]
            for ck in stale:
                del self._pix_cache[ck]
            if len(self._pix_cache) > 120:
                self._pix_cache.clear()
        self._pix_cache[k] = pm
        return pm

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._invalidate_board_cache()

    # ---- painting ----
    def _current_cache_key(self) -> tuple:
        return (
            self.width(),
            self.height(),
            self.devicePixelRatioF(),
            self.flipped,
            self.board_theme,
            self.piece_set,
            self._selected,
            self._drag_sq if self._dragging_piece else None,
            self._anim_to if self._anim_piece_key is not None else None,
        )

    def _ensure_board_cache(self) -> QPixmap:
        key = self._current_cache_key()
        if (
            not self._board_cache_dirty
            and self._board_cache is not None
            and self._board_cache_key == key
        ):
            return self._board_cache

        w, h = max(1, self.width()), max(1, self.height())
        dpr = self.devicePixelRatioF()
        px_w, px_h = max(1, round(w * dpr)), max(1, round(h * dpr))
        size_key = (px_w, px_h, dpr)
        if self._board_cache is None or self._board_cache_size != size_key:
            pm = QPixmap(px_w, px_h)
            pm.setDevicePixelRatio(dpr)
            self._board_cache = pm
            self._board_cache_size = size_key
        else:
            pm = self._board_cache
        pm.fill(Qt.transparent)

        p = QPainter(pm)
        self._paint_static_board(p)
        p.end()

        self._board_cache_key = key
        self._board_cache_dirty = False
        return pm

    def _paint_static_board(self, p: QPainter) -> None:
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        ox, oy, s, left, bottom = self._geom_with_gutters()
        side = s * 8.0
        font = QFont(self.font())
        font.setPixelSize(max(10, int(round(s * 0.175))))
        font.setWeight(QFont.DemiBold)
        p.setFont(font)

        theme = self._theme
        light_col = QColor(theme.light)
        dark_col = QColor(theme.dark)
        last_move_col = QColor(*theme.last_move_rgba)
        select_col = QColor(*theme.select_rgba)

        for sq in chess.SQUARES:
            r = self._sq_rect(sq)
            light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            p.fillRect(r, light_col if light else dark_col)
            if self.last_move and sq in (self.last_move.from_square, self.last_move.to_square):
                p.fillRect(r, last_move_col)
            if sq in self.user_highlights:
                hc = QColor(self.user_highlights[sq])
                hc.setAlpha(130)
                p.fillRect(r, hc)
            if sq == self._selected:
                p.fillRect(r, select_col)

        # Subtle outer frame around board
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(ox - 0.5, oy - 0.5, side + 1.0, side + 1.0))

        # Outer-gutter coordinates (zero overlap with pieces, always LTR)
        p.setPen(QColor(MUTED))
        for i in range(8):
            f = 7 - i if self.flipped else i
            file_rect = QRectF(ox + i * s, oy + side + 1.0, s, max(1.0, bottom - 1.0))
            p.drawText(file_rect, Qt.AlignCenter | Qt.AlignAbsolute, "abcdefgh"[f])
            rk = i if self.flipped else 7 - i
            rank_rect = QRectF(ox - left, oy + i * s, max(1.0, left - 1.0), s)
            p.drawText(rank_rect, Qt.AlignCenter | Qt.AlignAbsolute, str(rk + 1))

        # Legal move targets (cached & deduplicated)
        active_sq = self._drag_sq if self._dragging_piece else self._selected
        if active_sq is not None:
            p.setPen(Qt.NoPen)
            for to_sq, cap in self._get_legal_targets(active_sq):
                c = self._sq_rect(to_sq).center()
                if cap:
                    p.setPen(QPen(QColor(0, 0, 0, 72), s * 0.08))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(c, s * 0.42, s * 0.42)
                    p.setPen(Qt.NoPen)
                else:
                    p.setBrush(QColor(0, 0, 0, 55))
                    p.drawEllipse(c, s * 0.16, s * 0.16)

        # Static pieces
        size = max(1, int(s))
        for sq, pc in self.board.piece_map().items():
            if self._dragging_piece and sq == self._drag_sq:
                continue
            if self._anim_piece_key is not None and sq == self._anim_to:
                continue
            key = ("w" if pc.color else "b") + pc.symbol().upper()
            pm = self._piece_pix(key, size)
            if pm:
                r = self._sq_rect(sq)
                p.drawPixmap(QPointF(r.x(), r.y()), pm)

        # Arrows (engine / review + manual)
        for a in self.arrows:
            self._draw_arrow(p, *a, s, alpha=168)
        for a in self.user_arrows:
            self._draw_arrow(p, *a, s, alpha=190)
        if self._rdrag_from is not None and self._rdrag_to is not None and self._rdrag_from != self._rdrag_to:
            self._draw_arrow(p, self._rdrag_from, self._rdrag_to, ACCENT, s, alpha=190)

        # Move classification badge (clamped safely inside widget bounds)
        if self._badge is not None:
            from .badges import badge_pixmap
            bsq, mclass = self._badge
            r = self._sq_rect(bsq)
            bsize = max(16, int(s * 0.34))
            pm = badge_pixmap(mclass, bsize)
            bx = max(1.0, min(self.width() - bsize - 1.0, r.right() - bsize * 0.82))
            by = max(1.0, min(self.height() - bsize - 1.0, r.top() - bsize * 0.18))
            p.drawPixmap(QPointF(bx, by), pm)

    def paintEvent(self, e):
        p = QPainter(self)
        cache = self._ensure_board_cache()
        dirty = e.rect()
        p.setClipRect(dirty)
        p.drawPixmap(0, 0, cache)

        # Dynamic overlays only (animated piece or actively dragged piece)
        has_anim = (
            self._anim_piece_key is not None
            and self._anim_from is not None
            and self._anim_to is not None
        )
        has_drag = (
            self._dragging_piece
            and self._drag_sq is not None
            and self._drag_pos is not None
        )
        if not has_anim and not has_drag:
            return

        _, _, s = self._geom()
        size = max(1, int(s))
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        if has_anim:
            pm = self._piece_pix(self._anim_piece_key, size)
            if pm:
                ra = self._sq_rect(self._anim_from)
                rb = self._sq_rect(self._anim_to)
                t_val = self._anim_t
                x = ra.x() + (rb.x() - ra.x()) * t_val
                y = ra.y() + (rb.y() - ra.y()) * t_val
                p.drawPixmap(QPointF(x, y), pm)

        if has_drag:
            key = self._drag_piece_key
            if key is None:
                pc = self.board.piece_at(self._drag_sq)
                if pc is not None:
                    key = ("w" if pc.color else "b") + pc.symbol().upper()
                    self._drag_piece_key = key
            if key is not None:
                pm = self._piece_pix(key, size)
                if pm:
                    p.drawPixmap(
                        QPointF(self._drag_pos.x() - s / 2.0, self._drag_pos.y() - s / 2.0),
                        pm,
                    )

    def _draw_arrow(self, p: QPainter, frm: int, to: int, color: str, s: float, alpha: int = 168) -> None:
        a, b = self._sq_rect(frm).center(), self._sq_rect(to).center()
        w, head = s * 0.125, s * 0.30
        c = QColor(color)
        c.setAlpha(alpha)

        if is_knight_delta(frm, to):
            self._draw_knight_arrow(p, frm, to, a, b, c, w, head, s)
            return

        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        end = QPointF(b.x() - ux * head * 0.8, b.y() - uy * head * 0.8)
        p.setPen(QPen(c, w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(a.x() + ux * s * 0.12, a.y() + uy * s * 0.12), end)
        self._draw_arrowhead(p, b, ux, uy, head, c)

    def _draw_knight_arrow(
        self,
        p: QPainter,
        frm: int,
        to: int,
        a: QPointF,
        b: QPointF,
        c: QColor,
        w: float,
        head: float,
        s: float,
    ) -> None:
        """Draw L-shaped arrow for knight moves (2-square leg first, then 1-square leg)."""
        df = abs(chess.square_file(to) - chess.square_file(frm))
        elbow = QPointF(b.x(), a.y()) if df == 2 else QPointF(a.x(), b.y())

        dx1, dy1 = elbow.x() - a.x(), elbow.y() - a.y()
        l1 = math.hypot(dx1, dy1) or 1.0
        start = QPointF(a.x() + (dx1 / l1) * s * 0.12, a.y() + (dy1 / l1) * s * 0.12)

        dx2, dy2 = b.x() - elbow.x(), b.y() - elbow.y()
        l2 = math.hypot(dx2, dy2) or 1.0
        ux, uy = dx2 / l2, dy2 / l2
        end = QPointF(b.x() - ux * head * 0.78, b.y() - uy * head * 0.78)

        path = QPainterPath(start)
        path.lineTo(elbow)
        path.lineTo(end)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(c, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        self._draw_arrowhead(p, b, ux, uy, head, c)

    def _draw_arrowhead(self, p: QPainter, tip: QPointF, ux: float, uy: float, head: float, c: QColor) -> None:
        nx, ny = -uy, ux
        base = QPointF(tip.x() - ux * head * 0.85, tip.y() - uy * head * 0.85)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawPolygon(QPolygonF([
            tip,
            QPointF(base.x() + nx * head * 0.46, base.y() + ny * head * 0.46),
            QPointF(base.x() - nx * head * 0.46, base.y() - ny * head * 0.46),
        ]))

    # ---- interaction ----
    def _arrow_color_for_mods(self, mods) -> str:
        if mods & Qt.ControlModifier:
            return "#5c8bb0"
        if mods & Qt.ShiftModifier:
            return "#6aa84f"
        if mods & Qt.AltModifier:
            return "#ca3431"
        return ACCENT

    def _try_emit_move(self, frm: int, to: int, gpos) -> bool:
        moves = [m for m in self.board.legal_moves if m.from_square == frm and m.to_square == to]
        if not moves:
            return False
        move = moves[0]
        if len(moves) > 1:
            move = self._ask_promotion(moves, gpos)
            if move is None:
                return False
        self._selected = None
        self.moveMade.emit(move)
        return True

    def _cancel_drag(self) -> None:
        had_state = (
            self._dragging_piece
            or self._drag_sq is not None
            or self._rdrag_from is not None
        )
        self._drag_sq = None
        self._drag_start = None
        self._drag_pos = None
        self._dragging_piece = False
        self._drag_piece_key = None
        self._rdrag_from = None
        self._rdrag_to = None
        if had_state:
            self._invalidate_board_cache()
            self.update()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape and (
            self._dragging_piece or self._drag_sq is not None or self._rdrag_from is not None
        ):
            self._cancel_drag()
            e.accept()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        if self._dragging_piece:
            self._cancel_drag()
        super().focusOutEvent(e)

    def hideEvent(self, e) -> None:
        if self._dragging_piece or self._rdrag_from is not None:
            self._cancel_drag()
        super().hideEvent(e)

    def mousePressEvent(self, e):
        sq = self._sq_at(e.position())
        if e.button() == Qt.RightButton:
            if self._dragging_piece or self._drag_sq is not None:
                self._cancel_drag()
                return
            if sq is not None:
                self._rdrag_from = sq
                self._rdrag_to = sq
            return

        if not self.interactive or e.button() != Qt.LeftButton:
            return

        if self.user_arrows or self.user_highlights:
            self.user_arrows.clear()
            self.user_highlights.clear()
            self._invalidate_board_cache()

        if sq is None:
            self._selected = None
            self._invalidate_board_cache()
            self.update()
            return

        if self._selected is not None and sq != self._selected:
            if self._try_emit_move(self._selected, sq, e.globalPosition().toPoint()):
                return

        pc = self.board.piece_at(sq)
        if pc is not None and pc.color == self.board.turn:
            self._drag_sq = sq
            self._drag_start = e.position()
            self._drag_pos = e.position()
            self._dragging_piece = False
            self._drag_piece_key = ("w" if pc.color else "b") + pc.symbol().upper()
            self._selected = sq if sq != self._selected else None
        else:
            self._drag_sq = None
            self._drag_piece_key = None
            self._selected = None
        self._invalidate_board_cache()
        self.update()

    def mouseMoveEvent(self, e):
        if self._rdrag_from is not None:
            new_to = self._sq_at(e.position())
            if new_to != self._rdrag_to:
                self._rdrag_to = new_to
                self._invalidate_board_cache()
                self.update()
            return

        if self._drag_sq is not None and self._drag_start is not None:
            if not self._dragging_piece:
                d = e.position() - self._drag_start
                if math.hypot(d.x(), d.y()) >= 6.0:
                    self._dragging_piece = True
                    self._selected = self._drag_sq
                    self._drag_pos = e.position()
                    self._invalidate_board_cache()
                    self.update()
                    return
            if self._dragging_piece:
                old_pos = self._drag_pos
                new_pos = e.position()
                self._drag_pos = new_pos
                _, _, s = self._geom()
                new_rect = self._piece_rect_at(new_pos, s)
                dirty = (
                    self._piece_rect_at(old_pos, s).united(new_rect)
                    if old_pos is not None
                    else new_rect
                )
                self.update(dirty)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.RightButton and self._rdrag_from is not None:
            to_sq = self._sq_at(e.position())
            col = self._arrow_color_for_mods(e.modifiers())
            if to_sq is not None:
                if to_sq == self._rdrag_from:
                    if self.user_highlights.get(to_sq) == col:
                        self.user_highlights.pop(to_sq, None)
                    else:
                        self.user_highlights[to_sq] = col
                else:
                    arrow = (self._rdrag_from, to_sq, col)
                    existing = [a for a in self.user_arrows if a[0] == arrow[0] and a[1] == arrow[1]]
                    if existing:
                        for ex in existing:
                            self.user_arrows.remove(ex)
                    else:
                        self.user_arrows.append(arrow)
            self._rdrag_from = None
            self._rdrag_to = None
            self._invalidate_board_cache()
            self.update()
            return

        if e.button() == Qt.LeftButton and self._drag_sq is not None:
            frm = self._drag_sq
            was_dragging = self._dragging_piece
            self._drag_sq = None
            self._drag_start = None
            self._drag_pos = None
            self._dragging_piece = False
            self._drag_piece_key = None
            self._invalidate_board_cache()
            if was_dragging:
                to_sq = self._sq_at(e.position())
                if to_sq is not None and to_sq != frm:
                    self._skip_next_anim = True
                    if self._try_emit_move(frm, to_sq, e.globalPosition().toPoint()):
                        return
                    self._skip_next_anim = False
            self.update()

    def _ask_promotion(self, moves, gpos) -> Optional[chess.Move]:
        menu = QMenu(self)
        acts = {}
        for pt, i18n_key in _PROMO_KEYS:
            acts[menu.addAction(t(i18n_key))] = pt
        chosen = menu.exec(gpos)
        if chosen is None:
            return None
        return next(m for m in moves if m.promotion == acts[chosen])
