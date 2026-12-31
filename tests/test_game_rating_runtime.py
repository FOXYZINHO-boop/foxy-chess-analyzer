"""Stage 2 QA tests for Foxy Game Rating runtime, SQLite compatibility, i18n, and Qt UI."""
from __future__ import annotations

import ast
import copy
import io
import json
import math
import os
import shutil
import string
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
import chess.pgn
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from foxy import pgn_io
from foxy.analysis_job import GameAnalysis
from foxy.config import Settings
from foxy.engine import PVLine, PositionAnalysis
from foxy.game import GameModel
from foxy.i18n import get_language, is_rtl, set_language, t
from foxy.paths import app_root
from foxy.review import (
    GameRatingEstimate,
    classify_time_control,
    default_opening_book,
    estimate_game_ratings,
    load_rating_model,
    review_game,
)
from foxy.review import game_rating as gr
from foxy.review.criteria import ReviewCriteria
from foxy.review.openings import OpeningBook
from foxy.storage import Storage

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTED_LANGUAGES = ("en", "pt", "es", "ru", "zh", "ar")
REQUIRED_RATING_I18N_KEYS = (
    "review.foxy_rating",
    "review.foxy_rating_na",
    "review.foxy_rating_tip",
    "review.foxy_rating_tip_assumed",
    "review.foxy_rating_na_tip",
    "review.tc_bullet",
    "review.tc_blitz",
    "review.tc_rapid",
    "review.tc_classical",
)

# 32-move (64-ply) Sicilian game with rich non-book middlegame/endgame (>20 informative moves/side)
LONG_GAME_MOVES = (
    "1. e4 c5 2. d4 cxd4 3. Nf3 Nc6 4. Nxd4 g6 5. Nxc6 bxc6 6. Bd2 Bg7 "
    "7. Bc3 Bxc3+ 8. Nxc3 Nf6 9. Be2 O-O 10. Bf3 Qb6 11. b3 Qb4 12. Qd2 Ba6 "
    "13. O-O-O Bb5 14. e5 Ne8 15. Ne2 Qa3+ 16. Kb1 Rd8 17. Qc3 Nc7 "
    "18. Nd4 Nd5 19. Bxd5 cxd5 20. Nxb5 Qa6 21. Nd4 Rb8 22. Nf3 Rfc8 "
    "23. Qb2 Qe2 24. Rxd5 e6 25. Rxd7 Qxf2 26. Rhd1 Qxg2 27. Nd2 Qxh2 "
    "28. Nc4 Qh4 29. R7d2 Rxc4 30. bxc4 Rxb2+ 31. Kxb2 Kg7 32. Kc1 Qf4 0-1"
)

# Real ECO Ruy Lopez line (10 plies of standard book theory) + 12 non-book plies per side
RUY_LOPEZ_GAME_MOVES = (
    "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 "
    "6. Re1 b5 7. Bb3 d6 8. c3 O-O 9. h3 Na5 10. Bc2 c5 "
    "11. d4 Qc7 12. Nbd2 cxd4 13. cxd4 Nc6 14. Nb3 a5 15. Be3 a4 "
    "16. Nbd2 Bd7 17. Rc1 Qb7 18. Nf1 Rfc8 19. Ng3 g6 20. Qd2 Bf8 "
    "21. Bh6 Bxh6 22. Qxh6 Nxd4 23. Nxd4 exd4 24. Qd2 Qb6 25. Rcd1 Rc4 *"
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _clean_runtime_state():
    prev_lang = get_language()
    gr.clear_rating_model_cache()
    set_language("en")
    yield
    gr.clear_rating_model_cache()
    set_language(prev_lang)
    inst = QApplication.instance()
    if inst is not None:
        inst.setLayoutDirection(Qt.LeftToRight)


def _extract_placeholders(text: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in string.Formatter().parse(text)
        if field_name is not None
    }


def _parse_game(
    moves_text: str,
    *,
    time_control: Optional[str] = "600+0",
    event: str = "Rated Rapid game",
    white: str = "Alice",
    black: str = "Bob",
    white_elo: str = "1720",
    black_elo: str = "1680",
) -> chess.pgn.Game:
    headers = [
        f'[Event "{event}"]',
        '[Site "Local"]',
        '[Date "2026.12.30"]',
        f'[White "{white}"]',
        f'[Black "{black}"]',
        '[Result "0-1"]',
    ]
    if white_elo:
        headers.append(f'[WhiteElo "{white_elo}"]')
    if black_elo:
        headers.append(f'[BlackElo "{black_elo}"]')
    if time_control is not None:
        headers.append(f'[TimeControl "{time_control}"]')
    pgn = "\n".join(headers) + "\n\n" + moves_text + "\n"
    game = chess.pgn.read_game(io.StringIO(pgn))
    assert game is not None
    return game


def _make_synthetic_analyses(
    boards: List[chess.Board],
    moves: List[chess.Move],
    *,
    white_cp_loss_per_move: int = 12,
    black_cp_loss_per_move: int = 45,
    second_line_gap_cp: int = 65,
    base_cp: int = 20,
) -> Dict[int, PositionAnalysis]:
    """Build deterministic MultiPV=2 analyses with controllable per-side CP loss.

    When ``cp_loss == 0`` for a side, the played move is set as PV #1 so
    ``is_best_move`` triggers zero wp_loss. When ``cp_loss > 0``, PV #1 is a
    different legal move (when available) with better score than ``an_after``.
    """
    analyses: Dict[int, PositionAnalysis] = {}
    cur_cp = base_cp

    for idx, b in enumerate(boards):
        legal = list(b.legal_moves)
        if not legal:
            analyses[idx] = PositionAnalysis(
                fen=b.fen(),
                target_depth=14,
                multipv=2,
                lines=[],
                finished=True,
                engine_name="SyntheticSF",
            )
            continue

        mover = b.turn
        sign = 1 if mover == chess.WHITE else -1
        loss = white_cp_loss_per_move if mover == chess.WHITE else black_cp_loss_per_move

        played = moves[idx] if idx < len(moves) else legal[0]
        alt = next((m for m in legal if m != played), played)

        if loss <= 0 or idx >= len(moves) or alt == played:
            pv1_move = played
            pv2_move = alt
            best_cp = cur_cp
        else:
            pv1_move = alt
            pv2_move = played
            # Give PV #1 a higher score for the mover than what appears after the played move
            best_cp = cur_cp

        # Keep scores bounded in a realistic middlegame band so win_prob stays sensitive
        best_cp = max(-220, min(220, best_cp))
        second_cp = best_cp - sign * second_line_gap_cp

        lines = [
            PVLine(multipv=1, depth=14, cp=best_cp, mate=None, pv=(pv1_move,)),
        ]
        if pv2_move != pv1_move:
            pv2_cp = best_cp - sign * loss if pv2_move == played and loss > 0 else second_cp
            # Ensure PV2 reflects gap if loss == 0, or realistic loss if played is PV2
            lines.append(
                PVLine(multipv=2, depth=14, cp=pv2_cp, mate=None, pv=(pv2_move,))
            )

        analyses[idx] = PositionAnalysis(
            fen=b.fen(),
            target_depth=14,
            multipv=2,
            lines=lines,
            finished=True,
            engine_name="SyntheticSF",
        )

        # Next position's evaluation reflects the mover's loss, then gently mean-reverts
        # across moves so subsequent losses remain in the informative win-probability region.
        if idx < len(moves):
            after_cp = best_cp - sign * loss
            cur_cp = max(-200, min(200, after_cp))

    return analyses


def _make_exact_loss_analyses(
    boards: List[chess.Board],
    moves: List[chess.Move],
    *,
    white_losses_cp: List[int],
    black_losses_cp: List[int],
    gap_cp: int = 80,
) -> Dict[int, PositionAnalysis]:
    """Create analyses where each White/Black ply drops eval from 0 cp by an exact CP amount.

    Uses PV #1 = alternative legal move (cp=0) and PV #2 = second alternative (cp=-gap*sign),
    and sets ``an_after`` indirectly via a separate controlled drop when needed; or puts
    played move on PV #2 with exact cp = -loss*sign when loss > 0, and PV #1 = played when loss == 0.
    Note: ``game_rating`` uses ``min(wp_loss_after, wp_before - wp_pv)`` if played move is in PV,
    so placing played move outside PV ensures ``wp_loss == wp_loss_after`` cleanly.
    """
    analyses: Dict[int, PositionAnalysis] = {}
    w_i = 0
    b_i = 0

    # We set each position's top cp to an alternating target:
    # To avoid coupling ply i's after-eval with ply i+1's before-eval, we can rely on
    # PV-line lookup OR carefully set before/after. Simpler and exact:
    # Keep top eval = 0 cp at every ply EXCEPT when we want a loss: we put the played
    # move in an_before.lines with cp = -sign * loss AND set an_after.top.cp = -sign * loss?
    # Wait: if an_after is ALSO ply+1's an_before, ply+1 starts at -sign * loss (advantage for opponent).
    # That's totally valid! Because opponent's wp_before is symmetric around 0, we just clamp cur_cp.
    cur_cp = 0
    for idx, b in enumerate(boards):
        legal = list(b.legal_moves)
        if not legal:
            analyses[idx] = PositionAnalysis(
                fen=b.fen(),
                target_depth=14,
                multipv=2,
                lines=[],
                finished=True,
                engine_name="SyntheticSF",
            )
            continue

        mover = b.turn
        sign = 1 if mover == chess.WHITE else -1
        if idx < len(moves):
            played = moves[idx]
            if mover == chess.WHITE:
                loss = white_losses_cp[w_i % len(white_losses_cp)]
                w_i += 1
            else:
                loss = black_losses_cp[b_i % len(black_losses_cp)]
                b_i += 1
        else:
            played = legal[0]
            loss = 0

        others = [m for m in legal if m != played]
        if loss == 0 or not others:
            pv1 = played
            pv2 = others[0] if others else None
            lines = [PVLine(multipv=1, depth=14, cp=cur_cp, mate=None, pv=(pv1,))]
            if pv2 is not None:
                lines.append(
                    PVLine(multipv=2, depth=14, cp=cur_cp - sign * gap_cp, mate=None, pv=(pv2,))
                )
            next_cp = cur_cp
        else:
            pv1 = others[0]
            pv2 = others[1] if len(others) >= 2 else None
            lines = [PVLine(multipv=1, depth=14, cp=cur_cp, mate=None, pv=(pv1,))]
            if pv2 is not None:
                lines.append(
                    PVLine(multipv=2, depth=14, cp=cur_cp - sign * gap_cp, mate=None, pv=(pv2,))
                )
            next_cp = cur_cp - sign * loss

        analyses[idx] = PositionAnalysis(
            fen=b.fen(),
            target_depth=14,
            multipv=2,
            lines=lines,
            finished=True,
            engine_name="SyntheticSF",
        )
        cur_cp = max(-250, min(250, next_cp))

    return analyses


# ---------------------------------------------------------------------------
# 1. Valid estimate, coherent uncertainty interval, monotonicity, & 1:1 parity
# ---------------------------------------------------------------------------
def test_valid_white_black_estimates_interval_monotonicity_and_calibration_parity():
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts import rating_calibration as rc

    game = _parse_game(LONG_GAME_MOVES, time_control="600+0", event="Rated Rapid game")
    model = GameModel(game)
    analyses = _make_synthetic_analyses(
        model.boards,
        model.moves,
        white_cp_loss_per_move=10,
        black_cp_loss_per_move=70,
        second_line_gap_cp=75,
    )

    w_est, b_est = estimate_game_ratings(
        model.boards,
        model.moves,
        analyses,
        time_control="600+0",
        event="Rated Rapid game",
    )
    assert isinstance(w_est, GameRatingEstimate)
    assert isinstance(b_est, GameRatingEstimate)

    for est in (w_est, b_est):
        assert est.lower < est.rating < est.upper
        assert est.half_width > 0
        assert est.rating - est.lower <= est.half_width
        assert est.upper - est.rating <= est.half_width
        assert est.informative_moves >= 10
        assert est.time_control == "rapid"
        assert est.time_control_assumed is False
        assert 0.0 < est.confidence_level <= 1.0

    # Lower loss -> higher rating (both game-level and feature-level monotonicity)
    clean_analyses = _make_exact_loss_analyses(
        model.boards,
        model.moves,
        white_losses_cp=[0, 0, 5, 0, 0],
        black_losses_cp=[0, 5, 0, 5, 0],
    )
    blunder_analyses = _make_exact_loss_analyses(
        model.boards,
        model.moves,
        white_losses_cp=[220, 180, 250, 160, 210],
        black_losses_cp=[200, 240, 190, 220, 210],
    )
    w_clean, b_clean = estimate_game_ratings(
        model.boards, model.moves, clean_analyses, time_control="300+0"
    )
    w_blunder, b_blunder = estimate_game_ratings(
        model.boards, model.moves, blunder_analyses, time_control="300+0"
    )
    assert w_clean is not None and w_blunder is not None
    assert b_clean is not None and b_blunder is not None
    assert w_clean.rating > w_blunder.rating
    assert b_clean.rating > b_blunder.rating

    # 1:1 parity with scripts/rating_calibration.py (all 41 V2 features + predictions across all 4 TCs)
    assert gr.FEATURE_NAMES == rc.FEATURE_NAMES == gr.V1_FEATURE_NAMES
    assert gr.V2_FEATURE_NAMES == rc.V2_FEATURE_NAMES
    assert len(gr.V2_FEATURE_NAMES) == 41

    rt_feats = gr.extract_side_rating_features(model.boards, model.moves, analyses)
    cal_feats = rc.extract_side_features(model.boards, model.moves, analyses)
    loaded_model = gr.default_rating_model()
    assert loaded_model is not None
    assert loaded_model["schema_version"] == 2
    assert loaded_model["model_type"] == "hybrid_ridge_gbdt"

    for color in (chess.WHITE, chess.BLACK):
        rf = rt_feats[color]
        cf = cal_feats[color]
        assert rf is not None and cf is not None
        assert rf.informative_moves == cf.informative_moves
        for fname in gr.V2_FEATURE_NAMES:
            assert getattr(rf, fname) == pytest.approx(getattr(cf, fname), abs=1e-12)

        for tc in ("bullet", "blitz", "rapid", "classical"):
            rt_est = gr.estimate_from_features(rf, tc, loaded_model)
            cal_est = rc.estimate_game_rating(cf, tc, loaded_model)
            assert rt_est is not None and cal_est is not None
            assert rt_est.rating == cal_est["rating"]
            assert rt_est.lower == cal_est["lower"]
            assert rt_est.upper == cal_est["upper"]
            assert rt_est.half_width == cal_est["half_width"]
            assert rt_est.informative_moves == cal_est["informative_moves"]
            assert rt_est.time_control == cal_est["time_control"]
            assert rt_est.confidence_level == pytest.approx(
                loaded_model["uncertainty"]["target_coverage"], abs=1e-12
            )


# ---------------------------------------------------------------------------
# 2. Exclusion of real ECO opening book moves and single-legal moves
# ---------------------------------------------------------------------------
def _empty_opening_book(tmp_path: Path) -> OpeningBook:
    book = OpeningBook(path=tmp_path / "nonexistent_eco.tsv")
    assert len(book) == 0
    return book


def test_excludes_real_eco_opening_book_moves(tmp_path):
    game = _parse_game(RUY_LOPEZ_GAME_MOVES, time_control="300+0")
    model = GameModel(game)
    book = default_opening_book()
    opening = book.identify(model.boards)
    assert opening is not None and opening.last_book_ply >= 10

    # Zero-loss book moves so every book ply satisfies wp_loss <= book_max_wp_loss
    analyses = _make_synthetic_analyses(
        model.boards,
        model.moves,
        white_cp_loss_per_move=0,
        black_cp_loss_per_move=0,
    )

    with_book = gr.extract_side_rating_features(
        model.boards,
        model.moves,
        analyses,
        opening_book=book,
        min_informative_moves=1,
    )
    empty_book = _empty_opening_book(tmp_path)
    without_book = gr.extract_side_rating_features(
        model.boards,
        model.moves,
        analyses,
        opening_book=empty_book,
        min_informative_moves=1,
    )

    crit = ReviewCriteria()
    expected_white_book = sum(
        1
        for idx in range(len(model.moves))
        if (idx + 1) <= min(opening.last_book_ply, crit.max_book_ply)
        and model.boards[idx].turn == chess.WHITE
        and model.boards[idx].legal_moves.count() > 1
    )
    expected_black_book = sum(
        1
        for idx in range(len(model.moves))
        if (idx + 1) <= min(opening.last_book_ply, crit.max_book_ply)
        and model.boards[idx].turn == chess.BLACK
        and model.boards[idx].legal_moves.count() > 1
    )
    assert expected_white_book >= 5 and expected_black_book >= 5
    assert with_book[chess.WHITE] is not None and without_book[chess.WHITE] is not None
    assert with_book[chess.BLACK] is not None and without_book[chess.BLACK] is not None
    assert (
        without_book[chess.WHITE].informative_moves - with_book[chess.WHITE].informative_moves
        == expected_white_book
    )
    assert (
        without_book[chess.BLACK].informative_moves - with_book[chess.BLACK].informative_moves
        == expected_black_book
    )

    # Purely book game (e.g. 12 plies all in ECO book) must return None for both sides
    short_boards = model.boards[: opening.last_book_ply + 1]
    short_moves = model.moves[: opening.last_book_ply]
    short_an = {k: v for k, v in analyses.items() if k <= opening.last_book_ply}
    w_est, b_est = estimate_game_ratings(
        short_boards, short_moves, short_an, opening_book=book
    )
    assert w_est is None and b_est is None


def test_excludes_single_legal_moves(tmp_path):
    # Custom endgame sequence from a non-start FEN containing verified single-legal-move
    # plies (board.legal_moves.count() == 1) for Black interspersed with multi-legal plies.
    start_fen = "7k/R7/5K2/8/8/8/8/8 b - - 0 1"
    b = chess.Board(start_fen)
    boards = [b.copy(stack=False)]
    moves: List[chess.Move] = []
    uci_seq = [
        "h8g8",  # Black: 1 legal move
        "a7a8",  # White
        "g8h7",  # Black: 1 legal move
        "a8a7",  # White
        "h7h8",  # Black
        "a7b7",  # White
        "h8g8",  # Black: 1 legal move
        "b7a7",  # White
        "g8h8",  # Black
        "a7b7",  # White
        "h8g8",  # Black: 1 legal move
        "b7a7",  # White
        "g8h8",  # Black
        "a7c7",  # White
        "h8g8",  # Black: 1 legal move
        "c7a7",  # White
        "g8h8",  # Black
        "a7d7",  # White
        "h8g8",  # Black: 1 legal move
        "d7a7",  # White
        "g8h8",  # Black
        "a7e7",  # White
        "h8g8",  # Black: 1 legal move
        "e7a7",  # White
    ]
    for u in uci_seq:
        mv = chess.Move.from_uci(u)
        assert mv in b.legal_moves, f"Illegal move {u} in {b.fen()}"
        moves.append(mv)
        b.push(mv)
        boards.append(b.copy(stack=False))

    black_forced = sum(
        1
        for i in range(len(moves))
        if boards[i].turn == chess.BLACK and boards[i].legal_moves.count() == 1
    )
    black_non_forced = sum(
        1
        for i in range(len(moves))
        if boards[i].turn == chess.BLACK and boards[i].legal_moves.count() > 1
    )
    white_non_forced = sum(
        1
        for i in range(len(moves))
        if boards[i].turn == chess.WHITE and boards[i].legal_moves.count() > 1
    )
    assert black_forced >= 5
    assert black_non_forced < 10
    assert white_non_forced >= 10

    empty_book = _empty_opening_book(tmp_path)
    analyses = _make_synthetic_analyses(boards, moves, white_cp_loss_per_move=10, black_cp_loss_per_move=10)
    feats = gr.extract_side_rating_features(
        boards, moves, analyses, opening_book=empty_book, min_informative_moves=1
    )
    assert feats[chess.BLACK] is not None
    assert feats[chess.BLACK].informative_moves == black_non_forced
    assert feats[chess.WHITE] is not None
    assert feats[chess.WHITE].informative_moves == white_non_forced

    # Because forced moves are excluded, Black drops below min_informative_moves (10) -> None,
    # while White (>= 10 non-forced moves) still gets a valid estimate!
    w_est, b_est = estimate_game_ratings(
        boards, moves, analyses, time_control="300+0", opening_book=empty_book
    )
    assert w_est is not None
    assert b_est is None


# ---------------------------------------------------------------------------
# 3. None returns: < min_informative_moves, missing/corrupt model, partial analyses
# ---------------------------------------------------------------------------
def test_returns_none_below_min_informative_moves_boundary(tmp_path):
    game = _parse_game(LONG_GAME_MOVES, time_control="300+0")
    model = GameModel(game)
    empty_book = _empty_opening_book(tmp_path)

    # 18 plies -> 9 White moves, 9 Black moves (< 10) -> both None
    b9 = model.boards[:19]
    m9 = model.moves[:18]
    a9 = _make_synthetic_analyses(b9, m9)
    assert estimate_game_ratings(b9, m9, a9, opening_book=empty_book) == (None, None)

    # 19 plies -> 10 White moves, 9 Black moves -> White valid, Black None
    b10w = model.boards[:20]
    m10w = model.moves[:19]
    a10w = _make_synthetic_analyses(b10w, m10w)
    w_est, b_est = estimate_game_ratings(b10w, m10w, a10w, opening_book=empty_book)
    assert w_est is not None and w_est.informative_moves == 10
    assert b_est is None

    # 20 plies -> 10 White moves, 10 Black moves -> both valid
    b10 = model.boards[:21]
    m10 = model.moves[:20]
    a10 = _make_synthetic_analyses(b10, m10)
    w_est2, b_est2 = estimate_game_ratings(b10, m10, a10, opening_book=empty_book)
    assert w_est2 is not None and w_est2.informative_moves == 10
    assert b_est2 is not None and b_est2.informative_moves == 10


def test_returns_none_on_missing_or_corrupt_model_files(tmp_path, monkeypatch):
    # 1. Missing file
    assert load_rating_model(tmp_path / "missing.json") is None

    # 2. Various corrupt payloads
    corrupt_payloads = [
        "{not valid json",
        "[]",
        json.dumps({"scaler": {}, "intercept": 1500}),  # missing weights & uncertainty
        json.dumps({
            "scaler": {"mean": {}, "std": {}},
            "intercept": "not_a_number",
            "weights": {},
            "uncertainty": {},
        }),
        json.dumps({
            "scaler": {"mean": {k: 0.0 for k in gr.FEATURE_NAMES}, "std": {k: 1.0 for k in gr.FEATURE_NAMES}},
            "intercept": 1500.0,
            "weights": {k: (float("nan") if k == "mean_loss" else 1.0) for k in gr.FEATURE_NAMES},
            "uncertainty": {},
        }),
        json.dumps({
            "min_informative_moves": 0,
            "scaler": {"mean": {k: 0.0 for k in gr.FEATURE_NAMES}, "std": {k: 1.0 for k in gr.FEATURE_NAMES}},
            "intercept": 1500.0,
            "weights": {k: 1.0 for k in gr.FEATURE_NAMES},
            "uncertainty": {},
        }),
    ]
    for idx, payload in enumerate(corrupt_payloads):
        p = tmp_path / f"corrupt_{idx}.json"
        p.write_text(payload, encoding="utf-8")
        assert load_rating_model(p) is None

    # 3. Runtime graceful fallback when packaged asset is missing
    empty_root = tmp_path / "empty_bundle"
    empty_root.mkdir()
    monkeypatch.setattr(gr, "app_root", lambda: empty_root)
    gr.clear_rating_model_cache()
    assert gr.default_rating_model() is None

    game = _parse_game(LONG_GAME_MOVES, time_control="300+0")
    model = GameModel(game)
    analyses = _make_synthetic_analyses(model.boards, model.moves)
    assert estimate_game_ratings(model.boards, model.moves, analyses) == (None, None)
    rev = review_game(model.boards, model.moves, analyses, time_control="300+0")
    assert rev.white_game_rating is None and rev.black_game_rating is None


def test_returns_none_on_incomplete_or_partial_analyses():
    game = _parse_game(LONG_GAME_MOVES, time_control="300+0")
    model = GameModel(game)
    full_an = _make_synthetic_analyses(model.boards, model.moves)

    # Partial prefix (only first 12 plies analyzed -> < 10 moves/side)
    partial_prefix = {ply: an for ply, an in full_an.items() if ply <= 12}
    assert estimate_game_ratings(model.boards, model.moves, partial_prefix) == (None, None)

    # Every odd ply missing -> no move has both an_before and an_after!
    sparse_an = {ply: an for ply, an in full_an.items() if ply % 2 == 0}
    assert estimate_game_ratings(model.boards, model.moves, sparse_an) == (None, None)

    # Empty lines on most positions
    empty_lines_an = {
        ply: PositionAnalysis(
            fen=an.fen, target_depth=14, multipv=2, lines=[], finished=False
        )
        for ply, an in full_an.items()
    }
    assert estimate_game_ratings(model.boards, model.moves, empty_lines_an) == (None, None)


# ---------------------------------------------------------------------------
# 4. TimeControl fallback + PyInstaller _MEIPASS / app_root loading
# ---------------------------------------------------------------------------
def test_time_control_fallback_and_classification():
    game = _parse_game(LONG_GAME_MOVES, time_control=None, event="Casual Game")
    model = GameModel(game)
    analyses = _make_synthetic_analyses(model.boards, model.moves)

    # Absent or unknown TimeControl -> falls back to reference_time_control ("blitz") with assumed=True
    for raw_tc, ev in (
        ("", "Casual Game"),
        ("-", "Casual Game"),
        ("?", ""),
        ("*", "Friendly Match"),
        ("1/86400", "Daily Chess"),
        ("unknown_format", ""),
    ):
        assert classify_time_control(raw_tc, ev) is None
        w_est, b_est = estimate_game_ratings(
            model.boards, model.moves, analyses, time_control=raw_tc, event=ev
        )
        assert w_est is not None and b_est is not None
        assert w_est.time_control == "blitz"
        assert b_est.time_control == "blitz"
        assert w_est.time_control_assumed is True
        assert b_est.time_control_assumed is True

    # Event fallback when TimeControl is "-" but Event names Rapid -> rapid, assumed=False
    w_ev, _ = estimate_game_ratings(
        model.boards, model.moves, analyses, time_control="-", event="Rated Rapid tournament"
    )
    assert w_ev is not None
    assert w_ev.time_control == "rapid"
    assert w_ev.time_control_assumed is False

    # Explicit numeric headers across all 4 classes -> assumed=False
    for raw_tc, expected_tc in (
        ("60+0", "bullet"),
        ("180+2", "blitz"),
        ("600+0", "rapid"),
        ("1800+30", "classical"),
    ):
        w_est, _ = estimate_game_ratings(
            model.boards, model.moves, analyses, time_control=raw_tc
        )
        assert w_est is not None
        assert w_est.time_control == expected_tc
        assert w_est.time_control_assumed is False


def test_pyinstaller_meipass_and_app_root_model_loading(tmp_path, monkeypatch):
    real_model_path = REPO_ROOT / "assets" / "rating_model.json"
    assert real_model_path.is_file()
    base_data = json.loads(real_model_path.read_text(encoding="utf-8"))
    assert base_data.get("schema_version") == 2

    # 1. Monkeypatch sys._MEIPASS to a temp bundle containing V2 assets/rating_model.json
    meipass_dir = tmp_path / "frozen_meipass"
    (meipass_dir / "assets").mkdir(parents=True)
    custom_meipass = copy.deepcopy(base_data)
    custom_meipass["linear"]["intercept"] = 1888.5
    (meipass_dir / "assets" / "rating_model.json").write_text(
        json.dumps(custom_meipass), encoding="utf-8"
    )

    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)
    gr.clear_rating_model_cache()
    assert gr.rating_model_path() == meipass_dir / "assets" / "rating_model.json"
    loaded_meipass = gr.default_rating_model()
    assert loaded_meipass is not None
    assert loaded_meipass["linear"]["intercept"] == pytest.approx(1888.5)

    # 2. Monkeypatch app_root() directly to a different temp dir with V2 mutation
    alt_dir = tmp_path / "alt_app_root"
    (alt_dir / "assets").mkdir(parents=True)
    custom_alt = copy.deepcopy(base_data)
    custom_alt["linear"]["intercept"] = 1444.25
    (alt_dir / "assets" / "rating_model.json").write_text(
        json.dumps(custom_alt), encoding="utf-8"
    )

    monkeypatch.setattr(gr, "app_root", lambda: alt_dir)
    gr.clear_rating_model_cache()
    assert gr.rating_model_path() == alt_dir / "assets" / "rating_model.json"
    loaded_alt = gr.default_rating_model()
    assert loaded_alt is not None
    assert loaded_alt["linear"]["intercept"] == pytest.approx(1444.25)

    # 3. Cache invalidation & backwards-compatible V1 model loading via app_root()
    v1_payload = {
        "schema_version": 1,
        "min_informative_moves": 10,
        "feature_names": list(gr.V1_FEATURE_NAMES),
        "scaler": {
            "mean": {k: 0.0 for k in gr.V1_FEATURE_NAMES},
            "std": {k: 1.0 for k in gr.V1_FEATURE_NAMES},
        },
        "intercept": 1612.75,
        "weights": {k: (-100.0 if "loss" in k else 20.0) for k in gr.V1_FEATURE_NAMES},
        "time_control_offsets": {tc: 0.0 for tc in gr.SUPPORTED_TIME_CONTROLS},
        "uncertainty": {
            "target_coverage": 0.80,
            "n_ref": 25.0,
            "quantile_factor": 1.28,
            "global_scale": 150.0,
            "time_control_scales": {tc: 150.0 for tc in gr.SUPPORTED_TIME_CONTROLS},
            "min_half_width": 60,
            "max_half_width": 450,
        },
    }
    (alt_dir / "assets" / "rating_model.json").write_text(
        json.dumps(v1_payload), encoding="utf-8"
    )
    gr.clear_rating_model_cache()
    loaded_v1 = gr.default_rating_model()
    assert loaded_v1 is not None
    assert loaded_v1["schema_version"] == 1
    assert loaded_v1["intercept"] == pytest.approx(1612.75)


def test_v2_real_artifact_monotonicity_uncertainty_and_corrupt_rejection(tmp_path):
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts import rating_calibration as rc

    real_path = REPO_ROOT / "assets" / "rating_model.json"
    v2_model = load_rating_model(real_path)
    assert v2_model is not None
    assert v2_model["schema_version"] == 2
    assert v2_model["model_type"] == "hybrid_ridge_gbdt"

    game = _parse_game(LONG_GAME_MOVES, time_control="600+0", event="Rated Rapid game")
    gm = GameModel(game)
    clean_an = _make_exact_loss_analyses(
        gm.boards, gm.moves, white_losses_cp=[0, 0, 5, 0, 0], black_losses_cp=[0, 5, 0, 5, 0]
    )
    blunder_an = _make_exact_loss_analyses(
        gm.boards,
        gm.moves,
        white_losses_cp=[220, 180, 250, 160, 210],
        black_losses_cp=[200, 240, 190, 220, 210],
    )

    clean_feats = gr.extract_side_rating_features(gm.boards, gm.moves, clean_an)
    blunder_feats = gr.extract_side_rating_features(gm.boards, gm.moves, blunder_an)
    w_clean_f = clean_feats[chess.WHITE]
    w_blunder_f = blunder_feats[chess.WHITE]
    assert w_clean_f is not None and w_blunder_f is not None

    # Clean > Blunder across all 4 TCs, valid bounds, and half_width non-increasing with moves
    for tc in ("bullet", "blitz", "rapid", "classical"):
        e_clean = gr.estimate_from_features(w_clean_f, tc, v2_model)
        e_blunder = gr.estimate_from_features(w_blunder_f, tc, v2_model)
        assert e_clean is not None and e_blunder is not None
        assert e_clean.lower < e_clean.rating < e_clean.upper
        assert e_blunder.lower < e_blunder.rating < e_blunder.upper
        assert e_clean.rating > e_blunder.rating

        short_dict = dict(w_clean_f.to_dict())
        short_dict["informative_moves"] = 10
        short_dict["log_informative_moves"] = math.log1p(10)
        long_dict = dict(w_clean_f.to_dict())
        long_dict["informative_moves"] = 70
        long_dict["log_informative_moves"] = math.log1p(70)
        e_short = gr.estimate_from_features(short_dict, tc, v2_model)
        e_long = gr.estimate_from_features(long_dict, tc, v2_model)
        assert e_short is not None and e_long is not None
        assert e_short.half_width >= e_long.half_width

    # V2 corrupt JSON rejection: gr.load_rating_model -> None, rc.load_rating_model -> ValueError
    corrupt_v2_cases = []

    bad_sv = copy.deepcopy(v2_model)
    bad_sv["schema_version"] = 3
    corrupt_v2_cases.append(("bad_schema_version", bad_sv))

    bad_mtype = copy.deepcopy(v2_model)
    bad_mtype["model_type"] = "unsupported_v99"
    corrupt_v2_cases.append(("bad_model_type", bad_mtype))

    no_gbdt = copy.deepcopy(v2_model)
    del no_gbdt["gbdt"]
    corrupt_v2_cases.append(("missing_gbdt", no_gbdt))

    no_linear = copy.deepcopy(v2_model)
    del no_linear["linear"]
    corrupt_v2_cases.append(("missing_linear", no_linear))

    bad_wlin = copy.deepcopy(v2_model)
    bad_wlin["w_linear"] = float("nan")
    corrupt_v2_cases.append(("nan_w_linear", bad_wlin))

    bad_wgbdt = copy.deepcopy(v2_model)
    bad_wgbdt["w_gbdt"] = "not_a_float"
    corrupt_v2_cases.append(("invalid_w_gbdt", bad_wgbdt))

    bad_feat_idx = copy.deepcopy(v2_model)
    bad_feat_idx["gbdt"]["trees"][0]["f"][0] = 999
    corrupt_v2_cases.append(("oob_tree_feat_idx", bad_feat_idx))

    bad_child_idx = copy.deepcopy(v2_model)
    bad_child_idx["gbdt"]["trees"][0]["l"][0] = 999
    corrupt_v2_cases.append(("oob_tree_child_idx", bad_child_idx))

    cycle_tree = copy.deepcopy(v2_model)
    cycle_tree["gbdt"]["trees"][0]["l"][0] = 0
    corrupt_v2_cases.append(("cycle_in_tree", cycle_tree))

    nan_thresh = copy.deepcopy(v2_model)
    nan_thresh["gbdt"]["trees"][0]["t"][0] = float("nan")
    corrupt_v2_cases.append(("nan_tree_threshold", nan_thresh))

    zero_std = copy.deepcopy(v2_model)
    zero_std["linear"]["scaler"]["std"]["mean_loss"] = 0.0
    corrupt_v2_cases.append(("zero_linear_std", zero_std))

    bad_min_moves = copy.deepcopy(v2_model)
    bad_min_moves["min_informative_moves"] = 0
    corrupt_v2_cases.append(("zero_min_moves", bad_min_moves))

    for label, payload in corrupt_v2_cases:
        p = tmp_path / f"corrupt_v2_{label}.json"
        p.write_text(json.dumps(payload), encoding="utf-8")
        assert gr.load_rating_model(p) is None, f"Expected None for corrupt V2 case: {label}"
        with pytest.raises(ValueError):
            rc.load_rating_model(p)


def test_v1_backwards_compatibility_runtime_and_calibration(tmp_path):
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts import rating_calibration as rc

    v1_dict = {
        "schema_version": 1,
        "disclaimer": rc.DEFAULT_DISCLAIMER,
        "min_informative_moves": 10,
        "reference_time_control": "blitz",
        "supported_time_controls": list(gr.SUPPORTED_TIME_CONTROLS),
        "feature_names": list(gr.V1_FEATURE_NAMES),
        "scaler": {
            "mean": {k: 0.05 for k in gr.V1_FEATURE_NAMES},
            "std": {k: 0.05 for k in gr.V1_FEATURE_NAMES},
        },
        "intercept": 1500.0,
        "weights": {
            "mean_loss": -180.0,
            "log_mean_loss": -80.0,
            "difficulty_weighted_loss": -90.0,
            "mean_difficulty": 20.0,
            "severe_error_rate": -60.0,
            "blunder_rate": -70.0,
            "exact_best_rate": 110.0,
        },
        "time_control_offsets": {
            "bullet": -50.0,
            "blitz": 0.0,
            "rapid": 60.0,
            "classical": 120.0,
        },
        "rating_bounds": {"min": 100, "max": 3500},
        "uncertainty": {
            "target_coverage": 0.80,
            "n_ref": 25.0,
            "quantile_factor": 1.28,
            "global_scale": 140.0,
            "time_control_scales": {
                "bullet": 160.0,
                "blitz": 140.0,
                "rapid": 120.0,
                "classical": 100.0,
            },
            "min_half_width": 60,
            "max_half_width": 450,
        },
    }
    p = tmp_path / "v1_compat.json"
    p.write_text(json.dumps(v1_dict), encoding="utf-8")

    rt_m = gr.load_rating_model(p)
    cal_m = rc.load_rating_model(p)
    assert rt_m is not None

    # Positional 8-arg constructor works untouched
    feat = gr.PlayerGameFeatures(0.02, math.log1p(2.0), 0.022, 0.07, 0.04, 0.0, 0.62, 24)
    for tc in gr.SUPPORTED_TIME_CONTROLS:
        e_rt = gr.estimate_from_features(feat, tc, rt_m)
        e_cal = rc.estimate_game_rating(feat, tc, cal_m)
        assert e_rt is not None and e_cal is not None
        assert e_rt.rating == e_cal["rating"]
        assert e_rt.lower == e_cal["lower"]
        assert e_rt.upper == e_cal["upper"]
        assert e_rt.half_width == e_cal["half_width"]
        assert e_rt.lower < e_rt.rating < e_rt.upper


# ---------------------------------------------------------------------------
# 5. Qt-free & heavy-ML-free AST purity check on game_rating.py & rating_calibration.py
# ---------------------------------------------------------------------------
def test_game_rating_module_ast_purity():
    paths = (
        REPO_ROOT / "foxy" / "review" / "game_rating.py",
        REPO_ROOT / "scripts" / "rating_calibration.py",
    )
    forbidden_prefixes = (
        "PySide",
        "PyQt",
        "Qt",
        "sklearn",
        "scikit",
        "torch",
        "scipy",
        "numpy",
        "pandas",
        "xgboost",
        "lightgbm",
    )

    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for bad in forbidden_prefixes:
                        assert not alias.name.startswith(bad) and bad not in alias.name, (
                            f"Forbidden import in {path.name}: {alias.name}"
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for bad in forbidden_prefixes:
                    assert not mod.startswith(bad) and bad not in mod, (
                        f"Forbidden from-import in {path.name}: {mod}"
                    )
                for alias in node.names:
                    for bad in forbidden_prefixes:
                        assert not alias.name.startswith(bad) and bad not in alias.name, (
                            f"Forbidden imported symbol in {path.name}: {alias.name}"
                        )


# ---------------------------------------------------------------------------
# 6. Backwards compatibility with legacy SQLite games (reload without Stockfish)
# ---------------------------------------------------------------------------
def test_legacy_sqlite_reload_without_stockfish_computes_rating_and_handles_short(tmp_path):
    st = Storage(tmp_path / "legacy.db")

    # Save a full analyzed game WITHOUT passing a review (mimicking pre-Stage-2 DB rows)
    full_game = _parse_game(LONG_GAME_MOVES, time_control="600+0", event="Rated Rapid game")
    full_model = GameModel(full_game)
    full_an = _make_synthetic_analyses(full_model.boards, full_model.moves)
    ga_full = GameAnalysis(
        positions=full_an,
        target_depth=14,
        multipv=2,
        elapsed_s=1.2,
        completed=True,
        engine_name="LegacySF",
    )
    st.save_game_analysis(full_game, ga_full, review=None, source="pgn")

    reloaded = st.find_saved_analysis(full_game)
    assert reloaded is not None and reloaded.completed is True
    rev = review_game(
        full_model.boards,
        full_model.moves,
        reloaded.positions,
        time_control=full_game.headers.get("TimeControl", ""),
        event=full_game.headers.get("Event", ""),
    )
    assert rev.white_game_rating is not None
    assert rev.black_game_rating is not None
    assert rev.white_game_rating.time_control == "rapid"
    assert rev.white_game_rating.time_control_assumed is False
    assert rev.white_game_rating.lower < rev.white_game_rating.rating < rev.white_game_rating.upper

    # Save a short / partial legacy game -> reloads cleanly and returns None ratings without error
    short_game = _parse_game("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *", time_control=None, event="Casual")
    short_model = GameModel(short_game)
    short_an = _make_synthetic_analyses(short_model.boards, short_model.moves)
    # Drop last 2 positions to make it partial too
    partial_short_an = {k: v for k, v in short_an.items() if k <= 4}
    ga_short = GameAnalysis(
        positions=partial_short_an,
        target_depth=12,
        multipv=1,
        elapsed_s=0.3,
        completed=False,
        engine_name="LegacySF",
    )
    st.save_game_analysis(short_game, ga_short, review=None, source="pgn")

    reloaded_short = st.find_saved_analysis(short_game)
    assert reloaded_short is not None
    rev_short = review_game(
        short_model.boards,
        short_model.moves,
        reloaded_short.positions,
        time_control=short_game.headers.get("TimeControl", ""),
        event=short_game.headers.get("Event", ""),
    )
    assert rev_short.white_game_rating is None
    assert rev_short.black_game_rating is None


# ---------------------------------------------------------------------------
# 7. 6-language i18n parity & transparent non-Chess.com disclaimer check
# ---------------------------------------------------------------------------
def test_six_language_i18n_rating_keys_placeholders_and_disclaimer():
    i18n_dir = REPO_ROOT / "assets" / "i18n"
    catalogs: Dict[str, Dict[str, str]] = {}
    for code in EXPECTED_LANGUAGES:
        p = i18n_dir / f"{code}.json"
        assert p.is_file(), f"Missing locale catalog: {p}"
        catalogs[code] = json.loads(p.read_text(encoding="utf-8"))

    en_cat = catalogs["en"]
    for key in REQUIRED_RATING_I18N_KEYS:
        assert key in en_cat and en_cat[key].strip()

    for code in EXPECTED_LANGUAGES:
        cat = catalogs[code]
        for key in REQUIRED_RATING_I18N_KEYS:
            assert key in cat, f"Missing {key} in {code}"
            val = cat[key]
            assert isinstance(val, str) and val.strip() != "", f"Empty {key} in {code}"
            assert _extract_placeholders(val) == _extract_placeholders(en_cat[key]), (
                f"Placeholder mismatch in {code}:{key}: {val!r} vs {en_cat[key]!r}"
            )

        # Transparent non-Chess.com disclaimer present in both active tooltips and formats cleanly
        for tip_key in ("review.foxy_rating_tip", "review.foxy_rating_tip_assumed"):
            raw_tip = cat[tip_key]
            assert "Chess.com" in raw_tip, f"Missing non-Chess.com disclaimer in {code}:{tip_key}"
            assert "Foxy" in raw_tip, f"Missing Foxy attribution in {code}:{tip_key}"
            formatted = raw_tip.format(
                rating=1750,
                range="\u20661450\u20132050\u2069",
                confidence=80,
                moves=24,
                tc=cat["review.tc_rapid"],
            )
            assert "1750" in formatted and "24" in formatted and cat["review.tc_rapid"] in formatted


# ---------------------------------------------------------------------------
# 8. Offscreen Qt UI tests: ReviewPanel & MainWindow (EN / PT / AR RTL + 1280x720)
# ---------------------------------------------------------------------------
def test_ui_review_panel_populated_na_retranslate_rtl_and_1280x720(app, tmp_path):
    from foxy.ui.mainwindow import MainWindow

    st = Storage(tmp_path / "ui_rating.db")
    full_game = _parse_game(LONG_GAME_MOVES, time_control="600+0", event="Rated Rapid game")
    full_model = GameModel(full_game)
    full_an = _make_synthetic_analyses(
        full_model.boards,
        full_model.moves,
        white_cp_loss_per_move=12,
        black_cp_loss_per_move=55,
    )
    st.save_game_analysis(
        full_game,
        GameAnalysis(
            positions=full_an,
            target_depth=14,
            multipv=2,
            elapsed_s=0.5,
            completed=True,
            engine_name="SyntheticSF",
        ),
        review=None,
        source="pgn",
    )

    w = MainWindow(Settings(live_analysis=False, language="en"), storage=st)
    try:
        w.resize(1280, 720)
        w.show()
        w.load_game(full_game)
        app.processEvents()

        # Reloaded from SQLite without Stockfish -> review & ratings populated
        assert w.game_review is not None
        w_est = w.game_review.white_game_rating
        b_est = w.game_review.black_game_rating
        assert w_est is not None and b_est is not None

        rp = w.review_panel
        assert rp.isVisible() is True

        expected_w_range = f"\u2066{w_est.lower}\u2013{w_est.upper}\u2069"
        expected_b_range = f"\u2066{b_est.lower}\u2013{b_est.upper}\u2069"

        assert str(w_est.rating) in rp.white_rating_val.text()
        assert expected_w_range in rp.white_rating_val.text()
        assert str(b_est.rating) in rp.black_rating_val.text()
        assert expected_b_range in rp.black_rating_val.text()
        assert rp.white_rating_val.property("muted") == "false"
        assert rp.black_rating_val.property("muted") == "false"
        assert "Chess.com" in rp.white_rating_val.toolTip()
        assert "Rapid" in rp.white_rating_val.toolTip()

        # Live language switching across EN, PT, and AR (RTL) + 1280x720 non-clipping geometry check
        for lang, expected_lbl, expected_tc in (
            ("en", "Foxy Rating", "Rapid"),
            ("pt", "Rating Foxy", "Rápida"),
            ("ar", "تصنيف Foxy", "سريع"),
        ):
            w.set_app_language(lang)
            app.processEvents()

            assert rp.white_rating_lbl.text() == expected_lbl
            assert rp.black_rating_lbl.text() == expected_lbl
            assert expected_w_range in rp.white_rating_val.text()
            assert expected_b_range in rp.black_rating_val.text()
            assert expected_tc in rp.white_rating_val.toolTip()
            assert "Chess.com" in rp.white_rating_val.toolTip()

            if lang == "ar":
                assert w.layoutDirection() == Qt.RightToLeft
                assert rp.layoutDirection() == Qt.RightToLeft
                # Rating numeric values stay LTR-isolated even in Arabic RTL
                assert rp.white_rating_val.layoutDirection() == Qt.LeftToRight
                assert rp.black_rating_val.layoutDirection() == Qt.LeftToRight
            else:
                assert w.layoutDirection() == Qt.LeftToRight

            # Verify 1280x720 layout: cards and rating labels stay inside parent bounds without overlap/clipping
            assert w.width() == 1280 and w.height() == 720
            for card, r_lbl, r_val in (
                (rp.white_card, rp.white_rating_lbl, rp.white_rating_val),
                (rp.black_card, rp.black_rating_lbl, rp.black_rating_val),
            ):
                assert card.isVisible() and card.width() > 80 and card.height() > 28
                assert r_lbl.isVisible() and r_lbl.width() > 20 and r_lbl.height() > 8
                assert r_val.isVisible() and r_val.width() > 40 and r_val.height() > 8
                # Labels live inside their card's sub-row widget; map to card coordinates
                lbl_top_left = r_lbl.mapTo(card, r_lbl.rect().topLeft())
                val_top_left = r_val.mapTo(card, r_val.rect().topLeft())
                lbl_rect = r_lbl.rect().translated(lbl_top_left)
                val_rect = r_val.rect().translated(val_top_left)
                assert lbl_rect.left() >= 0 and lbl_rect.right() <= card.width()
                assert val_rect.left() >= 0 and val_rect.right() <= card.width()
                assert lbl_rect.bottom() <= card.height()
                assert val_rect.bottom() <= card.height()
                assert not lbl_rect.intersects(val_rect), (
                    f"Rating label/value overlap in {lang}: {lbl_rect} vs {val_rect}"
                )

            # Coach card must still fit comfortably above the fold at 1280x720
            vp = w.top_scroll.viewport()
            coach_bottom = rp.coach_card.mapTo(vp, rp.coach_card.rect().bottomLeft()).y()
            assert coach_bottom <= vp.height() + 2, (
                f"Coach card pushed below fold in {lang}: bottom={coach_bottom}, vp={vp.height()}"
            )

        # Short game (None ratings) -> shows localized N/A, muted=true, and updates live across locales
        short_game = _parse_game("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *", time_control=None, event="Casual")
        short_model = GameModel(short_game)
        short_an = _make_synthetic_analyses(short_model.boards, short_model.moves)
        st.save_game_analysis(
            short_game,
            GameAnalysis(
                positions=short_an,
                target_depth=12,
                multipv=2,
                elapsed_s=0.2,
                completed=True,
                engine_name="SyntheticSF",
            ),
            review=None,
            source="pgn",
        )
        w.load_game(short_game)
        app.processEvents()
        assert w.game_review is not None
        assert w.game_review.white_game_rating is None
        assert w.game_review.black_game_rating is None

        for lang, expected_na in (("en", "N/A"), ("pt", "N/D"), ("ar", "غير متاح")):
            w.set_app_language(lang)
            app.processEvents()
            assert rp.white_rating_val.text() == expected_na
            assert rp.black_rating_val.text() == expected_na
            assert rp.white_rating_val.property("muted") == "true"
            assert rp.black_rating_val.property("muted") == "true"
            assert rp.white_rating_val.toolTip() == t("review.foxy_rating_na_tip")

        # clear_review resets rating values cleanly
        rp.clear_review()
        assert rp.white_rating_val.text() == "—"
        assert rp.black_rating_val.text() == "—"
        assert rp.white_rating_val.property("muted") == "true"
        assert rp.black_rating_val.property("muted") == "true"
    finally:
        w.close()
