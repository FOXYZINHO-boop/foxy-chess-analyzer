"""Detecção tática determinística via python-chess + análise da PV do Stockfish e explicações localizadas (sem Qt)."""
from __future__ import annotations
import hashlib
import re
from typing import List, Optional, Tuple
import chess
from .. import evalutil
from ..engine import PVLine, PositionAnalysis
from ..i18n import t
from .criteria import BAD_CLASSES, MoveClass
from .phase import GamePhase, detect_game_phase, king_zone_pressure
from .sacrifice import (
    PIECE_NAME,
    PIECE_VAL,
    SacrificeAnalysis,
    analyze_sacrifice,
    captured_value,
    is_sacrifice,
    material_balance,
    sacrifice_amount_cp,
    static_exchange_eval,
    static_exchange_eval_move,
)

__all__ = [
    "PIECE_VAL",
    "PIECE_NAME",
    "material_balance",
    "static_exchange_eval",
    "static_exchange_eval_move",
    "sacrifice_amount_cp",
    "is_sacrifice",
    "detect_move_motif",
    "detect_move_themes",
    "explain_move",
    "explain_move_blind",
]

_PIECE_I18N_KEY = {
    chess.PAWN: "piece.pawn",
    chess.KNIGHT: "piece.knight",
    chess.BISHOP: "piece.bishop",
    chess.ROOK: "piece.rook",
    chess.QUEEN: "piece.queen",
    chess.KING: "piece.king",
}


def _piece_name(pt: chess.PieceType) -> str:
    return t(_PIECE_I18N_KEY[pt])


def _phase_in_label(phase: GamePhase) -> str:
    return t(f"tactics.phase_in.{phase.value}")


def _variant_index(
    board_before: chess.Board,
    played_move: chess.Move,
    count: int,
    salt: str = "",
) -> int:
    """Índice determinístico em [0, count) derivado de (epd, uci, salt)."""
    if count <= 1:
        return 0
    raw = f"{board_before.epd()}|{played_move.uci()}|{salt}".encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return int.from_bytes(digest[:4], "big") % count


def _pick_t(
    prefix: str,
    count: int,
    board_before: chess.Board,
    played_move: chess.Move,
    salt: str = "",
    **kwargs,
) -> str:
    """Escolhe de forma determinística uma variante `<prefix>_v<idx>` no catálogo i18n."""
    idx = _variant_index(board_before, played_move, count, salt=salt or prefix)
    return t(f"{prefix}_v{idx}", **kwargs)


def _line_wp_for_mover(line: Optional[PVLine], mover: chess.Color) -> Optional[float]:
    if line is None:
        return None
    white_wp = evalutil.bar_fraction(line.cp, line.mate)
    return white_wp if mover == chess.WHITE else (1.0 - white_wp)


def _ray_squares_beyond(origin: int, through: int) -> List[int]:
    """Casas além de `through` no mesmo raio saindo de `origin`."""
    of, or_ = chess.square_file(origin), chess.square_rank(origin)
    tf, tr = chess.square_file(through), chess.square_rank(through)
    df, dr = tf - of, tr - or_
    step_f = (1 if df > 0 else -1) if df != 0 else 0
    step_r = (1 if dr > 0 else -1) if dr != 0 else 0
    if df != 0 and dr != 0 and abs(df) != abs(dr):
        return []
    res = []
    f, r = tf + step_f, tr + step_r
    while 0 <= f <= 7 and 0 <= r <= 7:
        res.append(chess.square(f, r))
        f += step_f
        r += step_r
    return res


def _moves_txt(n: int) -> str:
    n_abs = abs(n)
    if n_abs == 1:
        return t("tactics.moves_one")
    return t("tactics.moves_many", n=n_abs)


def _detect_fork(after: chess.Board, to_sq: int, mover: chess.Color) -> Optional[str]:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None:
        return None
    att_val = PIECE_VAL[piece.piece_type]
    # Se a peça que tenta aplicar o garfo pode ser capturada com perda imediata (sem ser xeque duplo),
    # não é um garfo real salvo se der xeque e não puder ser tomada sem prejuízo
    checkers = list(after.checkers())
    if len(checkers) < 2 and static_exchange_eval(after, to_sq) >= att_val and att_val >= 300:
        return None
    targets: List[Tuple[int, str]] = []
    for sq in after.attacks(to_sq):
        p = after.piece_at(sq)
        if p is None or p.color != opp:
            continue
        pval = PIECE_VAL[p.piece_type]
        if p.piece_type == chess.KING:
            targets.append((10000, _piece_name(p.piece_type)))
        elif pval >= 300 and (pval > att_val or not after.is_attacked_by(opp, sq)):
            targets.append((pval, _piece_name(p.piece_type)))
    if len(targets) >= 2:
        targets.sort(key=lambda item: -item[0])
        return t("tactics.motif_fork", a=targets[0][1], b=targets[1][1])
    return None


def _detect_pin(before: chess.Board, after: chess.Board, to_sq: int, mover: chess.Color) -> Optional[str]:
    """Detecta cravada absoluta (contra o rei) e cravada relativa (contra dama ou torre)."""
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return None
    att_val = PIECE_VAL[piece.piece_type]

    # 1) Cravada absoluta contra o rei (somente peças menores/maiores, evitando ruído em peões)
    for sq in after.attacks(to_sq):
        p = after.piece_at(sq)
        if p and p.color == opp and PIECE_VAL[p.piece_type] >= 300:
            if after.is_pinned(opp, sq) and not before.is_pinned(opp, sq):
                opp_king = after.king(opp)
                if opp_king is not None and opp_king in _ray_squares_beyond(to_sq, sq):
                    return t("tactics.motif_pin_abs", piece=_piece_name(p.piece_type))

    # 2) Cravada relativa contra dama ou torre mais valiosa atrás
    for sq in after.attacks(to_sq):
        front = after.piece_at(sq)
        if front is None or front.color != opp or front.piece_type not in (chess.KNIGHT, chess.BISHOP, chess.ROOK):
            continue
        fval = PIECE_VAL[front.piece_type]
        for bsq in _ray_squares_beyond(to_sq, sq):
            behind = after.piece_at(bsq)
            if behind is None:
                continue
            if (
                behind.color == opp
                and behind.piece_type in (chess.QUEEN, chess.ROOK)
                and PIECE_VAL[behind.piece_type] > fval
                and (PIECE_VAL[behind.piece_type] > att_val or not after.is_attacked_by(opp, bsq))
            ):
                was_same = before.piece_at(to_sq) == piece and before.piece_at(sq) == front
                if not was_same:
                    return t(
                        "tactics.motif_pin_rel",
                        front=_piece_name(front.piece_type),
                        behind=_piece_name(behind.piece_type),
                    )
            break
    return None


