"""Comprehensive tests for multi-level variation trees, SQLite persistence & PGN round-trip."""
from __future__ import annotations

import ast
import io
import sqlite3
import subprocess
import sys
from pathlib import Path

import chess
import chess.pgn
import pytest

from foxy import pgn_io
from foxy.analysis_job import GameAnalysis
from foxy.engine import PVLine, PositionAnalysis
from foxy.game import BranchBlock, GameModel, TreeNodeInfo
from foxy.i18n import set_language
from foxy.paths import app_root
from foxy.review.classify import review_game
from foxy.storage import Storage, game_canonical_hash


BASE_PGN = (
    '[Event "Study"]\n'
    '[Site "Local"]\n'
    '[Date "2026.05.01"]\n'
    '[White "Alice"]\n'
    '[Black "Bob"]\n'
    '[Result "1-0"]\n\n'
    '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 1-0\n'
)


def _make_synthetic_analysis(game: chess.pgn.Game):
    moves = list(game.mainline_moves())
    b = game.board()
    boards = []
    analyses: dict[int, PositionAnalysis] = {}
    for ply in range(len(moves) + 1):
        boards.append(b.copy())
        best = moves[ply] if ply < len(moves) else next(iter(b.legal_moves))
        cp = 25 if ply < 5 else -320  # trigger a review classification swing
        analyses[ply] = PositionAnalysis(
            fen=b.fen(),
            target_depth=12,
            multipv=1,
            lines=[PVLine(multipv=1, depth=12, cp=cp, mate=None, pv=(best,))],
            finished=True,
            engine_name="TestSF",
        )
        if ply < len(moves):
            b.push(moves[ply])
    ga = GameAnalysis(
        positions=analyses,
        target_depth=12,
        multipv=1,
        elapsed_s=0.2,
        completed=True,
        engine_name="TestSF",
    )
    rev = review_game(boards, moves, analyses)
    return ga, rev


def _build_deep_tree_model() -> GameModel:
    """Build a game with sibling variations and 3 levels of nested subvariations."""
    game = pgn_io.read_games(BASE_PGN)[0]
    m = GameModel(game)

    # Branch 1 at ply 4 (after 2... Nc6): 3. Bc4 Nf6 4. d3
    m.go(4)
    n_bc4 = m.play_move(chess.Move.from_uci("f1c4"))
    assert n_bc4 is not None
    m.set_comment(n_bc4, "Italian sideline — Ótimo lance!")
    n_nf6 = m.play_move(chess.Move.from_uci("g8f6"))
    assert n_nf6 is not None
    n_d3 = m.play_move(chess.Move.from_uci("d2d3"))
    assert n_d3 is not None

    # Depth-2 subvariation after 3. Bc4: 3... Bc5 4. c3 Nf6
    m.go_to_node(n_bc4)
    n_bc5 = m.play_move(chess.Move.from_uci("f8c5"))
    assert n_bc5 is not None
    m.set_comment(n_bc5, "Giuoco Piano — تعليق عربي")
    n_c3 = m.play_move(chess.Move.from_uci("c2c3"))
    assert n_c3 is not None
    n_nf6_2 = m.play_move(chess.Move.from_uci("g8f6"))
    assert n_nf6_2 is not None

    # Depth-3 sub-subvariation after 3... Bc5: 4. b4 Bxb4 (Evans Gambit)
    m.go_to_node(n_bc5)
    n_b4 = m.play_move(chess.Move.from_uci("b2b4"))
    assert n_b4 is not None
    m.set_comment(n_b4, "Evans Gambit — Гамбит Эванса / 弃兵")
    n_bxb4 = m.play_move(chess.Move.from_uci("c5b4"))
    assert n_bxb4 is not None

    # Sibling Branch 2 at ply 4 (after 2... Nc6): 3. d4 exd4
    m.go(4)
    n_d4 = m.play_move(chess.Move.from_uci("d2d4"))
    assert n_d4 is not None
    n_exd4 = m.play_move(chess.Move.from_uci("e5d4"))
    assert n_exd4 is not None

    return m


