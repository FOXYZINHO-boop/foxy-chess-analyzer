"""Comprehensive QA tests for Foxy Chess Analyzer v2 features."""
from __future__ import annotations

import ast
import io
import json
import os
import string
import subprocess
import sys
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
import pytest
from PySide6.QtCore import Qt
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from foxy.config import Settings
from foxy.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_ORDER,
    get_language,
    is_rtl,
    set_language,
    t,
)
from foxy.paths import app_root
from foxy.pieces import (
    DEFAULT_PIECE_SET,
    PIECE_KEYS,
    is_valid_piece_set,
    list_piece_sets,
    piece_set_dir,
)
from foxy.sound import SOUND_KINDS, SoundPlayer, sound_kind_for_move, sounds_dir
from foxy.storage import Storage

EXPECTED_LANGUAGES = ("en", "pt", "es", "ru", "zh", "ar")
EXPECTED_PIECE_SETS = ("cburnett", "neo", "wood", "minimal", "editorial")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reset_language_after_test():
    set_language("en")
    yield
    set_language("en")
    inst = QApplication.instance()
    if inst is not None:
        inst.setLayoutDirection(Qt.LeftToRight)


def _extract_placeholders(text: str) -> set[str]:
    formatter = string.Formatter()
    fields: set[str] = set()
    for _, field_name, _, _ in formatter.parse(text):
        if field_name is not None:
            fields.add(field_name)
    return fields


# ---------------------------------------------------------------------------
# 1. Fresh first-launch defaults (English, cburnett, volume 0.8)
# ---------------------------------------------------------------------------
def test_fresh_first_launch_defaults_english(app, tmp_path):
    from foxy.ui.mainwindow import MainWindow

    st = Storage(tmp_path / "fresh.db")
    s = Settings.load(st)
    assert s.language == "en"
    assert s.piece_set == "cburnett"
    assert s.sound_volume == pytest.approx(0.8)

    s.live_analysis = False
    w = MainWindow(s, storage=st)
    try:
        w.show()
        app.processEvents()

        assert get_language() == "en"
        assert w.layoutDirection() == Qt.LeftToRight
        assert w.title.text() == "New Game"
        assert w.analyze_btn.text() == "Analyze Game"
        assert "Review" in w.tabs.tabText(0)
        assert w.tabs.tabText(1) == "Paste PGN"
        assert w.live_btn.text() == "Live"
        # Ensure no v1 Portuguese defaults leaked
        for pt_str in ("Nova Partida", "Analisar Partida", "Colar PGN", "Ao vivo"):
            assert pt_str not in w.title.text()
            assert pt_str not in w.analyze_btn.text()
            assert pt_str not in w.tabs.tabText(1)
            assert pt_str not in w.live_btn.text()
    finally:
        w.close()


# ---------------------------------------------------------------------------
# 2. All 6 languages: key parity, placeholder parity, live switching, Arabic RTL
# ---------------------------------------------------------------------------
def test_all_six_languages_catalog_key_and_placeholder_parity():
    assert DEFAULT_LANGUAGE == "en"
    assert tuple(LANGUAGE_ORDER) == EXPECTED_LANGUAGES

    i18n_dir = app_root() / "assets" / "i18n"
    catalogs: dict[str, dict[str, str]] = {}
    for code in EXPECTED_LANGUAGES:
        path = i18n_dir / f"{code}.json"
        assert path.is_file(), f"Missing catalog: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict) and len(data) > 300
        catalogs[code] = data

    base_keys = set(catalogs["en"].keys())
    for code in EXPECTED_LANGUAGES:
        keys = set(catalogs[code].keys())
        assert keys == base_keys, (
            f"Key mismatch in {code}: missing={base_keys - keys}, extra={keys - base_keys}"
        )
        for key, en_val in catalogs["en"].items():
            val = catalogs[code][key]
            assert isinstance(val, str) and val.strip() != "", f"Empty translation {code}:{key}"
            assert _extract_placeholders(val) == _extract_placeholders(en_val), (
                f"Placeholder mismatch in {code}:{key}: {val!r} vs {en_val!r}"
            )