def _detect_skewer(after: chess.Board, to_sq: int, mover: chess.Color) -> Optional[str]:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return None
    legal_moves = list(after.legal_moves)
    if not legal_moves:
        return None
    # Nunca é espeto se todas as respostas legais capturam a peça atacante (ex.: 16. Qb8+ Nxb8)
    if all(m.to_square == to_sq for m in legal_moves):
        return None
    att_val = PIECE_VAL[piece.piece_type]
    # Nunca é espeto se a peça atacante pode ser capturada com lucro (SEE >= valor da peça)
    if static_exchange_eval(after, to_sq) >= att_val:
        return None
    for sq in after.attacks(to_sq):
        front = after.piece_at(sq)
        if front is None or front.color != opp:
            continue
        if front.piece_type not in (chess.KING, chess.QUEEN, chess.ROOK):
            continue
        front_val = 10000 if front.piece_type == chess.KING else PIECE_VAL[front.piece_type]
        if front.piece_type != chess.KING and att_val > front_val and after.is_attacked_by(opp, sq):
            continue
        for bsq in _ray_squares_beyond(to_sq, sq):
            behind = after.piece_at(bsq)
            if behind is None:
                continue
            if behind.color == opp and PIECE_VAL[behind.piece_type] >= 300 and PIECE_VAL[behind.piece_type] < front_val:
                # Verifica se o alvo traseiro não está trivialmente defendido por outra peça
                behind_other_def = bool(int(after.attackers(opp, bsq)) & ~chess.BB_SQUARES[sq])
                if not behind_other_def or PIECE_VAL[behind.piece_type] > att_val:
                    return t(
                        "tactics.motif_skewer",
                        front=_piece_name(front.piece_type),
                        behind=_piece_name(behind.piece_type),
                    )
            break
    return None


def _has_mate_in_one(board: chess.Board) -> bool:
    """Retorna True se o lado a jogar em `board` tem xeque-mate em 1 lance."""
    for m in board.legal_moves:
        b2 = board.copy(stack=False)
        b2.push(m)
        if b2.is_checkmate():
            return True
    return False


def _detect_forced_mate_sacrifice(
    board_before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    mover: chess.Color,
    mate_after: Optional[int] = None,
) -> Optional[Tuple[chess.PieceType, int]]:
    """Detecta sacrifício de desvio/atração que força captura em `to_square` levando a mate imediato.

    Funciona mesmo sem MultiPV ou sem `an_after` (ex.: 16. Qb8+ Nxb8 17. Rd8#).
    Retorna `(sacrificed_piece_type, moves_to_mate)` ou `None`.
    """
    moved = board_before.piece_at(move.from_square)
    if moved is None or moved.color != mover or move.promotion is not None or PIECE_VAL[moved.piece_type] < 300:
        return None
    if after.is_game_over():
        return None
    cap_val = captured_value(board_before, move)
    if static_exchange_eval(after, move.to_square) - cap_val < 180:
        return None

    legal_moves = list(after.legal_moves)
    if not legal_moves:
        return None
    caps_on_sq = [m for m in legal_moves if m.to_square == move.to_square]
    if not caps_on_sq:
        return None

    all_force_capture = len(caps_on_sq) == len(legal_moves)

    # 1) Verificação direta no tabuleiro: toda resposta legal (com captura forçada em to_square) leva a mate em 1
    if len(legal_moves) <= 6:
        all_mate_1 = True
        for reply in legal_moves:
            b_rep = after.copy(stack=False)
            b_rep.push(reply)
            if not _has_mate_in_one(b_rep):
                all_mate_1 = False
                break
        if all_mate_1 and (all_force_capture or after.is_check()):
            return moved.piece_type, 1

    # 2) Motor confirma mate em 1 ou 2 após captura forçada em to_square
    if mate_after is not None and 1 <= mate_after <= 2 and all_force_capture:
        return moved.piece_type, mate_after

    return None


def _detect_discovered(before: chess.Board, after: chess.Board, move: chess.Move, mover: chess.Color) -> Optional[str]:
    opp = not mover
    opp_king = after.king(opp)
    if after.is_check() and opp_king is not None:
        checkers = list(after.checkers())
        if len(checkers) >= 2:
            return t("tactics.motif_double_check")
        if any(sq != move.to_square for sq in checkers):
            return t("tactics.motif_discovered_check")
    for pt in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        for sq in after.pieces(pt, mover):
            if sq == move.to_square:
                continue
            new_attacks = after.attacks(sq) & ~before.attacks(sq)
            for tsq in new_attacks:
                tp = after.piece_at(tsq)
                if tp and tp.color == opp:
                    tval = PIECE_VAL[tp.piece_type]
                    if tval >= 500 or (tval >= 300 and not after.is_attacked_by(opp, tsq)):
                        return t("tactics.motif_discovered_attack", piece=_piece_name(tp.piece_type))
    return None


def _detect_deflection_or_overload(
    before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    mover: chess.Color,
) -> Optional[str]:
    """Detecta desvio, atração ou sobrecarga: recapturar em `move.to_square` abre linha ou deixa peça/mate exposto."""
    opp = not mover
    caps_on_sq = [
        m for m in after.legal_moves
        if m.to_square == move.to_square and (m.promotion is None or m.promotion == chess.QUEEN)
    ]
    if not caps_on_sq:
        return None

    # Só considera quando o oponente é pressionado (captura, xeque ou oferta em `to_square`)
    is_capture = before.is_capture(move)
    if not is_capture and not after.is_check():
        if static_exchange_eval(after, move.to_square) < 180:
            return None

    # Referência de SEE do jogador ANTES de o adversário capturar em `to_square`
    if not after.is_check():
        ref_board = after.copy(stack=False)
        ref_board.turn = mover
        ref_board.ep_square = None
    else:
        ref_board = before

    def _cap_val(m: chess.Move) -> int:
        p = after.piece_at(m.from_square)
        return (PIECE_VAL[p.piece_type] or 10000) if p else 10000

    best_reply = min(caps_on_sq, key=_cap_val)
    def_pc = after.piece_at(best_reply.from_square)
    if def_pc is None:
        return None

    after_reply = after.copy(stack=False)
    after_reply.push(best_reply)
    if after_reply.is_game_over():
        return None

    # 1) Recapturar permite xeque-mate em 1
    for m2 in after_reply.legal_moves:
        b2 = after_reply.copy(stack=False)
        b2.push(m2)
        if b2.is_checkmate():
            return t("tactics.motif_deflect_mate", piece=_piece_name(def_pc.piece_type))

    # 2) Recapturar deixa peça inimiga (>= 500 ou ganho SEE >= 280) caindo
    best_gain = 0
    best_desc: Optional[str] = None
    for vsq, vpc in after_reply.piece_map().items():
        if vsq == move.to_square or vpc.color != opp or PIECE_VAL[vpc.piece_type] < 300:
            continue
        post_see = static_exchange_eval(after_reply, vsq)
        if post_see < 280:
            continue
        pre_see = static_exchange_eval(ref_board, vsq) if ref_board.piece_at(vsq) == vpc else 0
        delta = post_see - pre_see
        if delta >= 250 and delta > best_gain:
            best_gain = delta
            was_defending = best_reply.from_square in after.attackers(opp, vsq)
            if was_defending:
                best_desc = t(
                    "tactics.motif_overload",
                    piece=_piece_name(def_pc.piece_type),
                    target=_piece_name(vpc.piece_type),
                )
            else:
                best_desc = t(
                    "tactics.motif_deflect_line",
                    piece=_piece_name(def_pc.piece_type),
                    target=_piece_name(vpc.piece_type),
                )
    return best_desc


