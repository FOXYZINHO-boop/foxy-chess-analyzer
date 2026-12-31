"""Classificação de lances, precisão estimada calibrada e momentos decisivos (sem Qt)."""
from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import chess
from .. import evalutil
from ..engine import PVLine, PositionAnalysis
from .criteria import BAD_CLASSES, CLASS_ORDER, MoveClass, ReviewCriteria, class_label
from .game_rating import GameRatingEstimate, _line_win_prob, estimate_game_ratings
from .openings import OpeningBook, OpeningMatch, default_opening_book
from .phase import GamePhase, detect_game_phase
from .sacrifice import (
    SacrificeAnalysis,
    analyze_sacrifice,
    captured_value,
    is_sacrifice,
    is_trivial_free_capture,
    is_trivial_recapture,
)
from .tactics import detect_move_themes, explain_move, explain_move_blind


@dataclass
class MoveReview:
    ply: int                           # 1-based (ply 1 = 1º lance das brancas)
    mover: chess.Color
    san: str
    uci: str
    move_class: MoveClass
    wp_before: float                   # probabilidade de vitória do jogador (0..1)
    wp_after: float
    wp_loss: float
    best_move: Optional[chess.Move]
    best_san: str
    best_pv_san: str
    eval_before_cp: Optional[int]
    eval_before_mate: Optional[int]
    eval_after_cp: Optional[int]
    eval_after_mate: Optional[int]
    explanation: str
    is_sacrifice: bool = False
    is_only_move: bool = False
    phase: str = ""
    tactical_themes: Tuple[str, ...] = ()
    blind_explanation: str = ""

    @property
    def class_label(self) -> str:
        """Localized display label for this move's classification."""
        return class_label(self.move_class)


@dataclass
class GameReview:
    moves: List[MoveReview] = field(default_factory=list)
    white_accuracy: float = 0.0
    black_accuracy: float = 0.0
    white_counts: Dict[MoveClass, int] = field(default_factory=dict)
    black_counts: Dict[MoveClass, int] = field(default_factory=dict)
    key_moments: List[int] = field(default_factory=list)  # plies 1-based
    opening: Optional[OpeningMatch] = None
    eval_points: List[Tuple[int, float, Optional[int], Optional[int]]] = field(default_factory=list)
    # eval_points: (ply 0..N, bar_fraction 0..1 branco, cp, mate)
    white_game_rating: Optional[GameRatingEstimate] = None
    black_game_rating: Optional[GameRatingEstimate] = None

    def move_at(self, ply: int) -> Optional[MoveReview]:
        if 1 <= ply <= len(self.moves):
            return self.moves[ply - 1]
        return None


def _move_accuracy(wp_loss: float) -> float:
    """Pontuação de precisão estimada de um lance (0..100) a partir da perda de win_prob."""
    loss_pct = max(0.0, wp_loss * 100.0)
    raw = 103.1668 * math.exp(-0.04354 * loss_pct) - 3.1669
    return max(0.0, min(100.0, raw))


def _move_weight(r: MoveReview) -> float:
    """Peso de criticidade/volatilidade do lance para cálculo calibrado da precisão."""
    if r.move_class == MoveClass.LIVRO:
        return 0.45
    # Posição já decidida sem erro relevante pesa menos
    if (r.wp_before >= 0.96 or r.wp_before <= 0.04) and r.wp_loss < 0.06:
        return 0.50
    w = 1.0
    # Posição competitiva / aguda
    if 0.15 <= r.wp_before <= 0.85:
        w += 0.35
    if r.is_only_move or r.is_sacrifice:
        w += 0.35
    # Erros graves e viradas pesam mais para refletir o impacto real na partida
    if r.wp_loss >= 0.25:
        w += 1.25
    elif r.wp_loss >= 0.12:
        w += 0.65
    elif r.wp_loss >= 0.05:
        w += 0.25
    return w


