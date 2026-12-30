"""Roadmap review tests: skewer fix, concrete refutations, blind retry prose, Brilliant tuning & 6-lang i18n."""
from __future__ import annotations

import json
import string
from typing import Iterable, Optional

import chess
import pytest

from foxy import pgn_io
from foxy.analysis_job import AnalysisJob
from foxy.engine import PVLine, PositionAnalysis, StockfishEngine
from foxy.game import GameModel
from foxy.i18n import LANGUAGE_ORDER, clear_cache, get_language, set_language
from foxy.paths import app_root, find_stockfish
from foxy.review.classify import MoveReview, review_game
from foxy.review.criteria import BAD_CLASSES, MoveClass
from foxy.review.tactics import (
    detect_move_motif,
    detect_move_themes,
    explain_move,
    explain_move_blind,
)

OPERA_GAME_PGN = (
    "1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 "
    "7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 "
    "12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 "
    "16. Qb8+ Nxb8 17. Rd8#"
)

OPERA_QB8_FEN = "4kb1r/p2n1ppp/4q3/4p1B1/4P3/1Q6/PPP2PPP/2KR4 w k - 0 16"
OPERA_BG4_FEN = "rnbqkbnr/ppp2ppp/3p4/4p3/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 3"

EXPECTED_LANGUAGES = ("en", "pt", "es", "ru", "zh", "ar")

REQUIRED_ROADMAP_I18N_KEYS = (
    # Blind Retry
    "coach.blind_prompt",
    "coach.reveal_best",
    "coach.blind_hidden_engine",
    "coach.blind_mode_label",
    "coach.blind_mode_tip",
    # Mistakes SRS & Theme Filter
    "mistakes.filter_theme",
    "mistakes.theme_all",
    "mistakes.theme_hanging",
    "mistakes.theme_fork",
    "mistakes.theme_pin",
    "mistakes.theme_skewer",
    "mistakes.theme_discovered",
    "mistakes.theme_mate",
    "mistakes.theme_sacrifice",
    "mistakes.theme_other",
    "mistakes.srs_due_fmt",
    "mistakes.srs_due_only",
    "mistakes.srs_next_fmt",
    "mistakes.srs_interval_now",
    "mistakes.srs_interval_days_fmt",
    "mistakes.srs_streak_fmt",
    "mistakes.srs_all_caught_up",
    # Stats Evolution & Date Filter
    "stats.filter_date",
    "stats.date_all",
    "stats.date_7d",
    "stats.date_30d",
    "stats.date_90d",
    "stats.date_365d",
    "stats.section_trend",
    "stats.trend_empty",
    "stats.trend_tip_fmt",
)

SF = find_stockfish()


@pytest.fixture(scope="module")
def sf_engine():
    if not SF:
        pytest.skip("Stockfish not found")
    eng = StockfishEngine(SF, threads=4, hash_mb=128)
    try:
        yield eng
    finally:
        eng.close()


@pytest.fixture(autouse=True)
def _restore_lang():
    prev = get_language()
    clear_cache()
    set_language("en")
    try:
        yield
    finally:
        set_language(prev)


def _mk_analysis(
    board: chess.Board,
    pv_ucis: Iterable[str],
    cp: Optional[int] = 0,
    mate: Optional[int] = None,
) -> PositionAnalysis:
    return PositionAnalysis(
        fen=board.fen(),
        target_depth=18,
        multipv=1,
        lines=[
            PVLine(
                multipv=1,
                depth=18,
                cp=cp,
                mate=mate,
                pv=tuple(chess.Move.from_uci(u) for u in pv_ucis),
            )
        ],
        finished=True,
        engine_name="TestStockfish",
    )


def _extract_placeholders(text: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in string.Formatter().parse(text)
        if field_name is not None
    }


