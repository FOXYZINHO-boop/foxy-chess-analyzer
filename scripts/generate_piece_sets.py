"""Gera os 4 conjuntos originais de pecas SVG (neo, wood, minimal, editorial).

Todos os SVGs seguem SVG Tiny 1.2 (sem <style>, sem <filter>, sem <clipPath>)
para renderizacao nitida e deterministica em Qt QSvgRenderer com viewBox="0 0 45 45".
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
PIECES_ROOT = ROOT / "assets" / "pieces"


def _svg(body: str, defs: str = "") -> str:
    defs_block = f"<defs>{defs}</defs>" if defs else ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45" width="45" height="45">'
        f"{defs_block}{body}</svg>\n"
    )


def _lin_grad(gid: str, stops: list[tuple[str, str]], x1="0%", y1="0%", x2="100%", y2="100%") -> str:
    inner = "".join(f'<stop offset="{off}" stop-color="{col}"/>' for off, col in stops)
    return f'<linearGradient id="{gid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">{inner}</linearGradient>'


# =============================================================================
# 1. NEO (Neo Tournament)
# Bold contemporary tournament silhouettes, smooth tapered bases, gradient depth
# =============================================================================

def _neo_palette(color: str) -> dict[str, str]:
    if color == "w":
        defs = _lin_grad("ng", [("0%", "#FFFFFF"), ("58%", "#ECEFF4"), ("100%", "#CFD6E0")], x1="15%", y1="5%", x2="90%", y2="95%")
        defs += _lin_grad("nb", [("0%", "#F8FAFC"), ("100%", "#C8D0DC")], x1="0%", y1="0%", x2="100%", y2="0%")
        return {
            "defs": defs,
            "fill": "url(#ng)",
            "base_fill": "url(#nb)",
            "stroke": "#1B2330",
            "detail": "#273244",
            "accent": "#FFFFFF",
            "accent_op": "0.75",
            "halo": "none",
            "eye": "#1B2330",
        }
    defs = _lin_grad("ng", [("0%", "#4A5568"), ("45%", "#27303F"), ("100%", "#121720")], x1="15%", y1="5%", x2="90%", y2="95%")
    defs += _lin_grad("nb", [("0%", "#3C4658"), ("100%", "#11161F")], x1="0%", y1="0%", x2="100%", y2="0%")
    return {
        "defs": defs,
        "fill": "url(#ng)",
        "base_fill": "url(#nb)",
        "stroke": "#0D1117",
        "detail": "#E2E8F0",
        "accent": "#CBD5E1",
        "accent_op": "0.55",
        "halo": "#E2E8F0",
        "eye": "#F1F5F9",
    }


def _neo_piece(color: str, kind: str) -> str:
    p = _neo_palette(color)
    f, bf, st, dt, ac, aop = p["fill"], p["base_fill"], p["stroke"], p["detail"], p["accent"], p["accent_op"]
    sw = "1.6"
    # Subtle outer halo on dark pieces so silhouettes pop cleanly on dark squares
    halo_wrap = lambda d: (
        f'<path d="{d}" fill="none" stroke="{p["halo"]}" stroke-width="2.9" stroke-opacity="0.42" stroke-linejoin="round" stroke-linecap="round"/>'
        if color == "b" else ""
    )

    if kind == "K":
        crown = (
            "M 22.5 14.5 C 20 12 13 13 11.5 18.5 C 10.3 22.8 13.8 27.5 15 31 "
            "L 30 31 C 31.2 27.5 34.7 22.8 33.5 18.5 C 32 13 25 12 22.5 14.5 Z"
        )
        base = "M 12.5 31 L 32.5 31 C 34 31 35 32.5 35 34.5 L 35 37.2 C 35 38.6 33.8 39.5 32 39.5 L 13 39.5 C 11.2 39.5 10 38.6 10 37.2 L 10 34.5 C 10 32.5 11 31 12.5 31 Z"
        cross_v = "M 22.5 5.2 L 22.5 13.5"
        cross_h = "M 19.2 8.2 L 25.8 8.2"
        body = (
            halo_wrap(crown) + halo_wrap(base)
            + (f'<path d="{cross_v} {cross_h}" fill="none" stroke="{p["halo"]}" stroke-width="3.6" stroke-opacity="0.42" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="{cross_v} {cross_h}" fill="none" stroke="{st}" stroke-width="2.3" stroke-linecap="round"/>'
            + (f'<path d="{cross_v} {cross_h}" fill="none" stroke="{dt}" stroke-width="0.9" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 22.5 15.2 L 22.5 30.2" fill="none" stroke="{dt}" stroke-width="1.25" stroke-linecap="round"/>'
            + f'<path d="M 14.8 18.8 C 16.5 15.8 19.5 15.5 21 17.2" fill="none" stroke="{ac}" stroke-width="1.2" stroke-opacity="{aop}" stroke-linecap="round"/>'
            + f'<path d="{base}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 12.5 34.8 C 17 33.4 28 33.4 32.5 34.8" fill="none" stroke="{dt}" stroke-width="1.2" stroke-linecap="round"/>'
            + f'<path d="M 12.2 37.3 C 17 36.2 28 36.2 32.8 37.3" fill="none" stroke="{dt}" stroke-width="1.05" stroke-linecap="round"/>'
        )
        return _svg(body, p["defs"])

    if kind == "Q":
        crown = (
            "M 13.5 31.5 L 8.5 14.5 L 14.2 22.8 L 15.8 11.8 L 19.6 22.0 "
            "L 22.5 10.8 L 25.4 22.0 L 29.2 11.8 L 30.8 22.8 L 36.5 14.5 L 31.5 31.5 Z"
        )
        base = "M 12 31.5 L 33 31.5 C 34.5 31.5 35.2 33 35.2 35 L 35.2 37.4 C 35.2 38.7 34 39.5 32.2 39.5 L 12.8 39.5 C 11 39.5 9.8 38.7 9.8 37.4 L 9.8 35 C 9.8 33 10.5 31.5 12 31.5 Z"
        pearls = [(8.3, 13.3, 1.9), (15.7, 10.4, 2.0), (22.5, 9.2, 2.1), (29.3, 10.4, 2.0), (36.7, 13.3, 1.9)]
        pearl_halo = "".join(
            f'<circle cx="{cx}" cy="{cy}" r="{r + 0.8}" fill="{p["halo"]}" fill-opacity="0.42"/>'
            for cx, cy, r in pearls
        ) if color == "b" else ""
        pearl_svg = "".join(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{f}" stroke="{st}" stroke-width="1.4"/>'
            for cx, cy, r in pearls
        )
        body = (
            halo_wrap(crown) + halo_wrap(base) + pearl_halo
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + pearl_svg
            + f'<path d="{base}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 13 34.8 C 18 33.6 27 33.6 32 34.8" fill="none" stroke="{dt}" stroke-width="1.2" stroke-linecap="round"/>'
            + f'<path d="M 12.2 37.3 C 18 36.3 27 36.3 32.8 37.3" fill="none" stroke="{dt}" stroke-width="1.05" stroke-linecap="round"/>'
        )
        return _svg(body, p["defs"])

    if kind == "R":
        top = (
            "M 11.5 11.2 L 16.5 11.2 L 16.5 14.5 L 19.8 14.5 L 19.8 11.2 "
            "L 25.2 11.2 L 25.2 14.5 L 28.5 14.5 L 28.5 11.2 L 33.5 11.2 "
            "L 33.5 18.2 L 30.2 20.6 L 31.2 32 L 34 34.4 L 34 39.2 L 11 39.2 "
            "L 11 34.4 L 13.8 32 L 14.8 20.6 L 11.5 18.2 Z"
        )
        body = (
            halo_wrap(top)
            + f'<path d="{top}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="12.5" y1="18.2" x2="32.5" y2="18.2" stroke="{dt}" stroke-width="1.2"/>'
            + f'<line x1="15.2" y1="20.8" x2="29.8" y2="20.8" stroke="{dt}" stroke-width="1.15"/>'
            + f'<line x1="14.2" y1="32.0" x2="30.8" y2="32.0" stroke="{dt}" stroke-width="1.2"/>'
            + f'<line x1="12.0" y1="35.0" x2="33.0" y2="35.0" stroke="{dt}" stroke-width="1.15"/>'
            + f'<line x1="17.2" y1="22.8" x2="16.7" y2="30.2" stroke="{ac}" stroke-width="1.2" stroke-opacity="{aop}" stroke-linecap="round"/>'
        )
        return _svg(body, p["defs"])

    if kind == "B":
        mitre = (
            "M 22.5 11.5 C 16.2 15.2 13.8 21.5 16.2 27.2 L 15 31.2 L 30 31.2 "
            "L 28.8 27.2 C 31.2 21.5 28.8 15.2 22.5 11.5 Z"
        )
        base = "M 11.5 35.2 C 15.5 32.8 29.5 32.8 33.5 35.2 L 34.2 39.2 L 10.8 39.2 Z"
        body = (
            halo_wrap(mitre) + halo_wrap(base)
            + (f'<circle cx="22.5" cy="8.5" r="3.2" fill="{p["halo"]}" fill-opacity="0.42"/>' if color == "b" else "")
            + f'<circle cx="22.5" cy="8.5" r="2.4" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
            + f'<path d="{mitre}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 22.5 16.8 L 22.5 23.8 M 19.2 20.3 L 25.8 20.3" fill="none" stroke="{dt}" stroke-width="1.5" stroke-linecap="round"/>'
            + f'<path d="M 16.2 27.6 C 19.5 26.6 25.5 26.6 28.8 27.6" fill="none" stroke="{dt}" stroke-width="1.2" stroke-linecap="round"/>'
            + f'<path d="M 17.5 17.2 C 16.2 19.8 16.4 22.6 17.4 24.8" fill="none" stroke="{ac}" stroke-width="1.2" stroke-opacity="{aop}" stroke-linecap="round"/>'
            + f'<rect x="13.8" y="30.6" width="17.4" height="3.2" rx="1.5" fill="{bf}" stroke="{st}" stroke-width="1.45"/>'
            + f'<path d="{base}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="12.4" y1="36.8" x2="32.6" y2="36.8" stroke="{dt}" stroke-width="1.1"/>'
        )
        return _svg(body, p["defs"])

    if kind == "N":
        horse = (
            "M 11.5 39.2 L 34.0 39.2 L 34.0 35.2 C 34.0 24.2 32.0 15.2 25.2 11.2 "
            "L 23.0 7.6 L 20.4 10.6 C 16.4 11.8 12.2 16.0 9.6 21.8 "
            "C 8.8 23.5 10.0 25.4 11.8 25.4 L 15.2 24.6 C 16.8 24.2 18.2 23.2 19.4 22.0 "
            "C 18.8 26.0 15.0 29.0 12.4 33.4 L 11.5 35.4 Z"
        )
        body = (
            halo_wrap(horse)
            + f'<path d="{horse}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<circle cx="16.4" cy="16.6" r="1.35" fill="{p["eye"]}"/>'
            + f'<path d="M 11.8 22.8 L 13.0 21.9" fill="none" stroke="{dt}" stroke-width="1.3" stroke-linecap="round"/>'
            + f'<path d="M 24.8 12.6 C 29.8 16.2 31.6 24.0 31.6 33.4" fill="none" stroke="{ac}" stroke-width="1.35" stroke-opacity="{aop}" stroke-linecap="round"/>'
            + f'<line x1="11.8" y1="35.6" x2="33.6" y2="35.6" stroke="{dt}" stroke-width="1.25"/>'
        )
        return _svg(body, p["defs"])

    # Pawn
    stem = (
        "M 18.2 22.6 C 17.5 27.2 15.2 30.8 12.2 34.2 L 12.2 39.2 L 32.8 39.2 "
        "L 32.8 34.2 C 29.8 30.8 27.5 27.2 26.8 22.6 Z"
    )
    body = (
        halo_wrap(stem)
        + (f'<circle cx="22.5" cy="15.4" r="6.4" fill="{p["halo"]}" fill-opacity="0.42"/>' if color == "b" else "")
        + f'<path d="{stem}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
        + f'<rect x="15.8" y="20.6" width="13.4" height="3.1" rx="1.5" fill="{bf}" stroke="{st}" stroke-width="1.5"/>'
        + f'<circle cx="22.5" cy="15.4" r="5.5" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        + f'<path d="M 19.2 13.2 C 20.0 11.7 21.8 11.4 23.2 11.9" fill="none" stroke="{ac}" stroke-width="1.25" stroke-opacity="{aop}" stroke-linecap="round"/>'
        + f'<line x1="13.2" y1="35.4" x2="31.8" y2="35.4" stroke="{dt}" stroke-width="1.15"/>'
    )
    return _svg(body, p["defs"])


# =============================================================================
# 2. WOOD (Carved Wood / Madeira Esculpida)
# Warm ivory/maple white with walnut outlines & grain; dark walnut/ebony black
# with warm cream bevel highlights so pieces pop on dark squares.
# =============================================================================

def _wood_palette(color: str) -> dict[str, str]:
    if color == "w":
        defs = _lin_grad("wg", [("0%", "#FFF9EE"), ("52%", "#F0D9B5"), ("100%", "#D2AE7E")], x1="10%", y1="0%", x2="95%", y2="100%")
        defs += _lin_grad("wb", [("0%", "#F6E4C6"), ("100%", "#C8A06C")], x1="0%", y1="0%", x2="100%", y2="0%")
        return {
            "defs": defs,
            "fill": "url(#wg)",
            "base_fill": "url(#wb)",
            "stroke": "#462813",
            "detail": "#5C351A",
            "grain": "#B58752",
            "grain_op": "0.52",
            "hi": "#FFFDF8",
            "hi_op": "0.75",
            "halo": "none",
            "eye": "#3B200E",
        }
    defs = _lin_grad("wg", [("0%", "#6B442A"), ("48%", "#422615"), ("100%", "#231208")], x1="10%", y1="0%", x2="95%", y2="100%")
    defs += _lin_grad("wb", [("0%", "#5B3820"), ("100%", "#1E0F06")], x1="0%", y1="0%", x2="100%", y2="0%")
    return {
        "defs": defs,
        "fill": "url(#wg)",
        "base_fill": "url(#wb)",
        "stroke": "#1C0E06",
        "detail": "#F2DEC0",
        "grain": "#8A5E3E",
        "grain_op": "0.45",
        "hi": "#F5E2C4",
        "hi_op": "0.72",
        "halo": "#F2DEC0",
        "eye": "#F6E7CE",
    }


def _wood_piece(color: str, kind: str) -> str:
    p = _wood_palette(color)
    f, bf, st, dt, gr, gop, hi, hop = (
        p["fill"], p["base_fill"], p["stroke"], p["detail"],
        p["grain"], p["grain_op"], p["hi"], p["hi_op"],
    )
    sw = "1.6"
    halo = lambda d: (
        f'<path d="{d}" fill="none" stroke="{p["halo"]}" stroke-width="2.9" stroke-opacity="0.45" stroke-linejoin="round" stroke-linecap="round"/>'
        if color == "b" else ""
    )

    if kind == "K":
        crown = (
            "M 22.5 13.5 C 19.2 12.2 12.8 14.5 12.5 20.0 C 12.3 23.8 14.8 26.8 15.8 30.2 "
            "L 29.2 30.2 C 30.2 26.8 32.7 23.8 32.5 20.0 C 32.2 14.5 25.8 12.2 22.5 13.5 Z"
        )
        plinth = (
            "M 11.2 33.4 C 15.5 31.8 29.5 31.8 33.8 33.4 L 35.0 37.0 "
            "C 35.0 38.7 33.6 39.6 31.5 39.6 L 13.5 39.6 C 11.4 39.6 10.0 38.7 10.0 37.0 Z"
        )
        body = (
            halo(crown) + halo(plinth)
            + (f'<path d="M 22.5 5.4 L 22.5 12.8 M 19.0 8.3 L 26.0 8.3" fill="none" stroke="{p["halo"]}" stroke-width="3.8" stroke-opacity="0.45" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="M 22.5 5.4 L 22.5 12.8 M 19.0 8.3 L 26.0 8.3" fill="none" stroke="{st}" stroke-width="2.4" stroke-linecap="round"/>'
            + (f'<path d="M 22.5 5.8 L 22.5 12.2 M 19.5 8.3 L 25.5 8.3" fill="none" stroke="{dt}" stroke-width="0.95" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 18.2 16.4 C 17.5 20.5 18.0 24.5 18.8 28.5" fill="none" stroke="{gr}" stroke-width="1.0" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<path d="M 26.8 16.4 C 27.5 20.5 27.0 24.5 26.2 28.5" fill="none" stroke="{gr}" stroke-width="1.0" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<path d="M 22.5 14.5 L 22.5 29.5" fill="none" stroke="{dt}" stroke-width="1.25" stroke-linecap="round"/>'
            + f'<rect x="13.8" y="29.8" width="17.4" height="3.2" rx="1.6" fill="{bf}" stroke="{st}" stroke-width="1.5"/>'
            + f'<path d="{plinth}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 12.4 36.6 C 17.5 35.4 27.5 35.4 32.6 36.6" fill="none" stroke="{dt}" stroke-width="1.2" stroke-linecap="round"/>'
        )
        return _svg(body, p["defs"])

    if kind == "Q":
        crown = (
            "M 14.2 30.2 L 9.6 15.6 L 14.6 22.2 L 16.4 12.6 L 19.8 21.4 "
            "L 22.5 11.2 L 25.2 21.4 L 28.6 12.6 L 30.4 22.2 L 35.4 15.6 L 30.8 30.2 Z"
        )
        plinth = (
            "M 11.4 33.4 C 15.8 31.9 29.2 31.9 33.6 33.4 L 34.8 37.2 "
            "C 34.8 38.8 33.4 39.6 31.4 39.6 L 13.6 39.6 C 11.6 39.6 10.2 38.8 10.2 37.2 Z"
        )
        knobs = [(9.3, 14.2, 1.9), (16.3, 11.2, 2.0), (22.5, 9.6, 2.2), (28.7, 11.2, 2.0), (35.7, 14.2, 1.9)]
        knob_halo = "".join(
            f'<circle cx="{cx}" cy="{cy}" r="{r + 0.8}" fill="{p["halo"]}" fill-opacity="0.45"/>'
            for cx, cy, r in knobs
        ) if color == "b" else ""
        knob_svg = "".join(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{f}" stroke="{st}" stroke-width="1.45"/>'
            for cx, cy, r in knobs
        )
        body = (
            halo(crown) + halo(plinth) + knob_halo
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + knob_svg
            + f'<path d="M 17.0 24.5 C 20.5 23.6 24.5 23.6 28.0 24.5" fill="none" stroke="{gr}" stroke-width="1.1" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<rect x="13.4" y="29.8" width="18.2" height="3.2" rx="1.6" fill="{bf}" stroke="{st}" stroke-width="1.5"/>'
            + f'<path d="{plinth}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 12.6 36.6 C 17.5 35.5 27.5 35.5 32.4 36.6" fill="none" stroke="{dt}" stroke-width="1.2" stroke-linecap="round"/>'
        )
        return _svg(body, p["defs"])

    if kind == "R":
        turret = (
            "M 12.0 11.8 L 16.8 11.8 L 16.8 15.0 L 20.1 15.0 L 20.1 11.8 "
            "L 24.9 11.8 L 24.9 15.0 L 28.2 15.0 L 28.2 11.8 L 33.0 11.8 "
            "L 33.0 18.8 C 31.2 19.6 30.2 20.8 30.0 22.0 L 30.8 31.6 L 34.0 34.4 "
            "L 34.0 39.4 L 11.0 39.4 L 11.0 34.4 L 14.2 31.6 L 15.0 22.0 "
            "C 14.8 20.8 13.8 19.6 12.0 18.8 Z"
        )
        body = (
            halo(turret)
            + f'<path d="{turret}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="12.8" y1="18.6" x2="32.2" y2="18.6" stroke="{dt}" stroke-width="1.2"/>'
            + f'<line x1="15.2" y1="22.0" x2="29.8" y2="22.0" stroke="{dt}" stroke-width="1.15"/>'
            + f'<path d="M 18.4 23.6 C 18.0 26.2 18.2 28.4 18.6 30.2" fill="none" stroke="{gr}" stroke-width="1.05" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<path d="M 26.6 23.6 C 27.0 26.2 26.8 28.4 26.4 30.2" fill="none" stroke="{gr}" stroke-width="1.05" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<line x1="14.4" y1="31.6" x2="30.6" y2="31.6" stroke="{dt}" stroke-width="1.2"/>'
            + f'<line x1="12.2" y1="35.6" x2="32.8" y2="35.6" stroke="{dt}" stroke-width="1.2"/>'
        )
        return _svg(body, p["defs"])

    if kind == "B":
        mitre = (
            "M 22.5 11.6 C 16.5 14.8 14.4 21.0 16.5 26.6 L 15.4 30.6 L 29.6 30.6 "
            "L 28.5 26.6 C 30.6 21.0 28.5 14.8 22.5 11.6 Z"
        )
        plinth = "M 11.2 34.4 C 15.5 32.5 29.5 32.5 33.8 34.4 L 34.4 39.4 L 10.6 39.4 Z"
        body = (
            halo(mitre) + halo(plinth)
            + (f'<circle cx="22.5" cy="8.5" r="3.3" fill="{p["halo"]}" fill-opacity="0.45"/>' if color == "b" else "")
            + f'<circle cx="22.5" cy="8.5" r="2.4" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
            + f'<path d="{mitre}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 26.8 15.2 L 21.2 21.6" fill="none" stroke="{dt}" stroke-width="1.8" stroke-linecap="round"/>'
            + f'<path d="M 18.2 17.8 C 17.2 20.5 17.6 23.2 18.5 25.4" fill="none" stroke="{hi}" stroke-width="1.15" stroke-opacity="{hop}" stroke-linecap="round"/>'
            + f'<rect x="13.8" y="29.8" width="17.4" height="3.2" rx="1.6" fill="{bf}" stroke="{st}" stroke-width="1.5"/>'
            + f'<path d="{plinth}" fill="{bf}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="12.2" y1="36.8" x2="32.8" y2="36.8" stroke="{dt}" stroke-width="1.15"/>'
        )
        return _svg(body, p["defs"])

    if kind == "N":
        horse = (
            "M 11.2 39.4 L 34.2 39.4 L 34.2 35.4 C 34.2 25.0 32.8 15.8 25.6 11.4 "
            "L 22.8 7.8 L 20.0 10.8 C 15.8 12.2 12.0 16.4 10.0 21.6 "
            "C 9.2 23.6 10.6 25.8 12.6 25.6 L 16.0 24.4 C 17.6 23.8 18.8 23.0 19.8 21.8 "
            "C 19.6 25.8 15.6 29.0 12.6 33.4 L 11.2 35.4 Z"
        )
        body = (
            halo(horse)
            + f'<path d="{horse}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<circle cx="16.4" cy="16.5" r="1.4" fill="{p["eye"]}"/>'
            + f'<path d="M 25.2 13.0 C 29.4 16.4 31.4 23.6 31.4 33.2" fill="none" stroke="{dt}" stroke-width="1.3" stroke-linecap="round"/>'
            + f'<path d="M 26.8 17.8 L 29.8 17.2 M 28.0 21.8 L 31.0 21.4 M 28.5 26.0 L 31.5 25.8" fill="none" stroke="{dt}" stroke-width="1.1" stroke-linecap="round"/>'
            + f'<path d="M 21.2 26.0 C 20.5 29.2 18.5 31.5 16.4 33.5" fill="none" stroke="{gr}" stroke-width="1.1" stroke-opacity="{gop}" stroke-linecap="round"/>'
            + f'<line x1="12.0" y1="35.6" x2="33.4" y2="35.6" stroke="{dt}" stroke-width="1.2"/>'
        )
        return _svg(body, p["defs"])

    # Pawn (turned wood)
    stem = (
        "M 18.0 23.0 C 17.4 27.6 15.0 30.8 12.0 34.4 L 12.0 39.4 L 33.0 39.4 "
        "L 33.0 34.4 C 30.0 30.8 27.6 27.6 27.0 23.0 Z"
    )
    body = (
        halo(stem)
        + (f'<circle cx="22.5" cy="15.6" r="6.5" fill="{p["halo"]}" fill-opacity="0.45"/>' if color == "b" else "")
        + f'<path d="{stem}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
        + f'<rect x="15.0" y="20.8" width="15.0" height="3.2" rx="1.6" fill="{bf}" stroke="{st}" stroke-width="1.5"/>'
        + f'<circle cx="22.5" cy="15.6" r="5.6" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        + f'<path d="M 19.2 13.4 C 20.2 11.8 22.0 11.4 23.5 12.0" fill="none" stroke="{hi}" stroke-width="1.25" stroke-opacity="{hop}" stroke-linecap="round"/>'
        + f'<path d="M 18.8 27.0 C 18.4 29.4 17.6 31.4 16.4 33.2" fill="none" stroke="{gr}" stroke-width="1.0" stroke-opacity="{gop}" stroke-linecap="round"/>'
        + f'<line x1="13.2" y1="35.6" x2="31.8" y2="35.6" stroke="{dt}" stroke-width="1.2"/>'
    )
    return _svg(body, p["defs"])


# =============================================================================
# 3. MINIMAL (Minimalist Modern)
# Ultra-clean flat geometric silhouettes, balanced proportions, subtle inner
# negative-space cuts. White #F8FAFC / #1E293B; Charcoal #111827 / #E2E8F0.
# =============================================================================

def _minimal_palette(color: str) -> dict[str, str]:
    if color == "w":
        return {
            "fill": "#F8FAFC",
            "stroke": "#1E293B",
            "cut": "#1E293B",
            "sw": "1.75",
        }
    return {
        "fill": "#111827",
        "stroke": "#E2E8F0",
        "cut": "#E2E8F0",
        "sw": "1.45",
    }


def _minimal_piece(color: str, kind: str) -> str:
    p = _minimal_palette(color)
    f, st, cut, sw = p["fill"], p["stroke"], p["cut"], p["sw"]

    if kind == "K":
        cross_b = (
            f'<path d="M 22.5 5.8 L 22.5 13.0 M 19.0 8.8 L 26.0 8.8" fill="none" stroke="{st}" stroke-width="3.6" stroke-linecap="round"/>'
            f'<path d="M 22.5 5.8 L 22.5 13.0 M 19.0 8.8 L 26.0 8.8" fill="none" stroke="{f}" stroke-width="1.8" stroke-linecap="round"/>'
            if color == "b"
            else f'<path d="M 22.5 5.8 L 22.5 13.0 M 19.0 8.8 L 26.0 8.8" fill="none" stroke="{st}" stroke-width="2.4" stroke-linecap="round"/>'
        )
        body = (
            cross_b
            + f'<path d="M 12.0 16.2 L 22.5 13.4 L 33.0 16.2 L 29.6 32.0 L 15.4 32.0 Z" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="22.5" y1="16.8" x2="22.5" y2="28.6" stroke="{cut}" stroke-width="1.5" stroke-linecap="round"/>'
            + f'<rect x="11.2" y="34.2" width="22.6" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        )
        return _svg(body)

    if kind == "Q":
        crown = "M 14.5 32.0 L 10.0 14.8 L 17.0 22.2 L 22.5 12.2 L 28.0 22.2 L 35.0 14.8 L 30.5 32.0 Z"
        body = (
            f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<circle cx="10.0" cy="11.6" r="1.9" fill="{f}" stroke="{st}" stroke-width="1.5"/>'
            + f'<circle cx="22.5" cy="9.0" r="2.1" fill="{f}" stroke="{st}" stroke-width="1.5"/>'
            + f'<circle cx="35.0" cy="11.6" r="1.9" fill="{f}" stroke="{st}" stroke-width="1.5"/>'
            + f'<line x1="16.5" y1="28.2" x2="28.5" y2="28.2" stroke="{cut}" stroke-width="1.4" stroke-linecap="round"/>'
            + f'<rect x="11.2" y="34.2" width="22.6" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        )
        return _svg(body)

    if kind == "R":
        tower = (
            "M 12.2 11.5 L 16.8 11.5 L 16.8 15.2 L 20.2 15.2 L 20.2 11.5 "
            "L 24.8 11.5 L 24.8 15.2 L 28.2 15.2 L 28.2 11.5 L 32.8 11.5 "
            "L 32.8 19.2 L 29.6 21.4 L 30.6 32.2 L 14.4 32.2 L 15.4 21.4 L 12.2 19.2 Z"
        )
        body = (
            f'<path d="{tower}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="15.8" y1="21.4" x2="29.2" y2="21.4" stroke="{cut}" stroke-width="1.4"/>'
            + f'<rect x="11.6" y="34.2" width="21.8" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        )
        return _svg(body)

    if kind == "B":
        mitre = "M 22.5 11.8 C 16.0 16.2 14.5 24.5 16.2 32.0 L 28.8 32.0 C 30.5 24.5 29.0 16.2 22.5 11.8 Z"
        body = (
            f'<circle cx="22.5" cy="8.5" r="2.2" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
            + f'<path d="{mitre}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="26.5" y1="16.2" x2="20.6" y2="23.2" stroke="{cut}" stroke-width="1.75" stroke-linecap="round"/>'
            + f'<rect x="11.6" y="34.2" width="21.8" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        )
        return _svg(body)

    if kind == "N":
        horse = (
            "M 13.6 32.2 L 32.2 32.2 C 32.2 21.2 29.8 13.4 23.4 10.2 "
            "L 20.6 8.2 L 19.4 11.4 L 10.2 20.4 L 12.2 24.2 L 19.4 21.4 "
            "L 18.8 25.0 Z"
        )
        body = (
            f'<path d="{horse}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<circle cx="17.4" cy="16.4" r="1.35" fill="{cut}"/>'
            + f'<path d="M 24.5 14.2 C 28.0 17.5 29.2 23.0 29.2 29.2" fill="none" stroke="{cut}" stroke-width="1.35" stroke-linecap="round"/>'
            + f'<rect x="11.6" y="34.2" width="21.8" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        )
        return _svg(body)

    # Pawn
    body = (
        f'<path d="M 18.6 22.2 L 14.0 32.2 L 31.0 32.2 L 26.4 22.2 Z" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
        + f'<circle cx="22.5" cy="15.2" r="5.4" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        + f'<rect x="12.4" y="34.2" width="20.2" height="5.0" rx="2.0" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
    )
    return _svg(body)


# =============================================================================
# 4. EDITORIAL (Editorial Ink)
# Classic chess book / diagram-inspired refined silhouettes with crisp
# double-line collars, ivory white & deep obsidian black with fine silver/ivory
# engraving lines.
# =============================================================================

def _editorial_palette(color: str) -> dict[str, str]:
    if color == "w":
        defs = _lin_grad("eg", [("0%", "#FEFDF9"), ("100%", "#F1EAE0")], x1="0%", y1="0%", x2="100%", y2="100%")
        return {
            "defs": defs,
            "fill": "url(#eg)",
            "stroke": "#161618",
            "engrave": "#161618",
            "halo": "none",
            "eye": "#161618",
        }
    defs = _lin_grad("eg", [("0%", "#23252B"), ("60%", "#14161A"), ("100%", "#0B0C0F")], x1="0%", y1="0%", x2="100%", y2="100%")
    return {
        "defs": defs,
        "fill": "url(#eg)",
        "stroke": "#090A0C",
        "engrave": "#EAE4D8",
        "halo": "#EAE4D8",
        "eye": "#F3EFE6",
    }


def _editorial_piece(color: str, kind: str) -> str:
    p = _editorial_palette(color)
    f, st, eg = p["fill"], p["stroke"], p["engrave"]
    sw = "1.45"
    halo = lambda d: (
        f'<path d="{d}" fill="none" stroke="{p["halo"]}" stroke-width="2.7" stroke-opacity="0.52" stroke-linejoin="round" stroke-linecap="round"/>'
        if color == "b" else ""
    )

    if kind == "K":
        crown = (
            "M 22.5 14.0 C 18.8 11.2 12.2 13.8 11.6 19.2 C 11.1 23.6 14.2 26.8 15.2 29.8 "
            "L 29.8 29.8 C 30.8 26.8 33.9 23.6 33.4 19.2 C 32.8 13.8 26.2 11.2 22.5 14.0 Z"
        )
        base = "M 13.5 29.8 L 31.5 29.8 L 32.4 33.4 L 34.8 36.2 L 34.8 39.4 L 10.2 39.4 L 10.2 36.2 L 12.6 33.4 Z"
        body = (
            halo(crown) + halo(base)
            + (f'<path d="M 22.5 5.2 L 22.5 13.4 M 19.2 8.2 L 25.8 8.2" fill="none" stroke="{p["halo"]}" stroke-width="3.4" stroke-opacity="0.52" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="M 22.5 5.2 L 22.5 13.4 M 19.2 8.2 L 25.8 8.2" fill="none" stroke="{st}" stroke-width="2.0" stroke-linecap="round"/>'
            + (f'<path d="M 22.5 5.8 L 22.5 12.6 M 19.7 8.2 L 25.3 8.2" fill="none" stroke="{eg}" stroke-width="0.85" stroke-linecap="round"/>' if color == "b" else "")
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 22.5 14.8 L 22.5 29.2" fill="none" stroke="{eg}" stroke-width="1.15"/>'
            + f'<path d="M 15.6 16.8 C 17.8 15.4 20.0 16.0 21.0 18.0" fill="none" stroke="{eg}" stroke-width="0.95" stroke-linecap="round"/>'
            + f'<path d="M 29.4 16.8 C 27.2 15.4 25.0 16.0 24.0 18.0" fill="none" stroke="{eg}" stroke-width="0.95" stroke-linecap="round"/>'
            + f'<path d="{base}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            # Double-line editorial collar
            + f'<line x1="14.2" y1="31.4" x2="30.8" y2="31.4" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="13.2" y1="33.6" x2="31.8" y2="33.6" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="11.4" y1="36.6" x2="33.6" y2="36.6" stroke="{eg}" stroke-width="1.0"/>'
        )
        return _svg(body, p["defs"])

    if kind == "Q":
        crown = (
            "M 14.0 30.0 L 8.8 14.2 L 14.2 22.6 L 16.0 11.6 L 19.6 21.8 "
            "L 22.5 10.6 L 25.4 21.8 L 29.0 11.6 L 30.8 22.6 L 36.2 14.2 L 31.0 30.0 Z"
        )
        base = "M 13.5 30.0 L 31.5 30.0 L 32.4 33.4 L 34.8 36.2 L 34.8 39.4 L 10.2 39.4 L 10.2 36.2 L 12.6 33.4 Z"
        pearls = [(8.6, 13.0, 1.8), (15.9, 10.3, 1.9), (22.5, 9.0, 2.0), (29.1, 10.3, 1.9), (36.4, 13.0, 1.8)]
        p_halo = "".join(f'<circle cx="{cx}" cy="{cy}" r="{r + 0.75}" fill="{p["halo"]}" fill-opacity="0.52"/>' for cx, cy, r in pearls) if color == "b" else ""
        p_svg = "".join(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{f}" stroke="{st}" stroke-width="1.3"/>' for cx, cy, r in pearls)
        body = (
            halo(crown) + halo(base) + p_halo
            + f'<path d="{crown}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + p_svg
            + f'<path d="M 15.6 26.8 C 19.8 25.8 25.2 25.8 29.4 26.8" fill="none" stroke="{eg}" stroke-width="1.0"/>'
            + f'<path d="{base}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="14.2" y1="31.5" x2="30.8" y2="31.5" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="13.2" y1="33.7" x2="31.8" y2="33.7" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="11.4" y1="36.6" x2="33.6" y2="36.6" stroke="{eg}" stroke-width="1.0"/>'
        )
        return _svg(body, p["defs"])

    if kind == "R":
        tower = (
            "M 11.8 11.2 L 16.4 11.2 L 16.4 14.4 L 19.9 14.4 L 19.9 11.2 "
            "L 25.1 11.2 L 25.1 14.4 L 28.6 14.4 L 28.6 11.2 L 33.2 11.2 "
            "L 33.2 18.0 L 29.8 20.5 L 30.4 30.8 L 32.4 33.4 L 34.4 36.2 "
            "L 34.4 39.4 L 10.6 39.4 L 10.6 36.2 L 12.6 33.4 L 14.6 30.8 "
            "L 15.2 20.5 L 11.8 18.0 Z"
        )
        body = (
            halo(tower)
            + f'<path d="{tower}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="12.6" y1="17.8" x2="32.4" y2="17.8" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="15.4" y1="20.6" x2="29.6" y2="20.6" stroke="{eg}" stroke-width="1.05"/>'
            # Subtle masonry engraving lines
            + f'<line x1="15.2" y1="25.6" x2="29.8" y2="25.6" stroke="{eg}" stroke-width="0.9" stroke-opacity="0.75"/>'
            + f'<line x1="22.5" y1="20.6" x2="22.5" y2="25.6" stroke="{eg}" stroke-width="0.9" stroke-opacity="0.75"/>'
            # Double-line collar + plinth
            + f'<line x1="14.4" y1="31.0" x2="30.6" y2="31.0" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="13.2" y1="33.6" x2="31.8" y2="33.6" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="11.6" y1="36.6" x2="33.4" y2="36.6" stroke="{eg}" stroke-width="1.0"/>'
        )
        return _svg(body, p["defs"])

    if kind == "B":
        mitre = (
            "M 22.5 11.4 C 16.4 15.0 14.2 21.4 16.4 27.2 L 15.2 30.4 L 29.8 30.4 "
            "L 28.6 27.2 C 30.8 21.4 28.6 15.0 22.5 11.4 Z"
        )
        base = "M 14.2 30.4 L 30.8 30.4 L 32.0 33.6 L 34.4 36.2 L 34.4 39.4 L 10.6 39.4 L 10.6 36.2 L 13.0 33.6 Z"
        body = (
            halo(mitre) + halo(base)
            + (f'<circle cx="22.5" cy="8.4" r="3.1" fill="{p["halo"]}" fill-opacity="0.52"/>' if color == "b" else "")
            + f'<circle cx="22.5" cy="8.4" r="2.2" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
            + f'<path d="{mitre}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<path d="M 22.5 16.2 L 22.5 23.0 M 19.4 19.6 L 25.6 19.6" fill="none" stroke="{eg}" stroke-width="1.35" stroke-linecap="round"/>'
            + f'<path d="M 16.6 27.2 C 19.8 26.2 25.2 26.2 28.4 27.2" fill="none" stroke="{eg}" stroke-width="1.0"/>'
            + f'<path d="{base}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<line x1="14.6" y1="31.8" x2="30.4" y2="31.8" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="13.4" y1="33.8" x2="31.6" y2="33.8" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="11.8" y1="36.6" x2="33.2" y2="36.6" stroke="{eg}" stroke-width="1.0"/>'
        )
        return _svg(body, p["defs"])

    if kind == "N":
        horse = (
            "M 11.2 39.4 L 34.2 39.4 L 34.2 36.0 L 32.8 33.4 "
            "C 33.6 23.6 31.8 14.8 25.0 11.0 L 22.6 7.4 L 20.0 10.4 "
            "C 16.0 11.6 12.2 15.8 9.8 21.4 C 9.1 23.1 10.2 25.0 12.0 24.8 "
            "L 15.4 24.0 C 17.0 23.6 18.4 22.6 19.4 21.6 "
            "C 19.0 25.8 15.6 29.0 12.8 33.4 L 11.2 36.0 Z"
        )
        body = (
            halo(horse)
            + f'<path d="{horse}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
            + f'<circle cx="16.4" cy="16.2" r="1.25" fill="{p["eye"]}"/>'
            + f'<path d="M 12.0 22.4 L 13.4 21.4" fill="none" stroke="{eg}" stroke-width="1.15" stroke-linecap="round"/>'
            + f'<path d="M 24.8 12.6 C 29.4 16.0 31.0 23.4 30.8 32.0" fill="none" stroke="{eg}" stroke-width="1.15" stroke-linecap="round"/>'
            + f'<path d="M 23.2 15.4 C 26.8 18.4 28.0 24.0 28.0 31.2" fill="none" stroke="{eg}" stroke-width="0.9" stroke-opacity="0.75" stroke-linecap="round"/>'
            + f'<line x1="13.0" y1="33.8" x2="32.4" y2="33.8" stroke="{eg}" stroke-width="1.05"/>'
            + f'<line x1="12.0" y1="36.4" x2="33.4" y2="36.4" stroke="{eg}" stroke-width="1.0"/>'
        )
        return _svg(body, p["defs"])

    # Pawn (editorial)
    stem = (
        "M 18.4 22.2 C 17.8 26.6 15.6 30.2 13.2 33.4 L 11.6 36.2 L 11.6 39.4 "
        "L 33.4 39.4 L 33.4 36.2 L 31.8 33.4 C 29.4 30.2 27.2 26.6 26.6 22.2 Z"
    )
    body = (
        halo(stem)
        + (f'<circle cx="22.5" cy="15.2" r="6.0" fill="{p["halo"]}" fill-opacity="0.52"/>' if color == "b" else "")
        + f'<path d="{stem}" fill="{f}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round"/>'
        + f'<rect x="15.6" y="20.4" width="13.8" height="2.8" rx="1.2" fill="{f}" stroke="{st}" stroke-width="1.4"/>'
        + f'<circle cx="22.5" cy="15.2" r="5.2" fill="{f}" stroke="{st}" stroke-width="{sw}"/>'
        + f'<line x1="13.8" y1="33.6" x2="31.2" y2="33.6" stroke="{eg}" stroke-width="1.05"/>'
        + f'<line x1="12.6" y1="36.4" x2="32.4" y2="36.4" stroke="{eg}" stroke-width="1.0"/>'
    )
    return _svg(body, p["defs"])


GENERATORS: dict[str, Callable[[str, str], str]] = {
    "neo": _neo_piece,
    "wood": _wood_piece,
    "minimal": _minimal_piece,
    "editorial": _editorial_piece,
}


def generate_all(output_root: Path = PIECES_ROOT) -> list[Path]:
    written: list[Path] = []
    for set_id, fn in GENERATORS.items():
        set_dir = output_root / set_id
        set_dir.mkdir(parents=True, exist_ok=True)
        for color in ("w", "b"):
            for kind in ("K", "Q", "R", "B", "N", "P"):
                path = set_dir / f"{color}{kind}.svg"
                path.write_text(fn(color, kind), encoding="utf-8")
                written.append(path)
    return written


def main() -> None:
    files = generate_all()
    print(f"Generated {len(files)} SVG files across {len(GENERATORS)} piece sets.")


if __name__ == "__main__":
    main()
