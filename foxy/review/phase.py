"""Detecção de fase da partida e contexto posicional (sem Qt)."""
from __future__ import annotations
from enum import Enum
import chess

# Valores simplificados (escala de peões) para cálculo de fase (sem reis e peões)
_PHASE_WEIGHT = {
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}

# Casas iniciais das peças menores para detectar desenvolvimento na abertura
_WHITE_START_MINORS = (chess.B1, chess.G1, chess.C1, chess.F1)
_BLACK_START_MINORS = (chess.B8, chess.G8, chess.C8, chess.F8)


class GamePhase(str, Enum):
    ABERTURA = "abertura"
    MEIO_JOGO = "meio_jogo"
    FINAL = "final"


class PositionContext(str, Enum):
    VANTAGEM_DECISIVA = "vantagem_decisiva"
    VANTAGEM = "vantagem"
    IGUALDADE = "igualdade"
    DESVANTAGEM = "desvantagem"
    DESESPERO = "desespero"


PHASE_LABEL: dict[GamePhase, str] = {
    GamePhase.ABERTURA: "abertura",
    GamePhase.MEIO_JOGO: "meio-jogo",
    GamePhase.FINAL: "final",
}

PHASE_IN_LABEL: dict[GamePhase, str] = {
    GamePhase.ABERTURA: "na abertura",
    GamePhase.MEIO_JOGO: "no meio-jogo",
    GamePhase.FINAL: "no final",
}


def non_pawn_material(board: chess.Board, color: chess.Color) -> int:
    """Soma o material sem peões e sem rei para `color` (escala N=3, B=3, R=5, Q=9)."""
    total = 0
    for pt, weight in _PHASE_WEIGHT.items():
        total += weight * len(board.pieces(pt, color))
    return total


def detect_game_phase(board: chess.Board, ply: int, in_book: bool = False) -> GamePhase:
    """Classifica a posição em abertura, meio-jogo ou final."""
    w_npm = non_pawn_material(board, chess.WHITE)
    b_npm = non_pawn_material(board, chess.BLACK)
    total_npm = w_npm + b_npm
    queens = len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK))

    # Final: sem damas com pouco material, ou material reduzido no tabuleiro
    if (queens == 0 and (total_npm <= 20 or (w_npm <= 10 and b_npm <= 10))) or total_npm <= 16:
        return GamePhase.FINAL
    if queens <= 1 and total_npm <= 18:
        return GamePhase.FINAL

    # Abertura: no livro ECO ou primeiros lances com peças ainda por desenvolver
    if in_book:
        return GamePhase.ABERTURA
    if ply <= 18:
        undeveloped = 0
        for sq in _WHITE_START_MINORS:
            p = board.piece_at(sq)
            if p and p.color == chess.WHITE and p.piece_type in (chess.KNIGHT, chess.BISHOP):
                undeveloped += 1
        for sq in _BLACK_START_MINORS:
            p = board.piece_at(sq)
            if p and p.color == chess.BLACK and p.piece_type in (chess.KNIGHT, chess.BISHOP):
                undeveloped += 1
        if undeveloped >= 3 or (ply <= 14 and total_npm >= 52):
            return GamePhase.ABERTURA

    return GamePhase.MEIO_JOGO


def classify_position_context(wp: float, mate_for_mover: int | None = None) -> PositionContext:
    """Enquadra o contexto estratégico do lance pela probabilidade de vitória do jogador."""
    if mate_for_mover is not None:
        return PositionContext.VANTAGEM_DECISIVA if mate_for_mover > 0 else PositionContext.DESESPERO
    if wp >= 0.82:
        return PositionContext.VANTAGEM_DECISIVA
    if wp >= 0.62:
        return PositionContext.VANTAGEM
    if wp >= 0.38:
        return PositionContext.IGUALDADE
    if wp >= 0.18:
        return PositionContext.DESVANTAGEM
    return PositionContext.DESESPERO


def king_zone_squares(king_sq: int) -> chess.SquareSet:
    """Casa do rei e casas adjacentes (zona imediata do rei)."""
    zone = chess.BB_KING_ATTACKS[king_sq] | chess.BB_SQUARES[king_sq]
    return chess.SquareSet(zone)


def king_zone_pressure(board: chess.Board, defender: chess.Color) -> int:
    """Conta peças atacantes do adversário que incidem sobre a zona do rei de `defender`."""
    ksq = board.king(defender)
    if ksq is None:
        return 0
    attacker = not defender
    zone = king_zone_squares(ksq)
    attackers_bb = 0
    for sq in zone:
        attackers_bb |= int(board.attackers(attacker, sq))
    # Remove o rei atacante (raramente indica ataque tático direto no meio-jogo)
    att_king = board.king(attacker)
    if att_king is not None:
        attackers_bb &= ~chess.BB_SQUARES[att_king]
    return chess.popcount(attackers_bb)
