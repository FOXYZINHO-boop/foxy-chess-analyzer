"""Vertical evaluation bar (White at bottom unless flipped, always LTR)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .. import evalutil
from ..i18n import t
from .theme import ACCENT, BORDER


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
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedWidth(40)
        self._frac = 0.5
        self._target = 0.5
        self._white_ahead = True
        self._text = "0.0"
        self._flipped = False
        self._last_cp: Optional[int] = None
        self._last_mate: Optional[int] = None
        self._has_score = False
        self._anim = QPropertyAnimation(self, b"fraction", self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._font = QFont(self.font())
        self._font.setPixelSize(11)
        self._font.setBold(True)
        self.retranslate_ui()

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

    def _update_tooltip(self) -> None:
        if not self._has_score:
            self.setToolTip(t("board.evalbar_reset_tip"))
            return
        full_score = evalutil.format_score(self._last_cp, self._last_mate)
        pct = int(round(self._target * 100))
        self.setToolTip(
            t("board.evalbar_tip_fmt", score=full_score, white_pct=pct, black_pct=100 - pct)
        )

    def retranslate_ui(self) -> None:
        self.setAccessibleName(t("board.evalbar_name"))
        self._update_tooltip()

    def set_score(self, cp: Optional[int], mate: Optional[int]) -> None:
        target = evalutil.bar_fraction(cp, mate)
        new_text = _compact_eval(cp, mate)
        new_ahead = (mate > 0) if (mate is not None and mate != 0) else ((cp or 0) >= 0)
        self._last_cp = cp
        self._last_mate = mate
        self._has_score = True

        text_changed = (new_text != self._text) or (new_ahead != self._white_ahead)
        self._text = new_text
        self._white_ahead = new_ahead

        if abs(target - self._target) < 0.003:
            self._update_tooltip()
            if text_changed:
                self.update()
            return

        self._target = target
        self._update_tooltip()
        self._anim.stop()
        self._anim.setStartValue(self._frac)
        self._anim.setEndValue(target)
        self._anim.start()

    def reset(self) -> None:
        self._text = "0.0"
        self._target = 0.5
        self._white_ahead = True
        self._last_cp = None
        self._last_mate = None
        self._has_score = False
        self._anim.stop()
        self._frac = 0.5
        self._update_tooltip()
        self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        clip = QPainterPath()
        clip.addRoundedRect(r, 7, 7)
        p.save()
        p.setClipPath(clip)

        # Dark side (Black)
        p.fillRect(r, QColor("#1b2230"))

        # Light side (White)
        white_h = r.height() * max(0.0, min(1.0, self._frac))
        if self._flipped:
            p.fillRect(QRectF(r.x(), r.y(), r.width(), white_h), QColor("#eef2f6"))
        else:
            p.fillRect(QRectF(r.x(), r.bottom() - white_h, r.width(), white_h), QColor("#eef2f6"))

        # Center equality tick (0.0)
        mid_y = r.center().y()
        accent_c = QColor(ACCENT)
        accent_c.setAlpha(155)
        p.setPen(QPen(accent_c, 1.0))
        p.drawLine(QPointF(r.left() + 3, mid_y), QPointF(r.right() - 3, mid_y))

        # Score text on the leading side
        p.setFont(self._font)
        at_bottom = self._white_ahead != self._flipped
        tr = QRectF(r.x(), r.bottom() - 26 if at_bottom else r.y() + 4, r.width(), 22)
        p.setPen(QColor("#0d1117") if self._white_ahead else QColor("#f1f5f9"))
        p.drawText(tr, Qt.AlignCenter, self._text)
        p.restore()

        # Crisp outer border
        p.setPen(QPen(QColor(BORDER), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)
