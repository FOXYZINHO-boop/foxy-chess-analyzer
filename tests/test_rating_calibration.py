"""Unit and artifact verification tests for the Foxy Game Rating calibration pipeline."""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import random
import sys

import chess
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import rating_calibration as rc  # noqa: E402
from foxy.engine import PVLine, PositionAnalysis  # noqa: E402
from foxy.review.classify import _classify_single, _line_win_prob  # noqa: E402
from foxy.review.criteria import MoveClass, ReviewCriteria  # noqa: E402
from foxy.review.openings import default_opening_book  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_analysis(
    board: chess.Board,
    lines: list[tuple[str, int | None, int | None]],
    depth: int = 14,
) -> PositionAnalysis:
    pv_lines: list[PVLine] = []
    for idx, (uci, cp, mate) in enumerate(lines, start=1):
        mv = chess.Move.from_uci(uci)
        assert mv in board.legal_moves, f"Illegal move {uci} for {board.fen()}"
        pv_lines.append(
            PVLine(
                multipv=idx,
                cp=cp,
                mate=mate,
                depth=depth,
                pv=(mv,),
            )
        )
    return PositionAnalysis(
        fen=board.fen(),
        target_depth=depth,
        multipv=max(1, len(pv_lines)),
        lines=pv_lines,
        finished=True,
    )


def _boards_from_uci(start_fen: str | None, ucis: list[str]) -> tuple[list[chess.Board], list[chess.Move]]:
    b = chess.Board(start_fen) if start_fen else chess.Board()
    boards = [b.copy(stack=False)]
    moves: list[chess.Move] = []
    for uci in ucis:
        mv = chess.Move.from_uci(uci)
        assert mv in b.legal_moves, f"Illegal move {uci} on {b.fen()}"
        moves.append(mv)
        b.push(mv)
        boards.append(b.copy(stack=False))
    return boards, moves


def _make_synthetic_dataset(seed: int = 123, n_players: int = 120) -> list[rc.RatingObservation]:
    """Generate synthetic observations with known loss->Elo slope and TC offsets."""
    rng = random.Random(seed)
    true_offsets = {
        "bullet": -120.0,
        "blitz": 0.0,
        "rapid": 110.0,
        "classical": 190.0,
    }
    obs: list[rc.RatingObservation] = []
    tcs = list(rc.SUPPORTED_TIME_CONTROLS)

    for i in range(n_players):
        tc = tcs[i % len(tcs)]
        # Pair consecutive players into isolated games so components stay clean
        p_id = f"lichess:synth_p{i}"
        o_id = f"lichess:synth_opp{i}"
        g_id = f"game_{i}"

        mean_loss = rng.uniform(0.005, 0.16)
        log_mean_loss = math.log1p(mean_loss * 100.0)
        mean_diff = rng.uniform(0.02, 0.25)
        diff_weighted_loss = mean_loss * rng.uniform(0.9, 1.25)
        severe_rate = min(1.0, max(0.0, mean_loss * 2.5 + rng.uniform(-0.02, 0.02)))
        blunder_rate = min(severe_rate, max(0.0, mean_loss * 1.1 + rng.uniform(-0.01, 0.01)))
        exact_best_rate = min(1.0, max(0.0, 0.72 - mean_loss * 3.0 + rng.uniform(-0.05, 0.05)))
        n_inf = rng.randint(12, 45)

        noise_sd = 75.0 * math.sqrt(1.0 + rc.N_REF / n_inf)
        elo = (
            2350.0
            - 280.0 * log_mean_loss
            - 1200.0 * mean_loss
            + 200.0 * exact_best_rate
            + true_offsets[tc]
            + rng.gauss(0.0, noise_sd)
        )
        elo = max(600.0, min(2800.0, elo))

        obs.append(
            rc.RatingObservation(
                game_id=g_id,
                player_id=p_id,
                opponent_id=o_id,
                color="white",
                time_control=tc,
                elo=elo,
                features=rc.PlayerGameFeatures(
                    mean_loss=mean_loss,
                    log_mean_loss=log_mean_loss,
                    difficulty_weighted_loss=diff_weighted_loss,
                    mean_difficulty=mean_diff,
                    severe_error_rate=severe_rate,
                    blunder_rate=blunder_rate,
                    exact_best_rate=exact_best_rate,
                    informative_moves=n_inf,
                ),
            )
        )
    return obs


# ---------------------------------------------------------------------------
# 1. Dependency & purity audit
# ---------------------------------------------------------------------------

def test_pipeline_scripts_are_qt_free_and_avoid_heavy_ml_deps():
    forbidden = {
        "PySide6",
        "PySide2",
        "PyQt5",
        "PyQt6",
        "sklearn",
        "scikit",
        "torch",
        "scipy",
        "numpy",
        "pandas",
        "xgboost",
        "lightgbm",
    }
    for script_name in ("rating_calibration.py", "calibrate_game_rating.py"):
        path = SCRIPTS_DIR / script_name
        assert path.is_file(), f"Missing {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden, f"Forbidden import {alias.name} in {script_name}"
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".")[0]
                assert mod not in forbidden, f"Forbidden from-import {node.module} in {script_name}"


# ---------------------------------------------------------------------------
# 2. Time-control classification
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("tc", "event", "expected"),
    [
        # Bullet (< 180s)
        ("60+0", "", "bullet"),
        ("60", "", "bullet"),
        ("120+1", "", "bullet"),
        ("0+2", "", "bullet"),
        ("30+0", "", "bullet"),
        ("15+1", "", "bullet"),
        # Blitz (180s <= est < 600s)
        ("180+0", "", "blitz"),
        ("180+2", "", "blitz"),
        ("300+0", "", "blitz"),
        ("300+3", "", "blitz"),
        ("300+5", "", "blitz"),
        ("180+10", "", "blitz"),  # 180 + 400 = 580 < 600
        # Rapid (600s <= est < 1800s)
        ("600+0", "", "rapid"),
        ("600+5", "", "rapid"),
        ("900+10", "", "rapid"),
        ("1500+5", "", "rapid"),  # 1700 < 1800
        # Classical (>= 1800s or OTB moves/seconds)
        ("1800+0", "", "classical"),
        ("1800+20", "", "classical"),
        ("3600+30", "", "classical"),
        ("40/5400+30:1800+30", "", "classical"),
        # Event fallbacks when TimeControl is symbolic/missing
        ("-", "Rated Bullet game", "bullet"),
        ("?", "HyperBullet Arena", "bullet"),
        ("*", "Rated UltraBullet game", "bullet"),
        ("-", "Rated Blitz game", "blitz"),
        ("", "Live Rapid", "rapid"),
        ("-", "Rated Classical tournament", "classical"),
        # Invalid / correspondence / daily -> None
        ("1/86400", "Daily Chess", None),
        ("1/259200", "", None),
        ("correspondence", "", None),
        ("daily", "", None),
        ("-", "Rated Correspondence game", None),
        ("600+0", "Rated Correspondence game", None),
        ("600+0", "Chess.com Daily", None),
        ("0+0", "", None),
        ("-", "", None),
        ("?", "Unknown Event", None),
        ("not_a_tc", "", None),
        ("10/600", "", None),
    ],
)
def test_classify_time_control(tc: str, event: str, expected: str | None):
    assert rc.classify_time_control(tc, event) == expected


