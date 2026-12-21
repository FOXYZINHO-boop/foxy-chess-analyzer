"""Ícones vetoriais próprios (QPainter) para classificações de lances (sem emojis)."""
from __future__ import annotations
import math
from typing import Dict, Tuple
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from ..review.criteria import CLASS_META, MoveClass

_PIX_CACHE: Dict[Tuple[MoveClass, int], QPixmap] = {}


def _draw_star(p: QPainter, cx: float, cy: float, r_out: float, r_in: float) -> None:
    pts = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r = r_out if i % 2 == 0 else r_in
        pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
    p.drawPolygon(QPolygonF(pts))


def _draw_book(p: QPainter, cx: float, cy: float, r: float) -> None:
    w, h = r * 1.05, r * 0.85
    left = QRectF(cx - w * 0.52, cy - h * 0.5, w * 0.48, h)
    right = QRectF(cx + w * 0.04, cy - h * 0.5, w * 0.48, h)
    p.drawRoundedRect(left, 1.5, 1.5)
    p.drawRoundedRect(right, 1.5, 1.5)


def badge_pixmap(move_class: MoveClass, size: int = 20) -> QPixmap:
    key = (move_class, size)
    cached = _PIX_CACHE.get(key)
    if cached is not None:
        return cached

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)

    _, _, hex_col = CLASS_META[move_class]
    cx = cy = size / 2.0
    rad = size * 0.46

    # Círculo base com borda sutil
    p.setPen(QPen(QColor(0, 0, 0, 90), max(1.0, size * 0.05)))
    p.setBrush(QColor(hex_col))
    p.drawEllipse(QPointF(cx, cy), rad, rad)

    fg = QColor("#ffffff")
    p.setPen(Qt.NoPen)
    p.setBrush(fg)

    if move_class == MoveClass.MELHOR:
        _draw_star(p, cx, cy, rad * 0.68, rad * 0.30)
    elif move_class == MoveClass.EXCELENTE:
        path = QPainterPath()
        path.moveTo(cx - rad * 0.42, cy + rad * 0.02)
        path.lineTo(cx - rad * 0.10, cy + rad * 0.34)
        path.lineTo(cx + rad * 0.44, cy - rad * 0.30)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(fg, max(1.6, size * 0.12), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    elif move_class == MoveClass.BOM:
        path = QPainterPath()
        path.moveTo(cx - rad * 0.36, cy + rad * 0.04)
        path.lineTo(cx - rad * 0.08, cy + rad * 0.30)
        path.lineTo(cx + rad * 0.38, cy - rad * 0.24)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(fg, max(1.4, size * 0.10), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    elif move_class == MoveClass.LIVRO:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(fg, max(1.2, size * 0.09), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        _draw_book(p, cx, cy, rad)
    elif move_class == MoveClass.PERDIDO:
        d = rad * 0.38
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(fg, max(1.6, size * 0.12), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
    else:
        # Símbolos tipográficos limpos: !!, !, ?!, ?, ??
        sym = {
            MoveClass.BRILHANTE: "!!",
            MoveClass.OTIMO: "!",
            MoveClass.IMPRECISAO: "?!",
            MoveClass.ERRO: "?",
            MoveClass.ERRO_GRAVE: "??",
        }[move_class]
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(8, int(size * (0.48 if len(sym) == 2 else 0.58))))
        p.setFont(font)
        p.setPen(QColor("#111111") if move_class == MoveClass.IMPRECISAO else fg)
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, sym)

    p.end()
    _PIX_CACHE[key] = pm
    return pm


def badge_icon(move_class: MoveClass, size: int = 16) -> QIcon:
    return QIcon(badge_pixmap(move_class, size))
