"""Ícones vetoriais SVG (QSvgRenderer, com fallback QPainter) para classificações de lances."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtSvg import QSvgRenderer

from ..paths import app_root
from ..review.criteria import CLASS_META, MoveClass

_PIX_CACHE: Dict[Tuple[MoveClass, int], QPixmap] = {}
_RENDERER_CACHE: Dict[MoveClass, Optional[QSvgRenderer]] = {}


def badge_svg_path(move_class: MoveClass) -> Path:
    """Return the path to the SVG asset for the given move classification."""
    return app_root() / "assets" / "badges" / f"{move_class.value}.svg"


def _get_renderer(move_class: MoveClass) -> Optional[QSvgRenderer]:
    if move_class in _RENDERER_CACHE:
        return _RENDERER_CACHE[move_class]
    svg_path = badge_svg_path(move_class)
    renderer: Optional[QSvgRenderer] = None
    if svg_path.is_file():
        candidate = QSvgRenderer(str(svg_path))
        if candidate.isValid():
            renderer = candidate
    _RENDERER_CACHE[move_class] = renderer
    return renderer


def _render_svg_pixmap(renderer: QSvgRenderer, size: int) -> QPixmap:
    """Render an SVG with 2x supersampling for crisp edges at small sizes (13-28 px)."""
    hi_size = max(size * 2, 32)
    hi_img = QImage(hi_size, hi_size, QImage.Format_ARGB32_Premultiplied)
    hi_img.fill(Qt.transparent)
    hp = QPainter(hi_img)
    hp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    renderer.render(hp, QRectF(0.0, 0.0, float(hi_size), float(hi_size)))
    hp.end()

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(0.0, 0.0, float(size), float(size)), hi_img)
    p.end()
    return pm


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


def _fallback_pixmap(move_class: MoveClass, size: int) -> QPixmap:
    """Clean QPainter fallback if an SVG asset is ever missing."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)

    _, _, hex_col = CLASS_META[move_class]
    cx = cy = size / 2.0
    rad = size * 0.46

    p.setPen(QPen(QColor(0, 0, 0, 90), max(1.0, size * 0.05)))
    p.setBrush(QColor(hex_col))
    p.drawEllipse(QPointF(cx, cy), rad, rad)

    fg = QColor("#ffffff")
    p.setPen(Qt.NoPen)
    p.setBrush(fg)

    if move_class == MoveClass.MELHOR:
        _draw_star(p, cx, cy, rad * 0.68, rad * 0.30)
    elif move_class == MoveClass.EXCELENTE:
        # Simple thumbs-up fallback
        p.drawRoundedRect(QRectF(cx - rad * 0.50, cy - rad * 0.04, rad * 0.24, rad * 0.52), 1.0, 1.0)
        hand = QPolygonF([
            QPointF(cx - rad * 0.18, cy - rad * 0.02),
            QPointF(cx + rad * 0.08, cy - rad * 0.50),
            QPointF(cx + rad * 0.22, cy - rad * 0.44),
            QPointF(cx + rad * 0.18, cy - rad * 0.14),
            QPointF(cx + rad * 0.50, cy - rad * 0.14),
            QPointF(cx + rad * 0.42, cy + rad * 0.48),
            QPointF(cx - rad * 0.18, cy + rad * 0.48),
        ])
        p.drawPolygon(hand)
    elif move_class == MoveClass.BOM:
        path = QPainterPath()
        path.moveTo(cx - rad * 0.42, cy + rad * 0.02)
        path.lineTo(cx - rad * 0.10, cy + rad * 0.34)
        path.lineTo(cx + rad * 0.44, cy - rad * 0.30)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(fg, max(1.6, size * 0.12), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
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
        p.setPen(QColor("#141923") if move_class == MoveClass.IMPRECISAO else fg)
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, sym)

    p.end()
    return pm


def badge_pixmap(move_class: MoveClass, size: int = 20) -> QPixmap:
    key = (move_class, size)
    cached = _PIX_CACHE.get(key)
    if cached is not None:
        return cached

    renderer = _get_renderer(move_class)
    if renderer is not None:
        pm = _render_svg_pixmap(renderer, size)
    else:
        pm = _fallback_pixmap(move_class, size)

    _PIX_CACHE[key] = pm
    return pm


def badge_icon(move_class: MoveClass, size: int = 16) -> QIcon:
    return QIcon(badge_pixmap(move_class, size))