def test_live_language_switching_and_arabic_rtl(app, tmp_path):
    from foxy.ui.mainwindow import MainWindow

    st = Storage(tmp_path / "lang.db")
    w = MainWindow(Settings(live_analysis=False), storage=st)
    try:
        w.show()
        seen_titles: set[str] = set()
        for code in EXPECTED_LANGUAGES:
            w.set_app_language(code)
            app.processEvents()
            assert get_language() == code
            assert w.settings.language == code
            assert Settings.load(st).language == code
            assert w.title.text() == t("app.new_game")
            assert w.analyze_btn.text() == t("engine.analyze_game")
            seen_titles.add(w.title.text())

            if code == "ar":
                assert is_rtl("ar") is True
                assert w.layoutDirection() == Qt.RightToLeft
                assert app.layoutDirection() == Qt.RightToLeft
                # Board and evalbar MUST remain strictly LTR
                assert w.board.layoutDirection() == Qt.LeftToRight
                assert w.evalbar.layoutDirection() == Qt.LeftToRight
            else:
                assert is_rtl(code) is False
                assert w.layoutDirection() == Qt.LeftToRight
                assert w.board.layoutDirection() == Qt.LeftToRight
                assert w.evalbar.layoutDirection() == Qt.LeftToRight

        # Every language should have its own localized "New Game" label
        assert len(seen_titles) == len(EXPECTED_LANGUAGES)

        # Switch back to English and verify LTR restored
        w.set_app_language("en")
        app.processEvents()
        assert w.layoutDirection() == Qt.LeftToRight
        assert app.layoutDirection() == Qt.LeftToRight
        assert w.title.text() == "New Game"
    finally:
        w.close()


# ---------------------------------------------------------------------------
# 3. All 5 piece sets: 60 valid SVGs, BoardWidget switching & renderer cache
# ---------------------------------------------------------------------------
def test_all_five_piece_sets_svgs_and_board_caching(app, tmp_path):
    from foxy.ui.board import BoardWidget, _SVG_RENDERER_CACHE, get_piece_renderer

    assert DEFAULT_PIECE_SET == "cburnett"
    assert tuple(list_piece_sets()) == EXPECTED_PIECE_SETS
    assert is_valid_piece_set("nonexistent_set") is False
    assert piece_set_dir("nonexistent_set") == piece_set_dir("cburnett")

    valid_count = 0
    for sid in EXPECTED_PIECE_SETS:
        assert is_valid_piece_set(sid) is True
        folder = piece_set_dir(sid)
        assert folder.is_dir()
        for key in PIECE_KEYS:
            svg_path = folder / f"{key}.svg"
            assert svg_path.is_file(), f"Missing SVG: {svg_path}"
            ren = QSvgRenderer(str(svg_path))
            assert ren.isValid(), f"Invalid SVG: {svg_path}"
            valid_count += 1
    assert valid_count == 60

    bw = BoardWidget()
    try:
        bw.resize(360, 360)
        for sid in EXPECTED_PIECE_SETS:
            bw.set_piece_set(sid)
            assert bw.piece_set == sid
            pm = bw.grab()
            assert not pm.isNull()
            # Verify caching: repeated calls return the exact same QSvgRenderer instance
            r1 = get_piece_renderer(sid, "wK")
            r2 = get_piece_renderer(sid, "wK")
            assert r1 is not None and r1 is r2
            assert (sid, "wK") in _SVG_RENDERER_CACHE
    finally:
        bw.close()


