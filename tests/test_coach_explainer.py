"""Tests for the offline Foxy Coach explainer, 6-language i18n parity, and Qt-free review core."""
from __future__ import annotations

import ast
import json
import string
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

import chess
import pytest

from foxy.engine import PVLine, PositionAnalysis
from foxy.i18n import LANGUAGE_ORDER, clear_cache, get_language, set_language, t
from foxy.paths import app_root
from foxy.review.criteria import MoveClass
from foxy.review.phase import GamePhase
from foxy.review.sacrifice import SacrificeAnalysis
from foxy.review.tactics import explain_move

EXPECTED_LANGUAGES = ("en", "pt", "es", "ru", "zh", "ar")

REQUIRED_AUDIO_KEYS = (
    "settings.sound_pack",
    "settings.sound_pack_clean",
    "settings.sound_pack_classic",
    "settings.capture_sound",
    "settings.capture_sound_default",
    "settings.capture_sound_clean",
    "settings.capture_sound_classic",
    "settings.sound_test",
    "settings.sound_test_capture",
)

REQUIRED_COACH_UI_KEYS = (
    "coach.name",
    "coach.best_was_fmt",
    "coach.try_again",
    "coach.idle_hint",
    "coach.variation_hint",
    "coach.eval_change_fmt",
)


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
    second: Optional[tuple[Iterable[str], Optional[int], Optional[int]]] = None,
) -> PositionAnalysis:
    lines = [
        PVLine(
            multipv=1,
            depth=16,
            cp=cp,
            mate=mate,
            pv=tuple(chess.Move.from_uci(u) for u in pv_ucis),
        )
    ]
    if second is not None:
        pv2, cp2, mate2 = second
        lines.append(
            PVLine(
                multipv=2,
                depth=16,
                cp=cp2,
                mate=mate2,
                pv=tuple(chess.Move.from_uci(u) for u in pv2),
            )
        )
    return PositionAnalysis(
        fen=board.fen(),
        target_depth=16,
        multipv=len(lines),
        lines=lines,
        finished=True,
        engine_name="TestStockfish",
    )


def _extract_placeholders(text: str) -> set[str]:
    fields: set[str] = set()
    for _, field_name, _, _ in string.Formatter().parse(text):
        if field_name is not None:
            fields.add(field_name)
    return fields


# ---------------------------------------------------------------------------
# 1. Hung piece with concrete piece name + square
# ---------------------------------------------------------------------------
def test_hung_piece_names_piece_and_square_en_and_pt():
    # White plays Nf6?? leaving the knight on f6 undefended (Black pawn g7 or queen d8 can take).
    board = chess.Board("r1bqk2r/pppp1ppp/2n5/4p3/4P3/3P1N2/PPP2PPP/RNBQKB1R w KQkq - 0 5")
    # Put knight on d5 so d5f6 is legal and lands on f6 undefended, attacked by g7 pawn & queen d8
    board = chess.Board("r1bqk2r/pppp1ppp/2n5/3Np3/4P3/3P4/PPP2PPP/R1BQKBNR w KQkq - 0 5")
    played = chess.Move.from_uci("d5f6")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["g1f3", "g8f6"], cp=30)
    an_after = _mk_analysis(after, ["d8f6"], cp=-350)

    set_language("en")
    expl_en = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.53, wp_after=0.22,
    )
    assert "knight" in expl_en.lower()
    assert "f6" in expl_en.lower()
    assert "Nf3" in expl_en

    set_language("pt")
    expl_pt = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.53, wp_after=0.22,
    )
    assert "cavalo" in expl_pt.lower()
    assert "f6" in expl_pt.lower()
    assert "Nf3" in expl_pt