def _detect_removing_defender(
    before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    mover: chess.Color,
) -> Optional[str]:
    """Detecta eliminação de peça que defendia outra peça adversária vulnerável.

    Simula a recaptura adversária mais barata em `move.to_square` (quando existir) e exige
    que a peça-alvo fique vulnerável a outra peça de `mover` (evitando falsos positivos em
    trocas comuns como `Bxb3` ou `Nxc6`).
    """
    if not before.is_capture(move) or before.is_en_passant(move):
        return None
    opp = not mover
    cap = before.piece_at(move.to_square)
    if cap is None or cap.color != opp or PIECE_VAL[cap.piece_type] < 300:
        return None
    if after.is_check():
        return None

    recaps = [
        m for m in after.legal_moves
        if m.to_square == move.to_square and (m.promotion is None or m.promotion == chess.QUEEN)
    ]
    if recaps:
        def _recap_key(m: chess.Move) -> int:
            p = after.piece_at(m.from_square)
            return (PIECE_VAL[p.piece_type] or 10000) if p else 10000

        best_recap = min(recaps, key=_recap_key)
        check_board = after.copy(stack=False)
        check_board.push(best_recap)
        if check_board.is_game_over():
            return None
        exclude_sq: Optional[int] = None
    else:
        check_board = after.copy(stack=False)
        check_board.turn = mover
        check_board.ep_square = None
        exclude_sq = move.to_square

    for vsq, vpc in after.piece_map().items():
        if vsq == move.to_square or vpc.color != opp or PIECE_VAL[vpc.piece_type] < 300:
            continue
        if move.to_square not in before.attackers(opp, vsq):
            continue
        cur_pc = check_board.piece_at(vsq)
        if cur_pc is None or cur_pc != vpc:
            continue
        attackers_now = [asq for asq in check_board.attackers(mover, vsq) if asq != exclude_sq]
        if not attackers_now:
            continue
        pre_see = static_exchange_eval(before, vsq)
        post_see = static_exchange_eval(check_board, vsq)
        if post_see >= 250 and (post_see - pre_see) >= 200:
            return t("tactics.motif_remove_defender", target=_piece_name(vpc.piece_type))
    return None


def _is_passed_pawn(board: chess.Board, sq: int, color: chess.Color) -> bool:
    f = chess.square_file(sq)
    r = chess.square_rank(sq)
    opp = not color
    ranks = range(r + 1, 8) if color == chess.WHITE else range(r - 1, -1, -1)
    for df in (-1, 0, 1):
        nf = f + df
        if 0 <= nf <= 7:
            for nr in ranks:
                p = board.piece_at(chess.square(nf, nr))
                if p is not None and p.color == opp and p.piece_type == chess.PAWN:
                    return False
    return True


def _detect_promotion_or_passed_pawn(
    before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    mover: chess.Color,
    phase: Optional[GamePhase] = None,
) -> Optional[str]:
    if move.promotion is not None:
        return t("tactics.motif_promote", piece=_piece_name(move.promotion))
    pc = after.piece_at(move.to_square)
    if pc is None or pc.piece_type != chess.PAWN:
        return None
    rank = chess.square_rank(move.to_square)
    dist_promo = (7 - rank) if mover == chess.WHITE else rank
    if dist_promo <= 1 and _is_passed_pawn(after, move.to_square, mover):
        return t("tactics.motif_passed_promo")
    if phase == GamePhase.FINAL and dist_promo <= 2 and _is_passed_pawn(after, move.to_square, mover):
        if static_exchange_eval(after, move.to_square) == 0:
            return t("tactics.motif_passed_endgame")
    return None


def _detect_trapped_enemy_piece(after: chess.Board, mover: chess.Color) -> Optional[str]:
    """Detecta se uma peça adversária (>= 300) atacada ficou sem casa segura para escapar."""
    opp = not mover
    for sq, pc in after.piece_map().items():
        if pc.color != opp or PIECE_VAL[pc.piece_type] < 300:
            continue
        if not after.is_attacked_by(mover, sq):
            continue
        if not after.is_check():
            ref = after.copy(stack=False)
            ref.turn = mover
            ref.ep_square = None
            if static_exchange_eval(ref, sq) < 200:
                continue
        piece_moves = [m for m in after.legal_moves if m.from_square == sq]
        if not piece_moves:
            continue
        has_safe = False
        for m in piece_moves:
            cap_v = captured_value(after, m)
            b2 = after.copy(stack=False)
            b2.push(m)
            if b2.is_checkmate():
                has_safe = True
                break
            loss = static_exchange_eval(b2, m.to_square) - cap_v
            if loss < 180:
                has_safe = True
                break
        if not has_safe:
            return t("tactics.motif_trapped", piece=_piece_name(pc.piece_type))
    return None


def _detect_zwischenzug(
    before: chess.Board,
    after: chess.Board,
    move: chess.Move,
    prev_move: Optional[chess.Move],
    prev_captured_val: int,
) -> Optional[str]:
    """Detecta lance intermediário (zwischenzug) em vez de recaptura imediata."""
    if prev_move is None or prev_captured_val < 300:
        return None
    if move.to_square == prev_move.to_square:
        return None
    if after.is_check():
        return t("tactics.motif_zwischenzug")
    return None


def _detect_hung_piece_info(
    before: chess.Board,
    after: chess.Board,
    played_move: chess.Move,
    mover: chess.Color,
    best_move: Optional[chess.Move] = None,
) -> Optional[Tuple[chess.PieceType, int, bool]]:
    """Detecta com SEE corrigido a pior peça nossa (>= 300) deixada pendurada ou perdendo material.

    Retorna `(piece_type, square, is_completely_undefended)` ou `None`.
    """
    opp = not mover
    worst: Tuple[int, Optional[chess.PieceType], int, bool] = (0, None, -1, False)
    cap_val = captured_value(before, played_move)

    for sq, pc in after.piece_map().items():
        if pc.color != mover or PIECE_VAL[pc.piece_type] < 300:
            continue
        see_after = static_exchange_eval(after, sq)
        net_loss = see_after - cap_val
        if net_loss < 220:
            continue
        # Verifica se a peça já estava igualmente pendurada antes do lance
        already_hung = False
        was_pc = before.piece_at(sq)
        if was_pc is not None and was_pc.color == mover and was_pc.piece_type == pc.piece_type:
            if not before.is_check() and before.is_attacked_by(opp, sq):
                b_opp = before.copy(stack=False)
                b_opp.turn = opp
                b_opp.ep_square = None
                if static_exchange_eval(b_opp, sq) >= see_after - 50:
                    already_hung = True
        if already_hung:
            # Só acusa se o melhor lance realmente salvava/defendia a peça
            if best_move is None or best_move not in before.legal_moves:
                continue
            after_best = before.copy(stack=False)
            after_best.push(best_move)
            best_pc = after_best.piece_at(sq)
            if best_pc is not None and best_pc.color == mover and best_pc.piece_type == pc.piece_type:
                if static_exchange_eval(after_best, sq) >= see_after - 150:
                    continue
            elif best_move.from_square == sq:
                if static_exchange_eval(after_best, best_move.to_square) >= see_after - 150:
                    continue

        undefended = not after.is_attacked_by(mover, sq)
        if net_loss > worst[0]:
            worst = (net_loss, pc.piece_type, sq, undefended)

    if worst[1] is not None and worst[2] >= 0:
        return worst[1], worst[2], worst[3]
    return None


def _format_hung_reason(piece_type: chess.PieceType, sq: int, undefended: bool) -> str:
    key = "coach.hung_undefended" if undefended else "coach.hung_vulnerable"
    return t(key, piece=_piece_name(piece_type), sq=chess.square_name(sq))