# ---------------------------------------------------------------------------
# GOAL 1: Skewer fix & checkmate deflection/decoy sacrifice recognition
# ---------------------------------------------------------------------------
def test_opera_qb8_never_skewer_even_when_melhor_or_without_multipv():
    board = chess.Board(OPERA_QB8_FEN)
    mv = chess.Move.from_uci("b3b8")
    after = board.copy(stack=False)
    after.push(mv)

    # Motif and themes must NEVER call 16. Qb8+ a skewer (in EN or PT)
    for lang, forbidden in (("en", "skewer"), ("pt", "espeto")):
        set_language(lang)
        motif = detect_move_motif(board, mv) or ""
        themes = detect_move_themes(board, mv)
        assert forbidden not in motif.lower(), f"False skewer motif in {lang}: {motif!r}"
        assert all(forbidden not in th.lower() for th in themes), f"False skewer theme in {lang}: {themes!r}"

        # Partial DB cache without MultiPV (move_class=MELHOR or OTIMO, even with an_after=None or mate=1)
        an_before_single = _mk_analysis(board, ["b3b8", "d7b8", "d1d8"], cp=None, mate=2)
        an_after_single = _mk_analysis(after, ["d7b8", "d1d8"], cp=None, mate=1)

        for mclass in (MoveClass.MELHOR, MoveClass.OTIMO):
            for an_a in (an_after_single, None):
                expl = explain_move(board, mv, mclass, an_before_single, an_a)
                low = expl.lower()
                assert forbidden not in low, f"False skewer in {mclass}/{lang}: {expl!r}"
                assert "mate" in low, f"Expected checkmate sacrifice explanation in {lang}: {expl!r}"
                if lang == "en":
                    assert "sacrific" in low or "decoy" in low or "gives up" in low
                else:
                    assert "sacrif" in low or "desvio" in low or "entrega" in low


def test_skewer_rejects_capturable_attacker_and_defended_back_target():
    # 1) Attacking rook on e1 can be captured profitably by Black bishop on h4 -> NOT a skewer
    b_cap = chess.Board("4r3/8/8/4k3/7b/8/8/R3K3 w - - 0 1")
    mv_cap = chess.Move.from_uci("a1e1")
    assert "skewer" not in (detect_move_motif(b_cap, mv_cap) or "").lower()

    # 2) Non-king front (Queen on e5) with back Rook on e8 defended by pawn f7 -> Rook skewer is NOT winning the rook
    b_def_back = chess.Board("4r1k1/5p2/8/4q3/8/8/8/R5K1 w - - 0 1")
    mv_def = chess.Move.from_uci("a1e1")
    assert "skewer" not in (detect_move_motif(b_def_back, mv_def) or "").lower()

    # 3) Genuine skewer (Re1+ against Ke5 with undefended Re8 behind) MUST still be detected
    b_real = chess.Board("4r3/8/8/4k3/8/8/8/R3K3 w - - 0 1")
    mv_real = chess.Move.from_uci("a1e1")
    assert "skewer" in (detect_move_motif(b_real, mv_real) or "").lower()


# ---------------------------------------------------------------------------
# GOAL 2: Concrete opponent refutation + spoiler-free Blind Retry explanation
# ---------------------------------------------------------------------------
def test_opera_bg4_shows_dxe5_refutation_and_blind_never_leaks_exd4():
    board = chess.Board(OPERA_BG4_FEN)
    played = chess.Move.from_uci("c8g4")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["e5d4", "f3d4", "g8f6"], cp=55)
    an_after = _mk_analysis(after, ["d4e5", "g4f3", "d1f3", "d6e5"], cp=155)

    for lang in ("en", "pt"):
        set_language(lang)
        expl = explain_move(
            board, played, MoveClass.ERRO, an_before, an_after,
            wp_before=0.45, wp_after=0.32,
        )
        assert "dxe5" in expl, f"Expected concrete refutation dxe5 in {lang}: {expl!r}"
        assert "exd4" in expl, f"Expected recommended move exd4 in normal explanation ({lang}): {expl!r}"

        blind = explain_move_blind(
            board, played, MoveClass.ERRO, an_before, an_after,
            wp_before=0.45, wp_after=0.32,
        )
        assert blind, "Blind explanation must be non-empty for BAD_CLASSES"
        assert "dxe5" in blind, f"Blind explanation should explain opponent punishment dxe5 ({lang}): {blind!r}"
        assert "exd4" not in blind, f"Blind explanation leaked best_san exd4 ({lang}): {blind!r}"

    # Good moves must have empty blind_explanation
    assert explain_move_blind(board, played, MoveClass.MELHOR, an_before, an_after) == ""
    assert explain_move_blind(board, played, MoveClass.BOM, an_before, an_after) == ""


def test_blind_explanation_safeguard_prevents_accidental_best_san_leak():
    # Construct a position where opponent's refutation SAN could collide with best_san (e.g., both "c6" or similar)
    # Using a simple endgame where White best is "a4" and opponent reply after "h3" is also "a4" -> impossible same square,
    # instead test where hung piece square/reply could match or where best_san="Ke2" and check safeguard directly.
    board = chess.Board("4k3/8/8/8/3n4/8/7P/R3K3 w - - 0 1")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["a1c1"], cp=120)
    an_after = _mk_analysis(after, ["d4c2", "e1d2", "c2a1"], cp=-450)

    blind = explain_move_blind(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.61, wp_after=0.16,
    )
    assert "Nc2+" in blind
    assert "Rc1" not in blind

    # Direct MoveReview backwards compatibility: blind_explanation defaults to ""
    mr = MoveReview(
        ply=1, mover=chess.WHITE, san="e4", uci="e2e4", move_class=MoveClass.LIVRO,
        wp_before=0.52, wp_after=0.52, wp_loss=0.0, best_move=None, best_san="",
        best_pv_san="", eval_before_cp=20, eval_before_mate=None, eval_after_cp=20,
        eval_after_mate=None, explanation="Book move.",
    )
    assert mr.blind_explanation == ""