# ---------------------------------------------------------------------------
# 1. Multi-level tree structure, navigation, serialization & duplicate guard
# ---------------------------------------------------------------------------
def test_deep_nested_variations_and_navigation():
    m = _build_deep_tree_model()
    orig_ucis = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4", "g8f6"]
    assert [mv.uci() for mv in m.moves] == orig_ucis
    assert [mv.uci() for mv in m.game.mainline_moves()] == orig_ucis
    assert m.has_variations is True

    # Flat tree covers all mainline + 3 depths in PGN reading order
    flat = m.get_flat_tree()
    assert all(isinstance(n, TreeNodeInfo) for n in flat)
    depths = {n.san: n.depth for n in flat}
    assert depths["Bb5"] == 0
    assert depths["Bc4"] == 1
    assert depths["d4"] == 1
    assert depths["Bc5"] == 2
    assert depths["c3"] == 2
    assert depths["b4"] == 3
    assert depths["Bxb4"] == 3

    # Mainline branches structure
    ml_nodes = m.get_mainline_nodes()
    assert len(ml_nodes) == 8
    bb5_id = ml_nodes[4].node_id  # 3. Bb5 (ply 5)
    branches = m.get_mainline_branches()
    assert bb5_id in branches
    assert len(branches[bb5_id]) == 2  # (3. Bc4 ...) and (3. d4 ...)
    b_bc4, b_d4 = branches[bb5_id]
    assert isinstance(b_bc4, BranchBlock)
    assert b_bc4.depth == 1
    assert [n.san for n in b_bc4.moves] == ["Bc4", "Nf6", "d3"]
    assert [n.san for n in b_d4.moves] == ["d4", "exd4"]

    # Depth-2 sub-branch anchored after 3... Nf6 inside 3. Bc4 line
    nf6_id = b_bc4.moves[1].node_id
    assert nf6_id in b_bc4.sub_branches
    b_bc5 = b_bc4.sub_branches[nf6_id][0]
    assert b_bc5.depth == 2
    assert [n.san for n in b_bc5.moves] == ["Bc5", "c3", "Nf6"]

    # Depth-3 sub-sub-branch anchored after 4. c3 inside 3... Bc5 line
    c3_id = b_bc5.moves[1].node_id
    assert c3_id in b_bc5.sub_branches
    b_evans = b_bc5.sub_branches[c3_id][0]
    assert b_evans.depth == 3
    assert [n.san for n in b_evans.moves] == ["b4", "Bxb4"]

    # Duplicate move guard: replaying 3. Bc4 enters existing node rather than creating a 3rd sibling
    m.go(4)
    before_choices = len(m.get_child_choices())
    bc4_id = b_bc4.branch_root_id
    assert m.play_move(chess.Move.from_uci("f1c4")) == bc4_id
    assert len(m.get_child_choices(m.mainline_node_id(4))) == before_choices

    # Navigation inside depth-3 branch
    b4_id = b_evans.moves[0].node_id
    bxb4_id = b_evans.moves[1].node_id
    assert m.go_to_node(b4_id) is True
    assert m.in_variation is True
    assert m.variation_anchor_ply == 4
    assert m.ply == 4
    assert m.current_ply == 7
    assert m.step_forward() is True
    assert m.current_node_id == bxb4_id
    assert m.step_forward() is False
    assert m.step_back() is True
    assert m.current_node_id == b4_id
    assert m.go_branch_end() is True
    assert m.current_node_id == bxb4_id

    # Return to mainline preserves all variations (non-destructive)
    assert m.return_to_mainline() is True
    assert m.is_on_mainline is True
    assert m.ply == 4
    assert m.has_variations is True
    assert len(m.get_mainline_branches()[bb5_id]) == 2

    # Sibling variation stepping
    m.go_to_node(bb5_id)
    assert m.next_sibling_variation() is True
    assert m.current_node_id == bc4_id
    assert m.next_sibling_variation() is True
    assert m.current_node_id == b_d4.branch_root_id
    assert m.next_sibling_variation() is False
    assert m.prev_sibling_variation() is True
    assert m.current_node_id == bc4_id


