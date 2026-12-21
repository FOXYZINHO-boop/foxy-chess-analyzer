"""Crisp QPainter vector icons for toolbar actions (no emojis, cached)."""
from __future__ import annotations

import math
from typing import Dict, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from .theme import ACCENT, MUTED, TEXT_SECONDARY

_ICON_CACHE: Dict[Tuple[str, str, int], QIcon] = {}


def _new_pm(size: int) -> Tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    return pm, p


def guide_icon(color: str = TEXT_SECONDARY, size: int = 16) -> QIcon:
    """Discreet open-book vector icon for Quick Guide."""
    key = ("guide", color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm, p = _new_pm(size)
    s = float(size)
    pen = QPen(QColor(color), max(1.3, s * 0.095), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    # Left page
    left = QPainterPath()
    left.moveTo(s * 0.50, s * 0.28)
    left.quadTo(s * 0.34, s * 0.20, s * 0.14, s * 0.24)
    left.lineTo(s * 0.14, s * 0.78)
    left.quadTo(s * 0.34, s * 0.74, s * 0.50, s * 0.82)
    p.drawPath(left)

    # Right page
    right = QPainterPath()
    right.moveTo(s * 0.50, s * 0.28)
    right.quadTo(s * 0.66, s * 0.20, s * 0.86, s * 0.24)
    right.lineTo(s * 0.86, s * 0.78)
    right.quadTo(s * 0.66, s * 0.74, s * 0.50, s * 0.82)
    p.drawPath(right)

    # Center spine
    p.drawLine(QPointF(s * 0.50, s * 0.28), QPointF(s * 0.50, s * 0.82))
    p.end()

    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


def language_icon(color: str = TEXT_SECONDARY, size: int = 16) -> QIcon:
    """Vector globe icon for quick language selector."""
    key = ("lang", color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm, p = _new_pm(size)
    s = float(size)
    cx = cy = s / 2.0
    r = s * 0.38
    pen = QPen(QColor(color), max(1.2, s * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    p.drawEllipse(QPointF(cx, cy), r, r)
    p.drawEllipse(QPointF(cx, cy), r * 0.46, r)
    p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
    p.drawLine(QPointF(cx - r * 0.84, cy - r * 0.44), QPointF(cx + r * 0.84, cy - r * 0.44))
    p.drawLine(QPointF(cx - r * 0.84, cy + r * 0.44), QPointF(cx + r * 0.84, cy + r * 0.44))
    p.end()

    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


def pieces_icon(color: str = TEXT_SECONDARY, size: int = 16) -> QIcon:
    """Minimal vector chess crown/pawn silhouette for piece set selector."""
    key = ("pieces", color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm, p = _new_pm(size)
    s = float(size)
    pen = QPen(QColor(color), max(1.2, s * 0.09), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    # Crown top
    crown = QPolygonF([
        QPointF(s * 0.22, s * 0.68),
        QPointF(s * 0.16, s * 0.34),
        QPointF(s * 0.36, s * 0.48),
        QPointF(s * 0.50, s * 0.24),
        QPointF(s * 0.64, s * 0.48),
        QPointF(s * 0.84, s * 0.34),
        QPointF(s * 0.78, s * 0.68),
    ])
    p.drawPolygon(crown)
    # Base bar
    p.drawLine(QPointF(s * 0.20, s * 0.82), QPointF(s * 0.80, s * 0.82))
    p.end()

    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


def sound_icon(enabled: bool, size: int = 16) -> QIcon:
    """Speaker icon (with waves when enabled, slash when muted)."""
    color = ACCENT if enabled else MUTED
    key = (f"sound_{int(enabled)}", color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm, p = _new_pm(size)
    s = float(size)
    pen = QPen(QColor(color), max(1.3, s * 0.09), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(QColor(color))

    # Speaker cone
    cone = QPolygonF([
        QPointF(s * 0.14, s * 0.40),
        QPointF(s * 0.32, s * 0.40),
        QPointF(s * 0.52, s * 0.22),
        QPointF(s * 0.52, s * 0.78),
        QPointF(s * 0.32, s * 0.60),
        QPointF(s * 0.14, s * 0.60),
    ])
    p.drawPolygon(cone)

    p.setBrush(Qt.NoBrush)
    if enabled:
        # Two sound waves
        p.drawArc(QRectF(s * 0.44, s * 0.33, s * 0.24, s * 0.34), -50 * 16, 100 * 16)
        p.drawArc(QRectF(s * 0.48, s * 0.21, s * 0.38, s * 0.58), -55 * 16, 110 * 16)
    else:
        # Muted X
        p.drawLine(QPointF(s * 0.65, s * 0.38), QPointF(s * 0.87, s * 0.62))
        p.drawLine(QPointF(s * 0.87, s * 0.38), QPointF(s * 0.65, s * 0.62))
    p.end()

    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


def settings_icon(color: str = TEXT_SECONDARY, size: int = 16) -> QIcon:
    """Clean vector gear icon for Settings."""
    key = ("settings", color, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm, p = _new_pm(size)
    s = float(size)
    cx = cy = s / 2.0
    pen = QPen(QColor(color), max(1.25, s * 0.09), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    r_in = s * 0.16
    r_mid = s * 0.31
    r_out = s * 0.41
    p.drawEllipse(QPointF(cx, cy), r_in, r_in)
    p.drawEllipse(QPointF(cx, cy), r_mid, r_mid)
    for i in range(8):
        ang = math.radians(i * 45)
        p.drawLine(
            QPointF(cx + math.cos(ang) * r_mid, cy + math.sin(ang) * r_mid),
            QPointF(cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out),
        )
    p.end()

    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon
