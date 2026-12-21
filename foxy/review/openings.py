"""Identificação de aberturas com base ECO (lichess-org/chess-openings, CC0)."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import chess
from ..paths import app_root


@dataclass(frozen=True)
class OpeningMatch:
    eco: str
    name: str
    last_book_ply: int  # 1-based ply da última posição reconhecida no livro


class OpeningBook:
    def __init__(self, path: Optional[Path] = None):
        self._by_epd: Dict[str, Tuple[str, str]] = {}
        p = path or (app_root() / "assets" / "openings" / "eco.tsv")
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                parts = line.split("\t")
                if len(parts) >= 3:
                    self._by_epd[parts[2]] = (parts[0], parts[1])

    def __len__(self) -> int:
        return len(self._by_epd)

    def lookup(self, board: chess.Board) -> Optional[Tuple[str, str]]:
        return self._by_epd.get(board.epd())

    def identify(self, boards: List[chess.Board]) -> Optional[OpeningMatch]:
        """Retorna a abertura mais profunda alcançada a partir da posição inicial."""
        if not boards or not self._by_epd:
            return None
        if boards[0].epd() != chess.Board().epd():
            return None
        match: Optional[OpeningMatch] = None
        for ply in range(1, len(boards)):
            found = self._by_epd.get(boards[ply].epd())
            if found is not None:
                match = OpeningMatch(found[0], found[1], ply)
        return match


_BOOK: Optional[OpeningBook] = None


def default_opening_book() -> OpeningBook:
    global _BOOK
    if _BOOK is None:
        _BOOK = OpeningBook()
    return _BOOK