# ---------------------------------------------------------------------------
# 2. Promote & delete rules + mainline/hash protection
# ---------------------------------------------------------------------------
def test_promote_and_delete_preserve_mainline_and_hash():
    m = _build_deep_tree_model()
    orig_hash = game_canonical_hash(m.game)
    orig_moves = list(m.moves)
    assert not hasattr(m, "promote_to_mainline")

    ml_nodes = m.get_mainline_nodes()
    bb5_id = ml_nodes[4].node_id
    # Mainline nodes can NEVER be promoted or deleted
    assert m.can_promote_variation(0) is False
    assert m.can_delete_variation(0) is False
    assert m.can_promote_variation(bb5_id) is False
    assert m.can_delete_variation(bb5_id) is False
    assert m.promote_variation(bb5_id) is False
    assert m.delete_variation(bb5_id) is False

    b_bc4, b_d4 = m.get_mainline_branches()[bb5_id]
    # First depth-1 variation cannot overtake mainline (variations[0])
    assert m.can_promote_variation(b_bc4.branch_root_id) is False
    assert m.promote_variation(b_bc4.branch_root_id) is False

    # Second depth-1 variation CAN promote above first depth-1 variation
    assert m.can_promote_variation(b_d4.moves[1].node_id) is True
    assert m.promote_variation(b_d4.moves[1].node_id) is True
    reordered = m.get_mainline_branches()[bb5_id]
    assert [b.moves[0].san for b in reordered] == ["d4", "Bc4"]
    # Surviving node IDs stay stable and mainline/hash unchanged
    assert reordered[0].branch_root_id == b_d4.branch_root_id
    assert reordered[1].branch_root_id == b_bc4.branch_root_id
    assert m.moves == orig_moves
    assert game_canonical_hash(m.game) == orig_hash

    # Depth-2 subvariation CAN promote to become primary continuation of its enclosing side-line
    b_bc4_now = reordered[1]
    nf6_id = b_bc4_now.moves[1].node_id
    b_bc5 = b_bc4_now.sub_branches[nf6_id][0]
    assert m.can_promote_variation(b_bc5.branch_root_id) is True
    assert m.promote_variation(b_bc5.branch_root_id) is True
    b_bc4_after = m.get_mainline_branches()[bb5_id][1]
    assert [n.san for n in b_bc4_after.moves[:3]] == ["Bc4", "Bc5", "c3"]
    assert m.moves == orig_moves
    assert game_canonical_hash(m.game) == orig_hash

    # Truncate mid-branch with delete_from_node
    c3_id = b_bc4_after.moves[2].node_id
    m.go_to_node(c3_id)
    assert m.delete_from_node(c3_id) is True
    assert m.current_node_id == b_bc4_after.moves[1].node_id  # moved safely to parent 3... Bc5
    assert m.moves == orig_moves
    assert game_canonical_hash(m.game) == orig_hash

    # Delete entire variation branch when current_node is inside it -> moves to mainline parent
    assert m.delete_variation(b_bc4_after.moves[1].node_id) is True
    assert m.is_on_mainline is True
    assert m.ply == 4
    assert [b.moves[0].san for b in m.get_mainline_branches()[bb5_id]] == ["d4"]
    assert m.moves == orig_moves
    assert game_canonical_hash(m.game) == orig_hash