def _estimate_side_accuracy(reviews: List[MoveReview], color: chess.Color) -> float:
    """Precisão estimada (0..100) combinando média aritmética ponderada e média harmônica deslocada.

    Mantém monotonicidade estrita, intervalo [0, 100] e evita inflar a precisão quando o jogador
    comete erros graves decisivos após uma sequência de lances corretos.
    """
    side = [r for r in reviews if r.mover == color]
    if not side:
        return 0.0
    accs = [_move_accuracy(r.wp_loss) for r in side]
    weights = [_move_weight(r) for r in side]
    total_w = sum(weights)
    if total_w <= 0.0:
        return 0.0

    w_arith = sum(w * a for w, a in zip(weights, accs)) / total_w
    # Média harmônica deslocada (c=15): exata nos extremos (0->0, 100->100), penaliza blunders suavemente
    shift = 15.0
    w_harm = (total_w / sum(w / (a + shift) for w, a in zip(weights, accs))) - shift
    blended = 0.55 * w_arith + 0.45 * w_harm
    return round(max(0.0, min(100.0, blended)), 1)


def _best_alternative_calm_line(
    board_before: chess.Board,
    played_move: chess.Move,
    an_before: Optional[PositionAnalysis],
    mover: chess.Color,
    min_sac_cp: int,
    prev_move: Optional[chess.Move],
    prev_captured_val: int,
) -> Tuple[Optional[float], Optional[int]]:
    """Retorna `(wp, mate_dist)` da melhor linha alternativa não-sacrificial no MultiPV.

    `mate_dist` é a distância positiva de mate (em lances) para `mover`, ou `None` se não for mate.
    Se todas as alternativas no MultiPV também forem sacrifícios, faz fallback para a melhor
    outra linha disponível.
    """
    if not an_before or len(an_before.lines) < 2:
        return None, None

    sign = 1 if mover == chess.WHITE else -1
    fallback_wp: Optional[float] = None
    fallback_mate: Optional[int] = None

    for ln in an_before.lines:
        if ln.best is None or ln.best == played_move:
            continue
        wp = _line_win_prob(ln, mover, board_before)
        mate_dist = (ln.mate * sign) if (ln.mate is not None and (ln.mate * sign) > 0) else None
        if fallback_wp is None:
            fallback_wp = wp
            fallback_mate = mate_dist
        if ln.best in board_before.legal_moves:
            alt_sac = analyze_sacrifice(
                board_before,
                ln.best,
                min_sac_cp=min_sac_cp,
                prev_move=prev_move,
                prev_captured_val=prev_captured_val,
            )
            if not alt_sac.is_genuine:
                return wp, mate_dist
    return fallback_wp, fallback_mate


