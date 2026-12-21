"""Curated chessboard color themes (Qt-free)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

RGBA = Tuple[int, int, int, int]

DEFAULT_BOARD_THEME = "classic"


@dataclass(frozen=True)
class BoardTheme:
    id: str
    label_key: str
    light: str
    dark: str
    coord_on_light: str
    coord_on_dark: str
    last_move_rgba: RGBA
    select_rgba: RGBA


BOARD_THEMES: Dict[str, BoardTheme] = {
    "classic": BoardTheme(
        id="classic",
        label_key="board_theme.classic",
        light="#d8d2c5",
        dark="#8a6f56",
        coord_on_light="#6e5641",
        coord_on_dark="#e6dfd2",
        last_move_rgba=(244, 211, 94, 115),
        select_rgba=(244, 211, 94, 150),
    ),
    "green": BoardTheme(
        id="green",
        label_key="board_theme.green",
        light="#eeeed2",
        dark="#769656",
        coord_on_light="#5d7941",
        coord_on_dark="#eeeed2",
        last_move_rgba=(246, 246, 105, 130),
        select_rgba=(246, 246, 105, 165),
    ),
    "slate": BoardTheme(
        id="slate",
        label_key="board_theme.slate",
        light="#dee3e6",
        dark="#6b8299",
        coord_on_light="#4c637a",
        coord_on_dark="#dee3e6",
        last_move_rgba=(125, 211, 252, 115),
        select_rgba=(56, 189, 248, 150),
    ),
    "walnut": BoardTheme(
        id="walnut",
        label_key="board_theme.walnut",
        light="#c9b396",
        dark="#6b4c35",
        coord_on_light="#583c28",
        coord_on_dark="#dfd0bc",
        last_move_rgba=(245, 158, 11, 115),
        select_rgba=(245, 158, 11, 150),
    ),
    "obsidian": BoardTheme(
        id="obsidian",
        label_key="board_theme.obsidian",
        light="#4b5563",
        dark="#262e3d",
        coord_on_light="#e5e7eb",
        coord_on_dark="#9ca3af",
        last_move_rgba=(245, 158, 11, 110),
        select_rgba=(245, 158, 11, 150),
    ),
}


def is_valid_board_theme(theme_id: str) -> bool:
    return theme_id in BOARD_THEMES


def list_board_themes() -> List[BoardTheme]:
    return list(BOARD_THEMES.values())


def get_board_theme(theme_id: Optional[str]) -> BoardTheme:
    if theme_id and theme_id in BOARD_THEMES:
        return BOARD_THEMES[theme_id]
    return BOARD_THEMES[DEFAULT_BOARD_THEME]