# ---------------------------------------------------------------------------
# 3. Mainline-tip ephemeral exploration & New Game scratchpad sync (bug #6)
# ---------------------------------------------------------------------------
def test_mainline_tip_ephemeral_and_new_game_sync():
    game = pgn_io.read_games(BASE_PGN)[0]
    orig_hash = game_canonical_hash(game)
    m = GameModel(game)
    m.go_end()
    assert m.ply == 8
    # Play continuation past mainline tip: 5. O-O Be7
    n_oo = m.play_move(chess.Move.from_uci("e1g1"))
    assert n_oo is not None
    info_oo = m.get_node_info(n_oo)
    assert info_oo is not None and info_oo.is_ephemeral is True and info_oo.depth == 1
    assert m.in_variation is True
    assert len(m.moves) == 8
    assert game_canonical_hash(m.game) == orig_hash
    # Stepping back reaches mainline tip, stepping forward from tip does not auto-enter ephemeral
    assert m.step_back() is True
    assert m.is_on_mainline is True and m.ply == 8
    assert m.step_forward() is False
    # Deleting ephemeral branch works cleanly
    assert m.delete_variation(n_oo) is True
    assert m.has_variations is False

    # Bug #6: New Game scratchpad keeps self.game in sync with self.moves
    scratch = GameModel()
    for uci in ("e2e4", "e7e5", "g1f3"):
        scratch.push_user(chess.Move.from_uci(uci))
    assert [mv.uci() for mv in scratch.moves] == ["e2e4", "e7e5", "g1f3"]
    assert [mv.uci() for mv in scratch.game.mainline_moves()] == ["e2e4", "e7e5", "g1f3"]
    exported = pgn_io.export_annotated_pgn(scratch.game, {})
    reparsed = pgn_io.read_games(exported)[0]
    assert [mv.uci() for mv in reparsed.mainline_moves()] == ["e2e4", "e7e5", "g1f3"]


# ---------------------------------------------------------------------------
# 4. SQLite persistence, legacy DB migration, cache preservation & corruption guard
# ---------------------------------------------------------------------------
def test_sqlite_variation_persistence_and_review_cache_link(tmp_path):
    db_path = tmp_path / "foxy.db"
    st1 = Storage(db_path)

    base_game = pgn_io.read_games(BASE_PGN)[0]
    ga, rev = _make_synthetic_analysis(base_game)
    gid = st1.save_game_analysis(base_game, ga, review=rev, source="pgn")
    assert gid > 0

    # Add deep variation tree and persist without re-analyzing
    m = _build_deep_tree_model()
    assert game_canonical_hash(m.game) == game_canonical_hash(base_game)
    gid2 = st1.save_variations(m.game)
    assert gid2 == gid

    # Close / reopen with a brand-new Storage instance
    del st1
    st2 = Storage(db_path)

    # Cached Game Review is still found via mainline hash!
    found_an = st2.find_saved_analysis(m.game)
    assert found_an is not None and found_an.completed is True
    assert len(found_an.positions) == len(m.boards)

    # History reports has_variations=True
    hist = st2.list_history()
    assert len(hist) == 1 and hist[0]["has_variations"] is True

    # load_game_with_analysis restores identical nested variation tree + analysis
    loaded = st2.load_game_with_analysis(gid)
    assert loaded is not None
    loaded_game, loaded_an = loaded
    assert loaded_an is not None and len(loaded_an.positions) == len(m.boards)

    m_reopened = GameModel(loaded_game)
    orig_sig = [(n.san, n.depth, n.comment) for n in m.get_flat_tree()]
    reop_sig = [(n.san, n.depth, n.comment) for n in m_reopened.get_flat_tree()]
    assert reop_sig == orig_sig

    # load_saved_game_tree also restores variations when reopening from plain mainline PGN
    restored = st2.load_saved_game_tree(base_game)
    assert restored is not None
    m_restored = GameModel(restored)
    assert [(n.san, n.depth, n.comment) for n in m_restored.get_flat_tree()] == orig_sig

    # Re-saving analysis on plain mainline does NOT wipe saved variations_pgn
    st2.save_game_analysis(base_game, ga, review=rev, source="pgn")
    assert st2.load_saved_game_tree(base_game) is not None

    # Deleting all variations and calling save_variations clears variations_pgn
    bb5_id = m_reopened.get_mainline_nodes()[4].node_id
    for blk in list(m_reopened.get_mainline_branches().get(bb5_id, ())):
        m_reopened.delete_variation(blk.branch_root_id)
    assert m_reopened.has_variations is False
    st2.save_variations(m_reopened.game)
    assert st2.load_variations_pgn(base_game) is None
    assert st2.list_history()[0]["has_variations"] is False


