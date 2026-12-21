"""Ícone vetorial próprio do Foxy Chess Analyzer (QPainter)."""
from __future__ import annotations
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap, QPolygonF
from .theme import ACCENT, BG


def create_app_pixmap(size: int = 128) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing)

    # Fundo arredondado escuro
    m = size * 0.06
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(BG))
    p.drawRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.22, size * 0.22)

    # Raposa geométrica minimalista em laranja Foxy
    s = size
    head = QPolygonF([
        QPointF(s * 0.22, s * 0.24),  # orelha esquerda
        QPointF(s * 0.40, s * 0.40),
        QPointF(s * 0.60, s * 0.40),
        QPointF(s * 0.78, s * 0.24),  # orelha direita
        QPointF(s * 0.80, s * 0.54),
        QPointF(s * 0.50, s * 0.82),  # focinho
        QPointF(s * 0.20, s * 0.54),
    ])
    p.setBrush(QColor(ACCENT))
    p.drawPolygon(head)

    # Bochechas claras
    cheeks = QPolygonF([
        QPointF(s * 0.28, s * 0.56),
        QPointF(s * 0.50, s * 0.66),
        QPointF(s * 0.72, s * 0.56),
        QPointF(s * 0.50, s * 0.80),
    ])
    p.setBrush(QColor("#f5e6d3"))
    p.drawPolygon(cheeks)

    # Nariz e olhos
    p.setBrush(QColor("#1e1f22"))
    p.drawEllipse(QPointF(s * 0.50, s * 0.75), s * 0.045, s * 0.035)
    p.drawEllipse(QPointF(s * 0.39, s * 0.53), s * 0.035, s * 0.035)
    p.drawEllipse(QPointF(s * 0.61, s * 0.53), s * 0.035, s * 0.035)

    p.end()
    return pm


def create_app_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 32, 64, 128):
        icon.addPixmap(create_app_pixmap(sz))
    return icon
