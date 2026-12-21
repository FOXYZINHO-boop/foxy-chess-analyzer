"""Conversões de avaliação: probabilidade de vitória, texto e fração da barra."""
from __future__ import annotations
import math
from typing import Optional

MATE_CP = 10000


def win_prob(cp: float) -> float:
    """Probabilidade de vitória das brancas (0..1) a partir de centipeões (fórmula do Lichess)."""
    return 1.0 / (1.0 + math.exp(-0.00368208 * max(-MATE_CP, min(MATE_CP, cp))))


def to_cp(cp: Optional[int], mate: Optional[int]) -> int:
    """Centipeões equivalentes (mates viram ±10000 menos a distância)."""
    if mate is not None:
        if mate == 0:
            return 0
        return (MATE_CP - abs(mate)) * (1 if mate > 0 else -1)
    return cp or 0


def bar_fraction(cp: Optional[int], mate: Optional[int]) -> float:
    """Fração branca da barra (0..1). Mates preenchem totalmente."""
    if mate is not None and mate != 0:
        return 1.0 if mate > 0 else 0.0
    return win_prob(cp or 0)


def format_score(cp: Optional[int], mate: Optional[int]) -> str:
    if mate is not None:
        return f"M{abs(mate)}" if mate > 0 else f"-M{abs(mate)}"
    v = (cp or 0) / 100
    return f"{v:+.2f}"