def test_legacy_sqlite_db_without_variations_column_opens_cleanly(tmp_path):
    legacy_db = tmp_path / "legacy_v2.db"
    base_game = pgn_io.read_games(BASE_PGN)[0]
    ghash = game_canonical_hash(base_game)

    # Create a genuine v2 schema WITHOUT variations_pgn column
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_hash TEXT UNIQUE NOT NULL,
            source TEXT NOT NULL DEFAULT 'pgn',
            source_id TEXT NOT NULL DEFAULT '',
            white TEXT NOT NULL DEFAULT '?',
            black TEXT NOT NULL DEFAULT '?',
            white_elo TEXT NOT NULL DEFAULT '',
            black_elo TEXT NOT NULL DEFAULT '',
            result TEXT NOT NULL DEFAULT '*',
            date TEXT NOT NULL DEFAULT '',
            event TEXT NOT NULL DEFAULT '',
            time_class TEXT NOT NULL DEFAULT '',
            opening TEXT NOT NULL DEFAULT '',
            pgn TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            engine_name TEXT NOT NULL DEFAULT '',
            target_depth INTEGER NOT NULL,
            multipv INTEGER NOT NULL DEFAULT 1,
            time_limit_s REAL,
            threads INTEGER NOT NULL DEFAULT 0,
            hash_mb INTEGER NOT NULL DEFAULT 0,
            completed INTEGER NOT NULL DEFAULT 0,
            elapsed_s REAL NOT NULL DEFAULT 0.0,
            white_accuracy REAL,
            black_accuracy REAL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE positions (
            analysis_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
            ply INTEGER NOT NULL,
            fen TEXT NOT NULL,
            target_depth INTEGER NOT NULL,
            multipv INTEGER NOT NULL DEFAULT 1,
            finished INTEGER NOT NULL DEFAULT 1,
            engine_name TEXT NOT NULL DEFAULT '',
            lines_json TEXT NOT NULL,
            move_class TEXT NOT NULL DEFAULT '',
            explanation TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (analysis_id, ply)
        );
        """
    )
    conn.execute(
        """INSERT INTO games (game_hash, white, black, result, pgn, created_at, updated_at)
           VALUES (?, 'Alice', 'Bob', '1-0', ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00')""",
        (ghash, BASE_PGN),
    )
    conn.execute(
        """INSERT INTO analyses (game_id, engine_name, target_depth, multipv, completed, created_at)
           VALUES (1, 'Stockfish', 14, 1, 1, '2026-01-01 00:00:00')"""
    )
    conn.execute(
        """INSERT INTO positions (analysis_id, ply, fen, target_depth, multipv, finished, engine_name, lines_json)
           VALUES (1, 0, ?, 14, 1, 1, 'Stockfish', '[{"multipv":1,"cp":20,"mate":null,"depth":14,"pv":["e2e4"]}]')""",
        (chess.Board().fen(),),
    )
    conn.commit()
    conn.close()

    # Open with new Storage -> additive migration runs seamlessly
    st = Storage(legacy_db)
    loaded = st.load_game_with_analysis(1)
    assert loaded is not None
    lg, lan = loaded
    assert len(list(lg.mainline_moves())) == 8
    assert lan is not None and 0 in lan.positions and lan.positions[0].top.cp == 20
    assert st.list_history()[0]["has_variations"] is False

    # Saving variations onto migrated legacy row preserves cached analysis
    m = _build_deep_tree_model()
    assert st.save_variations(m.game) == 1
    assert st.find_saved_analysis(m.game) is not None


def test_corrupted_sqlite_rows_handled_gracefully(tmp_path):
    db_path = tmp_path / "corrupt.db"
    st = Storage(db_path)
    base_game = pgn_io.read_games(BASE_PGN)[0]
    ga, rev = _make_synthetic_analysis(base_game)
    gid = st.save_game_analysis(base_game, ga, review=rev)

    # Corrupt lines_json at ply 0 (bad JSON) and ply 1 (bad UCI + missing keys)
    with st._session() as conn:
        conn.execute("UPDATE positions SET lines_json = '{not json' WHERE ply = 0")
        conn.execute(
            """UPDATE positions
               SET lines_json = '[{"multipv":1,"cp":10,"mate":null,"depth":8,"pv":["zzzz"]}, "bad", {"missing":true}]'
               WHERE ply = 1"""
        )

    loaded = st.load_game_with_analysis(gid)
    assert loaded is not None
    lg, lan = loaded
    assert lg is not None and lan is not None
    assert 0 not in lan.positions  # skipped cleanly
    assert 1 in lan.positions and lan.positions[1].lines == []  # malformed PVLine skipped cleanly
    assert 2 in lan.positions and len(lan.positions[2].lines) == 1  # valid rows intact


