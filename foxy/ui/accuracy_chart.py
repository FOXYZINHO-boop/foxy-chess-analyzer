"""Accuracy Over Time evolution chart widget (QPainter) for StatsDialog."""
from __future__ import annotations

from typing import List, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..i18n import t
from ..stats import AccuracyPoint
from .theme import ACCENT, BORDER, MUTED, SURFACE, TEXT_DIM

_RESULT_COLORS = {
    "win": "#22c55e",
    "draw": "#94a3b8",
    "loss": "#ef4444",
    "other": "#f59e0b",
}


class AccuracyChart(QWidget):
    """Dark-theme QPainter line chart showing per-game accuracy evolution over time."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # Time always flows left -> right, even when the dialog is Arabic RTL.
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumHeight(175)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

        self._points: List[AccuracyPoint] = []
        self._avg_acc: Optional[float] = None
        self._hover_idx: Optional[int] = None

    def sizeHint(self) -> QSize:
        return QSize(520, 188)

    def set_points(
        self,
        points: Sequence[AccuracyPoint],
        avg_acc: Optional[float] = None,
    ) -> None:
        self._points = list(points)
        self._avg_acc = avg_acc
        self._hover_idx = None
        self.update()

    def clear(self) -> None:
        self._points = []
        self._avg_acc = None
        self._hover_idx = None
        self.update()

    def points(self) -> List[AccuracyPoint]:
        return list(self._points)

    def _card_rect(self) -> QRectF:
        return QRectF(1.0, 1.0, max(1.0, self.width() - 2.0), max(1.0, self.height() - 2.0))

    def _plot_rect(self, card: QRectF) -> QRectF:
        left_pad = 44.0
        right_pad = 18.0
        top_pad = 16.0
        bottom_pad = 28.0
        return QRectF(
            card.left() + left_pad,
            card.top() + top_pad,
            max(10.0, card.width() - left_pad - right_pad),
            max(10.0, card.height() - top_pad - bottom_pad),
        )

    def _point_coords(self, plot: QRectF) -> List[QPointF]:
        n = len(self._points)
        if n == 0:
            return []
        coords: List[QPointF] = []
        denom = max(1, n - 1)
        for i, pt in enumerate(self._points):
            x = plot.left() + (i / denom) * plot.width()
            acc = max(0.0, min(100.0, float(pt.accuracy)))
            y = plot.bottom() - (acc / 100.0) * plot.height()
            coords.append(QPointF(x, y))
        return coords

    def _hit_test(self, pos: QPointF) -> Optional[int]:
        if len(self._points) < 2:
            return None
        card = self._card_rect()
        plot = self._plot_rect(card)
        if not (plot.left() - 14.0 <= pos.x() <= plot.right() + 14.0):
            return None
        if not (plot.top() - 12.0 <= pos.y() <= plot.bottom() + 12.0):
            return None
        coords = self._point_coords(plot)
        best_idx: Optional[int] = None
        best_dist = float("inf")
        for i, c in enumerate(coords):
            d = abs(pos.x() - c.x())
            if d < best_dist:
                best_dist = d
                best_idx = i
        return best_idx

    def _format_tooltip(self, pt: AccuracyPoint) -> str:
        return t(
            "stats.trend_tip_fmt",
            date=pt.date_label,
            label=pt.game_label,
            acc=f"{float(pt.accuracy):.1f}",
        )

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        card = self._card_rect()
        clip = QPainterPath()
        clip.addRoundedRect(card, 10.0, 10.0)

        p.save()
        p.setClipPath(clip)
        p.fillRect(card, QColor(SURFACE))

        if len(self._points) < 2:
            f = QFont(self.font())
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(QColor(MUTED))
            msg_rect = card.adjusted(20.0, 16.0, -20.0, -16.0)
            p.drawText(msg_rect, Qt.AlignCenter | Qt.TextWordWrap, t("stats.trend_empty"))
            p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(BORDER), 1.0))
            p.drawPath(clip)
            return

        plot = self._plot_rect(card)
        coords = self._point_coords(plot)
        n = len(coords)

        # Horizontal guide lines and Y-axis labels (0%, 25%, 50%, 75%, 100%)
        axis_font = QFont(self.font())
        axis_font.setPixelSize(10)
        p.setFont(axis_font)
        fm = p.fontMetrics()

        for pct in (0, 25, 50, 75, 100):
            y = plot.bottom() - (pct / 100.0) * plot.height()
            line_alpha = 185 if pct == 0 else 115
            p.setPen(QPen(QColor(42, 51, 68, line_alpha), 1.0))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

            lbl = f"{pct}%"
            lbl_rect = QRectF(card.left() + 4.0, y - 7.0, plot.left() - card.left() - 10.0, 14.0)
            p.setPen(QColor(TEXT_DIM))
            p.drawText(lbl_rect, Qt.AlignRight | Qt.AlignVCenter, lbl)

        # Translucent amber vertical gradient fill under polyline
        fill_path = QPainterPath()
        fill_path.moveTo(coords[0].x(), plot.bottom())
        for pt in coords:
            fill_path.lineTo(pt)
        fill_path.lineTo(coords[-1].x(), plot.bottom())
        fill_path.closeSubpath()

        grad = QLinearGradient(0.0, plot.top(), 0.0, plot.bottom())
        grad.setColorAt(0.0, QColor(245, 158, 11, 74))
        grad.setColorAt(0.75, QColor(245, 158, 11, 18))
        grad.setColorAt(1.0, QColor(245, 158, 11, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(fill_path)

        # Subtle dashed horizontal average line
        if self._avg_acc is not None:
            avg_val = float(self._avg_acc)
        else:
            avg_val = sum(float(pt.accuracy) for pt in self._points) / n
        avg_val = max(0.0, min(100.0, avg_val))
        avg_y = plot.bottom() - (avg_val / 100.0) * plot.height()
        avg_pen = QPen(QColor(251, 191, 36, 155), 1.2, Qt.DashLine)
        p.setPen(avg_pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(plot.left(), avg_y), QPointF(plot.right(), avg_y))

        # Subtle vertical crosshair on hover
        if self._hover_idx is not None and 0 <= self._hover_idx < n:
            hx = coords[self._hover_idx].x()
            p.setPen(QPen(QColor(241, 245, 249, 64), 1.0, Qt.SolidLine))
            p.drawLine(QPointF(hx, plot.top()), QPointF(hx, plot.bottom()))

        # Anti-aliased Fox-amber polyline
        line_path = QPainterPath(coords[0])
        for pt in coords[1:]:
            line_path.lineTo(pt)
        line_pen = QPen(QColor(ACCENT), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(line_pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(line_path)

        # Individual game dots colored by result
        base_r = 3.8 if n <= 40 else 3.0
        for i, (pt, c) in enumerate(zip(self._points, coords)):
            col_hex = _RESULT_COLORS.get(str(pt.result or "other").lower(), _RESULT_COLORS["other"])
            col = QColor(col_hex)
            if self._hover_idx == i:
                halo = QColor(col)
                halo.setAlpha(65)
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawEllipse(c, 8.0, 8.0)

                p.setPen(QPen(QColor("#ffffff"), 1.8))
                p.setBrush(col)
                p.drawEllipse(c, 5.4, 5.4)
            else:
                p.setPen(QPen(QColor(SURFACE), 1.4))
                p.setBrush(col)
                p.drawEllipse(c, base_r, base_r)

        # X-axis date labels (first, middle, last) cleanly spaced with zero overlap
        p.setFont(axis_font)
        p.setPen(QColor(TEXT_DIM))
        label_y = plot.bottom() + 6.0
        label_h = max(12.0, card.bottom() - label_y - 2.0)

        first_txt = str(self._points[0].date_label or "")
        last_txt = str(self._points[-1].date_label or "")
        first_w = fm.horizontalAdvance(first_txt)
        last_w = fm.horizontalAdvance(last_txt)

        first_x = plot.left()
        last_x = plot.right() - last_w

        if first_txt:
            p.drawText(QRectF(first_x, label_y, first_w + 4.0, label_h), Qt.AlignLeft | Qt.AlignVCenter, first_txt)

        last_drawn_left = plot.right()
        if last_txt and last_x > first_x + first_w + 10.0:
            p.drawText(QRectF(last_x - 2.0, label_y, last_w + 4.0, label_h), Qt.AlignRight | Qt.AlignVCenter, last_txt)
            last_drawn_left = last_x

        if n >= 3:
            mid_idx = n // 2
            mid_txt = str(self._points[mid_idx].date_label or "")
            mid_w = fm.horizontalAdvance(mid_txt)
            mid_left = coords[mid_idx].x() - mid_w / 2.0
            mid_right = mid_left + mid_w
            if (
                mid_txt
                and mid_left > first_x + first_w + 12.0
                and mid_right < last_drawn_left - 12.0
            ):
                p.drawText(
                    QRectF(mid_left - 2.0, label_y, mid_w + 4.0, label_h),
                    Qt.AlignCenter,
                    mid_txt,
                )

        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.drawPath(clip)

    def mouseMoveEvent(self, event) -> None:
        idx = self._hit_test(event.position())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        if idx is not None and 0 <= idx < len(self._points):
            tip = self._format_tooltip(self._points[idx])
            self.setToolTip(tip)
            QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        else:
            self.setToolTip("")
            QToolTip.hideText()

    def leaveEvent(self, event) -> None:
        if self._hover_idx is not None:
            self._hover_idx = None
            self.update()
        self.setToolTip("")
        QToolTip.hideText()
        super().leaveEvent(event)