# ---------------------------------------------------------------------------
# 3. Feature extraction parity with foxy/review/classify.py
# ---------------------------------------------------------------------------

def test_extract_side_features_win_prob_parity_and_multipv_gap():
    # Non-book start position (custom FEN so opening book does not match)
    fen = "r2q1rk1/ppp2ppp/2np1n2/2b1p1B1/2B1P1b1/2NP1N2/PPP2PPP/R2Q1RK1 w - - 0 8"
    boards, moves = _boards_from_uci(fen, ["h2h3", "g4h5", "g2g4", "h5g6"])
    b0, b1, b2, b3, b4 = boards

    # Ply 1 (White h2h3): best is c3d5 (+120cp), 2nd is h2h3 (+20cp), after eval is +20cp
    # Ply 2 (Black g4h5): best is g4h5 (+20cp), 2nd is g4f3 (-150cp), after eval is +20cp (best move)
    # Ply 3 (White g2g4): best is c3d5 (+200cp), single PV, after eval is -120cp (big loss)
    # Ply 4 (Black h5g6): best is h5g6 (-120cp), single PV, after eval is -120cp
    analyses = {
        0: _make_analysis(b0, [("c3d5", 120, None), ("h2h3", 20, None)]),
        1: _make_analysis(b1, [("g4h5", 20, None), ("g4f3", 150, None)]),
        2: _make_analysis(b2, [("c3d5", 200, None)]),
        3: _make_analysis(b3, [("h5g6", -120, None)]),
        4: _make_analysis(b4, [("c3d5", -120, None)]),
    }

    feats = rc.extract_side_features(boards, moves, analyses, min_informative_moves=2)
    w_feat = feats[chess.WHITE]
    b_feat = feats[chess.BLACK]
    assert w_feat is not None and b_feat is not None
    assert w_feat.informative_moves == 2
    assert b_feat.informative_moves == 2

    # Verify exact parity with _line_win_prob & _classify_single on White's two moves
    crit = ReviewCriteria()
    _, wp_b0, _, loss_w0, *_ = _classify_single(b0, moves[0], 1, analyses[0], analyses[1], False, crit)
    _, wp_b2, _, loss_w2, *_ = _classify_single(b2, moves[2], 3, analyses[2], analyses[3], False, crit)

    expected_wp_b0 = _line_win_prob(analyses[0].top, chess.WHITE, b0)
    expected_wp_s0 = _line_win_prob(analyses[0].lines[1], chess.WHITE, b0)
    gap0 = max(0.0, expected_wp_b0 - expected_wp_s0)
    comp0 = 1.0 - abs(2.0 * expected_wp_b0 - 1.0)
    w0 = 0.5 + comp0 + 2.0 * gap0

    expected_wp_b2 = _line_win_prob(analyses[2].top, chess.WHITE, b2)
    gap2 = 0.0  # single PV -> gap == 0.0
    comp2 = 1.0 - abs(2.0 * expected_wp_b2 - 1.0)
    w2 = 0.5 + comp2 + 2.0 * gap2

    assert wp_b0 == pytest.approx(expected_wp_b0, abs=1e-12)
    assert wp_b2 == pytest.approx(expected_wp_b2, abs=1e-12)

    expected_mean_loss = (loss_w0 + loss_w2) / 2.0
    expected_diff_w_loss = (w0 * loss_w0 + w2 * loss_w2) / (w0 + w2)

    assert w_feat.mean_loss == pytest.approx(expected_mean_loss, abs=1e-12)
    assert w_feat.log_mean_loss == pytest.approx(math.log1p(expected_mean_loss * 100.0), abs=1e-12)
    assert w_feat.mean_difficulty == pytest.approx((gap0 + gap2) / 2.0, abs=1e-12)
    assert w_feat.difficulty_weighted_loss == pytest.approx(expected_diff_w_loss, abs=1e-12)
    assert w_feat.severe_error_rate == pytest.approx(
        sum(1 for x in (loss_w0, loss_w2) if x >= 0.10) / 2.0, abs=1e-12
    )
    assert w_feat.blunder_rate == pytest.approx(
        sum(1 for x in (loss_w0, loss_w2) if x >= 0.20) / 2.0, abs=1e-12
    )
    assert w_feat.exact_best_rate == pytest.approx(
        sum(1 for x in (loss_w0, loss_w2) if x <= 0.002) / 2.0, abs=1e-12
    )

    # Black played best move twice -> 0 loss, exact_best_rate == 1.0, positive MultiPV gap on ply 2
    assert b_feat.mean_loss == pytest.approx(0.0, abs=1e-12)
    assert b_feat.exact_best_rate == pytest.approx(1.0, abs=1e-12)
    expected_black_gap = max(
        0.0,
        _line_win_prob(analyses[1].top, chess.BLACK, b1)
        - _line_win_prob(analyses[1].lines[1], chess.BLACK, b1),
    )
    assert expected_black_gap > 0.05
    assert b_feat.mean_difficulty == pytest.approx(expected_black_gap / 2.0, abs=1e-12)


def test_extract_side_features_horizon_noise_guard():
    fen = "r2q1rk1/ppp2ppp/2np1n2/2b1p1B1/2B1P1b1/2NP1N2/PPP2PPP/R2Q1RK1 w - - 0 8"
    boards, moves = _boards_from_uci(fen, ["c3d5", "g4h5", "h2h3"])
    b0, b1, b2, b3 = boards

    # Move 1 (White c3d5): IS best move in an_before (+100cp), but an_after drops to -150cp (horizon noise).
    # Guard must clamp wp_loss to 0.0!
    # Move 3 (White h2h3): is 2nd PV line in an_before (+40cp vs best +60cp), while an_after drops to -300cp.
    # Guard must cap wp_loss at wp_before - wp_pv (much smaller than wp_before - wp_after)!
    analyses = {
        0: _make_analysis(b0, [("c3d5", 100, None), ("h2h3", 10, None)]),
        1: _make_analysis(b1, [("g4h5", -150, None)]),
        2: _make_analysis(b2, [("d1d2", 60, None), ("h2h3", 40, None)]),
        3: _make_analysis(b3, [("h5g6", -300, None)]),
    }

    feats = rc.extract_side_features(boards, moves, analyses, min_informative_moves=2)
    w_feat = feats[chess.WHITE]
    assert w_feat is not None
    assert w_feat.informative_moves == 2

    wp_before_2 = _line_win_prob(analyses[2].top, chess.WHITE, b2)
    wp_pv_2 = _line_win_prob(analyses[2].lines[1], chess.WHITE, b2)
    wp_after_2 = _line_win_prob(analyses[3].top, chess.WHITE, b3)
    expected_capped_loss_2 = max(0.0, wp_before_2 - wp_pv_2)
    uncapped_loss_2 = max(0.0, wp_before_2 - wp_after_2)
    assert expected_capped_loss_2 < uncapped_loss_2 / 5.0

    assert w_feat.mean_loss == pytest.approx((0.0 + expected_capped_loss_2) / 2.0, abs=1e-12)
    assert w_feat.blunder_rate == 0.0
    assert w_feat.severe_error_rate == 0.0