# ---------------------------------------------------------------------------
# 5. PGN export/re-import round-trip, Unicode, UTF-16 & garbage rejection
# ---------------------------------------------------------------------------
def test_pgn_export_round_trip_nested_variations_and_unicode(tmp_path):
    set_language("en")
    m = _build_deep_tree_model()
    orig_hash = game_canonical_hash(m.game)
    ga, rev = _make_synthetic_analysis(m.game)

    exported = pgn_io.export_annotated_pgn(m.game, ga.positions, rev, include_variations=True)
    assert 'Annotator "Foxy Chess Analyzer"' in exported
    assert "[%eval " in exported
    assert "(" in exported and ")" in exported
    assert "Ótimo lance!" in exported
    assert "تعليق عربي" in exported
    assert "Гамбит Эванса" in exported
    assert "弃兵" in exported

    # Ensure source game was NOT mutated in place by export
    assert "[%eval " not in (m.game.variations[0].comment or "")

    # Write UTF-8 and UTF-16 BOM files and verify round-trip
    utf8_file = tmp_path / "annotated_utf8.pgn"
    utf8_file.write_text(exported, encoding="utf-8")
    utf16_file = tmp_path / "annotated_utf16.pgn"
    utf16_file.write_bytes(exported.encode("utf-16"))

    for path in (utf8_file, utf16_file):
        games = pgn_io.read_pgn_file(path)
        assert len(games) == 1
        reimported = games[0]
        assert game_canonical_hash(reimported) == orig_hash

        m2 = GameModel(reimported)
        flat1 = m.get_flat_tree()
        flat2 = m2.get_flat_tree()
        assert [(n.san, n.depth) for n in flat2] == [(n.san, n.depth) for n in flat1]
        comments2 = {n.san: n.comment for n in flat2}
        assert "Ótimo lance!" in comments2["Bc4"]
        assert "تعليق عربي" in comments2["Bc5"]
        assert "Гамбит Эванса" in comments2["b4"]
        assert "弃兵" in comments2["b4"]

    # Idempotency: re-exporting an already-annotated game must not duplicate [%eval]
    reimported = pgn_io.read_games(exported)[0]
    exported2 = pgn_io.export_annotated_pgn(reimported, ga.positions, rev, include_variations=True)
    assert exported2.count("[%eval ") == exported.count("[%eval ")


def test_garbage_pgn_rejected():
    assert pgn_io.read_games("") == []
    assert pgn_io.read_games("   \n\t  ") == []
    assert pgn_io.read_games("hello world not a pgn at all ???") == []
    # Valid custom FEN game with 0 moves is still accepted
    fen_pgn = '[SetUp "1"]\n[FEN "8/8/8/8/8/k7/8/K6R w - - 0 1"]\n\n*\n'
    games = pgn_io.read_games(fen_pgn)
    assert len(games) == 1


# ---------------------------------------------------------------------------
# 6. Strictly Qt-free verification for game.py, storage.py, pgn_io.py
# ---------------------------------------------------------------------------
def test_backend_modules_are_qt_free():
    root = app_root()
    for rel in ("foxy/game.py", "foxy/storage.py", "foxy/pgn_io.py"):
        path = root / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt"))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(("PySide6", "PyQt"))

    code = (
        "import sys, foxy.game, foxy.storage, foxy.pgn_io; "
        "qt = [m for m in sys.modules if m.startswith(('PySide6', 'PyQt'))]; "
        "assert not qt, f'Unexpected Qt modules: {qt}'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr or res.stdout
