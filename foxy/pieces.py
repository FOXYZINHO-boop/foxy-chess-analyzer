"""Catalogo de conjuntos de pecas SVG (sem dependencias Qt)."""
from __future__ import annotations

from pathlib import Path
from typing import Final

from .paths import app_root

DEFAULT_PIECE_SET: Final[str] = "cburnett"

PIECE_KEYS: Final[tuple[str, ...]] = (
    "wK",
    "wQ",
    "wR",
    "wB",
    "wN",
    "wP",
    "bK",
    "bQ",
    "bR",
    "bB",
    "bN",
    "bP",
)

# Ordem exibida na UI: id -> chave i18n
PIECE_SETS: Final[dict[str, str]] = {
    "cburnett": "piece_set.cburnett",
    "neo": "piece_set.neo",
    "wood": "piece_set.wood",
    "minimal": "piece_set.minimal",
    "editorial": "piece_set.editorial",
}


def _pieces_root() -> Path:
    return app_root() / "assets" / "pieces"


def list_piece_sets() -> list[str]:
    """Retorna os IDs dos conjuntos de pecas disponiveis na ordem canonica."""
    return list(PIECE_SETS.keys())


def is_valid_piece_set(set_id: str) -> bool:
    """Verifica se o conjunto existe no catalogo e contem todos os 12 SVGs."""
    if not isinstance(set_id, str) or set_id not in PIECE_SETS:
        return False
    folder = _pieces_root() / set_id
    if not folder.is_dir():
        return False
    return all((folder / f"{key}.svg").is_file() for key in PIECE_KEYS)


def piece_set_dir(set_id: str) -> Path:
    """Retorna o diretorio do conjunto solicitado, com fallback para cburnett."""
    if is_valid_piece_set(set_id):
        return _pieces_root() / set_id
    return _pieces_root() / DEFAULT_PIECE_SET
