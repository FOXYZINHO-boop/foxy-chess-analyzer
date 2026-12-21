"""Detecção tática determinística via python-chess + análise da PV do Stockfish e explicações em pt-BR (sem Qt)."""
from __future__ import annotations
from typing import List, Optional, Tuple
import chess
from .. import evalutil
from ..engine import PositionAnalysis
from .criteria import BAD_CLASSES, MoveClass
from .phase import GamePhase, PHASE_IN_LABEL, detect_game_phase, king_zone_pressure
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
]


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


def _is_fem(pt: chess.PieceType) -> bool:
    return pt in (chess.QUEEN, chess.ROOK)


def _artigo_nome(pt: chess.PieceType) -> str:
    """Artigo definido + nome da peça em pt-BR (ex.: 'a dama', 'o cavalo')."""
    return f"{'a' if _is_fem(pt) else 'o'} {PIECE_NAME[pt]}"


def _do_da_nome(pt: chess.PieceType) -> str:
    """Contração de + artigo + peça (ex.: 'da dama', 'do cavalo')."""
    return f"{'da' if _is_fem(pt) else 'do'} {PIECE_NAME[pt]}"


def _no_na_nome(pt: chess.PieceType) -> str:
    """Contração em + artigo + peça (ex.: 'na dama', 'no rei')."""
    return f"{'na' if _is_fem(pt) else 'no'} {PIECE_NAME[pt]}"


def _adj(pt: chess.PieceType, masc: str, fem: str) -> str:
    return fem if _is_fem(pt) else masc


def _lances_txt(n: int) -> str:
    n_abs = abs(n)
    return "1 lance" if n_abs == 1 else f"{n_abs} lances"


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
            targets.append((10000, PIECE_NAME[p.piece_type]))
        elif pval >= 300 and (pval > att_val or not after.is_attacked_by(opp, sq)):
            targets.append((pval, PIECE_NAME[p.piece_type]))
    if len(targets) >= 2:
        targets.sort(key=lambda t: -t[0])
        return f"cria um garfo atacando {targets[0][1]} e {targets[1][1]}"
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
                    return f"crava {_artigo_nome(p.piece_type)} {_adj(p.piece_type, 'adversário', 'adversária')} contra o rei"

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
                    return f"crava {_artigo_nome(front.piece_type)} na linha {_do_da_nome(behind.piece_type)}"
            break
    return None


def _detect_skewer(after: chess.Board, to_sq: int, mover: chess.Color) -> Optional[str]:
    opp = not mover
    piece = after.piece_at(to_sq)
    if piece is None or piece.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        return None
    att_val = PIECE_VAL[piece.piece_type]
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
                if front.piece_type == chess.KING or not after.is_attacked_by(opp, bsq) or PIECE_VAL[behind.piece_type] >= att_val:
                    return f"aplica um espeto {_no_na_nome(front.piece_type)} expondo {_artigo_nome(behind.piece_type)} atrás"
            break
    return None


def _detect_discovered(before: chess.Board, after: chess.Board, move: chess.Move, mover: chess.Color) -> Optional[str]:
    opp = not mover
    opp_king = after.king(opp)
    if after.is_check() and opp_king is not None:
        checkers = list(after.checkers())
        if len(checkers) >= 2:
            return "aplica um xeque duplo descoberto"
        if any(sq != move.to_square for sq in checkers):
            return "aplica um xeque descoberto"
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
                        return f"revela um ataque descoberto contra {_artigo_nome(tp.piece_type)}"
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
        # Oferta tática ativa na casa
        if static_exchange_eval(after, move.to_square) < 180:
            return None

    # Referência de SEE do jogador ANTES de o adversário capturar em `to_square`
    if not after.is_check():
        ref_board = after.copy(stack=False)
        ref_board.turn = mover
        ref_board.ep_square = None
    else:
        ref_board = before

    # Verifica o defensor mais natural (mais barato) que recapturaria em `to_square`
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
            return f"desvia {_artigo_nome(def_pc.piece_type)} para criar ameaça de xeque-mate"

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
                best_desc = f"sobrecarrega/desvia {_artigo_nome(def_pc.piece_type)} da defesa {_do_da_nome(vpc.piece_type)}"
            else:
                best_desc = f"atrai/desvia {_artigo_nome(def_pc.piece_type)} abrindo linha contra {_artigo_nome(vpc.piece_type)}"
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

    # Se o adversário pode recapturar em `move.to_square`, simula a recaptura mais barata primeiro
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
        # Se a própria peça-alvo saiu da casa para recapturar, ela escapou
        cur_pc = check_board.piece_at(vsq)
        if cur_pc is None or cur_pc != vpc:
            continue
        # Exige que exista atacante de `mover` (outro que não a peça que acabou de capturar)
        attackers_now = [asq for asq in check_board.attackers(mover, vsq) if asq != exclude_sq]
        if not attackers_now:
            continue
        pre_see = static_exchange_eval(before, vsq)
        post_see = static_exchange_eval(check_board, vsq)
        if post_see >= 250 and (post_see - pre_see) >= 200:
            return f"elimina o defensor {_do_da_nome(vpc.piece_type)}"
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
        return f"promove o peão a {PIECE_NAME[move.promotion]}"
    pc = after.piece_at(move.to_square)
    if pc is None or pc.piece_type != chess.PAWN:
        return None
    rank = chess.square_rank(move.to_square)
    dist_promo = (7 - rank) if mover == chess.WHITE else rank
    if dist_promo <= 1 and _is_passed_pawn(after, move.to_square, mover):
        return "avança peão passado às portas da promoção"
    if phase == GamePhase.FINAL and dist_promo <= 2 and _is_passed_pawn(after, move.to_square, mover):
        if static_exchange_eval(after, move.to_square) == 0:
            return "avança peão passado decisivo no final"
    return None