def _classify_single(
    board_before: chess.Board,
    move: chess.Move,
    ply: int,
    an_before: Optional[PositionAnalysis],
    an_after: Optional[PositionAnalysis],
    in_book: bool,
    criteria: ReviewCriteria,
    player_elo: Optional[int] = None,
    prev_move: Optional[chess.Move] = None,
    prev_captured_val: int = 0,
) -> Tuple[MoveClass, float, float, float, bool, bool, Optional[SacrificeAnalysis], GamePhase, Optional[float]]:
    mover = board_before.turn
    after = board_before.copy(stack=False)
    after.push(move)

    phase = detect_game_phase(board_before, ply, in_book=in_book)

    best_line = an_before.top if an_before else None
    second_line = an_before.lines[1] if (an_before and len(an_before.lines) >= 2) else None
    after_line = an_after.top if an_after else None

    wp_before = _line_win_prob(best_line, mover, board_before)
    wp_after = _line_win_prob(after_line, mover, after)
    wp_loss_after = max(0.0, wp_before - wp_after)

    best_move = best_line.best if best_line else None
    is_best_move = (best_move == move) or after.is_checkmate()

    # Elimina ruído de horizonte entre plies quando o lance está no MultiPV de an_before
    if is_best_move:
        wp_loss = 0.0
        wp_after = max(wp_after, wp_before)
    else:
        wp_loss = wp_loss_after
        if an_before:
            for ln in an_before.lines:
                if ln.best == move:
                    wp_pv = _line_win_prob(ln, mover, board_before)
                    wp_loss = min(wp_loss_after, max(0.0, wp_before - wp_pv))
                    wp_after = max(wp_after, wp_pv)
                    break

    if in_book and ply <= criteria.max_book_ply and wp_loss <= criteria.book_max_wp_loss:
        return MoveClass.LIVRO, wp_before, wp_after, wp_loss, False, False, None, phase, None

    legal_count = board_before.legal_moves.count()

    # Mates forçados do ponto de vista do jogador
    sign = 1 if mover == chess.WHITE else -1
    had_forced_mate = best_line is not None and best_line.mate is not None and (best_line.mate * sign) > 0
    still_forced_mate = after_line is not None and after_line.mate is not None and (after_line.mate * sign) > 0
    was_getting_mated = best_line is not None and best_line.mate is not None and (best_line.mate * sign) < 0
    now_getting_mated = after_line is not None and after_line.mate is not None and (after_line.mate * sign) < 0

    wp_second: Optional[float] = None
    second_has_forced_mate = False
    if second_line is not None and best_line is not None:
        wp_second = _line_win_prob(second_line, mover, board_before)
        second_has_forced_mate = second_line.mate is not None and (second_line.mate * sign) > 0

    raw_gap = (wp_before - wp_second) if wp_second is not None else None
    trivial_recap = is_trivial_recapture(board_before, move, prev_move, prev_captured_val)
    trivial_free = is_trivial_free_capture(board_before, move)

    # Lance único / crítico (gap entre 1ª e 2ª linha do MultiPV)
    defensive_or_endgame = (phase == GamePhase.FINAL) or (wp_second is not None and wp_second <= 0.35)
    required_great_gap = criteria.great_defensive_gap if defensive_or_endgame else criteria.great_only_move_gap
    only_move = (
        legal_count > 1
        and raw_gap is not None
        and raw_gap >= required_great_gap
        and not trivial_recap
    )

    # ---- Brilhante (!!): sacrifício genuíno (SEE + contra-captura + PV) + criticidade real ----
    if player_elo is not None and player_elo >= 1800:
        max_bril_loss = criteria.brilliant_max_wp_loss_high_elo
    elif player_elo is not None and player_elo < 1600:
        max_bril_loss = criteria.brilliant_max_wp_loss_low_elo
    else:
        max_bril_loss = criteria.brilliant_max_wp_loss

    sac_info: Optional[SacrificeAnalysis] = None
    is_brilliant = False
    if (
        legal_count > 1
        and not trivial_recap
        and not trivial_free
        and wp_loss <= max_bril_loss
        and wp_after >= criteria.brilliant_min_wp_after
    ):
        alt_calm_wp, alt_calm_mate_dist = _best_alternative_calm_line(
            board_before,
            move,
            an_before,
            mover,
            criteria.brilliant_min_sac_cp,
            prev_move,
            prev_captured_val,
        )
        # Distância de mate do lance jogado (a partir de board_before)
        played_mate_dist: Optional[int] = None
        if is_best_move and had_forced_mate and best_line is not None and best_line.mate is not None:
            played_mate_dist = best_line.mate * sign
        elif still_forced_mate and after_line is not None and after_line.mate is not None:
            played_mate_dist = (after_line.mate * sign) + 1

        # O sacrifício força mate se a melhor alternativa calma não tem mate, OU se o sacrifício
        # entrega mate curto (<= 4 lances) pelo menos 2 lances mais rápido (ex.: mate afogado Qg8+! M2 vs Nf7+ M4)
        sac_forces_mate = still_forced_mate and (
            alt_calm_mate_dist is None
            or (played_mate_dist is not None and played_mate_dist <= 4 and (alt_calm_mate_dist - played_mate_dist) >= 2)
        )
        played_wp = max(wp_after, wp_before - wp_loss)
        gap_vs_calm = (played_wp - alt_calm_wp) if alt_calm_wp is not None else None

        already_trivially_won = (
            (alt_calm_wp > criteria.brilliant_max_wp_before)
            if alt_calm_wp is not None
            else (wp_before > criteria.brilliant_max_wp_before)
        )

        if (not already_trivially_won) or sac_forces_mate:
            sac_info = analyze_sacrifice(
                board_before,
                move,
                an_before=an_before,
                an_after=an_after,
                min_sac_cp=criteria.brilliant_min_sac_cp,
                prev_move=prev_move,
                prev_captured_val=prev_captured_val,
                wp_after=wp_after,
                gap=gap_vs_calm,
                creates_forced_mate=sac_forces_mate,
                passive_preexisting_min_gap=criteria.brilliant_passive_preexisting_min_gap,
                min_piece_for_pawns_cp=criteria.brilliant_piece_for_pawns_min_cp,
            )

            if sac_info.is_genuine:
                is_piece_for_pawns = sac_info.net_sac_cp < criteria.brilliant_min_sac_cp
                if is_piece_for_pawns:
                    # Sacrifício ativo de peça por 2 peões (ex.: 10. Nxb5!! na Opera Game):
                    # exige exclusividade alta contra linha calma, aceitação na PV e ataque/vantagem clara.
                    if sac_forces_mate:
                        is_brilliant = True
                    elif (
                        gap_vs_calm is not None
                        and gap_vs_calm >= criteria.brilliant_min_gap_piece_for_pawns
                        and (is_best_move or wp_loss <= 0.010)
                        and sac_info.pv_accepted
                        and sac_info.counter_capture_cp == 0
                        and wp_after >= 0.60
                    ):
                        is_brilliant = True
                elif gap_vs_calm is not None:
                    # Com MultiPV >= 2: exige exclusividade real contra a melhor alternativa calma
                    if sac_forces_mate:
                        is_brilliant = True
                    elif sac_info.pv_accepted:
                        if (
                            gap_vs_calm >= criteria.brilliant_min_gap
                            or (
                                gap_vs_calm >= criteria.brilliant_min_gap_accepted_winning
                                and wp_after >= 0.60
                                and sac_info.pv_min_material_delta <= -criteria.brilliant_min_sac_cp
                            )
                        ):
                            is_brilliant = True
                    elif an_after is not None and an_after.top is not None and an_after.top.pv:
                        # Sacrifício recusado ("peça envenenada"): exige ser melhor/quase melhor e gap alto
                        if (
                            (is_best_move or wp_loss <= 0.010)
                            and gap_vs_calm >= criteria.brilliant_min_gap_declined
                            and sac_info.preexisting_see_cp < criteria.brilliant_min_sac_cp
                        ):
                            is_brilliant = True
                    else:
                        if gap_vs_calm >= criteria.brilliant_min_gap:
                            is_brilliant = True
                else:
                    # Sem MultiPV2 (análise single-PV): critério conservador baseado na PV confirmada
                    if (
                        is_best_move
                        and sac_info.preexisting_see_cp < criteria.brilliant_min_sac_cp
                        and (sac_forces_mate or (sac_info.pv_accepted and sac_info.net_sac_cp >= 200))
                    ):
                        is_brilliant = True

    if is_brilliant:
        return MoveClass.BRILHANTE, wp_before, wp_after, wp_loss, True, only_move, sac_info, phase, wp_second

    # ---- Ótimo (!): lance único / crítico (sem recaptura trivial ou peça completamente pendurada) ----
    if only_move and not trivial_free and (is_best_move or wp_loss <= criteria.great_max_wp_loss):
        creates_mate_great = still_forced_mate and not second_has_forced_mate
        second_not_already_won = (wp_second is None) or (wp_second <= criteria.great_max_wp_second) or creates_mate_great
        if wp_after >= criteria.great_min_wp_after and second_not_already_won:
            return MoveClass.OTIMO, wp_before, wp_after, wp_loss, False, True, sac_info, phase, wp_second

    if is_best_move or wp_loss <= criteria.best_max_wp_loss:
        return MoveClass.MELHOR, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second
    if wp_loss <= criteria.excellent_max_wp_loss:
        return MoveClass.EXCELENTE, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second
    if wp_loss <= criteria.good_max_wp_loss:
        return MoveClass.BOM, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second

    # Permitir xeque-mate forçado quando não levava mate antes -> Erro grave
    if now_getting_mated and not was_getting_mated:
        return MoveClass.ERRO_GRAVE, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second

    # Oportunidade perdida (Perdido ×): tinha ganho claro ou mate, desperdiçou mas continuou jogável (>= 0.44)
    if (
        (had_forced_mate and not still_forced_mate and wp_after >= criteria.missed_min_after_wp)
        or (
            wp_before >= criteria.missed_min_best_wp
            and wp_loss >= criteria.missed_min_wp_loss
            and wp_after >= criteria.missed_min_after_wp
        )
    ):
        return MoveClass.PERDIDO, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second

    if wp_loss <= criteria.inaccuracy_max_wp_loss:
        return MoveClass.IMPRECISAO, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second
    if wp_loss <= criteria.mistake_max_wp_loss:
        return MoveClass.ERRO, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second
    return MoveClass.ERRO_GRAVE, wp_before, wp_after, wp_loss, False, only_move, sac_info, phase, wp_second