# ---------------------------------------------------------------------------
# GOAL 3: Real Stockfish Opera Game Brilliant calibration (10. Nxb5 & 16. Qb8+)
# ---------------------------------------------------------------------------
def test_opera_game_brilliants_and_blind_explanations_with_real_stockfish(sf_engine):
    g = pgn_io.read_games(OPERA_GAME_PGN)[0]
    m = GameModel(g)
    an = AnalysisJob(sf_engine, m.boards, depth=14, multipv=3, time_limit=6.0).run()
    assert an.completed

    rev = review_game(m.boards, m.moves, an.positions)

    nxb5 = rev.move_at(19)   # 10. Nxb5!!
    qb8 = rev.move_at(31)    # 16. Qb8+!!
    assert nxb5 is not None and nxb5.san == "Nxb5"
    assert qb8 is not None and qb8.san == "Qb8+"

    assert nxb5.move_class == MoveClass.BRILHANTE, (
        f"10. Nxb5 should be BRILHANTE, got {nxb5.move_class} ({nxb5.explanation})"
    )
    assert nxb5.is_sacrifice is True

    assert qb8.move_class == MoveClass.BRILHANTE, (
        f"16. Qb8+ should be BRILHANTE, got {qb8.move_class} ({qb8.explanation})"
    )
    assert qb8.is_sacrifice is True
    assert "skewer" not in qb8.explanation.lower()
    assert all("skewer" not in th.lower() for th in qb8.tactical_themes)

    # Normal moves in the Opera Game must NOT get false Brilliant awards
    brilliants = [(r.ply, r.san) for r in rev.moves if r.move_class == MoveClass.BRILHANTE]
    assert brilliants == [(19, "Nxb5"), (31, "Qb8+")], f"Unexpected brilliants in Opera Game: {brilliants}"

    # Verify blind_explanation invariant across the whole reviewed game
    for r in rev.moves:
        if r.move_class in BAD_CLASSES:
            assert r.blind_explanation, f"Missing blind_explanation on ply {r.ply} ({r.san})"
            if r.best_san and r.best_san != r.san:
                scrubbed = r.blind_explanation.replace(r.san, "")
                assert r.best_san not in scrubbed, (
                    f"best_san {r.best_san!r} leaked in blind_explanation for ply {r.ply} ({r.san}): {r.blind_explanation!r}"
                )
        else:
            assert r.blind_explanation == ""


# ---------------------------------------------------------------------------
# GOAL 4: 100% 6-language i18n key & {placeholder} parity + roadmap keys
# ---------------------------------------------------------------------------
def test_roadmap_i18n_six_language_key_and_placeholder_parity():
    assert tuple(LANGUAGE_ORDER) == EXPECTED_LANGUAGES
    i18n_dir = app_root() / "assets" / "i18n"

    catalogs: dict[str, dict[str, str]] = {}
    for code in EXPECTED_LANGUAGES:
        path = i18n_dir / f"{code}.json"
        assert path.is_file(), f"Missing catalog: {path}"
        catalogs[code] = json.loads(path.read_text(encoding="utf-8"))

    en_cat = catalogs["en"]
    en_keys = set(en_cat.keys())

    # Every required roadmap key exists in en.json
    for key in REQUIRED_ROADMAP_I18N_KEYS:
        assert key in en_keys, f"Missing required roadmap i18n key: {key}"

    # Exact 100% key and {placeholder} parity across all 6 languages
    for code in EXPECTED_LANGUAGES:
        cat = catalogs[code]
        keys = set(cat.keys())
        assert keys == en_keys, (
            f"Key mismatch in {code}.json: missing={sorted(en_keys - keys)}, extra={sorted(keys - en_keys)}"
        )
        for key, en_val in en_cat.items():
            val = cat[key]
            assert isinstance(val, str) and val.strip() != "", f"Empty translation {code}:{key}"
            en_ph = _extract_placeholders(en_val)
            ph = _extract_placeholders(val)
            assert ph == en_ph, f"Placeholder mismatch in {code}:{key}: got {ph}, expected {en_ph}"
            if en_ph:
                val.format(**{name: "X" for name in en_ph})
