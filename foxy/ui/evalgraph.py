"""Interactive game evaluation graph (QPainter) with live hover pill and click-to-seek."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import evalutil
from ..i18n import t
from ..review.criteria import CLASS_META, MoveClass
from .theme import ACCENT, BG, BORDER, SURFACE, TEXT

EvalPoint = Tuple[int, float, Optional[int], Optional[int]]  # ply, frac_white (0..1), cp, mate


class EvalGraph(QWidget):
    plySelected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumHeight(76)
        self.setMaximumHeight(92)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self._points: List[EvalPoint] = []
        self._markers: Dict[int, MoveClass] = {}
        self._labels: Dict[int, str] = {}
        self._current_ply: int = 0
        self._hover_idx: Optional[int] = None
        self._dragging = False

    def retranslate_ui(self) -> None:
        self.update()

    def set_data(
        self,
        points: List[EvalPoint],
        markers: Optional[Dict[int, MoveClass]] = None,
        labels: Optional[Dict[int, str]] = None,
    ) -> None:
        self._points = list(points)
        self._markers = dict(markers or {})
        self._labels = dict(labels or {})
        self._hover_idx = None
        self.update()

    def set_current_ply(self, ply: int) -> None:
        if ply != self._current_ply:
            self._current_ply = ply
            self.update()

    def clear(self) -> None:
        self._points = []
        self._markers = {}
        self._labels = {}
        self._current_ply = 0
        self._hover_idx = None
        self.update()

    def _x_for(self, idx: int, total: int, rect: QRectF) -> float:
        if total <= 1:
            return rect.left()
        return rect.left() + (idx / (total - 1)) * rect.width()

    def _y_for(self, frac_white: float, rect: QRectF) -> float:
        f = max(0.0, min(1.0, frac_white))
        return rect.bottom() - f * rect.height()

    def _idx_at_x(self, x: float) -> Optional[int]:
        if not self._points:
            return None
        rect = QRectF(4, 4, max(1, self.width() - 8), max(1, self.height() - 8))
        n = len(self._points)
        if n == 1:
            return 0
        frac = max(0.0, min(1.0, (x - rect.left()) / rect.width()))
        return int(round(frac * (n - 1)))

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(1.5, 1.5, max(1, self.width() - 3), max(1, self.height() - 3))

        clip = QPainterPath()
        clip.addRoundedRect(rect, 8, 8)
        p.save()
        p.setClipPath(clip)

        # Dark background (Black advantage)
        p.fillRect(rect, QColor(SURFACE))

        mid_y = rect.center().y()
        if self._points:
            n = len(self._points)
            pts = [
                QPointF(self._x_for(i, n, rect), self._y_for(frac, rect))
                for i, (_, frac, _, _) in enumerate(self._points)
            ]

            # Light area (White advantage)
            poly = QPolygonF(
                [QPointF(rect.left(), rect.bottom())] + pts + [QPointF(rect.right(), rect.bottom())]
            )
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#e2e8f0"))
            p.drawPolygon(poly)

            # Main curve
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#94a3b8"), 1.5))
            p.drawPath(path)

            # Equality baseline (0.0)
            p.setPen(QPen(QColor(148, 163, 184, 110), 1, Qt.DashLine))
            p.drawLine(QPointF(rect.left(), mid_y), QPointF(rect.right(), mid_y))

            # Key moment dots
            highlight = {MoveClass.BRILHANTE, MoveClass.OTIMO, MoveClass.PERDIDO, MoveClass.ERRO_GRAVE}
            for i, (ply, _, _, _) in enumerate(self._points):
                mc = self._markers.get(ply)
                if mc in highlight:
                    _, _, col = CLASS_META[mc]
                    p.setPen(QPen(QColor(BG), 1.2))
                    p.setBrush(QColor(col))
                    p.drawEllipse(pts[i], 3.8, 3.8)

            # Hover guide + floating pill
            if self._hover_idx is not None and 0 <= self._hover_idx < n:
                hx = pts[self._hover_idx].x()
                p.setPen(QPen(QColor(241, 245, 249, 115), 1.0, Qt.SolidLine))
                p.drawLine(QPointF(hx, rect.top()), QPointF(hx, rect.bottom()))
                p.setPen(QPen(QColor(BG), 1.2))
                p.setBrush(QColor("#ffffff"))
                p.drawEllipse(pts[self._hover_idx], 4.0, 4.0)

                ply, _, cp, mate = self._points[self._hover_idx]
                sc = evalutil.format_score(cp, mate)
                lbl = self._labels.get(ply, t("board.evalgraph_start"))
                tip = f"{lbl}  {sc}"
                f = QFont(self.font())
                f.setPixelSize(10)
                f.setBold(True)
                p.setFont(f)
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(tip) + 12
                th = 18
                tx = max(rect.left() + 4, min(rect.right() - tw - 4, hx - tw / 2))
                ty = rect.top() + 4
                pill = QRectF(tx, ty, tw, th)
                p.setPen(QPen(QColor(BORDER), 1.0))
                p.setBrush(QColor(13, 17, 23, 232))
                p.drawRoundedRect(pill, 5, 5)
                p.setPen(QColor(TEXT))
                p.drawText(pill, Qt.AlignCenter, tip)

            # Active ply marker
            for i, (ply, _, _, _) in enumerate(self._points):
                if ply == self._current_ply:
                    cx = pts[i].x()
                    p.setPen(QPen(QColor(ACCENT), 2.0))
                    p.drawLine(QPointF(cx, rect.top()), QPointF(cx, rect.bottom()))
                    p.setPen(QPen(QColor(BG), 1.2))
                    p.setBrush(QColor(ACCENT))
                    p.drawEllipse(pts[i], 4.2, 4.2)
                    break
        else:
            p.setPen(QPen(QColor(BORDER), 1, Qt.DashLine))
            p.drawLine(QPointF(rect.left(), mid_y), QPointF(rect.right(), mid_y))

        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.drawPath(clip)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._points:
            self._dragging = True
            idx = self._idx_at_x(e.position().x())
            if idx is not None:
                self._hover_idx = idx
                self.plySelected.emit(self._points[idx][0])
                self.update()

    def mouseMoveEvent(self, e) -> None:
        idx = self._idx_at_x(e.position().x())
        changed = idx != self._hover_idx
        if changed:
            self._hover_idx = idx
            self.update()
        if self._dragging and changed and idx is not None:
            self.plySelected.emit(self._points[idx][0])

    def mouseReleaseEvent(self, e) -> None:
        self._dragging = False

    def leaveEvent(self, _) -> None:
        if self._hover_idx is not None:
            self._hover_idx = None
            self.update()