def _select_key_moments(move_reviews: List[MoveReview], criteria: ReviewCriteria) -> List[int]:
    """Seleciona momentos decisivos relevantes (viradas, golpes !/!!, mates e blunders), evitando redundância."""
    candidates: List[Tuple[float, int, bool]] = []
    for r in move_reviews:
        bonus = 0.0
        always_keep = False
        if r.move_class == MoveClass.BRILHANTE:
            bonus += 0.55
            always_keep = True
        elif r.move_class == MoveClass.OTIMO:
            bonus += 0.32
            always_keep = True
        elif r.move_class == MoveClass.ERRO_GRAVE:
            bonus += 0.26
        elif r.move_class == MoveClass.PERDIDO:
            bonus += 0.22
        elif r.move_class == MoveClass.ERRO:
            bonus += 0.08

        # Virada real de avaliação (cruza a linha de igualdade 0.50)
        if r.wp_before >= 0.58 and r.wp_after <= 0.42:
            bonus += 0.22

        # Mudança de mate forçado
        sign = 1 if r.mover == chess.WHITE else -1
        mb = (r.eval_before_mate * sign) if r.eval_before_mate is not None else None
        ma = (r.eval_after_mate * sign) if r.eval_after_mate is not None else None
        if (ma is not None and ma < 0 and (mb is None or mb > 0)) or (mb is not None and mb > 0 and (ma is None or ma <= 0)):
            bonus += 0.25

        score = r.wp_loss + bonus
        if score >= criteria.key_moment_min_swing:
            candidates.append((score, r.ply, always_keep))

    candidates.sort(key=lambda x: (-x[0], x[1]))
    chosen: List[int] = []
    deferred: List[int] = []
    for score, ply, always_keep in candidates:
        if len(chosen) >= criteria.max_key_moments:
            break
        if not always_keep and any(abs(ply - p) <= 1 for p in chosen):
            deferred.append(ply)
            continue
        chosen.append(ply)

    # Preenche se sobrar pouco momento relevante após deduplicação
    min_fill = min(criteria.max_key_moments, max(3, criteria.max_key_moments // 2))
    for ply in deferred:
        if len(chosen) >= min_fill:
            break
        chosen.append(ply)

    return sorted(chosen)


def review_game(
    boards: List[chess.Board],
    moves: List[chess.Move],
    analyses: Dict[int, PositionAnalysis],
    criteria: Optional[ReviewCriteria] = None,
    opening_book: Optional[OpeningBook] = None,
    white_elo: Optional[int] = None,
    black_elo: Optional[int] = None,
    time_control: str = "",
    event: str = "",
) -> GameReview:
    """Gera o GameReview completo a partir das posições, lances e análises do Stockfish."""
    crit = criteria or ReviewCriteria()
    book = opening_book if opening_book is not None else default_opening_book()
    opening = book.identify(boards) if book else None
    last_book_ply = opening.last_book_ply if opening else 0

    eval_points: List[Tuple[int, float, Optional[int], Optional[int]]] = []
    for ply, b in enumerate(boards):
        an = analyses.get(ply)
        top = an.top if an else None
        if top is not None:
            frac = evalutil.bar_fraction(top.cp, top.mate)
            eval_points.append((ply, frac, top.cp, top.mate))
        elif b.is_game_over():
            res = b.result()
            if res == "1/2-1/2":
                eval_points.append((ply, 0.5, 0, None))
            else:
                m = 1 if res == "1-0" else -1
                eval_points.append((ply, 1.0 if m > 0 else 0.0, None, m))
        else:
            eval_points.append((ply, 0.5, 0, None))

    move_reviews: List[MoveReview] = []
    white_counts = {c: 0 for c in CLASS_ORDER}
    black_counts = {c: 0 for c in CLASS_ORDER}

    prev_move: Optional[chess.Move] = None
    prev_cap_val = 0

    for idx, mv in enumerate(moves):
        ply = idx + 1
        b_before = boards[idx]
        an_before = analyses.get(idx)
        an_after = analyses.get(ply)
        in_book = ply <= last_book_ply

        p_elo = white_elo if b_before.turn == chess.WHITE else black_elo
        mclass, wp_b, wp_a, wp_loss, sac, only, sac_info, phase, wp_second = _classify_single(
            b_before,
            mv,
            ply,
            an_before,
            an_after,
            in_book,
            crit,
            player_elo=p_elo,
            prev_move=prev_move,
            prev_captured_val=prev_cap_val,
        )
        san = b_before.san(mv)
        best_line = an_before.top if an_before else None
        best_mv = best_line.best if best_line else None
        best_san = b_before.san(best_mv) if (best_mv and best_mv in b_before.legal_moves) else ""
        try:
            best_pv_san = b_before.variation_san(list(best_line.pv[:6])) if best_line else ""
        except ValueError:
            best_pv_san = " ".join(m.uci() for m in best_line.pv[:6]) if best_line else ""

        expl = explain_move(
            b_before,
            mv,
            mclass,
            an_before,
            an_after,
            sacrificed=sac,
            sacrifice_info=sac_info,
            phase=phase,
            prev_move=prev_move,
            prev_captured_val=prev_cap_val,
            is_only_move=only,
            wp_second=wp_second,
            wp_after=wp_a,
            wp_before=wp_b,
        )
        blind_expl = (
            explain_move_blind(
                b_before,
                mv,
                mclass,
                an_before,
                an_after,
                phase=phase,
                wp_after=wp_a,
                wp_before=wp_b,
            )
            if mclass in BAD_CLASSES
            else ""
        )
        themes = detect_move_themes(
            b_before,
            mv,
            an_after=an_after,
            phase=phase,
            prev_move=prev_move,
            prev_captured_val=prev_cap_val,
        )
        after_top = an_after.top if an_after else None

        mr = MoveReview(
            ply=ply,
            mover=b_before.turn,
            san=san,
            uci=mv.uci(),
            move_class=mclass,
            wp_before=wp_b,
            wp_after=wp_a,
            wp_loss=wp_loss,
            best_move=best_mv,
            best_san=best_san,
            best_pv_san=best_pv_san,
            eval_before_cp=best_line.cp if best_line else None,
            eval_before_mate=best_line.mate if best_line else None,
            eval_after_cp=after_top.cp if after_top else None,
            eval_after_mate=after_top.mate if after_top else None,
            explanation=expl,
            is_sacrifice=sac,
            is_only_move=only,
            phase=phase.value,
            tactical_themes=themes,
            blind_explanation=blind_expl,
        )
        move_reviews.append(mr)
        if b_before.turn == chess.WHITE:
            white_counts[mclass] += 1
        else:
            black_counts[mclass] += 1

        prev_cap_val = captured_value(b_before, mv)
        prev_move = mv

    key_moments = _select_key_moments(move_reviews, crit)
    white_game_rating, black_game_rating = estimate_game_ratings(
        boards,
        moves,
        analyses,
        time_control=time_control,
        event=event,
        opening_book=book,
        criteria=crit,
    )

    return GameReview(
        moves=move_reviews,
        white_accuracy=_estimate_side_accuracy(move_reviews, chess.WHITE),
        black_accuracy=_estimate_side_accuracy(move_reviews, chess.BLACK),
        white_counts=white_counts,
        black_counts=black_counts,
        key_moments=key_moments,
        opening=opening,
        eval_points=eval_points,
        white_game_rating=white_game_rating,
        black_game_rating=black_game_rating,
    )