def _detect_trapped_enemy_piece(after: chess.Board, mover: chess.Color) -> Optional[str]:
    """Detecta se uma peça adversária (>= 300) atacada ficou sem casa segura para escapar."""
    opp = not mover
    for sq, pc in after.piece_map().items():
        if pc.color != opp or PIECE_VAL[pc.piece_type] < 300:
            continue
        if not after.is_attacked_by(mover, sq):
            continue
        # Só interessa se ficar parada perde material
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
            return f"prende {_artigo_nome(pc.piece_type)} {_adj(pc.piece_type, 'adversário', 'adversária')} sem casa segura"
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
        return "insere um xeque intermediário antes de recapturar"
    return None


def _detect_hung_piece(before: chess.Board, after: chess.Board, mover: chess.Color) -> Optional[str]:
    """Detecta com SEE corrigido se o lance deixou uma peça nossa (>= 300) pendurada ou perdendo material."""
    opp = not mover
    worst: Tuple[int, Optional[chess.PieceType]] = (0, None)
    cap_val = captured_value(before, after.peek()) if after.move_stack else 0

    for sq, pc in after.piece_map().items():
        if pc.color != mover or PIECE_VAL[pc.piece_type] < 300:
            continue
        see_after = static_exchange_eval(after, sq)
        net_loss = see_after - cap_val
        if net_loss < 220:
            continue
        # Verifica se a peça já estava igualmente pendurada antes do lance
        was_pc = before.piece_at(sq)
        if was_pc is not None and was_pc.color == mover and was_pc.piece_type == pc.piece_type:
            if not before.is_check() and before.is_attacked_by(opp, sq):
                b_opp = before.copy(stack=False)
                b_opp.turn = opp
                b_opp.ep_square = None
                if static_exchange_eval(b_opp, sq) >= see_after - 50:
                    continue
        if net_loss > worst[0]:
            worst = (net_loss, pc.piece_type)

    if worst[1] is not None:
        return f"deixa {_artigo_nome(worst[1])} vulnerável à captura"
    return None


def _detect_captured_hanging(before: chess.Board, move: chess.Move, mover: chess.Color) -> Optional[str]:
    opp = not mover
    cap = before.piece_at(move.to_square)
    if cap and cap.color == opp and PIECE_VAL[cap.piece_type] >= 300:
        if not before.is_attacked_by(opp, move.to_square):
            return f"captura {_artigo_nome(cap.piece_type)} {_adj(cap.piece_type, 'pendurado', 'pendurada')}"
    return None


def detect_move_motif(
    before: chess.Board,
    move: chess.Move,
    phase: Optional[GamePhase] = None,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
) -> Optional[str]:
    """Retorna o principal motivo tático confirmado do lance, ou None se incerto."""
    mover = before.turn
    after = before.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return "dá xeque-mate"
    for fn in (
        lambda: _detect_fork(after, move.to_square, mover),
        lambda: _detect_discovered(before, after, move, mover),
        lambda: _detect_skewer(after, move.to_square, mover),
        lambda: _detect_pin(before, after, move.to_square, mover),
        lambda: _detect_deflection_or_overload(before, after, move, mover),
        lambda: _detect_removing_defender(before, after, move, mover),
        lambda: _detect_promotion_or_passed_pawn(before, after, move, mover, phase=phase),
        lambda: _detect_zwischenzug(before, after, move, prev_move, prev_captured_val),
        lambda: _detect_captured_hanging(before, move, mover),
    ):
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
        return ("xeque-mate",)

    checks = (
        ("garfo", lambda: _detect_fork(after, move.to_square, mover)),
        ("descoberto", lambda: _detect_discovered(before, after, move, mover)),
        ("espeto", lambda: _detect_skewer(after, move.to_square, mover)),
        ("cravada", lambda: _detect_pin(before, after, move.to_square, mover)),
        ("desvio", lambda: _detect_deflection_or_overload(before, after, move, mover)),
        ("eliminação do defensor", lambda: _detect_removing_defender(before, after, move, mover)),
        ("promoção/peão passado", lambda: _detect_promotion_or_passed_pawn(before, after, move, mover, phase=phase)),
        ("lance intermediário", lambda: _detect_zwischenzug(before, after, move, prev_move, prev_captured_val)),
    )
    for tag, fn in checks:
        if fn():
            themes.append(tag)

    if an_after and an_after.top and an_after.top.pv:
        sign = 1 if mover == chess.WHITE else -1
        if an_after.top.mate is not None and (an_after.top.mate * sign) > 0:
            themes.append("mate forçado")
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
    for idx, m in enumerate(pv[:max_plies]):
        if m not in b.legal_moves:
            break
        if b.turn == target_color:
            san = b.san(m)
            motif = detect_move_motif(b, m)
            if motif and "captura" not in motif:
                return san, motif
        b.push(m)
    return None