def _detect_hung_piece(before: chess.Board, after: chess.Board, mover: chess.Color) -> Optional[str]:
    """Compatibilidade: retorna texto descrevendo peça pendurada (com casa quando disponível)."""
    if not after.move_stack:
        return None
    info = _detect_hung_piece_info(before, after, after.peek(), mover)
    if info is None:
        return None
    return _format_hung_reason(info[0], info[1], info[2])


def _detect_captured_hanging_info(
    before: chess.Board,
    move: chess.Move,
    mover: chess.Color,
) -> Optional[Tuple[chess.PieceType, int]]:
    opp = not mover
    cap = before.piece_at(move.to_square)
    if cap and cap.color == opp and PIECE_VAL[cap.piece_type] >= 300:
        if not before.is_attacked_by(opp, move.to_square):
            return cap.piece_type, move.to_square
    return None


def _detect_captured_hanging(before: chess.Board, move: chess.Move, mover: chess.Color) -> Optional[str]:
    info = _detect_captured_hanging_info(before, move, mover)
    if info is not None:
        return t("tactics.motif_cap_hanging", piece=_piece_name(info[0]))
    return None


def _detect_king_safety_drop(
    board_before: chess.Board,
    after: chess.Board,
    mover: chess.Color,
    ref_pv: Tuple[chess.Move, ...] = (),
    phase: Optional[GamePhase] = None,
) -> Optional[str]:
    """Detecta queda concreta na segurança do rei de `mover` usando `king_zone_pressure`."""
    if phase == GamePhase.FINAL:
        return None
    kp_before = king_zone_pressure(board_before, mover)
    kp_after = king_zone_pressure(after, mover)
    if kp_after - kp_before >= 2 and kp_after >= 2:
        return t("coach.king_safety_drop")
    if ref_pv and ref_pv[0] in after.legal_moves:
        after_ref = after.copy(stack=False)
        after_ref.push(ref_pv[0])
        kp_ref = king_zone_pressure(after_ref, mover)
        if kp_ref - kp_before >= 2 and kp_ref >= 3:
            return t("coach.king_safety_ref", ref_san=after.san(ref_pv[0]))
    return None


def _detect_allowed_passed_pawn(
    board_before: chess.Board,
    after: chess.Board,
    mover: chess.Color,
    ref_pv: Tuple[chess.Move, ...] = (),
) -> Optional[str]:
    """Detecta quando o lance permite promoção ou cria/libera um peão passado perigoso do adversário."""
    opp = not mover
    if ref_pv and ref_pv[0] in after.legal_moves:
        rm = ref_pv[0]
        if rm.promotion is not None:
            return t("coach.allowed_passed_ref", ref_san=after.san(rm))
        b_ref = after.copy(stack=False)
        b_ref.push(rm)
        rp = b_ref.piece_at(rm.to_square)
        if rp is not None and rp.color == opp and rp.piece_type == chess.PAWN:
            rank = chess.square_rank(rm.to_square)
            dist = (7 - rank) if opp == chess.WHITE else rank
            if dist <= 1 and _is_passed_pawn(b_ref, rm.to_square, opp):
                return t("coach.allowed_passed_ref", ref_san=after.san(rm))

    for sq in after.pieces(chess.PAWN, opp):
        rank = chess.square_rank(sq)
        dist = (7 - rank) if opp == chess.WHITE else rank
        if dist <= 2 and _is_passed_pawn(after, sq, opp):
            was_pawn = board_before.piece_at(sq)
            if was_pawn is not None and was_pawn.color == opp and was_pawn.piece_type == chess.PAWN:
                if not _is_passed_pawn(board_before, sq, opp):
                    return t("coach.allowed_passed_pawn", sq=chess.square_name(sq))
    return None


def detect_move_motif(
    before: chess.Board,
    move: chess.Move,
    phase: Optional[GamePhase] = None,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
    include_hanging_capture: bool = True,
) -> Optional[str]:
    """Retorna o principal motivo tático confirmado do lance, ou None se incerto."""
    mover = before.turn
    after = before.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return t("tactics.motif_checkmate")
    checks = [
        lambda: _detect_fork(after, move.to_square, mover),
        lambda: _detect_discovered(before, after, move, mover),
        lambda: _detect_deflection_or_overload(before, after, move, mover),
        lambda: _detect_skewer(after, move.to_square, mover),
        lambda: _detect_pin(before, after, move.to_square, mover),
        lambda: _detect_removing_defender(before, after, move, mover),
        lambda: _detect_promotion_or_passed_pawn(before, after, move, mover, phase=phase),
        lambda: _detect_zwischenzug(before, after, move, prev_move, prev_captured_val),
    ]
    if include_hanging_capture:
        checks.append(lambda: _detect_captured_hanging(before, move, mover))
    for fn in checks:
        found = fn()
        if found:
            return found
    return None


def detect_move_themes(
    before: chess.Board,
    move: chess.Move,
    an_after: Optional[PositionAnalysis] = None,
    phase: Optional[GamePhase] = None,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
) -> Tuple[str, ...]:
    """Lista curta de temas táticos confirmados (1-ply e continuação da PV)."""
    themes: List[str] = []
    mover = before.turn
    after = before.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return (t("tactics.theme_checkmate"),)

    checks = (
        ("tactics.theme_fork", lambda: _detect_fork(after, move.to_square, mover)),
        ("tactics.theme_discovered", lambda: _detect_discovered(before, after, move, mover)),
        ("tactics.theme_skewer", lambda: _detect_skewer(after, move.to_square, mover)),
        ("tactics.theme_pin", lambda: _detect_pin(before, after, move.to_square, mover)),
        ("tactics.theme_deflection", lambda: _detect_deflection_or_overload(before, after, move, mover)),
        ("tactics.theme_remove_defender", lambda: _detect_removing_defender(before, after, move, mover)),
        ("tactics.theme_promotion", lambda: _detect_promotion_or_passed_pawn(before, after, move, mover, phase=phase)),
        ("tactics.theme_zwischenzug", lambda: _detect_zwischenzug(before, after, move, prev_move, prev_captured_val)),
    )
    for key, fn in checks:
        if fn():
            themes.append(t(key))

    if an_after and an_after.top and an_after.top.pv:
        sign = 1 if mover == chess.WHITE else -1
        if an_after.top.mate is not None and (an_after.top.mate * sign) > 0:
            themes.append(t("tactics.theme_forced_mate"))
    return tuple(themes)


def _pv_material_delta(board: chess.Board, pv: Tuple[chess.Move, ...], mover: chess.Color, max_plies: int = 6) -> int:
    """Diferença de material ao fim de até `max_plies` da PV do Stockfish."""
    base = material_balance(board, mover)
    b = board.copy(stack=False)
    for m in pv[:max_plies]:
        if m not in b.legal_moves:
            break
        b.push(m)
    return material_balance(b, mover) - base


def _inspect_pv_motif(
    start_board: chess.Board,
    pv: Tuple[chess.Move, ...],
    target_color: chess.Color,
    max_plies: int = 4,
) -> Optional[Tuple[str, str]]:
    """Procura um motivo tático confirmado de `target_color` nos primeiros plies da PV.

    Retorna `(san, motif)` se encontrado.
    """
    b = start_board.copy(stack=False)
    for m in pv[:max_plies]:
        if m not in b.legal_moves:
            break
        if b.turn == target_color:
            san = b.san(m)
            motif = detect_move_motif(b, m, include_hanging_capture=False)
            if motif:
                return san, motif
            b_next = b.copy(stack=False)
            b_next.push(m)
            trapped = _detect_trapped_enemy_piece(b_next, target_color)
            if trapped:
                return san, trapped
        b.push(m)
    return None