def test_ignoring_already_attacked_piece_reports_hung_square():
    # White knight on c3 is attacked by Black bishop on b4 and undefended (king on g1 so not pinned);
    # White ignores it with h2h3?? while best_move c3d5 rescues the knight.
    board = chess.Board("4k3/8/8/8/1b6/2N5/7P/6K1 w - - 0 1")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["c3d5"], cp=20)
    an_after = _mk_analysis(after, ["b4c3"], cp=-310)

    expl = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.52, wp_after=0.24,
    )
    assert "knight" in expl.lower()
    assert "c3" in expl.lower()
    assert "Nd5" in expl


# ---------------------------------------------------------------------------
# 2. Fork / tactical refutation & missed tactic
# ---------------------------------------------------------------------------
def test_opponent_fork_refutation_detected():
    # White plays Kf1?? allowing Black Nc2+ forking king and rook on a1 (actually let's build a clean fork):
    # White king e1, rook a1, pawn h2; Black king e8, knight d4. White plays h2h3?? allowing Nxc2+!
    board = chess.Board("4k3/8/8/8/3n4/8/7P/R3K3 w - - 0 1")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["a1c1"], cp=120)
    an_after = _mk_analysis(after, ["d4c2", "e1d2", "c2a1"], cp=-450)

    expl = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.61, wp_after=0.16,
    )
    assert "Nc2+" in expl
    assert "fork" in expl.lower()
    assert "Rc1" in expl


def test_missed_fork_tactic_in_miss_class():
    # White has Nd5->Nc7+ forking king e8 and rook a8, plays h2h3 instead (Miss).
    board = chess.Board("r3k3/8/8/3N4/8/8/7P/4K3 w - - 0 1")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["d5c7", "e8d7", "c7a8"], cp=450)
    an_after = _mk_analysis(after, ["a8c8"], cp=20)

    expl = explain_move(
        board, played, MoveClass.PERDIDO, an_before, an_after,
        wp_before=0.84, wp_after=0.52,
    )
    assert "Nc7+" in expl
    assert "fork" in expl.lower()


# ---------------------------------------------------------------------------
# 3. King safety drop & dangerous passed pawn allowed
# ---------------------------------------------------------------------------
def test_king_safety_drop_detected_via_king_zone_pressure():
    # White knight on f3 shields g1's king zone from BOTH Black's bishop on b7 (b7-g2-h1)
    # and Black's rook on f8 (f8-f2-f1). Retreating Nf3-h2 (safe square) uncovers both (+2 pressure).
    board = chess.Board("r1q2rk1/1bpn2pp/p2p4/1p2p3/8/2NP1N1P/PPPBQPP1/R3R1K1 w - - 0 12")
    played = chess.Move.from_uci("f3h2")
    assert played in board.legal_moves
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["d2e3"], cp=30)
    an_after = _mk_analysis(after, ["c8e6"], cp=-180)

    expl = explain_move(
        board, played, MoveClass.ERRO, an_before, an_after,
        phase=GamePhase.MEIO_JOGO, wp_before=0.53, wp_after=0.34,
    )
    assert "king" in expl.lower()


def test_allowed_passed_pawn_detected():
    # White pawn on c3 guards against Black pawn on b3? Wait: if White captures away b-blocker:
    # Black pawn on b3, White pawn on a2 and c2; White captures c2xd3? Let's make White pawn on c2 block/guard b3:
    # On b3 (rank 2, dist=2 for Black), Black pawn is NOT passed while White has pawn on a2 or c2.
    # If White plays a2xb3? No, that captures it. If White plays a2a3 (Wait: a3 is on rank 2, same rank as b3, so b3 is now passed!).
    board = chess.Board("6k1/8/8/8/8/1p6/P7/6K1 w - - 0 40")
    played = chess.Move.from_uci("a2a3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["a2b3"], cp=100)
    an_after = _mk_analysis(after, ["b3b2"], cp=-400)

    expl = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        phase=GamePhase.FINAL, wp_before=0.59, wp_after=0.18,
    )
    assert "passed pawn" in expl.lower()