def _format_pv(board: chess.Board, pv: Tuple[chess.Move, ...]) -> str:
    try:
        return board.variation_san(list(pv))
    except ValueError:
        return " ".join(m.uci() for m in pv)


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
) -> str:
    """Gera explicação tática honesta em pt-BR (somente fatos confirmados no tabuleiro/PV)."""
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

    if move_class == MoveClass.LIVRO:
        return "Lance teórico conhecido de abertura (base ECO)."

    if after.is_checkmate():
        return f"{played_san} encerra a partida com xeque-mate."

    sign = 1 if mover == chess.WHITE else -1
    mate_before = (best_line.mate * sign) if (best_line and best_line.mate is not None) else None
    mate_after = (after_line.mate * sign) if (after_line and after_line.mate is not None) else None

    # ---- Classes negativas (Imprecisão, Erro, Perdido, Erro grave) ----
    if move_class in BAD_CLASSES:
        reasons: List[str] = []
        if mate_after is not None and mate_after < 0 and (mate_before is None or mate_before > 0):
            reasons.append(f"permite xeque-mate forçado em {_lances_txt(mate_after)}")
        elif mate_before is not None and mate_before > 0 and (mate_after is None or mate_after <= 0):
            reasons.append(f"desperdiça xeque-mate forçado em {_lances_txt(mate_before)} com {best_san}")

        hung = _detect_hung_piece(board_before, after, mover)
        if hung:
            reasons.append(hung)

        # Inspeciona a refutação do adversário na PV após o lance jogado
        if after_line and after_line.pv:
            ref_pv = after_line.pv
            if not reasons:
                ref_motif = _inspect_pv_motif(after, ref_pv, opp, max_plies=3)
                if ref_motif:
                    reasons.append(f"permite {ref_motif[0]}, que {ref_motif[1]}")
            if not reasons:
                delta_after = _pv_material_delta(after, ref_pv, mover, max_plies=6)
                if delta_after <= -250:
                    ref_short = _format_pv(after, ref_pv[:4])
                    reasons.append(f"permite perda de material na refutação ({ref_short})")

        # Para "Perdido" ou quando ainda sem razão concreta, checa o golpe perdido em `best_move` / PV
        if (move_class == MoveClass.PERDIDO or not reasons) and best_move and best_move != played_move:
            best_motif = detect_move_motif(board_before, best_move, phase=cur_phase)
            if best_motif:
                reasons.append(f"deixa passar {best_san}, que {best_motif}")
            elif best_line and best_line.pv:
                pv_best_motif = _inspect_pv_motif(board_before, best_line.pv, mover, max_plies=4)
                if pv_best_motif:
                    reasons.append(f"perde a chance de jogar {best_san} visando {pv_best_motif[0]} ({pv_best_motif[1]})")
                elif _pv_material_delta(board_before, best_line.pv, mover, max_plies=6) >= 250:
                    reasons.append(f"desperdiça ganho de material iniciado por {best_san}")

        if reasons:
            base = f"{played_san} " + "; ".join(reasons[:2]) + "."
        else:
            if move_class == MoveClass.PERDIDO:
                base = f"{played_san} desperdiça uma vantagem clara {PHASE_IN_LABEL[cur_phase]}."
            else:
                base = f"{played_san} piora a avaliação {PHASE_IN_LABEL[cur_phase]}."

        if best_line and best_move and best_move != played_move:
            pv_txt = _format_pv(board_before, best_line.pv[:5])
            sc_before = evalutil.format_score(best_line.cp, best_line.mate)
            sc_after = evalutil.format_score(after_line.cp, after_line.mate) if after_line else "?"
            return f"{base} Melhor: {pv_txt} ({sc_before} → {sc_after})."
        return base

    # ---- Classes positivas ----
    motif = detect_move_motif(
        board_before, played_move, phase=cur_phase,
        prev_move=prev_move, prev_captured_val=prev_captured_val,
    )

    if move_class == MoveClass.BRILHANTE and (sacrificed or (sacrifice_info and sacrifice_info.is_genuine)):
        sinfo = sacrifice_info
        piece_do_da = _do_da_nome(sinfo.sacrificed_piece) if (sinfo and sinfo.sacrificed_piece) else "de material"
        piece_art = _artigo_nome(sinfo.sacrificed_piece) if (sinfo and sinfo.sacrificed_piece) else "material"
        if sinfo and sinfo.kind == "qualidade":
            intro = f"Sacrifício brilhante de qualidade com {played_san}"
        elif sinfo and sinfo.kind == "passivo":
            intro = f"Sacrifício brilhante ({played_san}, deixando {piece_art} em oferta)"
        else:
            intro = f"Sacrifício brilhante {piece_do_da} com {played_san}"

        comp = sinfo.pv_compensation if sinfo else ""
        if mate_after is not None and mate_after > 0:
            detail = f" forçando xeque-mate em {_lances_txt(mate_after)}"
        elif comp == "ataque_rei":
            detail = " abrindo ataque perigoso ao rei adversário"
        elif comp == "ganho_tatico":
            detail = " com recuperação tática vantajosa na linha do Stockfish"
        elif comp == "igualdade":
            detail = " como recurso decisivo para segurar a posição"
        elif comp == "recusado":
            detail = " (oferta envenenada que o adversário não pode aceitar sem piorar)"
        else:
            detail = " com compensação concreta confirmada pelo Stockfish"

        skip_extra = mate_after is not None and mate_after == 1
        extra = f" e {motif}" if (not skip_extra and motif and "captura" not in motif) else ""
        return f"{intro}{detail}{extra}."

    if move_class == MoveClass.OTIMO:
        defensive = wp_second is not None and wp_second <= 0.35 and (wp_after is None or wp_after < 0.62)
        if mate_after is not None and mate_after > 0:
            return f"Lance único decisivo: {played_san} força xeque-mate em {_lances_txt(mate_after)}."
        if motif:
            prefix = "Defesa única precisa" if defensive else "Lance único preciso"
            return f"{prefix}: {played_san} {motif}."
        if after_line and after_line.pv:
            pv_m = _inspect_pv_motif(after, after_line.pv, mover, max_plies=4)
            if pv_m:
                return f"Lance único preciso: {played_san} prepara {pv_m[0]}, que {pv_m[1]}."
            if _pv_material_delta(board_before, (played_move,) + after_line.pv, mover, max_plies=6) >= 250:
                return f"Lance único preciso: {played_san} garante ganho de material na sequência."
        if defensive:
            return f"Defesa única precisa {PHASE_IN_LABEL[cur_phase]}: {played_san} salva a posição diante de alternativas perdidas."
        return f"Lance único preciso {PHASE_IN_LABEL[cur_phase]}: {played_san} mantém a vantagem diante de alternativas bem piores."

    if mate_after is not None and mate_after > 0:
        return f"{played_san} mantém xeque-mate forçado em {_lances_txt(mate_after)}."

    if motif:
        return f"{played_san} {motif}."

    trapped = _detect_trapped_enemy_piece(after, mover)
    if trapped and move_class in (MoveClass.MELHOR, MoveClass.EXCELENTE):
        return f"{played_san} {trapped}."

    if after_line and after_line.pv:
        pv_m = _inspect_pv_motif(after, after_line.pv, mover, max_plies=3)
        if pv_m and move_class in (MoveClass.MELHOR, MoveClass.EXCELENTE):
            return f"{played_san} prepara {pv_m[0]}, que {pv_m[1]}."
        if _pv_material_delta(board_before, (played_move,) + after_line.pv, mover, max_plies=5) >= 250 and move_class == MoveClass.MELHOR:
            return f"{played_san} acompanha a linha principal do Stockfish com ganho material."

    if best_line and best_move == played_move:
        if cur_phase == GamePhase.FINAL:
            return "Melhor lance técnico no final segundo o Stockfish."
        return "Acompanha a recomendação principal do Stockfish."

    if best_line and best_move and best_move != played_move:
        sc_before = evalutil.format_score(best_line.cp, best_line.mate)
        sc_after = evalutil.format_score(after_line.cp, after_line.mate) if after_line else "?"
        return f"Lance sólido {PHASE_IN_LABEL[cur_phase]} ({sc_before} → {sc_after}); alternativa principal: {best_san}."
    return f"Lance sólido {PHASE_IN_LABEL[cur_phase]} dentro da avaliação da posição."