def _format_pv(board: chess.Board, pv: Tuple[chess.Move, ...]) -> str:
    try:
        return board.variation_san(list(pv))
    except ValueError:
        return " ".join(m.uci() for m in pv)


def _describe_best_reason(
    board_before: chess.Board,
    best_move: Optional[chess.Move],
    best_san: str,
    best_line: Optional[PVLine],
    mover: chess.Color,
    phase: GamePhase,
) -> Optional[str]:
    """Descreve concretamente o que `best_move` alcança (somente fatos verificados)."""
    if not best_move or not best_san or best_move not in board_before.legal_moves:
        return None
    cap_info = _detect_captured_hanging_info(board_before, best_move, mover)
    if cap_info is not None:
        motif = t("coach.cap_hanging_sq", piece=_piece_name(cap_info[0]), sq=chess.square_name(cap_info[1]))
        return t("coach.reason_misses_motif", best=best_san, motif=motif)
    best_motif = detect_move_motif(board_before, best_move, phase=phase, include_hanging_capture=False)
    if best_motif:
        return t("coach.reason_misses_motif", best=best_san, motif=best_motif)
    if best_line and best_line.pv:
        pv_best_motif = _inspect_pv_motif(board_before, best_line.pv, mover, max_plies=4)
        if pv_best_motif:
            return t(
                "coach.reason_misses_pv_motif",
                best=best_san,
                pv_san=pv_best_motif[0],
                motif=pv_best_motif[1],
            )
        if _pv_material_delta(board_before, best_line.pv, mover, max_plies=6) >= 250:
            return t("coach.reason_misses_mat_gain", best=best_san)
    return None


def _append_best_followup(
    base: str,
    board_before: chess.Board,
    played_move: chess.Move,
    best_move: Optional[chess.Move],
    best_san: str,
    best_line: Optional[PVLine],
    after_line: Optional[PVLine],
    mover: chess.Color,
    phase: GamePhase,
    flips_game: bool = False,
    best_already_named: bool = False,
) -> str:
    """Adiciona uma 2ª frase curta comparando com `best_san` / PV quando agrega valor."""
    if not best_move or not best_san or best_move == played_move:
        return base

    if best_already_named:
        return base

    # Se o melhor lance tem um motivo tático claro (ex.: captura peça solta ou golpe), destaca brevemente
    if best_move in board_before.legal_moves:
        cap_info = _detect_captured_hanging_info(board_before, best_move, mover)
        if cap_info is not None:
            motif = t("coach.cap_hanging_sq", piece=_piece_name(cap_info[0]), sq=chess.square_name(cap_info[1]))
            return _pick_t(
                "coach.better_was_motif", 3, board_before, played_move,
                base=base, best=best_san, motif=motif,
            )
        b_motif = detect_move_motif(board_before, best_move, phase=phase, include_hanging_capture=False)
        if b_motif:
            return _pick_t(
                "coach.better_was_motif", 3, board_before, played_move,
                base=base, best=best_san, motif=b_motif,
            )

    if flips_game:
        return _pick_t(
            "coach.better_keeps_win", 3, board_before, played_move,
            base=base, best=best_san,
        )

    if best_line and best_line.pv and len(best_line.pv) >= 3:
        pv_txt = _format_pv(board_before, best_line.pv[:4])
        if pv_txt and pv_txt != best_san:
            return _pick_t(
                "coach.better_was_pv", 3, board_before, played_move,
                base=base, pv=pv_txt,
            )

    return _pick_t(
        "coach.better_was_simple", 3, board_before, played_move,
        base=base, best=best_san,
    )