def test_extract_side_features_excludes_real_opening_book_moves():
    book = default_opening_book()
    assert len(book) > 3000

    # Ruy Lopez mainline (in ECO book) followed by quirky non-book moves
    ucis = [
        "e2e4", "e7e5",
        "g1f3", "b8c6",
        "f1b5", "a7a6",
        "b5a4", "g8f6",
        "a2a3", "h7h6",
        "h2h3", "g7g6",
    ]
    boards, moves = _boards_from_uci(None, ucis)
    opening = book.identify(boards)
    assert opening is not None and opening.last_book_ply >= 6

    # All moves played accurately (0 loss) -> all plies <= last_book_ply excluded as book
    analyses = {}
    for ply, b in enumerate(boards):
        mv = moves[ply] if ply < len(moves) else next(iter(b.legal_moves))
        analyses[ply] = _make_analysis(b, [(mv.uci(), 20, None)])

    crit = ReviewCriteria()
    expected_white_non_book = sum(
        1 for idx in range(0, len(moves), 2) if (idx + 1) > opening.last_book_ply
    )
    expected_black_non_book = sum(
        1 for idx in range(1, len(moves), 2) if (idx + 1) > opening.last_book_ply
    )
    assert expected_white_non_book >= 1 and expected_black_non_book >= 1

    feats = rc.extract_side_features(
        boards,
        moves,
        analyses,
        opening_book=book,
        criteria=crit,
        min_informative_moves=1,
    )
    assert feats[chess.WHITE] is not None
    assert feats[chess.BLACK] is not None
    assert feats[chess.WHITE].informative_moves == expected_white_non_book
    assert feats[chess.BLACK].informative_moves == expected_black_non_book

    # If a move inside book plies loses MORE than criteria.book_max_wp_loss, it must NOT be excluded
    analyses_with_book_blunder = dict(analyses)
    # Ply 1 (e2e4): say best was d2d4 at +400cp while e2e4 drops to -400cp -> wp_loss >> 0.08
    analyses_with_book_blunder[0] = _make_analysis(boards[0], [("d2d4", 400, None)])
    analyses_with_book_blunder[1] = _make_analysis(boards[1], [("e7e5", -400, None)])
    feats_blunder = rc.extract_side_features(
        boards,
        moves,
        analyses_with_book_blunder,
        opening_book=book,
        criteria=crit,
        min_informative_moves=1,
    )
    assert feats_blunder[chess.WHITE] is not None
    assert feats_blunder[chess.WHITE].informative_moves == expected_white_non_book + 1

    # Respects criteria.max_book_ply: setting max_book_ply=2 keeps plies > 2 even if in ECO book
    short_book_crit = ReviewCriteria(max_book_ply=2)
    feats_short = rc.extract_side_features(
        boards,
        moves,
        analyses,
        opening_book=book,
        criteria=short_book_crit,
        min_informative_moves=1,
    )
    assert feats_short[chess.WHITE] is not None
    assert feats_short[chess.WHITE].informative_moves == (len(moves) // 2) - 1


def test_extract_side_features_excludes_single_legal_move_and_min_moves_threshold():
    # White king on h1 is in check from Black rook on f1; pawns on g2/h2 block rank 2,
    # so the ONLY legal move for White is blocking with the bishop on e3 -> g1.
    forced_fen = "4k3/8/8/8/8/4B3/6PP/5r1K w - - 0 1"
    b_forced = chess.Board(forced_fen)
    legal = list(b_forced.legal_moves)
    assert len(legal) == 1 and legal[0].uci() == "e3g1"

    # Follow with Black move (multiple legal moves) and White move (multiple legal moves)
    boards, moves = _boards_from_uci(forced_fen, ["e3g1", "f1f2", "g1f2"])
    assert boards[0].legal_moves.count() == 1
    assert boards[1].legal_moves.count() > 1
    assert boards[2].legal_moves.count() > 1

    analyses = {
        0: _make_analysis(boards[0], [("e3g1", -200, None)]),
        1: _make_analysis(boards[1], [("f1f2", -200, None)]),
        2: _make_analysis(boards[2], [("g1f2", 200, None)]),
        3: _make_analysis(boards[3], [("e8d7", 200, None)]),
    }

    # White made 2 moves total, 1 of which had only 1 legal move -> only 1 informative move!
    feats_min1 = rc.extract_side_features(boards, moves, analyses, min_informative_moves=1)
    assert feats_min1[chess.WHITE] is not None
    assert feats_min1[chess.WHITE].informative_moves == 1
    assert feats_min1[chess.BLACK] is not None
    assert feats_min1[chess.BLACK].informative_moves == 1

    # Below min_informative_moves=2 -> must return None for both sides
    feats_min2 = rc.extract_side_features(boards, moves, analyses, min_informative_moves=2)
    assert feats_min2[chess.WHITE] is None
    assert feats_min2[chess.BLACK] is None


# ---------------------------------------------------------------------------
# 4. Player-grouped connected-component splitting
# ---------------------------------------------------------------------------

def test_split_by_player_zero_leakage_connected_graphs_and_determinism():
    dummy_feat = rc.PlayerGameFeatures(0.03, math.log1p(3.0), 0.03, 0.05, 0.1, 0.0, 0.5, 20)
    obs: list[rc.RatingObservation] = []

    # Build 12 disconnected multi-game player chains (each component has 4 players & 3 games -> 6 obs)
    for comp_idx in range(12):
        base_elo = 1000.0 + comp_idx * 120.0
        players = [f"lichess:c{comp_idx}_p{j}" for j in range(4)]
        for g_idx in range(3):
            w = players[g_idx]
            b = players[g_idx + 1]
            gid = f"comp{comp_idx}_game{g_idx}"
            obs.append(rc.RatingObservation(gid, w, b, "white", "blitz", base_elo, dummy_feat))
            obs.append(rc.RatingObservation(gid, b, w, "black", "blitz", base_elo + 20.0, dummy_feat))

    train1, test1 = rc.split_by_player(obs, test_fraction=0.25, seed=42)
    train2, test2 = rc.split_by_player(obs, test_fraction=0.25, seed=42)

    assert len(train1) > 0 and len(test1) > 0
    assert len(train1) + len(test1) == len(obs)

    # Exact determinism for identical seed
    assert [(o.game_id, o.player_id) for o in train1] == [(o.game_id, o.player_id) for o in train2]
    assert [(o.game_id, o.player_id) for o in test1] == [(o.game_id, o.player_id) for o in test2]

    # Zero player leakage (including opponent_id!) and zero game leakage
    train_players = {o.player_id for o in train1} | {o.opponent_id for o in train1}
    test_players = {o.player_id for o in test1} | {o.opponent_id for o in test1}
    train_games = {o.game_id for o in train1}
    test_games = {o.game_id for o in test1}

    assert train_players.isdisjoint(test_players)
    assert train_games.isdisjoint(test_games)

    # Different seed still guarantees zero leakage
    train3, test3 = rc.split_by_player(obs, test_fraction=0.25, seed=999)
    assert len(train3) > 0 and len(test3) > 0
    assert ({o.player_id for o in train3}).isdisjoint({o.player_id for o in test3})
    assert ({o.game_id for o in train3}).isdisjoint({o.game_id for o in test3})

    # Single connected component falls back cleanly without crashing
    single_comp = [o for o in obs if o.game_id.startswith("comp0_")]
    tr_s, te_s = rc.split_by_player(single_comp, test_fraction=0.25, seed=42)
    assert len(tr_s) == len(single_comp) and te_s == []

    # kfold_by_player also guarantees zero player/game leakage per fold
    folds = rc.kfold_by_player(obs, n_folds=4, seed=42)
    assert len(folds) == 4
    for f_train, f_val in folds:
        assert len(f_train) > 0 and len(f_val) > 0
        assert ({o.player_id for o in f_train}).isdisjoint({o.player_id for o in f_val})
        assert ({o.game_id for o in f_train}).isdisjoint({o.game_id for o in f_val})


def test_load_rated_games_filters_invalid_and_deduplicates(tmp_path: Path):
    pgn_text = """
[Event "Rated Blitz game"]
[Site "https://lichess.org/abc12345"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]
[WhiteElo "1800"]
[BlackElo "1750"]
[TimeControl "180+2"]

1. e4 e5 2. Nf3 Nc6 1-0

[Event "Rated Blitz game"]
[Site "https://lichess.org/abc12345"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]
[WhiteElo "1800"]
[BlackElo "1750"]
[TimeControl "180+2"]

1. e4 e5 2. Nf3 Nc6 1-0

[Event "Daily Chess"]
[Site "https://www.chess.com/game/daily/1"]
[White "Carol"]
[Black "Dave"]
[Result "0-1"]
[WhiteElo "1500"]
[BlackElo "1520"]
[TimeControl "1/86400"]

1. d4 d5 0-1

[Event "Casual Blitz"]
[Site "https://lichess.org/unrated1"]
[White "Eve"]
[Black "Frank"]
[Result "1/2-1/2"]
[WhiteElo "?"]
[BlackElo "1600"]
[TimeControl "300+0"]

1. c4 c5 1/2-1/2

[Event "Rated Chess960"]
[Site "https://lichess.org/c960"]
[Variant "Chess960"]
[White "Gina"]
[Black "Hank"]
[Result "1-0"]
[WhiteElo "1900"]
[BlackElo "1880"]
[TimeControl "300+0"]

1. e4 e5 1-0
""".strip()
    pgn_file = tmp_path / "sample.pgn"
    pgn_file.write_text(pgn_text + "\n", encoding="utf-8")

    games = rc.load_rated_games([pgn_file])
    assert len(games) == 1
    g = games[0]
    assert g.time_control == "blitz"
    assert g.white_id == "lichess:alice"
    assert g.black_id == "lichess:bob"
    assert g.white_elo == 1800 and g.black_elo == 1750
    assert g.moves_uci == ("e2e4", "e7e5", "g1f3", "b8c6")


# ---------------------------------------------------------------------------
# 5. Model fitting, prediction, uncertainty, evaluation
# ---------------------------------------------------------------------------

def test_fit_estimate_and_evaluate_synthetic_sanity():
    dataset = _make_synthetic_dataset(seed=77, n_players=160)
    train_obs, test_obs = rc.split_by_player(dataset, test_fraction=0.25, seed=42)
    assert len(train_obs) >= 80 and len(test_obs) >= 20

    model = rc.fit_rating_model(
        train_obs,
        l2_alpha=2.0,
        target_coverage=0.80,
        min_informative_moves=10,
        seed=42,
    )

    # Lower loss -> higher estimated rating
    strong = rc.PlayerGameFeatures(
        mean_loss=0.012,
        log_mean_loss=math.log1p(1.2),
        difficulty_weighted_loss=0.013,
        mean_difficulty=0.10,
        severe_error_rate=0.02,
        blunder_rate=0.0,
        exact_best_rate=0.68,
        informative_moves=30,
    )
    weak = rc.PlayerGameFeatures(
        mean_loss=0.135,
        log_mean_loss=math.log1p(13.5),
        difficulty_weighted_loss=0.145,
        mean_difficulty=0.10,
        severe_error_rate=0.35,
        blunder_rate=0.18,
        exact_best_rate=0.25,
        informative_moves=30,
    )

    est_strong = rc.estimate_game_rating(strong, "blitz", model)
    est_weak = rc.estimate_game_rating(weak, "blitz", model)
    assert est_strong is not None and est_weak is not None
    assert est_strong["rating"] > est_weak["rating"] + 300
    assert est_strong["lower"] < est_strong["rating"] < est_strong["upper"]
    assert est_weak["lower"] < est_weak["rating"] < est_weak["upper"]

    # Time-control offsets applied in synthetic ground-truth order: bullet < blitz < rapid < classical
    est_by_tc = {tc: rc.estimate_game_rating(strong, tc, model) for tc in rc.SUPPORTED_TIME_CONTROLS}
    assert all(v is not None for v in est_by_tc.values())
    assert est_by_tc["bullet"]["rating"] < est_by_tc["blitz"]["rating"]
    assert est_by_tc["blitz"]["rating"] < est_by_tc["rapid"]["rating"]
    assert est_by_tc["rapid"]["rating"] < est_by_tc["classical"]["rating"]

    # Fewer informative moves -> wider uncertainty half-width
    few_moves = rc.PlayerGameFeatures(
        mean_loss=0.04,
        log_mean_loss=math.log1p(4.0),
        difficulty_weighted_loss=0.04,
        mean_difficulty=0.10,
        severe_error_rate=0.10,
        blunder_rate=0.02,
        exact_best_rate=0.55,
        informative_moves=10,
    )
    many_moves = rc.PlayerGameFeatures(
        mean_loss=0.04,
        log_mean_loss=math.log1p(4.0),
        difficulty_weighted_loss=0.04,
        mean_difficulty=0.10,
        severe_error_rate=0.10,
        blunder_rate=0.02,
        exact_best_rate=0.55,
        informative_moves=80,
    )
    est_few = rc.estimate_game_rating(few_moves, "rapid", model)
    est_many = rc.estimate_game_rating(many_moves, "rapid", model)
    assert est_few is not None and est_many is not None
    assert est_few["half_width"] > est_many["half_width"]
    assert est_few["rating"] == est_many["rating"]

    # Below min_informative_moves or None -> returns None
    too_short = rc.PlayerGameFeatures(
        mean_loss=0.03,
        log_mean_loss=math.log1p(3.0),
        difficulty_weighted_loss=0.03,
        mean_difficulty=0.10,
        severe_error_rate=0.05,
        blunder_rate=0.0,
        exact_best_rate=0.60,
        informative_moves=9,
    )
    assert rc.estimate_game_rating(too_short, "blitz", model) is None
    assert rc.estimate_game_rating(None, "blitz", model) is None

    # Held-out evaluation metrics
    metrics = rc.evaluate_model(test_obs, model)
    overall = metrics["overall"]
    assert overall["count"] == len(test_obs)
    assert overall["unique_players"] == len(test_obs)
    assert overall["mae"] is not None and overall["mae"] < 200.0
    assert overall["rmse"] is not None and overall["rmse"] >= overall["mae"]
    assert overall["r2"] is not None and overall["r2"] > 0.6
    assert overall["pearson_r"] is not None and overall["pearson_r"] > 0.75
    assert overall["coverage"] is not None and 0.50 <= overall["coverage"] <= 1.0
    assert overall["mean_half_width"] is not None and overall["mean_half_width"] > 0


# ---------------------------------------------------------------------------
# 6. JSON serialization & disclaimer
# ---------------------------------------------------------------------------

def test_save_and_load_rating_model_roundtrip_and_disclaimer(tmp_path: Path):
    dataset = _make_synthetic_dataset(seed=5, n_players=48)
    model = rc.fit_rating_model(dataset, l2_alpha=1.5, min_informative_moves=10, seed=5)

    out_path = tmp_path / "rating_model.json"
    saved_path = rc.save_rating_model(out_path, model)
    assert saved_path == out_path and out_path.is_file()

    loaded = rc.load_rating_model(out_path)
    assert loaded["weights"] == model["weights"]
    assert loaded["intercept"] == model["intercept"]
    assert loaded["scaler"] == model["scaler"]
    assert loaded["time_control_offsets"] == model["time_control_offsets"]
    assert loaded["uncertainty"] == model["uncertainty"]

    disclaimer = loaded["disclaimer"].lower()
    assert "foxy" in disclaimer
    assert "not" in disclaimer and "chess.com" in disclaimer

    # Identical predictions after JSON round-trip
    sample_feat = dataset[0].features
    assert rc.estimate_game_rating(sample_feat, "rapid", loaded) == rc.estimate_game_rating(
        sample_feat, "rapid", model
    )

    # Empty disclaimer gets replaced with DEFAULT_DISCLAIMER on save
    stripped = dict(model)
    stripped["disclaimer"] = ""
    out_path2 = tmp_path / "default_disclaimer.json"
    rc.save_rating_model(out_path2, stripped)
    loaded2 = rc.load_rating_model(out_path2)
    assert loaded2["disclaimer"] == rc.DEFAULT_DISCLAIMER

    # Invalid JSON payload raises ValueError
    bad_path = tmp_path / "bad_model.json"
    bad_path.write_text(json.dumps({"disclaimer": "ok"}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required keys"):
        rc.load_rating_model(bad_path)

    bad_scaler = dict(model)
    bad_scaler["scaler"] = {"mean": {}}
    bad_scaler_path = tmp_path / "bad_scaler.json"
    bad_scaler_path.write_text(json.dumps(bad_scaler), encoding="utf-8")
    with pytest.raises(ValueError, match="scaler"):
        rc.load_rating_model(bad_scaler_path)


# ---------------------------------------------------------------------------
# 7. Real calibrated artifact verification (assets/rating_model.json)
# ---------------------------------------------------------------------------

def _make_v2_feature_sample(
    *,
    mean_loss: float,
    informative_moves: int = 28,
    blunder_rate: float = 0.0,
    severe_error_rate: float = 0.02,
    exact_best_rate: float = 0.65,
    mean_difficulty: float = 0.06,
    book_depth_norm: float = 0.25,
) -> rc.PlayerGameFeatures:
    """Build a self-consistent 41-feature V2 PlayerGameFeatures sample for artifact tests."""
    log_ml = math.log1p(mean_loss * 100.0)
    median_loss = mean_loss * 0.35
    p25_loss = mean_loss * 0.05
    p75_loss = mean_loss * 1.15
    p90_loss = min(0.95, mean_loss * 2.4)
    diff_w = mean_loss * 1.05
    inacc = min(1.0, max(severe_error_rate, mean_loss * 3.5))
    catastrophic = min(blunder_rate, blunder_rate * 0.4)
    near_best = min(1.0, max(exact_best_rate, exact_best_rate + 0.18))
    good_rate = max(0.0, 1.0 - inacc)
    return rc.PlayerGameFeatures(
        mean_loss=mean_loss,
        log_mean_loss=log_ml,
        difficulty_weighted_loss=diff_w,
        mean_difficulty=mean_difficulty,
        severe_error_rate=severe_error_rate,
        blunder_rate=blunder_rate,
        exact_best_rate=exact_best_rate,
        informative_moves=informative_moves,
        median_loss=median_loss,
        log_median_loss=math.log1p(median_loss * 100.0),
        p25_loss=p25_loss,
        p75_loss=p75_loss,
        p90_loss=p90_loss,
        log_p90_loss=math.log1p(p90_loss * 100.0),
        top3_mean_loss=min(0.95, mean_loss * 4.0),
        max_loss=min(0.98, mean_loss * 5.0),
        inaccuracy_rate=inacc,
        catastrophic_rate=catastrophic,
        near_best_rate=near_best,
        log_diff_weighted_loss=math.log1p(diff_w * 100.0),
        opening_mean_loss=mean_loss * 0.9,
        middlegame_mean_loss=mean_loss * 1.1,
        endgame_mean_loss=mean_loss * 0.85,
        endgame_blunder_rate=blunder_rate * 0.8,
        has_endgame=1.0,
        endgame_move_share=0.25,
        book_depth_norm=book_depth_norm,
        loss_std=mean_loss * 1.5,
        loss_iqr=max(0.0, p75_loss - p25_loss),
        good_move_rate=good_rate,
        eval_volatility=max(0.015, mean_loss * 1.1),
        log_informative_moves=math.log1p(informative_moves),
        critical_mean_loss=mean_loss * 1.6,
        critical_exact_rate=exact_best_rate,
        critical_blunder_rate=min(1.0, blunder_rate * 1.5),
        critical_move_rate=0.20,
        sharp_mean_loss=mean_loss * 1.8,
        sharp_move_rate=0.09,
        competitive_mean_loss=mean_loss * 1.2,
        competitive_move_share=0.55,
        winning_pos_loss=mean_loss * 1.1,
        losing_pos_loss=mean_loss * 0.7,
    )


def test_calibrated_rating_model_artifact():
    artifact_path = REPO_ROOT / "assets" / "rating_model.json"
    assert artifact_path.is_file(), f"Calibrated artifact missing: {artifact_path}"

    model = rc.load_rating_model(artifact_path)

    # Independent Foxy disclaimer
    disclaimer = str(model["disclaimer"]).lower()
    assert "foxy" in disclaimer
    assert "not" in disclaimer and "chess.com" in disclaimer

    # Schema V2 hybrid_ridge_gbdt structure
    assert model["schema_version"] == 2
    assert model["model_type"] == "hybrid_ridge_gbdt"
    assert model["feature_names"] == list(rc.V2_FEATURE_NAMES)
    assert len(model["feature_names"]) == 41
    assert int(model["min_informative_moves"]) >= 1
    assert math.isfinite(float(model["w_linear"]))
    assert math.isfinite(float(model["w_gbdt"]))

    # Linear component validation
    lin = model["linear"]
    assert lin["feature_names"] == list(rc.V2_FEATURE_NAMES)
    assert math.isfinite(float(lin["intercept"]))
    for feat_name in rc.V2_FEATURE_NAMES:
        assert math.isfinite(float(lin["weights"][feat_name]))
        assert math.isfinite(float(lin["scaler"]["mean"][feat_name]))
        assert float(lin["scaler"]["std"][feat_name]) > 0.0
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        assert tc in lin["time_control_offsets"]
        assert math.isfinite(float(lin["time_control_offsets"][tc]))

    # GBDT component validation
    gbdt = model["gbdt"]
    assert len(gbdt["input_features"]) == len(rc.V2_FEATURE_NAMES) + 5
    assert math.isfinite(float(gbdt["init_prediction"]))
    assert float(gbdt["learning_rate"]) > 0.0
    assert len(gbdt["trees"]) > 0

    # Valid uncertainty parameters
    unc = model["uncertainty"]
    assert 0.0 < float(unc["target_coverage"]) < 1.0
    assert float(unc["n_ref"]) > 0.0
    assert float(unc["quantile_factor"]) > 0.0
    assert float(unc["global_scale"]) > 0.0
    assert 0 < int(unc["min_half_width"]) < int(unc["max_half_width"])
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        assert float(unc["time_control_scales"][tc]) > 0.0

    # Training summary & zero-leakage unseen-player held-out test metrics
    tsum = model.get("training_summary")
    assert isinstance(tsum, dict)
    assert tsum["observations"] > 0
    assert tsum["unique_players"] > 0
    assert tsum["unique_games"] > 0

    meta = model.get("calibration_metadata")
    assert isinstance(meta, dict), "calibration_metadata missing from calibrated artifact"
    assert meta["player_leakage_count"] == 0
    assert meta["game_leakage_count"] == 0

    test_metrics = meta["test_metrics"]
    overall = test_metrics["overall"]
    assert overall["count"] > 0
    assert overall["unique_players"] > 0
    assert overall["mae"] is not None and overall["mae"] > 0
    assert overall["rmse"] is not None and overall["rmse"] >= overall["mae"]
    assert overall["coverage"] is not None and 0.0 < overall["coverage"] <= 1.0
    assert overall["mean_half_width"] is not None and overall["mean_half_width"] > 0

    # End-to-end runtime check with estimate_game_rating across all 4 TCs
    strong_game = _make_v2_feature_sample(
        mean_loss=0.014,
        informative_moves=28,
        blunder_rate=0.0,
        severe_error_rate=0.02,
        exact_best_rate=0.66,
        book_depth_norm=0.35,
    )
    weak_game = _make_v2_feature_sample(
        mean_loss=0.115,
        informative_moves=28,
        blunder_rate=0.22,
        severe_error_rate=0.38,
        exact_best_rate=0.22,
        book_depth_norm=0.08,
    )

    for tc in rc.SUPPORTED_TIME_CONTROLS:
        est_s = rc.estimate_game_rating(strong_game, tc, model)
        est_w = rc.estimate_game_rating(weak_game, tc, model)
        assert est_s is not None and est_w is not None
        assert est_s["time_control"] == tc
        assert est_s["lower"] < est_s["rating"] < est_s["upper"]
        assert est_w["lower"] < est_w["rating"] < est_w["upper"]
        assert est_s["rating"] > est_w["rating"]

    # Shorter game gives wider (or equal if clamped) uncertainty interval
    short_ok = _make_v2_feature_sample(
        mean_loss=0.045,
        informative_moves=int(model["min_informative_moves"]),
        blunder_rate=0.04,
        severe_error_rate=0.10,
        exact_best_rate=0.45,
    )
    long_ok = _make_v2_feature_sample(
        mean_loss=0.045,
        informative_moves=max(60, int(model["min_informative_moves"]) * 5),
        blunder_rate=0.04,
        severe_error_rate=0.10,
        exact_best_rate=0.45,
    )
    est_short = rc.estimate_game_rating(short_ok, "blitz", model)
    est_long = rc.estimate_game_rating(long_ok, "blitz", model)
    assert est_short is not None and est_long is not None
    assert est_short["half_width"] >= est_long["half_width"]

    # Below min_informative_moves returns None
    too_few = _make_v2_feature_sample(
        mean_loss=0.03,
        informative_moves=max(0, int(model["min_informative_moves"]) - 1),
    )
    assert rc.estimate_game_rating(too_few, "blitz", model) is None


def test_v1_schema_backwards_compatibility_loading_and_estimation(tmp_path: Path):
    """V1 schema models (with schema_version=1 or omitted) remain 100% supported."""
    from foxy.review import game_rating as gr

    dataset = _make_synthetic_dataset(seed=31, n_players=60)
    v1_model = rc.fit_rating_model(dataset, l2_alpha=2.0, min_informative_moves=10, seed=31)
    assert v1_model["schema_version"] == 1
    assert v1_model["feature_names"] == list(rc.V1_FEATURE_NAMES)

    # Save with explicit schema_version=1 and also without schema_version key
    p_v1 = tmp_path / "model_v1.json"
    rc.save_rating_model(p_v1, v1_model)
    loaded_v1 = rc.load_rating_model(p_v1)
    rt_v1 = gr.load_rating_model(p_v1)
    assert rt_v1 is not None

    no_sv = dict(v1_model)
    no_sv.pop("schema_version", None)
    p_legacy = tmp_path / "model_legacy_no_sv.json"
    rc.save_rating_model(p_legacy, no_sv)
    loaded_legacy = rc.load_rating_model(p_legacy)
    rt_legacy = gr.load_rating_model(p_legacy)
    assert rt_legacy is not None

    # Positional 8-arg PlayerGameFeatures construction still works and produces identical V1 estimates
    feat8 = rc.PlayerGameFeatures(0.03, math.log1p(3.0), 0.032, 0.08, 0.06, 0.01, 0.58, 26)
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        e_cal_v1 = rc.estimate_game_rating(feat8, tc, loaded_v1)
        e_cal_leg = rc.estimate_game_rating(feat8, tc, loaded_legacy)
        e_rt_v1 = gr.estimate_from_features(feat8, tc, rt_v1)
        e_rt_leg = gr.estimate_from_features(feat8, tc, rt_legacy)
        assert e_cal_v1 == e_cal_leg
        assert e_rt_v1 == e_rt_leg
        assert e_cal_v1 is not None and e_rt_v1 is not None
        assert e_cal_v1["rating"] == e_rt_v1.rating
        assert e_cal_v1["lower"] == e_rt_v1.lower
        assert e_cal_v1["upper"] == e_rt_v1.upper
        assert e_cal_v1["half_width"] == e_rt_v1.half_width


# ---------------------------------------------------------------------------
# 8. TC+Elo stratified component split, CV l2 selection, conformal uncertainty,
#    baseline comparison, Linux Stockfish resolution, and Elo-stratified fetcher
# ---------------------------------------------------------------------------

def test_split_by_player_stratifies_time_control_and_elo_with_zero_leakage():
    dummy_feat = rc.PlayerGameFeatures(0.03, math.log1p(3.0), 0.03, 0.05, 0.1, 0.0, 0.5, 25)
    obs: list[rc.RatingObservation] = []

    # Build 20 disconnected 2-game components per TC (80 components = 320 obs) spanning 900-2300 Elo
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        for comp_idx in range(20):
            elo = 900.0 + comp_idx * 70.0
            p0 = f"lichess:{tc}_c{comp_idx}_p0"
            p1 = f"lichess:{tc}_c{comp_idx}_p1"
            p2 = f"lichess:{tc}_c{comp_idx}_p2"
            g1 = f"{tc}_c{comp_idx}_g1"
            g2 = f"{tc}_c{comp_idx}_g2"
            obs.append(rc.RatingObservation(g1, p0, p1, "white", tc, elo, dummy_feat))
            obs.append(rc.RatingObservation(g1, p1, p0, "black", tc, elo + 10.0, dummy_feat))
            obs.append(rc.RatingObservation(g2, p1, p2, "white", tc, elo + 15.0, dummy_feat))
            obs.append(rc.RatingObservation(g2, p2, p1, "black", tc, elo + 20.0, dummy_feat))

    train_obs, test_obs = rc.split_by_player(obs, test_fraction=0.25, seed=42)
    assert len(train_obs) + len(test_obs) == len(obs)

    # Zero player (including opponent_id) and zero game leakage
    tr_players = {o.player_id for o in train_obs} | {o.opponent_id for o in train_obs}
    te_players = {o.player_id for o in test_obs} | {o.opponent_id for o in test_obs}
    assert tr_players.isdisjoint(te_players)
    assert ({o.game_id for o in train_obs}).isdisjoint({o.game_id for o in test_obs})

    # Balanced across all 4 time controls (~25% each, i.e., 20 of 80 obs per TC)
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        tc_test = [o for o in test_obs if o.time_control == tc]
        tc_train = [o for o in train_obs if o.time_control == tc]
        assert 12 <= len(tc_test) <= 28, f"Unbalanced test split for {tc}: {len(tc_test)}"
        assert len(tc_train) >= 52
        # Elo range spans both lower and upper halves in test split
        elos = [o.elo for o in tc_test]
        assert min(elos) < 1300.0 and max(elos) > 1800.0

    # kfold_by_player also balances all 4 TCs across every fold with zero leakage
    folds = rc.kfold_by_player(obs, n_folds=5, seed=42)
    assert len(folds) == 5
    for f_tr, f_va in folds:
        assert ({o.player_id for o in f_tr}).isdisjoint({o.player_id for o in f_va})
        assert ({o.game_id for o in f_tr}).isdisjoint({o.game_id for o in f_va})
        for tc in rc.SUPPORTED_TIME_CONTROLS:
            tc_va = sum(1 for o in f_va if o.time_control == tc)
            assert 8 <= tc_va <= 24, f"Unbalanced fold TC count for {tc}: {tc_va}"


def test_auto_l2_cv_selection_zero_leakage_and_backwards_compat():
    dataset = _make_synthetic_dataset(seed=2026, n_players=160)
    train_obs, test_obs = rc.split_by_player(dataset, test_fraction=0.25, seed=42)

    grid = [0.5, 2.0, 10.0, 50.0, 150.0]
    best_alpha, cv_results = rc.select_l2_alpha_cv(train_obs, grid, n_folds=5, seed=42)
    assert best_alpha in grid
    assert len(cv_results) == len(grid)
    for row in cv_results:
        assert row["l2_alpha"] in grid
        assert row["oof_count"] == len(train_obs)
        assert row["oof_mae"] > 0 and row["oof_rmse"] >= row["oof_mae"]
        assert row["oof_r2"] is not None

    # fit_rating_model with l2_grid selects identical alpha and attaches l2_cv_results
    model_cv = rc.fit_rating_model(train_obs, l2_grid=grid, oof_folds=5, seed=42)
    assert model_cv["l2_alpha"] == best_alpha
    assert model_cv["l2_cv_results"] == cv_results
    # Test set was never passed into fit_rating_model -> held-out evaluation works cleanly
    metrics_cv = rc.evaluate_model(test_obs, model_cv)
    assert metrics_cv["overall"]["count"] == len(test_obs)
    assert metrics_cv["overall"]["r2"] is not None and metrics_cv["overall"]["r2"] > 0.6

    # Backwards compatibility: l2_grid=None keeps fixed l2_alpha and omits l2_cv_results
    model_fixed = rc.fit_rating_model(train_obs, l2_alpha=3.5, seed=42)
    assert model_fixed["l2_alpha"] == 3.5
    assert "l2_cv_results" not in model_fixed


def test_per_tc_conformal_uncertainty_reflects_tc_noise_and_runtime_parity():
    from foxy.review import game_rating as gr

    rng = random.Random(99)
    obs: list[rc.RatingObservation] = []
    tc_noise = {"bullet": 260.0, "blitz": 210.0, "rapid": 160.0, "classical": 70.0}
    idx = 0
    for tc, sd in tc_noise.items():
        for j in range(40):
            ml = rng.uniform(0.01, 0.14)
            n_inf = rng.randint(20, 40)
            elo = max(500.0, min(2800.0, 2100.0 - 3000.0 * ml + rng.gauss(0.0, sd)))
            obs.append(
                rc.RatingObservation(
                    game_id=f"g_{idx}",
                    player_id=f"lichess:p_{idx}",
                    opponent_id=f"lichess:o_{idx}",
                    color="white",
                    time_control=tc,
                    elo=elo,
                    features=rc.PlayerGameFeatures(
                        mean_loss=ml,
                        log_mean_loss=math.log1p(ml * 100.0),
                        difficulty_weighted_loss=ml * 1.05,
                        mean_difficulty=0.08,
                        severe_error_rate=min(1.0, ml * 2.0),
                        blunder_rate=min(1.0, ml * 0.8),
                        exact_best_rate=max(0.0, 0.7 - ml * 2.5),
                        informative_moves=n_inf,
                    ),
                )
            )
            idx += 1

    model = rc.fit_rating_model(obs, l2_alpha=5.0, max_half_width=550, seed=42)
    assert model["uncertainty"]["max_half_width"] == 550
    tc_scales = model["uncertainty"]["time_control_scales"]
    # Noisier bullet gets strictly wider calibrated scale than quieter classical
    assert tc_scales["bullet"] > tc_scales["classical"] * 1.4

    # 100% runtime parity with foxy/review/game_rating.py
    sample_f = obs[0].features
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        cal_est = rc.estimate_game_rating(sample_f, tc, model)
        rt_est = gr.estimate_from_features(sample_f, tc, model)
        assert cal_est is not None and rt_est is not None
        assert cal_est["rating"] == rt_est.rating
        assert cal_est["lower"] == rt_est.lower
        assert cal_est["upper"] == rt_est.upper
        assert cal_est["half_width"] == rt_est.half_width


def test_compare_with_baseline_and_cli_flags():
    import calibrate_game_rating as cli

    base_metrics = {
        "overall": {
            "count": 60, "unique_players": 60, "mae": 302.4, "rmse": 379.2,
            "bias": -20.5, "r2": 0.1832, "pearson_r": 0.4692, "coverage": 0.75, "mean_half_width": 433.0,
        },
        "by_time_control": {
            tc: {
                "count": 15, "unique_players": 15, "mae": 300.0, "rmse": 370.0,
                "bias": 0.0, "r2": 0.2, "pearson_r": 0.45, "coverage": 0.75, "mean_half_width": 430.0,
            }
            for tc in rc.SUPPORTED_TIME_CONTROLS
        },
    }
    better_metrics = {
        "overall": {
            "count": 160, "unique_players": 155, "mae": 265.0, "rmse": 335.0,
            "bias": -4.0, "r2": 0.34, "pearson_r": 0.59, "coverage": 0.795, "mean_half_width": 410.0,
        },
        "by_time_control": base_metrics["by_time_control"],
    }
    worse_metrics = {
        "overall": {
            "count": 160, "unique_players": 155, "mae": 325.0, "rmse": 395.0,
            "bias": -15.0, "r2": 0.12, "pearson_r": 0.39, "coverage": 0.71, "mean_half_width": 440.0,
        },
        "by_time_control": base_metrics["by_time_control"],
    }

    cmp_better = rc.compare_with_baseline(better_metrics, {"calibration_metadata": {"test_metrics": base_metrics}})
    assert cmp_better["recommendation"] == "update"
    assert cmp_better["overall"]["delta"]["mae"] == pytest.approx(-37.4)
    assert cmp_better["overall"]["delta"]["rmse"] == pytest.approx(-44.2)
    report = rc.format_baseline_comparison(cmp_better)
    assert "Recommendation: UPDATE" in report
    assert "overall" in report

    cmp_worse = rc.compare_with_baseline(worse_metrics, base_metrics)
    assert cmp_worse["recommendation"] == "keep_baseline"

    parser = cli.build_parser()
    args = parser.parse_args([
        "--pgn", "games.pgn",
        "--auto-l2",
        "--l2-grid", "1", "5", "20",
        "--max-half-width", "500",
        "--max-per-player", "2",
        "--fetch-resume",
        "--baseline", "baseline.json",
    ])
    assert args.auto_l2 is True
    assert args.l2_grid == [1.0, 5.0, 20.0]
    assert args.max_half_width == 500
    assert args.max_per_player == 2
    assert args.fetch_resume is True
    assert args.baseline == Path("baseline.json")


def test_resolve_stockfish_path_windows_and_linux(tmp_path: Path, monkeypatch):
    # Explicit file path
    fake_bin = tmp_path / "stockfish-ubuntu-x86-64-avx2"
    fake_bin.write_bytes(b"#!/bin/sh\n")
    monkeypatch.setattr(rc.sys, "platform", "linux")
    monkeypatch.setattr(rc.os, "access", lambda p, mode: True)
    assert rc.resolve_stockfish_path(str(fake_bin)) == str(fake_bin)

    # Directory discovery for Linux binary without .exe
    assert rc.resolve_stockfish_path(str(tmp_path)) == str(fake_bin)

    # Non-executable Linux binary raises clear PermissionError
    monkeypatch.setattr(rc.os, "access", lambda p, mode: False)
    with pytest.raises(PermissionError, match="chmod"):
        rc.resolve_stockfish_path(str(fake_bin))

    # Missing explicit path raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        rc.resolve_stockfish_path(str(tmp_path / "does_not_exist"))


def test_fetch_public_calibration_pgn_elo_stratified_and_resume(tmp_path: Path):
    # 44-ply valid game moves (>= min_plies=40)
    sample_moves = (
        "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 "
        "8. c3 O-O 9. h3 Na5 10. Bc2 c5 11. d4 Qc7 12. Nbd2 cxd4 13. cxd4 Nc6 "
        "14. Nb3 a5 15. Be3 a4 16. Nbd2 Bd7 17. Rc1 Qb7 18. Nf1 Rfc8 19. Ng3 g6 "
        "20. Qd2 Bf8 21. Bh6 Bxh6 22. Qxh6 Nxd4 1-0"
    )
    tc_headers = {
        "bullet": ("60+0", "Rated Bullet game"),
        "blitz": ("180+2", "Rated Blitz game"),
        "rapid": ("600+0", "Rated Rapid game"),
        "classical": ("1800+0", "Rated Classical game"),
    }

    def _make_pgn(tc: str, w: str, b: str, w_elo: int, b_elo: int, gid: str) -> str:
        tc_raw, ev = tc_headers[tc]
        return (
            f'[Event "{ev}"]\n'
            f'[Site "https://lichess.org/{gid}"]\n'
            f'[White "{w}"]\n[Black "{b}"]\n[Result "1-0"]\n'
            f'[WhiteElo "{w_elo}"]\n[BlackElo "{b_elo}"]\n'
            f'[TimeControl "{tc_raw}"]\n\n{sample_moves}\n'
        )

    class _FakeResp:
        def __init__(self, status_code: int, text: str = "", json_data=None):
            self.status_code = status_code
            self.text = text
            self._json = json_data

        def json(self):
            return self._json

    class _FakeSession:
        def __init__(self):
            self.headers = {}

        def get(self, url: str, headers=None, timeout=10.0):
            if url.endswith("/api/tournament"):
                finished = []
                for tc in rc.SUPPORTED_TIME_CONTROLS:
                    finished.append({
                        "id": f"t_{tc}_u1300",
                        "rated": True,
                        "variant": {"key": "standard"},
                        "perf": {"key": tc},
                        "nbPlayers": 40,
                        "maxRating": {"rating": 1300},
                    })
                    finished.append({
                        "id": f"t_{tc}_u1700",
                        "rated": True,
                        "variant": {"key": "standard"},
                        "perf": {"key": tc},
                        "nbPlayers": 40,
                        "maxRating": {"rating": 1700},
                    })
                    finished.append({
                        "id": f"t_{tc}_open",
                        "rated": True,
                        "variant": {"key": "standard"},
                        "perf": {"key": tc},
                        "nbPlayers": 50,
                    })
                return _FakeResp(200, json_data={"finished": finished, "started": [], "created": []})

            if "/api/tournament/" in url and "/results" in url:
                tid = url.split("/api/tournament/")[1].split("/results")[0]
                if "u1300" in tid:
                    rows = [
                        {"username": f"{tid}_beg1", "rating": 1020},
                        {"username": f"{tid}_beg2", "rating": 1110},
                    ]
                elif "u1700" in tid:
                    rows = [
                        {"username": f"{tid}_mid1", "rating": 1480},
                        {"username": f"{tid}_mid2", "rating": 1620},
                    ]
                else:
                    rows = [
                        {"username": f"{tid}_adv1", "rating": 2050},
                        {"username": f"{tid}_adv2", "rating": 2180},
                    ]
                ndjson = "\n".join(json.dumps(r) for r in rows)
                return _FakeResp(200, text=ndjson)

            if url.endswith("/api/tv/channels"):
                return _FakeResp(200, json_data={})
            if "/api/player/top/10/" in url:
                return _FakeResp(200, json_data={"users": []})

            if "/api/games/user/" in url:
                uname = url.split("/api/games/user/")[1].split("?")[0]
                tc = url.split("perfType=")[1].split("&")[0]
                if "_beg" in uname:
                    elo = 1050
                elif "_mid" in uname:
                    elo = 1520
                else:
                    elo = 2080
                pgns = [
                    _make_pgn(tc, uname, f"{uname}_opp1", elo, elo + 20, f"{uname}_{tc}_1"),
                    _make_pgn(tc, f"{uname}_opp2", uname, elo - 15, elo, f"{uname}_{tc}_2"),
                ]
                return _FakeResp(200, text="\n\n".join(pgns))

            return _FakeResp(404)

    out_pgn = tmp_path / "stratified.pgn"
    info1 = rc.fetch_public_calibration_pgn(
        out_pgn,
        target_per_tc=3,
        min_plies=40,
        max_per_player=2,
        seed=42,
        delay_s=0.0,
        resume=False,
        session=_FakeSession(),
    )
    assert info1["total_games"] == 12
    assert info1["resumed_games"] == 0
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        assert info1["by_time_control"][tc] == 3
        assert info1["by_time_control_and_band"][tc] == {
            "beginner": 1,
            "intermediate": 1,
            "advanced": 1,
        }

    # Resume with higher target_per_tc preserves all 12 games and tops up cleanly
    info2 = rc.fetch_public_calibration_pgn(
        out_pgn,
        target_per_tc=6,
        min_plies=40,
        max_per_player=2,
        seed=42,
        delay_s=0.0,
        resume=True,
        session=_FakeSession(),
    )
    assert info2["resumed_games"] == 12
    assert info2["total_games"] == 24
    for tc in rc.SUPPORTED_TIME_CONTROLS:
        assert info2["by_time_control"][tc] == 6
        assert info2["by_time_control_and_band"][tc] == {
            "beginner": 2,
            "intermediate": 2,
            "advanced": 2,
        }

