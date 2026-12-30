"""Minimalist Foxy mascot expressions rendered from original SVGs (cached)."""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

from ..paths import app_root
from ..review.criteria import MoveClass


class MascotMood(str, Enum):
    HAPPY = "happy"
    CALM = "calm"
    THINKING = "thinking"
    SURPRISED = "surprised"


_CLASS_TO_MOOD: Dict[MoveClass, MascotMood] = {
    MoveClass.BRILHANTE: MascotMood.HAPPY,
    MoveClass.OTIMO: MascotMood.HAPPY,
    MoveClass.MELHOR: MascotMood.HAPPY,
    MoveClass.EXCELENTE: MascotMood.CALM,
    MoveClass.BOM: MascotMood.CALM,
    MoveClass.LIVRO: MascotMood.CALM,
    MoveClass.IMPRECISAO: MascotMood.THINKING,
    MoveClass.ERRO: MascotMood.SURPRISED,
    MoveClass.PERDIDO: MascotMood.SURPRISED,
    MoveClass.ERRO_GRAVE: MascotMood.SURPRISED,
}

_RENDERER_CACHE: Dict[MascotMood, Optional[QSvgRenderer]] = {}
_PIX_CACHE: Dict[Tuple[MascotMood, int], QPixmap] = {}


def mascot_mood_for_class(move_class: Optional[MoveClass]) -> MascotMood:
    """Map a move classification (or None) to the corresponding Foxy mascot mood."""
    if move_class is None:
        return MascotMood.CALM
    return _CLASS_TO_MOOD.get(move_class, MascotMood.CALM)


def mascot_svg_path(mood: MascotMood) -> Path:
    """Return the path to the SVG asset for the given mascot mood."""
    return app_root() / "assets" / "mascot" / f"foxy_{mood.value}.svg"


def _get_renderer(mood: MascotMood) -> Optional[QSvgRenderer]:
    if mood in _RENDERER_CACHE:
        return _RENDERER_CACHE[mood]
    svg_path = mascot_svg_path(mood)
    renderer: Optional[QSvgRenderer] = None
    if svg_path.is_file():
        candidate = QSvgRenderer(str(svg_path))
        if candidate.isValid():
            renderer = candidate
    _RENDERER_CACHE[mood] = renderer
    return renderer


def _fallback_mascot_pixmap(size: int) -> QPixmap:
    """Simple geometric fox head fallback if an SVG asset is missing."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing)
    s = float(size)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#f59e0b"))
    head = QPolygonF([
        QPointF(s * 0.20, s * 0.20),
        QPointF(s * 0.40, s * 0.36),
        QPointF(s * 0.60, s * 0.36),
        QPointF(s * 0.80, s * 0.20),
        QPointF(s * 0.84, s * 0.56),
        QPointF(s * 0.50, s * 0.84),
        QPointF(s * 0.16, s * 0.56),
    ])
    p.drawPolygon(head)
    p.setBrush(QColor("#fef3c7"))
    cheeks = QPolygonF([
        QPointF(s * 0.26, s * 0.56),
        QPointF(s * 0.50, s * 0.66),
        QPointF(s * 0.74, s * 0.56),
        QPointF(s * 0.50, s * 0.82),
    ])
    p.drawPolygon(cheeks)
    p.setBrush(QColor("#1b2230"))
    p.drawEllipse(QPointF(s * 0.50, s * 0.74), s * 0.045, s * 0.035)
    p.drawEllipse(QPointF(s * 0.38, s * 0.52), s * 0.04, s * 0.04)
    p.drawEllipse(QPointF(s * 0.62, s * 0.52), s * 0.04, s * 0.04)
    p.end()
    return pm


def mascot_pixmap(mood: MascotMood, size: int = 56) -> QPixmap:
    """Render and cache a crisp supersampled QPixmap for the requested mascot mood."""
    key = (mood, size)
    cached = _PIX_CACHE.get(key)
    if cached is not None:
        return cached

    renderer = _get_renderer(mood)
    if renderer is not None:
        hi_size = max(size * 2, 64)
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
    else:
        pm = _fallback_mascot_pixmap(size)

    _PIX_CACHE[key] = pm
    return pm