# ---------------------------------------------------------------------------
# 4. Missed forced mate & allowed forced mate
# ---------------------------------------------------------------------------
def test_missed_forced_mate():
    # White has Ra8# (mate in 1), plays Kh2 instead.
    board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    played = chess.Move.from_uci("g1h1")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["a1a8"], cp=None, mate=1)
    an_after = _mk_analysis(after, ["g7g6"], cp=50, mate=None)

    expl = explain_move(
        board, played, MoveClass.PERDIDO, an_before, an_after,
        wp_before=1.0, wp_after=0.55,
    )
    assert "Ra8#" in expl
    assert "mate" in expl.lower()


def test_allowed_forced_mate():
    # White plays h2h3?? allowing Black Ra1# (mate in 1); best was Kf1.
    board = chess.Board("6k1/8/8/8/8/8/5PPP/r5K1 w - - 0 1")
    # Put Black rook on a2 so White isn't currently in check; Kh1?? allows Ra1#? Let's make it crisp:
    board = chess.Board("6k1/8/8/8/8/8/r4PPP/6K1 w - - 0 1")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["g2g3"], cp=0, mate=None)
    an_after = _mk_analysis(after, ["a2a1"], cp=None, mate=-1)

    expl = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.50, wp_after=0.0,
    )
    assert "mate" in expl.lower()
    assert "g3" in expl


# ---------------------------------------------------------------------------
# 5. Practical game-state context
# ---------------------------------------------------------------------------
def test_inaccuracy_while_still_clearly_winning():
    # White is up a full queen (+8.00 -> +5.20, wp_after = 0.86 >= 0.78); Kh7 luft so Qe8+ is not mate
    board = chess.Board("6k1/5pp1/7p/8/8/4Q3/5PPP/6K1 w - - 0 30")
    played = chess.Move.from_uci("h2h3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["e3e8"], cp=800)
    an_after = _mk_analysis(after, ["g7g6"], cp=520)

    set_language("en")
    expl_en = explain_move(
        board, played, MoveClass.IMPRECISAO, an_before, an_after,
        wp_before=0.95, wp_after=0.86,
    )
    assert "Qe8+" in expl_en
    assert any(w in expl_en.lower() for w in ("winning", "control", "advantage"))

    set_language("pt")
    expl_pt = explain_move(
        board, played, MoveClass.IMPRECISAO, an_before, an_after,
        wp_before=0.95, wp_after=0.86,
    )
    assert "Qe8+" in expl_pt
    assert any(w in expl_pt.lower() for w in ("vencendo", "controle", "vitória"))


def test_game_flipping_blunder():
    # No hanging piece / no tactical motif -> honest game-flipping explanation
    board = chess.Board("4k3/ppp2ppp/8/8/8/8/PPP2PPP/4K3 w - - 0 25")
    played = chess.Move.from_uci("e1d2")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["e1e2"], cp=250)
    an_after = _mk_analysis(after, ["e8d7"], cp=-260)

    expl = explain_move(
        board, played, MoveClass.ERRO_GRAVE, an_before, an_after,
        wp_before=0.72, wp_after=0.28,
    )
    assert "Ke2" in expl
    assert "→" not in expl  # Eval delta is shown in coach_eval pill, not duplicated in prose
    assert any(w in expl.lower() for w in ("flip", "turnaround", "gives away", "opponent"))


def test_only_move_holding_draw_and_keeping_win():
    board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 40")
    played = chess.Move.from_uci("e1f2")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(
        board, ["e1f2"], cp=0,
        second=(["e1d1"], -350, None),
    )
    an_after = _mk_analysis(after, ["e8e7"], cp=0)

    set_language("en")
    expl_draw = explain_move(
        board, played, MoveClass.OTIMO, an_before, an_after,
        is_only_move=True, wp_second=0.22, wp_after=0.50, wp_before=0.50,
    )
    assert "Kf2" in expl_draw
    assert any(w in expl_draw.lower() for w in ("draw", "level", "only"))

    expl_win = explain_move(
        board, played, MoveClass.OTIMO, an_before, an_after,
        is_only_move=True, wp_second=0.45, wp_after=0.78, wp_before=0.78,
    )
    assert "Kf2" in expl_win
    assert any(w in expl_win.lower() for w in ("win", "advantage", "only", "sole"))


