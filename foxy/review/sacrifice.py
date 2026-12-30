"""Análise rigorosa de SEE (Static Exchange Evaluation) e sacrifícios genuínos (sem Qt).

Separa sacrifício intencional real de:
- trocas equivalentes e recapturas triviais;
- tensão pré-existente / peças já penduradas antes do lance;
- contra-ataques mútuos (onde o jogador tem contra-captura equivalente imediata em outra casa);
- lances em posições onde a PV do Stockfish não confirma compensação ou aceitação.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional, Tuple
import chess
from ..engine import PositionAnalysis
from .phase import king_zone_pressure

PIECE_VAL = {
    chess.PAWN: 100,
    chess.KNIGHT: 300,
    chess.BISHOP: 320,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}

PIECE_NAME = {
    chess.PAWN: "peão",
    chess.KNIGHT: "cavalo",
    chess.BISHOP: "bispo",
    chess.ROOK: "torre",
    chess.QUEEN: "dama",
    chess.KING: "rei",
}


def material_balance(board: chess.Board, color: chess.Color) -> int:
    """Saldo material (em centipeões) do ponto de vista de `color`."""
    total = 0
    for pt, val in PIECE_VAL.items():
        if val:
            total += val * (len(board.pieces(pt, color)) - len(board.pieces(pt, not color)))
    return total


def _attacker_sort_key(board: chess.Board, move: chess.Move) -> Tuple[int, int]:
    p = board.piece_at(move.from_square)
    val = (PIECE_VAL[p.piece_type] or 10000) if p else 10000
    promo_pref = 0 if move.promotion == chess.QUEEN else 1
    return (val, promo_pref)


def static_exchange_eval(board: chess.Board, sq: int) -> int:
    """SEE (Static Exchange Evaluation) do ponto de vista do lado a jogar em `board`, na casa `sq`.

    Simula capturas/recapturas legais na casa `sq` sempre escolhendo o atacante mais barato
    e aplica retropropagação minimax correta: cada lado pode optar por parar a sequência (valor 0)
    ou capturar e enfrentar a resposta ótima do adversário (`max(0, cap_val - next_score)`).
    Retorna o ganho material ótimo (>= 0) que o lado a jogar pode obter em `sq`.
    """
    target = board.piece_at(sq)
    if target is None or target.color == board.turn:
        return 0
    b = board.copy(stack=False)
    cap_vals: List[int] = []
    while len(cap_vals) < 16:
        target = b.piece_at(sq)
        if target is None:
            break
        caps = [
            m for m in b.legal_moves
            if m.to_square == sq and (m.promotion is None or m.promotion == chess.QUEEN)
        ]
        if not caps:
            break
        best_cap = min(caps, key=lambda m: _attacker_sort_key(b, m))
        val = PIECE_VAL[target.piece_type] or 10000
        if best_cap.promotion == chess.QUEEN:
            val += PIECE_VAL[chess.QUEEN] - PIECE_VAL[chess.PAWN]
        cap_vals.append(val)
        b.push(best_cap)

    if not cap_vals:
        return 0
    score = 0
    for v in reversed(cap_vals):
        score = max(0, v - score)
    return score


def static_exchange_eval_move(board: chess.Board, move: chess.Move) -> int:
    """Ganho material líquido (pode ser negativo) via SEE de um lance de captura específico."""
    if board.is_en_passant(move):
        cap_val = PIECE_VAL[chess.PAWN]
    else:
        target = board.piece_at(move.to_square)
        cap_val = PIECE_VAL[target.piece_type] if target is not None else 0
    if move.promotion == chess.QUEEN:
        cap_val += PIECE_VAL[chess.QUEEN] - PIECE_VAL[chess.PAWN]
    if cap_val == 0:
        return 0
    after = board.copy(stack=False)
    after.push(move)
    if after.is_game_over():
        return cap_val
    return cap_val - static_exchange_eval(after, move.to_square)


def captured_value(board: chess.Board, move: chess.Move) -> int:
    """Valor em cp da peça capturada imediatamente por `move` (incluindo en passant)."""
    if board.is_en_passant(move):
        return PIECE_VAL[chess.PAWN]
    cap = board.piece_at(move.to_square)
    return PIECE_VAL[cap.piece_type] if cap is not None else 0


def _threat_see_if_opponent_moved(board: chess.Board, sq: int) -> int:
    """Estima quanto o adversário ganharia via SEE em `sq` se fosse a vez dele em `board`."""
    pc = board.piece_at(sq)
    if pc is None or pc.color != board.turn:
        return 0
    opp = not board.turn
    if not board.is_attacked_by(opp, sq):
        return 0
    if not board.is_check():
        b_opp = board.copy(stack=False)
        b_opp.turn = opp
        b_opp.ep_square = None
        return static_exchange_eval(b_opp, sq)
    # Em xeque, não podemos inverter a vez legalmente; usamos estimativa conservadora
    vval = PIECE_VAL[pc.piece_type]
    if not board.is_attacked_by(board.turn, sq):
        return vval
    min_att = min(
        (PIECE_VAL[board.piece_at(asq).piece_type] or 10000 for asq in board.attackers(opp, sq) if board.piece_at(asq)),
        default=10000,
    )
    return max(0, vval - min_att)


def is_trivial_recapture(
    board_before: chess.Board,
    move: chess.Move,
    prev_move: Optional[chess.Move],
    prev_captured_val: int,
) -> bool:
    """Retorna True se `move` é uma recaptura óbvia na mesma casa do lance anterior.

    Distingue recaptura automática (apenas uma recaptura sensata sem perder material)
    de situações onde há múltiplas recapturas válidas e escolher a correta é crítico.
    """
    if prev_move is None or prev_captured_val <= 0:
        return False
    if move.to_square != prev_move.to_square:
        return False
    if static_exchange_eval_move(board_before, move) < -50:
        return False

    # Conta recapturas sensatas (sem perder material no SEE) e identifica a(s) mais barata(s)
    sensible: List[Tuple[int, chess.Move]] = []
    for m in board_before.legal_moves:
        if m.to_square == prev_move.to_square and (m.promotion is None or m.promotion == chess.QUEEN):
            if static_exchange_eval_move(board_before, m) >= -50:
                pc = board_before.piece_at(m.from_square)
                pval = (PIECE_VAL[pc.piece_type] or 10000) if pc else 10000
                sensible.append((pval, m))
    if len(sensible) <= 1:
        return True
    min_val = min(v for v, _ in sensible)
    cheapest = [m for v, m in sensible if v == min_val]
    # Se há uma única recaptura mais barata e o jogador escolheu exatamente ela (ex.: Nxd4 vs Bxd4/Qxd4),
    # trata-se de recaptura óbvia/automática
    return len(cheapest) == 1 and cheapest[0] == move


def is_trivial_free_capture(board_before: chess.Board, move: chess.Move) -> bool:
    """Retorna True se `move` captura uma peça (>= 300) completamente pendurada (0 defensores)."""
    opp = not board_before.turn
    cap = board_before.piece_at(move.to_square)
    if cap is None or cap.color != opp or PIECE_VAL[cap.piece_type] < 300:
        return False
    if board_before.is_attacked_by(opp, move.to_square):
        return False
    after = board_before.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return False
    if static_exchange_eval(after, move.to_square) > 0:
        return False
    return True


@dataclass(frozen=True)
class SacrificeAnalysis:
    is_genuine: bool
    kind: str                                  # "nenhum", "ativo", "passivo", "qualidade"
    sacrificed_square: Optional[int] = None
    sacrificed_piece: Optional[chess.PieceType] = None
    gross_sac_cp: int = 0
    counter_capture_cp: int = 0
    net_sac_cp: int = 0
    preexisting_see_cp: int = 0
    pv_accepted: bool = False
    pv_min_material_delta: int = 0
    pv_end_material_delta: int = 0
    pv_compensation: str = ""                  # "mate", "ataque_rei", "ganho_tatico", "igualdade", "recusado", "compensacao"
    reason_rejected: str = ""


def _independent_counter_capture_cp(
    board_before: chess.Board,
    after: chess.Board,
    sac_sq: int,
    mover: chess.Color,
) -> int:
    """Calcula a melhor contra-captura independente disponível ao jogador se o oponente capturar `sac_sq`.

    Desconta apenas contra-capturas que JÁ existiam independentemente (tensão mútua / contra-ataque,
    como `12... b4` -> `13. gxf6 bxc3`), preservando sacrifícios de desvio/atração (como
    `Bxf7+! Kxf7 Qxd8`, onde `Qxd8` só se torna capturável PORQUE `Kxf7` desviou o defensor).
    """
    opp = not mover
    caps = [
        m for m in after.legal_moves
        if m.to_square == sac_sq and (m.promotion is None or m.promotion == chess.QUEEN)
    ]
    if not caps:
        return 0
    opp_cap = min(caps, key=lambda m: _attacker_sort_key(after, m))
    after_opp = after.copy(stack=False)
    after_opp.push(opp_cap)
    if after_opp.is_game_over():
        return 0

    # Estado de referência para medir se a contra-captura já existia sem o desvio de opp_cap
    if not after.is_check():
        ref_board = after.copy(stack=False)
        ref_board.turn = mover
        ref_board.ep_square = None
    else:
        ref_board = board_before

    best_independent = 0
    for osq, opc in after_opp.piece_map().items():
        # Só conta contra-ataque em peça menor/maior (>= 300), nunca um peão solto aleatório
        if osq == sac_sq or opc.color != opp or PIECE_VAL[opc.piece_type] < 300:
            continue
        post_see = static_exchange_eval(after_opp, osq)
        if post_see < 150 or post_see <= best_independent:
            continue
        # Se a peça em osq já era vulnerável antes de opp_cap se mover, é contra-ataque mútuo
        ref_pc = ref_board.piece_at(osq)
        if ref_pc is not None and ref_pc.color == opp:
            pre_see = static_exchange_eval(ref_board, osq)
            independent = min(pre_see, post_see)
            if independent >= 150 and independent > best_independent:
                best_independent = independent
    return best_independent


def _inspect_pv_for_sacrifice(
    board_before: chess.Board,
    after: chess.Board,
    sac_sq: int,
    mover: chess.Color,
    an_after: Optional[PositionAnalysis],
    min_sac_cp: int,
    wp_after: Optional[float] = None,
) -> Tuple[bool, int, int, str]:
    """Valida o sacrifício ao longo da PV do Stockfish após o lance."""
    if an_after is None or an_after.top is None:
        return False, 0, 0, ""

    top = an_after.top
    pv = top.pv[:8]
    sign = 1 if mover == chess.WHITE else -1
    mate_mover = (top.mate * sign) if top.mate is not None else None

    base_mat = material_balance(board_before, mover)
    base_king_pressure = king_zone_pressure(board_before, not mover)

    b = after.copy(stack=False)
    mat_deltas: List[int] = [material_balance(b, mover) - base_mat]
    mover_checks = 1 if after.is_check() else 0
    max_king_pressure = king_zone_pressure(after, not mover)

    pv_direct_accept = bool(pv and pv[0].to_square == sac_sq)
    for m in pv:
        if m not in b.legal_moves:
            break
        turn = b.turn
        b.push(m)
        mat_deltas.append(material_balance(b, mover) - base_mat)
        if turn == mover and b.is_check():
            mover_checks += 1
        kp = king_zone_pressure(b, not mover)
        if kp > max_king_pressure:
            max_king_pressure = kp

    pv_min_delta = min(mat_deltas)
    pv_end_delta = mat_deltas[-1]
    pv_accepted = pv_direct_accept or (pv_min_delta <= -(min_sac_cp - 30))

    if mate_mover is not None and mate_mover > 0:
        comp = "mate"
    elif not pv_accepted:
        comp = "recusado"
    elif pv_end_delta >= 150:
        comp = "ganho_tatico"
    elif mover_checks >= 2 or (mover_checks >= 1 and max_king_pressure > base_king_pressure) or (max_king_pressure - base_king_pressure >= 2):
        comp = "ataque_rei"
    elif wp_after is not None and 0.45 <= wp_after <= 0.60:
        comp = "igualdade"
    else:
        comp = "compensacao"

    return pv_accepted, pv_min_delta, pv_end_delta, comp


def analyze_sacrifice(
    board_before: chess.Board,
    move: chess.Move,
    an_before: Optional[PositionAnalysis] = None,
    an_after: Optional[PositionAnalysis] = None,
    min_sac_cp: int = 180,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
    wp_after: Optional[float] = None,
    gap: Optional[float] = None,
    creates_forced_mate: bool = False,
    passive_preexisting_min_gap: float = 0.12,
    min_piece_for_pawns_cp: Optional[int] = None,
) -> SacrificeAnalysis:
    """Analisa se `move` constitui um sacrifício material genuíno e relevante."""
    if board_before.legal_moves.count() <= 1:
        return SacrificeAnalysis(False, "nenhum", reason_rejected="único lance legal")

    if is_trivial_recapture(board_before, move, prev_move, prev_captured_val):
        return SacrificeAnalysis(False, "nenhum", reason_rejected="recaptura trivial")

    mover = board_before.turn
    cap_val = captured_value(board_before, move)
    moved_before = board_before.piece_at(move.from_square)

    after = board_before.copy(stack=False)
    after.push(move)
    if after.is_game_over():
        return SacrificeAnalysis(False, "nenhum", reason_rejected="encerra a partida")

    # Lista de candidatos: (sq, piece_type, gross_cp, is_passive, pre_see_cp)
    candidates: List[Tuple[int, chess.PieceType, int, bool, int]] = []

    # 1) Exposição ativa na casa de destino (exceto promoção de peão que investiu só 100cp)
    if (
        moved_before is not None
        and moved_before.color == mover
        and move.promotion is None
        and PIECE_VAL[moved_before.piece_type] >= 300
    ):
        opp_gain = static_exchange_eval(after, move.to_square)
        gross = opp_gain - cap_val
        if gross >= min_sac_cp:
            candidates.append((move.to_square, moved_before.piece_type, gross, False, 0))
        elif (
            min_piece_for_pawns_cp is not None
            and opp_gain >= 200
            and gross >= min_piece_for_pawns_cp
        ):
            # Sacrifício ativo de peça por 2 peões (ex.: 10. Nxb5 cxb5 11. Bxb5+ -> 300 - 200 = 100cp)
            candidates.append((move.to_square, moved_before.piece_type, gross, False, 0))

    # 2) Exposição passiva / contragolpe: outra peça nossa (>= 300) fica capturável via SEE
    for sq, pc in after.piece_map().items():
        if sq == move.to_square or pc.color != mover or PIECE_VAL[pc.piece_type] < 300:
            continue
        opp_gain = static_exchange_eval(after, sq)
        gross = opp_gain - cap_val
        if gross >= min_sac_cp:
            pre_see = _threat_see_if_opponent_moved(board_before, sq)
            candidates.append((sq, pc.piece_type, gross, True, pre_see))

    if not candidates:
        return SacrificeAnalysis(False, "nenhum", reason_rejected="sem exposição material suficiente")

    best_rejected: Optional[SacrificeAnalysis] = None
    best_accepted: Optional[SacrificeAnalysis] = None

    for sq, pt, gross, is_passive, pre_see in candidates:
        counter_cp = _independent_counter_capture_cp(board_before, after, sq, mover)
        net_sac = gross - counter_cp
        is_piece_for_pawns = (
            not is_passive
            and min_piece_for_pawns_cp is not None
            and gross < min_sac_cp
            and counter_cp == 0
            and net_sac >= min_piece_for_pawns_cp
        )
        if net_sac < min_sac_cp and not is_piece_for_pawns:
            cand_rej = SacrificeAnalysis(
                False, "nenhum", sq, pt, gross, counter_cp, net_sac, pre_see,
                reason_rejected="contra-captura equivalente disponível",
            )
            if best_rejected is None or cand_rej.gross_sac_cp > best_rejected.gross_sac_cp:
                best_rejected = cand_rej
            continue

        pv_acc, pv_min_d, pv_end_d, pv_comp = _inspect_pv_for_sacrifice(
            board_before, after, sq, mover, an_after, min_sac_cp, wp_after=wp_after
        )

        # Se a peça já estava pendurada antes do lance (sacrifício passivo pré-existente),
        # só aceita se o lance cria justificativa ativa forte (xeque, mate, ataque ao rei ou gap crítico)
        if is_passive and pre_see >= min_sac_cp:
            strong_active = (
                after.is_check()
                or creates_forced_mate
                or (
                    gap is not None
                    and gap >= passive_preexisting_min_gap
                    and (pv_acc or pv_comp in ("mate", "ataque_rei"))
                )
            )
            if not strong_active:
                cand_rej = SacrificeAnalysis(
                    False, "nenhum", sq, pt, gross, counter_cp, net_sac, pre_see,
                    pv_acc, pv_min_d, pv_end_d, pv_comp,
                    reason_rejected="tensão/ameaça pré-existente sem contragolpe decisivo",
                )
                if best_rejected is None or cand_rej.net_sac_cp > best_rejected.net_sac_cp:
                    best_rejected = cand_rej
                continue

        if not is_passive and pt == chess.ROOK and cap_val in (300, 320) and net_sac <= 250:
            kind = "qualidade"
        elif is_passive:
            kind = "passivo"
        else:
            kind = "ativo"

        cand_ok = SacrificeAnalysis(
            True, kind, sq, pt, gross, counter_cp, net_sac, pre_see,
            pv_acc, pv_min_d, pv_end_d, pv_comp, "",
        )
        # Prioriza ativo sobre passivo se net_sac próximo; caso contrário maior sacrifício líquido
        if best_accepted is None:
            best_accepted = cand_ok
        else:
            score_new = cand_ok.net_sac_cp + (100 if cand_ok.pv_accepted else 0) + (40 if not is_passive else 0)
            score_old = best_accepted.net_sac_cp + (100 if best_accepted.pv_accepted else 0) + (40 if best_accepted.kind != "passivo" else 0)
            if score_new > score_old:
                best_accepted = cand_ok

    if best_accepted is not None:
        return best_accepted
    if best_rejected is not None:
        return best_rejected
    return SacrificeAnalysis(False, "nenhum", reason_rejected="sem sacrifício genuíno")


def sacrifice_amount_cp(board_before: chess.Board, move: chess.Move) -> int:
    """Retorna o maior sacrifício material líquido genuíno (em cp) exposto pelo lance."""
    res = analyze_sacrifice(board_before, move, min_sac_cp=150)
    return res.net_sac_cp if res.is_genuine else 0


def is_sacrifice(board_before: chess.Board, move: chess.Move, min_sac_cp: int = 180) -> bool:
    """Verifica se o lance constitui um sacrifício material genuíno >= `min_sac_cp`."""
    return analyze_sacrifice(board_before, move, min_sac_cp=min_sac_cp).is_genuine
