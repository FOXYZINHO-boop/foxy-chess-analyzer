import chess.pgn
import io
import pytest
from foxy import pgn_io
from foxy.analysis_job import AnalysisJob
from foxy.chesscom import ChessComClient, ChessComError, filter_games, parse_game_item
from foxy.config import Settings
from foxy.engine import StockfishEngine
from foxy.game import GameModel
from foxy.paths import find_stockfish
from foxy.review import review_game
from foxy.storage import Storage

SF = find_stockfish()


def test_storage_settings_and_cache(tmp_path):
    st = Storage(tmp_path / "test.db")
    s = Settings(preset="profunda", custom=True, depth=20, threads=4, hash_mb=256, multipv=4)
    s.save(st)
    s2 = Settings.load(st)
    assert s2.custom and s2.effective() == (20, 4, 256) and s2.multipv == 4

    st.set_cache("https://example.test/a", '{"ok": true}')
    assert st.get_cache("https://example.test/a", max_age_s=60) == '{"ok": true}'
    assert st.get_cache("https://example.test/a", max_age_s=-1) is None


@pytest.mark.skipif(not SF, reason="Stockfish não encontrado")
def test_storage_save_reload_and_export_pgn(tmp_path):
    st = Storage(tmp_path / "games.db")
    g = pgn_io.read_games('[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 3. Nc3 Qg5 4. Nxg5 1-0\n')[0]
    m = GameModel(g)

    eng = StockfishEngine(SF, threads=2, hash_mb=64)
    try:
        an = AnalysisJob(eng, m.boards, depth=8, multipv=2, time_limit=5.0).run()
    finally:
        eng.close()

    rev = review_game(m.boards, m.moves, an.positions)
    gid = st.save_game_analysis(g, an, rev, source="pgn")
    assert gid > 0

    # Recarrega pelo hash canônico sem rodar Stockfish
    found = st.find_saved_analysis(g)
    assert found is not None and found.completed and len(found.positions) == len(m.boards)
    assert found.positions[0].top.best == an.positions[0].top.best

    hist = st.list_history()
    assert len(hist) == 1 and hist[0]["white"] == "A" and hist[0]["target_depth"] == 8

    loaded_g, loaded_an = st.load_game_with_analysis(gid)
    assert loaded_g is not None and loaded_an is not None and len(loaded_an.positions) == len(m.boards)

    # Exportação PGN anotado
    exported = pgn_io.export_annotated_pgn(g, an.positions, rev)
    assert "[%eval" in exported and 'Annotator "Foxy Chess Analyzer"' in exported
    reparsed = chess.pgn.read_game(io.StringIO(exported))
    assert reparsed is not None and len(list(reparsed.mainline_moves())) == len(m.moves)

    st.delete_game(gid)
    assert st.list_history() == []


def test_chesscom_parse_and_filter():
    raw1 = {
        "url": "https://www.chess.com/game/live/1",
        "pgn": "1. e4 e5 *",
        "time_class": "rapid",
        "end_time": 1700000000,
        "white": {"username": "SamplePlayer", "rating": 1200, "result": "win"},
        "black": {"username": "RivalOne", "rating": 1180, "result": "resigned"},
    }
    raw2 = {
        "url": "https://www.chess.com/game/live/2",
        "pgn": "1. d4 d5 *",
        "time_class": "blitz",
        "end_time": 1700001000,
        "white": {"username": "RivalTwo", "rating": 1250, "result": "win"},
        "black": {"username": "SamplePlayer", "rating": 1190, "result": "checkmated"},
    }
    g1 = parse_game_item(raw1, "SamplePlayer")
    g2 = parse_game_item(raw2, "SamplePlayer")
    assert g1 is not None and g1.result_for_user == "vitoria" and g1.opponent == "RivalOne"
    assert g2 is not None and g2.result_for_user == "derrota" and g2.user_color == "black"
    assert len(filter_games([g1, g2], time_class="rapid")) == 1
    assert len(filter_games([g1, g2], result="derrota")) == 1
    assert len(filter_games([g1, g2], opponent_query="two")) == 1


def test_chesscom_live_api_public_account(tmp_path):
    """Valida a API pública do Chess.com + cache local (pula se offline)."""
    st = Storage(tmp_path / "cc.db")
    client = ChessComClient(storage=st, timeout=10.0)
    try:
        archives = client.list_archives("hikaru")
    except ChessComError as e:
        pytest.skip(f"Sem acesso à API do Chess.com: {e}")
    assert isinstance(archives, list)
    if archives:
        games = client.get_month_games("hikaru", archives[0])
        assert isinstance(games, list)
        games_cached = client.get_month_games("hikaru", archives[0])
        assert len(games_cached) == len(games)