# ---------------------------------------------------------------------------
# 6. Strict honesty fallback (NEVER hallucinate a motif)
# ---------------------------------------------------------------------------
def test_honest_fallback_never_invents_tactical_motifs():
    # Quiet endgame pawn move with eval drop, zero tactical motifs, zero hanging pieces
    board = chess.Board("4k3/pp3ppp/8/8/8/8/PP3PPP/4K3 w - - 0 30")
    played = chess.Move.from_uci("a2a3")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["e1e2"], cp=45)
    an_after = _mk_analysis(after, ["e8e7"], cp=-90)

    for mclass in (MoveClass.IMPRECISAO, MoveClass.ERRO, MoveClass.ERRO_GRAVE):
        expl = explain_move(
            board, played, mclass, an_before, an_after,
            wp_before=0.54, wp_after=0.42,
        )
        lower = expl.lower()
        for forbidden in ("fork", "pin", "skewer", "undefended", "hanging", "trapped", "mate", "passed pawn"):
            assert forbidden not in lower, f"Hallucinated motif {forbidden!r} in: {expl!r}"
        assert "Ke2" in expl
        assert "→" not in expl  # No duplicate eval delta in prose (avoids RTL bidi artifacts)


# ---------------------------------------------------------------------------
# 7. Multi-variant phrasing diversity & determinism
# ---------------------------------------------------------------------------
def test_multi_variant_diversity_and_determinism():
    positions = [
        ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "e2e4"),
        ("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1", "e7e5"),
        ("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "g1f3"),
        ("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2", "b8c6"),
        ("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", "f1b5"),
        ("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3", "a7a6"),
        ("r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4", "b5a4"),
        ("r1bqkbnr/1ppp1ppp/p1n5/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 1 4", "g8f6"),
        ("r1bqkb1r/1ppp1ppp/p1n2n2/4p3/B3P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 5", "e1g1"),
    ]

    best_templates_seen: set[str] = set()
    for fen, uci in positions:
        b = chess.Board(fen)
        mv = chess.Move.from_uci(uci)
        san = b.san(mv)
        an_b = _mk_analysis(b, [uci], cp=25)
        b_after = b.copy(stack=False)
        b_after.push(mv)
        an_a = _mk_analysis(b_after, [], cp=25)

        out1 = explain_move(b, mv, MoveClass.MELHOR, an_b, an_a, wp_before=0.52, wp_after=0.52)
        out2 = explain_move(b, mv, MoveClass.MELHOR, an_b, an_a, wp_before=0.52, wp_after=0.52)
        # Strictly deterministic for the same (epd, uci)
        assert out1 == out2
        # Strip the SAN to check distinct phrasing templates
        best_templates_seen.add(out1.replace(san, "<SAN>"))

    assert len(best_templates_seen) >= 2, f"Expected multiple phrasing variants, got: {best_templates_seen}"


# ---------------------------------------------------------------------------
# 8. Brilliant sacrifice & backwards compatibility (None analyses / omitted wp_before)
# ---------------------------------------------------------------------------
def test_brilliant_phrasing_pt_and_en_and_backwards_compat():
    board = chess.Board("r1bq1rk1/pp2nppp/2n1p3/2ppP3/3P4/P1PB1N2/2P2PPP/R1BQK2R w KQ - 1 9")
    played = chess.Move.from_uci("d3h7")
    after = board.copy(stack=False)
    after.push(played)

    an_before = _mk_analysis(board, ["d3h7"], cp=300)
    an_after = _mk_analysis(after, ["g8h7"], cp=300)
    sac = SacrificeAnalysis(
        is_genuine=True,
        kind="ativo",
        sacrificed_square=chess.H7,
        sacrificed_piece=chess.BISHOP,
        gross_sac_cp=320,
        net_sac_cp=320,
        pv_accepted=True,
        pv_compensation="ataque_rei",
    )

    set_language("pt")
    expl_pt = explain_move(
        board, played, MoveClass.BRILHANTE, an_before, an_after,
        sacrificed=True, sacrifice_info=sac,
    )
    assert "sacrifício brilhante" in expl_pt.lower()
    assert "Bxh7+" in expl_pt

    set_language("en")
    expl_en = explain_move(
        board, played, MoveClass.BRILHANTE, an_before, an_after,
        sacrificed=True, sacrifice_info=sac,
    )
    assert "Bxh7+" in expl_en

    # Backwards-compatible call with an_before=None, an_after=None, no wp_before
    expl_minimal = explain_move(board, played, MoveClass.BOM, None, None)
    assert isinstance(expl_minimal, str) and len(expl_minimal) > 5