def explain_move(
    board_before: chess.Board,
    played_move: chess.Move,
    move_class: MoveClass,
    an_before: Optional[PositionAnalysis],
    an_after: Optional[PositionAnalysis],
    sacrificed: bool = False,
    sacrifice_info: Optional[SacrificeAnalysis] = None,
    phase: Optional[GamePhase] = None,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
    is_only_move: bool = False,
    wp_second: Optional[float] = None,
    wp_after: Optional[float] = None,
    wp_before: Optional[float] = None,
) -> str:
    """Gera explicação tática natural e honesta no idioma ativo (100% offline e determinística)."""
    mover = board_before.turn
    opp = not mover
    played_san = board_before.san(played_move)
    after = board_before.copy(stack=False)
    after.push(played_move)

    best_line = an_before.top if an_before and an_before.top else None
    after_line = an_after.top if an_after and an_after.top else None
    best_move = best_line.best if best_line else None
    best_san = board_before.san(best_move) if best_move and best_move in board_before.legal_moves else ""
    cur_phase = phase if phase is not None else detect_game_phase(board_before, ply=board_before.ply())
    phase_in = _phase_in_label(cur_phase)

    eff_wp_before = wp_before if wp_before is not None else _line_wp_for_mover(best_line, mover)
    eff_wp_after = wp_after if wp_after is not None else _line_wp_for_mover(after_line, mover)

    if move_class == MoveClass.LIVRO:
        return _pick_t("coach.book", 3, board_before, played_move, san=played_san)

    if after.is_checkmate():
        return _pick_t("coach.checkmate", 3, board_before, played_move, san=played_san)

    sign = 1 if mover == chess.WHITE else -1
    mate_before = (best_line.mate * sign) if (best_line and best_line.mate is not None) else None
    mate_after = (after_line.mate * sign) if (after_line and after_line.mate is not None) else None

    # ---- Classes negativas (Imprecisão, Erro, Perdido, Erro grave) ----
    if move_class in BAD_CLASSES:
        allows_mate = mate_after is not None and mate_after < 0 and (mate_before is None or mate_before > 0)
        misses_mate = mate_before is not None and mate_before > 0 and (mate_after is None or mate_after <= 0)

        # 1) Permite mate forçado
        if allows_mate and mate_after is not None:
            mv_txt = _moves_txt(mate_after)
            if best_move and best_san and best_move != played_move:
                return _pick_t(
                    "coach.allows_mate_best", 3, board_before, played_move,
                    san=played_san, moves=mv_txt, best=best_san,
                )
            return _pick_t(
                "coach.allows_mate", 3, board_before, played_move,
                san=played_san, moves=mv_txt,
            )

        # 2) Desperdiça mate forçado
        if misses_mate and mate_before is not None:
            mv_txt = _moves_txt(mate_before)
            if best_move and best_san and best_move != played_move:
                return _pick_t(
                    "coach.misses_mate", 3, board_before, played_move,
                    san=played_san, moves=mv_txt, best=best_san,
                )
            return _pick_t(
                "coach.misses_mate_nobest", 3, board_before, played_move,
                san=played_san, moves=mv_txt,
            )

        # Contextos práticos de jogo
        still_winning = (
            move_class in (MoveClass.IMPRECISAO, MoveClass.ERRO)
            and eff_wp_after is not None
            and eff_wp_after >= 0.78
        )
        flips_game = (
            move_class in (MoveClass.ERRO_GRAVE, MoveClass.ERRO)
            and eff_wp_before is not None
            and eff_wp_after is not None
            and eff_wp_before >= 0.62
            and eff_wp_after <= 0.38
        )

        # Diagnósticos concretos confirmados
        hung_info = _detect_hung_piece_info(board_before, after, played_move, mover, best_move=best_move)
        hung_txt = _format_hung_reason(hung_info[0], hung_info[1], hung_info[2]) if hung_info else None

        ref_pv = after_line.pv if (after_line and after_line.pv) else ()
        ref_move_txt = _format_pv(after, ref_pv[:1]) if (ref_pv and ref_pv[0] in after.legal_moves) else ""
        ref_reason: Optional[str] = None
        if ref_pv:
            ref_motif = _inspect_pv_motif(after, ref_pv, opp, max_plies=3)
            if ref_motif:
                ref_reason = t("coach.reason_allows_motif", ref_san=ref_motif[0], motif=ref_motif[1])
            else:
                delta_after = _pv_material_delta(after, ref_pv, mover, max_plies=6)
                if delta_after <= -250:
                    ref_short = _format_pv(after, ref_pv[:4])
                    ref_reason = t("coach.reason_allows_mat_loss", pv=ref_short)

        king_reason = _detect_king_safety_drop(board_before, after, mover, ref_pv=ref_pv, phase=cur_phase)
        passed_reason = _detect_allowed_passed_pawn(board_before, after, mover, ref_pv=ref_pv)

        best_reason = (
            _describe_best_reason(board_before, best_move, best_san, best_line, mover, cur_phase)
            if (best_move and best_move != played_move)
            else None
        )

        # 3) Imprecisão / Erro quando AINDA está vencendo com folga (wp_after >= 0.78)
        if still_winning:
            concrete_still = hung_txt or ref_reason or king_reason or passed_reason
            if concrete_still and best_move and best_san and best_move != played_move:
                return _pick_t(
                    "coach.inacc_winning_reason", 3, board_before, played_move,
                    san=played_san, reason=concrete_still, best=best_san,
                )
            if best_move and best_san and best_move != played_move:
                return _pick_t(
                    "coach.inacc_winning", 3, board_before, played_move,
                    san=played_san, best=best_san,
                )
            return _pick_t(
                "coach.inacc_winning_nobest", 3, board_before, played_move,
                san=played_san,
            )

        # 4) Peça pendurada com nome e casa (prioridade máxima em erros/blunders)
        if hung_txt is not None:
            if flips_game:
                base = _pick_t(
                    "coach.flip_hung", 3, board_before, played_move,
                    san=played_san, hung=hung_txt,
                )
            else:
                base = _pick_t(
                    "coach.blunder_hung", 3, board_before, played_move,
                    san=played_san, hung=hung_txt,
                )
            return _append_best_followup(
                base, board_before, played_move, best_move, best_san,
                best_line, after_line, mover, cur_phase, flips_game=flips_game,
            )

        # Seleciona a principal razão tática/posicional concreta (sem inventar!)
        if move_class == MoveClass.PERDIDO:
            primary_reason = best_reason or ref_reason or king_reason or passed_reason
            reason_names_best = bool(best_reason and primary_reason == best_reason)
        else:
            primary_reason = ref_reason or king_reason or passed_reason or best_reason
            reason_names_best = bool(best_reason and primary_reason == best_reason)

        # 5) Erro / Erro grave que VIRA a partida (wp_before >= 0.62 -> wp_after <= 0.38)
        if flips_game:
            if primary_reason:
                base = _pick_t(
                    "coach.flip_reason", 3, board_before, played_move,
                    san=played_san, reason=primary_reason,
                )
            elif ref_move_txt:
                base = _pick_t(
                    "coach.flip_ref", 3, board_before, played_move,
                    san=played_san, ref=ref_move_txt,
                )
            else:
                base = _pick_t(
                    "coach.flip_eval", 3, board_before, played_move,
                    san=played_san,
                )
            return _append_best_followup(
                base, board_before, played_move, best_move, best_san,
                best_line, after_line, mover, cur_phase,
                flips_game=True, best_already_named=reason_names_best,
            )

        # 6) Oportunidade perdida (Perdido ×)
        if move_class == MoveClass.PERDIDO:
            if primary_reason:
                base = _pick_t(
                    "coach.miss_reason", 3, board_before, played_move,
                    san=played_san, reason=primary_reason,
                )
                return _append_best_followup(
                    base, board_before, played_move, best_move, best_san,
                    best_line, after_line, mover, cur_phase,
                    best_already_named=reason_names_best,
                )
            base = _pick_t(
                "coach.miss_eval", 3, board_before, played_move,
                san=played_san, phase_in=phase_in,
            )
            return _append_best_followup(
                base, board_before, played_move, best_move, best_san,
                best_line, after_line, mover, cur_phase,
            )

        # 7) Demais Imprecisões / Erros / Erros graves com razão concreta
        if primary_reason:
            if move_class == MoveClass.ERRO_GRAVE:
                prefix = "coach.blunder_reason"
            elif move_class == MoveClass.ERRO:
                prefix = "coach.mistake_reason"
            else:
                prefix = "coach.inaccuracy_reason"
            base = _pick_t(
                prefix, 3, board_before, played_move,
                san=played_san, reason=primary_reason,
            )
            return _append_best_followup(
                base, board_before, played_move, best_move, best_san,
                best_line, after_line, mover, cur_phase,
                best_already_named=reason_names_best,
            )

        # 8) Refutação concreta do adversário na PV (sem inventar motivos inexistentes)
        if ref_move_txt:
            if move_class == MoveClass.ERRO_GRAVE:
                prefix = "coach.blunder_ref"
            elif move_class == MoveClass.ERRO:
                prefix = "coach.mistake_ref"
            else:
                prefix = "coach.inaccuracy_ref"
            base = _pick_t(
                prefix, 3, board_before, played_move,
                san=played_san, ref=ref_move_txt, phase_in=phase_in,
            )
            return _append_best_followup(
                base, board_before, played_move, best_move, best_san,
                best_line, after_line, mover, cur_phase,
            )

        # 9) Fallback honesto: sem motivo tático confirmado e sem PV -> explica a queda e a melhor linha
        if move_class == MoveClass.ERRO_GRAVE:
            prefix = "coach.blunder_eval"
        elif move_class == MoveClass.ERRO:
            prefix = "coach.mistake_eval"
        else:
            prefix = "coach.inaccuracy_eval"
        base = _pick_t(
            prefix, 3, board_before, played_move,
            san=played_san, phase_in=phase_in,
        )
        return _append_best_followup(
            base, board_before, played_move, best_move, best_san,
            best_line, after_line, mover, cur_phase,
        )

    # ---- Classes positivas ----
    cap_hang_info = _detect_captured_hanging_info(board_before, played_move, mover)
    motif = detect_move_motif(
        board_before, played_move, phase=cur_phase,
        prev_move=prev_move, prev_captured_val=prev_captured_val,
        include_hanging_capture=False,
    )
    if motif is None and cap_hang_info is not None:
        motif = t("coach.cap_hanging_sq", piece=_piece_name(cap_hang_info[0]), sq=chess.square_name(cap_hang_info[1]))

    # Brilhante (!!) com sacrifício genuíno
    if move_class == MoveClass.BRILHANTE and (sacrificed or (sacrifice_info and sacrifice_info.is_genuine)):
        sinfo = sacrifice_info
        piece_txt = (
            _piece_name(sinfo.sacrificed_piece)
            if (sinfo and sinfo.sacrificed_piece)
            else t("tactics.sac_material")
        )
        comp = sinfo.pv_compensation if sinfo else ""
        if mate_after is not None and mate_after > 0:
            detail = t("tactics.sac_detail_mate", moves=_moves_txt(mate_after))
        elif comp == "ataque_rei":
            detail = t("tactics.sac_detail_king")
        elif comp == "ganho_tatico":
            detail = t("tactics.sac_detail_tactic")
        elif comp == "igualdade":
            detail = t("tactics.sac_detail_equal")
        elif comp == "recusado":
            detail = t("tactics.sac_detail_declined")
        else:
            detail = t("tactics.sac_detail_comp")

        skip_extra = mate_after is not None and mate_after == 1
        tactical_motif = detect_move_motif(
            board_before, played_move, phase=cur_phase,
            prev_move=prev_move, prev_captured_val=prev_captured_val,
            include_hanging_capture=False,
        )
        extra = t("tactics.sac_extra", motif=tactical_motif) if (not skip_extra and tactical_motif) else ""

        if sinfo and sinfo.kind == "qualidade":
            return _pick_t(
                "coach.brilliant_exchange", 3, board_before, played_move,
                san=played_san, detail=detail, extra=extra,
            )
        if sinfo and sinfo.kind == "passivo":
            return _pick_t(
                "coach.brilliant_passive", 3, board_before, played_move,
                san=played_san, piece=piece_txt, detail=detail, extra=extra,
            )
        return _pick_t(
            "coach.brilliant_piece", 3, board_before, played_move,
            san=played_san, piece=piece_txt, detail=detail, extra=extra,
        )

    # Ótimo (!) — lance único / crítico
    only_saves_draw = (
        is_only_move
        and wp_second is not None
        and wp_second <= 0.30
        and eff_wp_after is not None
        and 0.42 <= eff_wp_after <= 0.58
    )
    only_keeps_win = (
        is_only_move
        and eff_wp_after is not None
        and eff_wp_after >= 0.68
    )

    # Sacrifício de desvio/atração para xeque-mate imediato mesmo quando classificado como Ótimo ou Melhor
    # (ex.: cache parcial sem MultiPV em 16. Qb8+ Nxb8 17. Rd8#).
    if move_class in (MoveClass.OTIMO, MoveClass.MELHOR):
        mate_sac = _detect_forced_mate_sacrifice(board_before, after, played_move, mover, mate_after=mate_after)
        if mate_sac is not None:
            return _pick_t(
                "coach.mate_sacrifice", 3, board_before, played_move,
                san=played_san, piece=_piece_name(mate_sac[0]), moves=_moves_txt(mate_sac[1]),
            )

    if move_class == MoveClass.OTIMO:
        defensive = wp_second is not None and wp_second <= 0.35 and (eff_wp_after is None or eff_wp_after < 0.62)
        if mate_after is not None and mate_after > 0:
            return _pick_t(
                "coach.great_mate", 3, board_before, played_move,
                san=played_san, moves=_moves_txt(mate_after),
            )
        if only_saves_draw:
            if motif:
                return _pick_t(
                    "coach.great_draw_motif", 3, board_before, played_move,
                    san=played_san, motif=motif,
                )
            return _pick_t("coach.great_draw", 3, board_before, played_move, san=played_san)
        if only_keeps_win:
            if motif:
                return _pick_t(
                    "coach.great_win_motif", 3, board_before, played_move,
                    san=played_san, motif=motif,
                )
            if after_line and after_line.pv:
                pv_m = _inspect_pv_motif(after, after_line.pv, mover, max_plies=4)
                if pv_m:
                    return _pick_t(
                        "coach.great_pv_motif", 3, board_before, played_move,
                        san=played_san, pv_san=pv_m[0], motif=pv_m[1],
                    )
            return _pick_t("coach.great_win", 3, board_before, played_move, san=played_san)
        if motif:
            prefix = "coach.great_def_motif" if defensive else "coach.great_atk_motif"
            return _pick_t(prefix, 3, board_before, played_move, san=played_san, motif=motif)
        if after_line and after_line.pv:
            pv_m = _inspect_pv_motif(after, after_line.pv, mover, max_plies=4)
            if pv_m:
                return _pick_t(
                    "coach.great_pv_motif", 3, board_before, played_move,
                    san=played_san, pv_san=pv_m[0], motif=pv_m[1],
                )
            if _pv_material_delta(board_before, (played_move,) + after_line.pv, mover, max_plies=6) >= 250:
                return _pick_t("coach.great_pv_mat", 3, board_before, played_move, san=played_san)
        if defensive:
            return _pick_t(
                "coach.great_def_save", 3, board_before, played_move,
                phase_in=phase_in, san=played_san,
            )
        return _pick_t(
            "coach.great_keep_adv", 3, board_before, played_move,
            phase_in=phase_in, san=played_san,
        )

    # Lance único que salva empate mesmo se classificado como Melhor
    if only_saves_draw and move_class == MoveClass.MELHOR:
        if motif:
            return _pick_t(
                "coach.great_draw_motif", 3, board_before, played_move,
                san=played_san, motif=motif,
            )
        return _pick_t("coach.great_draw", 3, board_before, played_move, san=played_san)

    if mate_after is not None and mate_after > 0:
        return _pick_t(
            "coach.keeps_mate", 3, board_before, played_move,
            san=played_san, moves=_moves_txt(mate_after),
        )

    if motif:
        if move_class == MoveClass.MELHOR:
            return _pick_t("coach.best_motif", 3, board_before, played_move, san=played_san, motif=motif)
        if move_class == MoveClass.EXCELENTE:
            return _pick_t("coach.excellent_motif", 3, board_before, played_move, san=played_san, motif=motif)
        return _pick_t("coach.good_motif", 3, board_before, played_move, san=played_san, motif=motif)

    trapped = _detect_trapped_enemy_piece(after, mover)
    if trapped and move_class in (MoveClass.MELHOR, MoveClass.EXCELENTE):
        prefix = "coach.best_motif" if move_class == MoveClass.MELHOR else "coach.excellent_motif"
        return _pick_t(prefix, 3, board_before, played_move, san=played_san, motif=trapped)

    if after_line and after_line.pv:
        pv_m = _inspect_pv_motif(after, after_line.pv, mover, max_plies=3)
        if pv_m and move_class in (MoveClass.MELHOR, MoveClass.EXCELENTE):
            return _pick_t(
                "coach.best_pv_motif", 3, board_before, played_move,
                san=played_san, pv_san=pv_m[0], motif=pv_m[1],
            )
        if (
            move_class == MoveClass.MELHOR
            and _pv_material_delta(board_before, (played_move,) + after_line.pv, mover, max_plies=5) >= 250
        ):
            return _pick_t("coach.best_pv_mat", 3, board_before, played_move, san=played_san)

    if move_class == MoveClass.MELHOR or (best_line and best_move == played_move):
        if cur_phase == GamePhase.FINAL:
            return _pick_t("coach.best_endgame", 3, board_before, played_move, san=played_san)
        return _pick_t("coach.best", 3, board_before, played_move, san=played_san)

    if move_class == MoveClass.EXCELENTE:
        if best_move and best_san and best_move != played_move:
            return _pick_t(
                "coach.excellent_alt", 3, board_before, played_move,
                san=played_san, best=best_san,
            )
        return _pick_t(
            "coach.excellent", 3, board_before, played_move,
            san=played_san, phase_in=phase_in,
        )

    # Bom (Good)
    if best_move and best_san and best_move != played_move:
        return _pick_t(
            "coach.good_alt", 3, board_before, played_move,
            san=played_san, best=best_san,
        )
    return _pick_t(
        "coach.good", 3, board_before, played_move,
        san=played_san, phase_in=phase_in,
    )


