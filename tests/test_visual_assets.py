"""Tests for SVG move classification badges and minimalist Foxy mascot assets."""
from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from foxy.review.criteria import CLASS_ORDER, MoveClass
from foxy.ui.badges import badge_icon, badge_pixmap, badge_svg_path
from foxy.ui.mascot import (
    MascotMood,
    mascot_mood_for_class,
    mascot_pixmap,
    mascot_svg_path,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _count_opaque_pixels(pm: QPixmap) -> int:
    img = pm.toImage().convertToFormat(QImage.Format_ARGB32)
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 20:
                count += 1
    return count


def _pixmap_png_bytes(pm: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


def test_all_badge_svgs_exist_valid_and_text_free(app):
    assert len(CLASS_ORDER) == 10
    for mc in CLASS_ORDER:
        path = badge_svg_path(mc)
        assert path.is_file(), f"Missing badge SVG: {path}"
        raw = path.read_text(encoding="utf-8")
        assert not re.search(r"<text\b", raw, re.IGNORECASE), (
            f"Badge SVG must use pure vector geometry without <text>: {path.name}"
        )
        renderer = QSvgRenderer(str(path))
        assert renderer.isValid(), f"Invalid badge SVG: {path}"


def test_badge_pixmap_and_icon_render_all_sizes(app):
    for size in (14, 18, 22, 28):
        seen_hashes: set[bytes] = set()
        for mc in CLASS_ORDER:
            pm = badge_pixmap(mc, size)
            assert not pm.isNull()
            assert pm.width() == size and pm.height() == size
            opaque = _count_opaque_pixels(pm)
            assert opaque > (size * size) * 0.35, (
                f"Badge {mc.value} at {size}px looks empty/transparent ({opaque} opaque px)"
            )
            seen_hashes.add(_pixmap_png_bytes(pm))

            icon = badge_icon(mc, size)
            assert not icon.isNull()

        # All 10 badges should render distinctly
        assert len(seen_hashes) == len(CLASS_ORDER)


def test_all_mascot_svgs_exist_and_valid(app):
    moods = list(MascotMood)
    assert len(moods) == 4
    for mood in moods:
        path = mascot_svg_path(mood)
        assert path.is_file(), f"Missing mascot SVG: {path}"
        raw = path.read_text(encoding="utf-8")
        assert not re.search(r"<text\b", raw, re.IGNORECASE), (
            f"Mascot SVG should not contain <text>: {path.name}"
        )
        renderer = QSvgRenderer(str(path))
        assert renderer.isValid(), f"Invalid mascot SVG: {path}"


def test_mascot_pixmap_renders_distinct_non_empty_moods(app):
    rendered: dict[MascotMood, bytes] = {}
    for mood in MascotMood:
        pm = mascot_pixmap(mood, 56)
        assert not pm.isNull()
        assert pm.width() == 56 and pm.height() == 56
        opaque = _count_opaque_pixels(pm)
        assert opaque > (56 * 56) * 0.25, (
            f"Mascot {mood.value} looks too empty ({opaque} opaque px)"
        )
        rendered[mood] = _pixmap_png_bytes(pm)

    assert len(set(rendered.values())) == len(MascotMood)


def test_mascot_mood_for_class_mapping():
    expected = {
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
    assert set(expected.keys()) == set(MoveClass)
    for mc, mood in expected.items():
        assert mascot_mood_for_class(mc) == mood
    assert mascot_mood_for_class(None) == MascotMood.CALM