# ---------------------------------------------------------------------------
# 9. Complete 6-language i18n key parity, placeholder parity & required keys
# ---------------------------------------------------------------------------
def test_i18n_six_languages_full_key_and_placeholder_parity():
    assert tuple(LANGUAGE_ORDER) == EXPECTED_LANGUAGES
    i18n_dir = app_root() / "assets" / "i18n"

    catalogs: dict[str, dict[str, str]] = {}
    for code in EXPECTED_LANGUAGES:
        path = i18n_dir / f"{code}.json"
        assert path.is_file(), f"Missing i18n file: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        catalogs[code] = data

    en_keys = set(catalogs["en"].keys())

    # All required Audio & Coach UI keys present
    for req in REQUIRED_AUDIO_KEYS + REQUIRED_COACH_UI_KEYS:
        assert req in en_keys, f"Missing required key in en.json: {req}"

    # All legacy tactics.* keys preserved
    for legacy in (
        "tactics.expl_book",
        "tactics.motif_fork",
        "tactics.motif_pin_abs",
        "tactics.motif_hung",
        "tactics.bad_better",
        "tactics.sac_piece",
        "tactics.great_mate",
        "tactics.best_main",
    ):
        assert legacy in en_keys, f"Legacy tactics key removed: {legacy}"

    # 100% key parity & {placeholder} parity across all 6 languages
    for code in EXPECTED_LANGUAGES:
        cat = catalogs[code]
        keys = set(cat.keys())
        assert keys == en_keys, (
            f"Key mismatch in {code}.json: missing={sorted(en_keys - keys)}, extra={sorted(keys - en_keys)}"
        )
        for key, en_val in catalogs["en"].items():
            val = cat[key]
            assert isinstance(val, str) and val.strip() != "", f"Empty translation {code}:{key}"
            assert _extract_placeholders(val) == _extract_placeholders(en_val), (
                f"Placeholder mismatch in {code}:{key}: {val!r} vs {en_val!r}"
            )
            # Ensure .format(...) succeeds with dummy values
            dummy = {ph: "X" for ph in _extract_placeholders(en_val)}
            if dummy:
                val.format(**dummy)

    # Sanity-check localized UI strings in all 6 languages
    for code in EXPECTED_LANGUAGES:
        set_language(code)
        assert t("coach.name") != "coach.name"
        assert t("settings.sound_pack") != "settings.sound_pack"


# ---------------------------------------------------------------------------
# 10. Qt-free assertion on foxy/review/
# ---------------------------------------------------------------------------
def test_review_package_is_strictly_qt_free():
    root = app_root()
    review_dir = root / "foxy" / "review"
    py_files = sorted(review_dir.glob("*.py"))
    assert len(py_files) >= 5

    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt")), f"Qt import in {path}: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(("PySide6", "PyQt")), f"Qt import in {path}: {mod}"

    code = (
        "import sys, foxy.review, foxy.review.tactics, foxy.review.classify; "
        "qt = [m for m in sys.modules if m.startswith(('PySide6', 'PyQt'))]; "
        "assert not qt, f'Unexpected Qt modules loaded: {qt}'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Runtime Qt-free check failed: {res.stderr or res.stdout}"