def _contains_san_leak(text: str, best_san: str, played_san: str) -> bool:
    """Retorna True se `best_san` (ou sua forma sem +/#) vazar no texto sem spoiler."""
    if not best_san or best_san == played_san:
        return False
    scrubbed = text.replace(played_san, "")
    for tok in (best_san, best_san.rstrip("+#")):
        if not tok:
            continue
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])", scrubbed):
            return True
    return False


def explain_move_blind(
    board_before: chess.Board,
    played_move: chess.Move,
    move_class: MoveClass,
    an_before: Optional[PositionAnalysis],
    an_after: Optional[PositionAnalysis],
    phase: Optional[GamePhase] = None,
    wp_after: Optional[float] = None,
    wp_before: Optional[float] = None,
) -> str:
    """Explicação sem spoiler para Blind Retry (apenas para BAD_CLASSES; vazia para lances bons).

    Explica POR QUE o lance jogado é fraco (peça pendurada + casa, mate permitido, resposta concreta
    do adversário ou queda de avaliação) SEM NUNCA mencionar `best_san` ou a linha recomendada.
    """
    if move_class not in BAD_CLASSES:
        return ""

    mover = board_before.turn
    opp = not mover
    played_san = board_before.san(played_move)
    after = board_before.copy(stack=False)
    after.push(played_move)

    best_line = an_before.top if an_before and an_before.top else None
    after_line = an_after.top if an_after and an_after.top else None
    best_move = best_line.best if best_line else None
    best_san = board_before.san(best_move) if best_move and best_move in board_before.legal_moves else ""

    cur_phase = phase if phase is not None else detect_game_phase(board_before, ply=board_before.ply())
    phase_in = _phase_in_label(cur_phase)
    eff_wp_before = wp_before if wp_before is not None else _line_wp_for_mover(best_line, mover)
    eff_wp_after = wp_after if wp_after is not None else _line_wp_for_mover(after_line, mover)

    sign = 1 if mover == chess.WHITE else -1
    mate_before = (best_line.mate * sign) if (best_line and best_line.mate is not None) else None
    mate_after = (after_line.mate * sign) if (after_line and after_line.mate is not None) else None

    allows_mate = mate_after is not None and mate_after < 0 and (mate_before is None or mate_before > 0)
    misses_mate = mate_before is not None and mate_before > 0 and (mate_after is None or mate_after <= 0)

    body = ""
    if allows_mate and mate_after is not None:
        body = _pick_t(
            "coach.allows_mate", 3, board_before, played_move,
            san=played_san, moves=_moves_txt(mate_after),
        )
    elif misses_mate and mate_before is not None:
        body = _pick_t(
            "coach.misses_mate_nobest", 3, board_before, played_move,
            san=played_san, moves=_moves_txt(mate_before),
        )
    else:
        still_winning = (
            move_class in (MoveClass.IMPRECISAO, MoveClass.ERRO)
            and eff_wp_after is not None
            and eff_wp_after >= 0.78
        )
        flips_game = (
            move_class in (MoveClass.ERRO_GRAVE, MoveClass.ERRO)
            and eff_wp_before is not None
            and eff_wp_after is not None
            and eff_wp_before >= 0.62
            and eff_wp_after <= 0.38
        )

        hung_info = _detect_hung_piece_info(board_before, after, played_move, mover, best_move=best_move)
        hung_txt = _format_hung_reason(hung_info[0], hung_info[1], hung_info[2]) if hung_info else None

        ref_pv = after_line.pv if (after_line and after_line.pv) else ()
        ref_move_txt = _format_pv(after, ref_pv[:1]) if (ref_pv and ref_pv[0] in after.legal_moves) else ""
        ref_reason: Optional[str] = None
        if ref_pv:
            ref_motif = _inspect_pv_motif(after, ref_pv, opp, max_plies=3)
            if ref_motif:
                ref_reason = t("coach.reason_allows_motif", ref_san=ref_motif[0], motif=ref_motif[1])
            else:
                delta_after = _pv_material_delta(after, ref_pv, mover, max_plies=6)
                if delta_after <= -250:
                    ref_short = _format_pv(after, ref_pv[:4])
                    ref_reason = t("coach.reason_allows_mat_loss", pv=ref_short)

        king_reason = _detect_king_safety_drop(board_before, after, mover, ref_pv=ref_pv, phase=cur_phase)
        passed_reason = _detect_allowed_passed_pawn(board_before, after, mover, ref_pv=ref_pv)
        primary_reason = ref_reason or king_reason or passed_reason

        if still_winning:
            body = _pick_t(
                "coach.inacc_winning_nobest", 3, board_before, played_move,
                san=played_san,
            )
        elif hung_txt is not None:
            prefix = "coach.flip_hung" if flips_game else "coach.blunder_hung"
            body = _pick_t(prefix, 3, board_before, played_move, san=played_san, hung=hung_txt)
        elif flips_game:
            if primary_reason:
                body = _pick_t("coach.flip_reason", 3, board_before, played_move, san=played_san, reason=primary_reason)
            elif ref_move_txt:
                body = _pick_t("coach.flip_ref", 3, board_before, played_move, san=played_san, ref=ref_move_txt)
            else:
                body = _pick_t("coach.flip_eval", 3, board_before, played_move, san=played_san)
        elif move_class == MoveClass.PERDIDO:
            if primary_reason:
                body = _pick_t("coach.miss_reason", 3, board_before, played_move, san=played_san, reason=primary_reason)
            else:
                body = _pick_t("coach.miss_eval", 3, board_before, played_move, san=played_san, phase_in=phase_in)
        elif primary_reason:
            if move_class == MoveClass.ERRO_GRAVE:
                prefix = "coach.blunder_reason"
            elif move_class == MoveClass.ERRO:
                prefix = "coach.mistake_reason"
            else:
                prefix = "coach.inaccuracy_reason"
            body = _pick_t(prefix, 3, board_before, played_move, san=played_san, reason=primary_reason)
        elif ref_move_txt:
            if move_class == MoveClass.ERRO_GRAVE:
                prefix = "coach.blunder_ref"
            elif move_class == MoveClass.ERRO:
                prefix = "coach.mistake_ref"
            else:
                prefix = "coach.inaccuracy_ref"
            body = _pick_t(prefix, 3, board_before, played_move, san=played_san, ref=ref_move_txt, phase_in=phase_in)
        else:
            if move_class == MoveClass.ERRO_GRAVE:
                prefix = "coach.blunder_eval"
            elif move_class == MoveClass.ERRO:
                prefix = "coach.mistake_eval"
            else:
                prefix = "coach.inaccuracy_eval"
            body = _pick_t(prefix, 3, board_before, played_move, san=played_san, phase_in=phase_in)

    prompt = t("coach.blind_prompt", san=played_san)
    result = f"{body} {prompt}".strip() if body else prompt

    # Salvaguarda final: nunca vazar `best_san` na explicação às cegas
    if _contains_san_leak(result, best_san, played_san):
        return prompt
    return result
