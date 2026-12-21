"""Barra vertical de avaliação otimizada (brancas embaixo, a menos que o tabuleiro esteja invertido)."""
from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget
from .. import evalutil


def _compact_eval(cp: Optional[int], mate: Optional[int]) -> str:
    if mate is not None:
        return f"M{abs(mate)}"
    v = abs((cp or 0) / 100.0)
    if v >= 10.0:
        return f"{v:.0f}"
    return f"{v:.1f}"


class EvalBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(34)
        self._frac = 0.5
        self._target = 0.5
        self._white_ahead = True
        self._text = "0.0"
        self._flipped = False
        self._anim = QPropertyAnimation(self, b"fraction", self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._font = QFont(self.font())
        self._font.setPixelSize(10)
        self._font.setBold(True)

    def _get(self) -> float:
        return self._frac

    def _set(self, v: float) -> None:
        if abs(v - self._frac) > 1e-4:
            self._frac = v
            self.update()

    fraction = Property(float, _get, _set)

    def set_flipped(self, f: bool) -> None:
        if f != self._flipped:
            self._flipped = f
            self.update()

    def set_score(self, cp: Optional[int], mate: Optional[int]) -> None:
        target = evalutil.bar_fraction(cp, mate)
        new_text = _compact_eval(cp, mate)
        new_ahead = (mate > 0) if (mate is not None and mate != 0) else ((cp or 0) >= 0)
        full_score = evalutil.format_score(cp, mate)
        pct = int(round(target * 100))
        self.setToolTip(f"Avaliação: {full_score} · Brancas {pct}% / Pretas {100 - pct}%")

        text_changed = (new_text != self._text) or (new_ahead != self._white_ahead)
        self._text = new_text
        self._white_ahead = new_ahead

        if abs(target - self._target) < 0.003:
            if text_changed:
                self.update()
            return

        self._target = target
        self._anim.stop()
        self._anim.setStartValue(self._frac)
        self._anim.setEndValue(target)
        self._anim.start()

    def reset(self) -> None:
        self._text = "0.0"
        self._target = 0.5
        self._white_ahead = True
        self._anim.stop()
        self._frac = 0.5
        self.setToolTip("Avaliação: 0.00")
        self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        clip = QPainterPath()
        clip.addRoundedRect(r, 6, 6)
        p.save()
        p.setClipPath(clip)

        # Fundo escuro (pretas)
        p.fillRect(r, QColor("#2c2e33"))

        # Preenchimento claro (brancas) com divisão reta limpa
        white_h = r.height() * max(0.0, min(1.0, self._frac))
        if self._flipped:
            p.fillRect(QRectF(r.x(), r.y(), r.width(), white_h), QColor("#eceef0"))
        else:
            p.fillRect(QRectF(r.x(), r.bottom() - white_h, r.width(), white_h), QColor("#eceef0"))

        # Marca central de igualdade (0.0)
        mid_y = r.center().y()
        p.setPen(QPen(QColor(242, 140, 40, 140), 1.0))
        p.drawLine(QPointF(r.left() + 3, mid_y), QPointF(r.right() - 3, mid_y))

        # Texto legível na extremidade do lado em vantagem
        p.setFont(self._font)
        at_bottom = self._white_ahead != self._flipped
        tr = QRectF(r.x(), r.bottom() - 20 if at_bottom else r.y() + 3, r.width(), 17)
        p.setPen(QColor("#1e1f22") if self._white_ahead else QColor("#f0f0f0"))
        p.drawText(tr, Qt.AlignCenter, self._text)
        p.restore()

        # Borda sutil externa
        p.setPen(QPen(QColor("#3c4047"), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)