# ---------------------------------------------------------------------------
# 4. All 6 wooden sounds: valid WAVs, priority rules, preload, volume clamping
# ---------------------------------------------------------------------------
def test_all_six_wooden_sounds_priority_and_player():
    assert SOUND_KINDS == ("move", "capture", "castle", "check", "promote", "game_end")

    sdir = sounds_dir()
    for kind in SOUND_KINDS:
        wav_path = sdir / f"{kind}.wav"
        assert wav_path.is_file(), f"Missing WAV: {wav_path}"
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() >= 16000
            assert wf.getnframes() > 0

    # Priority: game_end > check > promote > castle > capture > move
    # 1. Plain move
    b = chess.Board()
    assert sound_kind_for_move(b, chess.Move.from_uci("e2e4")) == "move"

    # 2. Capture
    b_cap = chess.Board("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
    assert sound_kind_for_move(b_cap, chess.Move.from_uci("e4d5")) == "capture"

    # 3. Castle
    b_cas = chess.Board("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    assert sound_kind_for_move(b_cas, chess.Move.from_uci("e1g1")) == "castle"

    # 4. Promote (and promote + capture without check still returns promote)
    b_pro = chess.Board("3r4/4P2k/8/8/8/8/8/4K3 w - - 0 1")
    assert sound_kind_for_move(b_pro, chess.Move.from_uci("e7e8q")) == "promote"
    assert sound_kind_for_move(b_pro, chess.Move.from_uci("e7d8q")) == "promote"

    # 5. Check (including promote + check -> check wins)
    b_chk = chess.Board("4k3/8/8/8/8/8/8/4R1K1 w - - 0 1")
    assert sound_kind_for_move(b_chk, chess.Move.from_uci("e1e7")) == "check"
    b_pchk = chess.Board("k7/4P3/8/8/8/8/8/4K3 w - - 0 1")
    assert sound_kind_for_move(b_pchk, chess.Move.from_uci("e7e8q")) == "check"

    # 6. Game end: checkmate and stalemate beat everything
    b_mate = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    assert sound_kind_for_move(b_mate, chess.Move.from_uci("a1a8")) == "game_end"
    b_stale = chess.Board("7k/5K2/4Q3/8/8/8/8/8 w - - 0 1")
    assert sound_kind_for_move(b_stale, chess.Move.from_uci("e6g6")) == "game_end"

    # SoundPlayer preload, volume clamping, scaling & cache
    sp = SoundPlayer(enabled=True, volume=0.8)
    assert set(sp._sounds.keys()) == set(SOUND_KINDS)

    sp.set_volume(-0.5)
    assert sp.volume == 0.0
    assert sp._get_wav_bytes("move") is None

    sp.set_volume(2.5)
    assert sp.volume == 1.0
    assert sp._get_wav_bytes("move") == sp._sounds["move"].raw_bytes

    sp.set_volume(float("nan"))
    assert sp.volume == pytest.approx(0.8)

    sp.set_volume(0.5)
    assert sp.volume == pytest.approx(0.5)
    scaled = sp._get_wav_bytes("move")
    assert scaled is not None
    assert ("move", 50) in sp._scaled_cache
    assert sp._get_wav_bytes("move") is scaled
    with wave.open(io.BytesIO(scaled), "rb") as wf:
        assert wf.getnframes() > 0

    sp.set_enabled(False)
    assert sp.enabled is False
    sp.play("move")  # safe no-op


# ---------------------------------------------------------------------------
# 5. GuideDialog & PieceSelectorDialog in English and Arabic RTL
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("lang,expected_dir", [("en", Qt.LeftToRight), ("ar", Qt.RightToLeft)])
def test_guide_and_piece_selector_dialogs_ltr_and_rtl(app, lang, expected_dir):
    from foxy.ui.guide_dialog import GuideDialog
    from foxy.ui.piece_selector import PieceSelectorDialog

    set_language(lang)

    gd = GuideDialog()
    try:
        gd.show()
        app.processEvents()
        assert gd.layoutDirection() == expected_dir
        assert gd.windowTitle() == t("guide.title")
        pm = gd.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        gd.close()

    selected_events: list[str] = []
    ps = PieceSelectorDialog(current_set="cburnett")
    try:
        ps.pieceSetSelected.connect(selected_events.append)
        ps.show()
        app.processEvents()
        assert ps.layoutDirection() == expected_dir
        assert ps.windowTitle() == t("appearance.title")
        assert set(ps._cards.keys()) == set(EXPECTED_PIECE_SETS)
        ps._on_select("wood")
        assert ps.selected_set == "wood"
        assert selected_events == ["wood"]
        pm = ps.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        ps.close()


# ---------------------------------------------------------------------------
# 6. Qt-free core check (static AST + runtime isolated subprocess)
# ---------------------------------------------------------------------------
def test_core_modules_are_qt_free():
    root = app_root()
    targets = [
        root / "foxy" / "i18n.py",
        root / "foxy" / "pieces.py",
        root / "foxy" / "sound.py",
        root / "foxy" / "config.py",
        root / "foxy" / "board_themes.py",
        root / "foxy" / "lichess.py",
        root / "foxy" / "stats.py",
    ] + sorted((root / "foxy" / "review").glob("*.py"))

    for path in targets:
        assert path.is_file(), f"Missing module: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt")), (
                        f"Qt import {alias.name!r} found in {path}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(("PySide6", "PyQt")), (
                    f"Qt import from {mod!r} found in {path}"
                )

    code = (
        "import sys, foxy.i18n, foxy.pieces, foxy.sound, foxy.config, "
        "foxy.board_themes, foxy.lichess, foxy.stats, foxy.review; "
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


# ---------------------------------------------------------------------------
# 7. Real Windows sound playback via _get_wav_path + winsound.PlaySound
# ---------------------------------------------------------------------------
def test_windows_sound_wav_path_and_playback():
    sp = SoundPlayer(enabled=True, volume=0.8)
    for kind in SOUND_KINDS:
        wav_path = sp._get_wav_path(kind)
        assert wav_path is not None and wav_path.is_file(), f"Missing cached WAV for {kind}"
        assert wav_path.suffix.lower() == ".wav"

    sp.set_volume(1.0)
    for kind in SOUND_KINDS:
        wav_path = sp._get_wav_path(kind)
        assert wav_path is not None and wav_path.is_file()

    if sys.platform == "win32":
        import winsound

        p = sp._get_wav_path("move")
        assert p is not None
        winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        winsound.PlaySound(None, winsound.SND_PURGE)


# ---------------------------------------------------------------------------
# 8. All 5 board color themes + BoardWidget.set_board_theme()
# ---------------------------------------------------------------------------
def test_all_five_board_themes_and_board_widget(app):
    from foxy.board_themes import (
        BOARD_THEMES,
        DEFAULT_BOARD_THEME,
        get_board_theme,
        is_valid_board_theme,
        list_board_themes,
    )
    from foxy.ui.board import BoardWidget

    expected = ("classic", "green", "slate", "walnut", "obsidian")
    assert DEFAULT_BOARD_THEME == "classic"
    assert tuple(th.id for th in list_board_themes()) == expected
    assert set(BOARD_THEMES.keys()) == set(expected)
    assert is_valid_board_theme("nonexistent") is False
    assert get_board_theme("nonexistent").id == "classic"

    bw = BoardWidget()
    try:
        bw.resize(320, 320)
        for tid in expected:
            assert is_valid_board_theme(tid) is True
            th = get_board_theme(tid)
            assert th.label_key == f"board_theme.{tid}"
            assert t(th.label_key) != th.label_key
            bw.set_board_theme(tid)
            assert bw.board_theme == tid
            pm = bw.grab()
            assert not pm.isNull() and pm.width() > 0
    finally:
        bw.close()


# ---------------------------------------------------------------------------
# 9. Lichess NDJSON parsing, URL ID extraction, filtering & SQLite caching
# ---------------------------------------------------------------------------
def test_lichess_parsing_filtering_and_cache(tmp_path, monkeypatch):
    from foxy import lichess

    assert lichess.extract_lichess_game_id("https://lichess.org/AbCdEfGh") == "AbCdEfGh"
    assert lichess.extract_lichess_game_id("https://lichess.org/AbCdEfGh1234/black#20") == "AbCdEfGh"
    assert lichess.extract_lichess_game_id("AbCdEfGh") == "AbCdEfGh"
    with pytest.raises(lichess.LichessError):
        lichess.extract_lichess_game_id("https://example.com/not-a-game")

    sample_ndjson = "\n".join([
        json.dumps({
            "id": "Game0001",
            "speed": "blitz",
            "lastMoveAt": 1700000000000,
            "winner": "white",
            "opening": {"eco": "C50", "name": "Italian Game"},
            "players": {
                "white": {"user": {"name": "FoxyPlayer"}, "rating": 1850},
                "black": {"user": {"name": "RivalOne"}, "rating": 1820},
            },
            "pgn": "1. e4 e5 2. Nf3 Nc6 3. Bc4 1-0",
        }),
        json.dumps({
            "id": "Game0002",
            "speed": "rapid",
            "lastMoveAt": 1700001000000,
            "winner": "white",
            "opening": {"eco": "B20", "name": "Sicilian Defense"},
            "players": {
                "white": {"user": {"name": "RivalTwo"}, "rating": 1900},
                "black": {"user": {"name": "FoxyPlayer"}, "rating": 1860},
            },
            "pgn": "1. e4 c5 2. Nf3 d6 1-0",
        }),
    ])

    st = Storage(tmp_path / "lichess.db")
    calls = {"count": 0}

    class _FakeResp:
        status_code = 200
        text = sample_ndjson

    def _fake_get(*args, **kwargs):
        calls["count"] += 1
        return _FakeResp()

    monkeypatch.setattr(lichess.requests, "get", _fake_get)

    games = lichess.fetch_recent_games("FoxyPlayer", max_games=10, storage=st)
    assert calls["count"] == 1
    assert len(games) == 2
    # Sorted most-recent first (Game0002 has higher lastMoveAt)
    assert games[0].game_id == "Game0002"
    assert games[0].result_for_user == "loss"
    assert games[0].time_class == "rapid"
    assert games[1].game_id == "Game0001"
    assert games[1].result_for_user == "win"
    assert games[1].opponent == "RivalOne"

    # Second call should hit SQLite cache without network call
    cached_games = lichess.fetch_recent_games("FoxyPlayer", max_games=10, storage=st)
    assert calls["count"] == 1
    assert len(cached_games) == 2

    # Filtering
    assert len(lichess.filter_lichess_games(games, time_class="blitz")) == 1
    assert len(lichess.filter_lichess_games(games, result="loss")) == 1
    assert len(lichess.filter_lichess_games(games, opponent_query="rivaltwo")) == 1


# ---------------------------------------------------------------------------
# 10. Non-destructive variation exploration in GameModel
# ---------------------------------------------------------------------------
def test_game_model_non_destructive_variation():
    import chess.pgn
    from foxy.game import GameModel

    pgn = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0"
    gm = GameModel()
    gm.set_game(chess.pgn.read_game(io.StringIO(pgn)))
    orig_ucis = [m.uci() for m in gm.moves]
    assert orig_ucis == ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"]

    gm.go(4)  # After 2... Nc6
    assert gm.in_variation is False
    assert gm.enter_variation_move(chess.Move.from_uci("f1c4")) is True
    assert gm.in_variation is True
    assert gm.variation_anchor_ply == 4
    assert gm.enter_variation_move(chess.Move.from_uci("g8f6")) is True
    assert len(gm.variation_moves) == 2
    assert gm.variation_san() == ["3. Bc4", "3... Nf6"]
    # Mainline must remain completely untouched
    assert [m.uci() for m in gm.moves] == orig_ucis

    gm.exit_variation()
    assert gm.in_variation is False
    assert gm.ply == 4
    assert [m.uci() for m in gm.moves] == orig_ucis


# ---------------------------------------------------------------------------
# 11. MistakePuzzle extraction + MistakesDialog (empty & populated)
# 12. compute_stats + StatsDialog (empty & populated)
# ---------------------------------------------------------------------------
def _seed_analyzed_game(st: Storage) -> None:
    import chess.pgn
    from foxy.analysis_job import GameAnalysis
    from foxy.engine import PVLine, PositionAnalysis
    from foxy.review.classify import review_game

    pgn = (
        '[Event "Test Match"]\n'
        '[Site "Local"]\n'
        '[Date "2026.04.01"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "0-1"]\n'
        '[Opening "C50 Italian Game"]\n\n'
        '1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Ng5 Qxg5 0-1\n'
    )
    game = chess.pgn.read_game(io.StringIO(pgn))
    moves = list(game.mainline_moves())

    # Synthetic evaluations: ply 6 (before 4. Ng5) is equal (+20cp, best d2d3),
    # ply 7 (after 4. Ng5) drops sharply (-360cp) so 4. Ng5 is classified as a blunder.
    evals = [
        (20, ["e2e4"]),
        (20, ["e7e5"]),
        (25, ["g1f3"]),
        (20, ["b8c6"]),
        (25, ["f1c4"]),
        (20, ["f8c5"]),
        (25, ["d2d3", "g8f6"]),   # ply 6: White to move, best is d2d3
        (-360, ["d8g5"]),         # ply 7: after 4. Ng5 blunder
        (-370, ["d2d4"]),         # ply 8: after 4... Qxg5
    ]
    boards = []
    analyses: dict[int, PositionAnalysis] = {}
    b = game.board()
    for ply in range(len(moves) + 1):
        boards.append(b.copy())
        cp, pv_ucis = evals[ply]
        pv_moves = tuple(chess.Move.from_uci(u) for u in pv_ucis)
        analyses[ply] = PositionAnalysis(
            fen=b.fen(),
            target_depth=12,
            multipv=1,
            lines=[PVLine(multipv=1, depth=12, cp=cp, mate=None, pv=pv_moves)],
            finished=True,
            engine_name="TestEngine",
        )
        if ply < len(moves):
            b.push(moves[ply])

    ga = GameAnalysis(
        positions=analyses,
        target_depth=12,
        multipv=1,
        elapsed_s=0.1,
        completed=True,
        engine_name="TestEngine",
    )
    review = review_game(boards, moves, analyses)
    st.save_game_analysis(game, ga, review=review, source="pgn")


def test_mistakes_extraction_and_dialog_empty_and_populated(app, tmp_path):
    from foxy.stats import extract_mistake_puzzles
    from foxy.ui.mistakes_dialog import MistakesDialog

    # Empty DB
    empty_st = Storage(tmp_path / "empty_mistakes.db")
    assert extract_mistake_puzzles(empty_st) == []
    dlg_empty = MistakesDialog(empty_st)
    try:
        dlg_empty.show()
        app.processEvents()
        assert dlg_empty.stack.currentIndex() == 0
    finally:
        dlg_empty.close()

    # Populated DB
    pop_st = Storage(tmp_path / "pop_mistakes.db")
    _seed_analyzed_game(pop_st)
    puzzles = extract_mistake_puzzles(pop_st)
    assert len(puzzles) >= 1
    assert any(p.played_uci == "f3g5" and p.best_uci == "d2d3" for p in puzzles)

    dlg_pop = MistakesDialog(pop_st)
    try:
        dlg_pop.show()
        app.processEvents()
        assert dlg_pop.stack.currentIndex() == 1
        assert len(dlg_pop._puzzles) >= 1
        pm = dlg_pop.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        dlg_pop.close()


def test_stats_computation_and_dialog_empty_and_populated(app, tmp_path):
    from foxy.stats import compute_stats
    from foxy.ui.stats_dialog import StatsDialog

    # Empty DB
    empty_st = Storage(tmp_path / "empty_stats.db")
    empty_res = compute_stats(empty_st)
    assert empty_res.total_games == 0
    dlg_empty = StatsDialog(empty_st)
    try:
        dlg_empty.show()
        app.processEvents()
        assert dlg_empty.stack.currentIndex() == 0
    finally:
        dlg_empty.close()

    # Populated DB
    pop_st = Storage(tmp_path / "pop_stats.db")
    _seed_analyzed_game(pop_st)
    res = compute_stats(pop_st)
    assert res.total_games == 1
    assert "abertura" in res.phase_stats
    assert len(res.top_openings) >= 1

    dlg_pop = StatsDialog(pop_st)
    try:
        dlg_pop.show()
        app.processEvents()
        assert dlg_pop.stack.currentIndex() == 1
        pm = dlg_pop.grab()
        assert not pm.isNull() and pm.width() > 0
    finally:
        dlg_pop.close()
