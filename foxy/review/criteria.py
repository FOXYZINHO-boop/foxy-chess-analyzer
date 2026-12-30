"""Critérios e limiares configuráveis para classificação de lances (sem Qt).

Nota: os critérios abaixo são próprios do Foxy Chess Analyzer, baseados em
probabilidade de vitória (Expected Points), diferença para o melhor lance,
MultiPV, análise de sacrifício com SEE corrigido + validação na PV do Stockfish
e fase da partida. Não reproduzem o algoritmo proprietário do Chess.com.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

from ..i18n import t


class MoveClass(str, Enum):
    BRILHANTE = "brilhante"
    OTIMO = "otimo"
    MELHOR = "melhor"
    EXCELENTE = "excelente"
    BOM = "bom"
    LIVRO = "livro"
    IMPRECISAO = "imprecisao"
    ERRO = "erro"
    PERDIDO = "perdido"
    ERRO_GRAVE = "erro_grave"


# código -> (rótulo padrão, símbolo curto, cor hex)
CLASS_META: dict[MoveClass, tuple[str, str, str]] = {
    MoveClass.BRILHANTE: ("Brilhante", "!!", "#1baca6"),
    MoveClass.OTIMO: ("Ótimo", "!", "#5c8bb0"),
    MoveClass.MELHOR: ("Melhor", "★", "#96bc4b"),
    MoveClass.EXCELENTE: ("Excelente", "✓", "#81b64c"),
    MoveClass.BOM: ("Bom", "•", "#96af8b"),
    MoveClass.LIVRO: ("Livro", "B", "#a88865"),
    MoveClass.IMPRECISAO: ("Imprecisão", "?!", "#f7c631"),
    MoveClass.ERRO: ("Erro", "?", "#e6912c"),
    MoveClass.PERDIDO: ("Perdido", "×", "#db6e35"),
    MoveClass.ERRO_GRAVE: ("Erro grave", "??", "#ca3431"),
}

CLASS_I18N_KEYS: dict[MoveClass, str] = {
    mc: f"move_class.{mc.value}" for mc in MoveClass
}


def class_label(mc: MoveClass) -> str:
    """Return the localized display label for a MoveClass."""
    return t(CLASS_I18N_KEYS[mc])


def class_meta(mc: MoveClass) -> tuple[str, str, str]:
    """Return `(localized_label, short_symbol, hex_color)` for a MoveClass."""
    _, sym, col = CLASS_META[mc]
    return class_label(mc), sym, col

CLASS_ORDER: tuple[MoveClass, ...] = (
    MoveClass.BRILHANTE,
    MoveClass.OTIMO,
    MoveClass.MELHOR,
    MoveClass.EXCELENTE,
    MoveClass.BOM,
    MoveClass.LIVRO,
    MoveClass.IMPRECISAO,
    MoveClass.ERRO,
    MoveClass.PERDIDO,
    MoveClass.ERRO_GRAVE,
)

BAD_CLASSES: frozenset[MoveClass] = frozenset({
    MoveClass.IMPRECISAO,
    MoveClass.ERRO,
    MoveClass.PERDIDO,
    MoveClass.ERRO_GRAVE,
})


@dataclass
class ReviewCriteria:
    """Limiares de classificação baseados em perda de pontos esperados (Expected Points, 0..1).

    Faixas padrão:
      Melhor <= 0.002 (ou lance #1 do motor)
      Excelente <= 0.020
      Bom <= 0.050
      Imprecisão <= 0.100
      Erro <= 0.200
      Erro grave > 0.200
    """
    best_max_wp_loss: float = 0.002
    excellent_max_wp_loss: float = 0.020
    good_max_wp_loss: float = 0.050
    inaccuracy_max_wp_loss: float = 0.100
    mistake_max_wp_loss: float = 0.200

    # Lance único / crítico (Ótimo !): diferença mínima de win_prob entre 1ª e 2ª linha do MultiPV
    great_only_move_gap: float = 0.12
    great_defensive_gap: float = 0.09          # final ou recurso defensivo único (2ª linha <= 0.35)
    great_max_wp_loss: float = 0.012
    great_min_wp_after: float = 0.42           # não premiar em posição já perdida
    great_max_wp_before: float = 0.92          # mantido por compatibilidade
    great_max_wp_second: float = 0.80          # não premiar se a 2ª opção já vence folgado

    # Brilhante (!!): raro e merecido — sacrifício genuíno (SEE + contra-captura + PV) + criticidade
    brilliant_max_wp_loss: float = 0.015       # lance precisa ser ótimo/quase melhor (nunca inferior a calma)
    brilliant_max_wp_loss_low_elo: float = 0.025   # pequena margem extra para Elo < 1600
    brilliant_max_wp_loss_high_elo: float = 0.010  # mais rigoroso para Elo >= 1800
    brilliant_min_wp_after: float = 0.45       # permite igualdade salvadora ou vantagem
    brilliant_max_wp_before: float = 0.85      # não premiar se já estava esmagadoramente ganho sem o sacrifício
    brilliant_min_sac_cp: int = 180            # qualidade (180-200), peça por peão (200) ou peça inteira
    brilliant_piece_for_pawns_min_cp: int = 100   # peça menor/maior por 2 peões (ex.: 10. Nxb5!! na Opera Game)
    brilliant_min_gap: float = 0.07            # exclusividade mínima frente à melhor alternativa calma
    brilliant_min_gap_accepted_winning: float = 0.04  # aceito na PV mantendo déficit >= 180cp e wp_after >= 0.60
    brilliant_min_gap_piece_for_pawns: float = 0.14   # peça por 2 peões exige exclusividade alta frente à linha calma
    brilliant_min_gap_declined: float = 0.10   # sacrifício recusado ("peça envenenada") exige maior criticidade
    brilliant_passive_preexisting_min_gap: float = 0.12  # peça já ameaçada antes exige contragolpe único

    # Oportunidade perdida (Perdido ×): desperdiçou ganho claro ou mate, mas posição ainda jogável (>= 0.44)
    missed_min_best_wp: float = 0.72
    missed_min_wp_loss: float = 0.12
    missed_min_after_wp: float = 0.44

    # Livro: profundidade máxima de ply considerada para livro (além da base ECO)
    max_book_ply: int = 24
    book_max_wp_loss: float = 0.08

    # Momentos decisivos
    key_moment_min_swing: float = 0.14
    max_key_moments: int = 8
