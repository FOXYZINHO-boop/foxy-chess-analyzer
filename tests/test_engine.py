import threading, time
import chess, pytest
from foxy.engine import StockfishEngine, EngineError
from foxy.paths import find_stockfish

SF = find_stockfish()
pytestmark = pytest.mark.skipif(not SF, reason="Stockfish não encontrado (rode scripts/fetch_stockfish.py)")


@pytest.fixture(scope="module")
def eng():
    e = StockfishEngine(SF, threads=2, hash_mb=64)
    yield e
    e.close()


def test_mate_in_one(eng):
    b = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")  # Ra8#
    r = eng.analyse(b, depth=10)
    assert r.finished and r.top.mate == 1 and r.top.best == chess.Move.from_uci("a1a8")
    assert "Stockfish" in eng.name


def test_multipv_and_cache(eng):
    b = chess.Board()
    r1 = eng.analyse(b, depth=10, multipv=3)
    assert len(r1.lines) == 3 and r1.depth >= 10 and not r1.from_cache
    t = time.time()
    r2 = eng.analyse(b, depth=10, multipv=3)
    assert r2.from_cache and time.time() - t < 0.05 and r2.top == r1.top
    assert eng.analyse(b, depth=8, multipv=3).from_cache   # profundidade menor reaproveita


def test_cancel(eng):
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    t = time.time()
    r = eng.analyse(chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"),
                    depth=40, cancel=ev)
    assert not r.finished and time.time() - t < 3


def test_game_over_and_options(eng):
    done = chess.Board("R5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1")
    assert done.is_checkmate()
    r = eng.analyse(done, depth=10)
    assert r.finished and r.lines == []
    eng.set_options(3, 32)
    assert eng.analyse(chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"), depth=8).finished


def test_restart_after_kill(eng):
    eng.analyse(chess.Board(), depth=6)
    eng._engine.close()          # simula morte do processo
    r = eng.analyse(chess.Board("4k3/8/8/8/8/8/3P4/4K3 w - - 0 1"), depth=8)
    assert r.finished and r.lines


def test_analysis_job_queue_cache_and_serialize(eng):
    from foxy.analysis_job import AnalysisJob, GameAnalysis, format_duration
    from foxy.game import GameModel
    from foxy import pgn_io

    g = pgn_io.read_games("1. e4 e5 2. Nf3 Nc6 *")[0]
    m = GameModel(g)
    progs = []
    job1 = AnalysisJob(eng, m.boards, depth=8, multipv=2, time_limit=5.0)
    res1 = job1.run(on_progress=progs.append)
    assert res1.completed and len(res1.positions) == len(m.boards)
    assert len(progs) == len(m.boards) and progs[-1].done == len(m.boards) and progs[-1].eta_s == 0.0
    assert format_duration(65) == "01:05" and format_duration(None) == "--:--"

    # Segunda execução com mesma profundidade deve reaproveitar cache
    t = time.time()
    job2 = AnalysisJob(eng, m.boards, depth=8, multipv=2, time_limit=5.0)
    res2 = job2.run()
    assert res2.completed and time.time() - t < 0.2
    assert all(p.from_cache for p in res2.positions.values())

    # Serialização (preparo Fase 4)
    restored = GameAnalysis.from_dict(res1.to_dict())
    assert restored.completed and restored.target_depth == 8 and len(restored.positions) == len(m.boards)
    assert restored.positions[0].top.best == res1.positions[0].top.best


def test_analysis_job_cancel(eng):
    from foxy.analysis_job import AnalysisJob
    boards = [
        chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"),
        chess.Board("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"),
    ]
    job = AnalysisJob(eng, boards, depth=40, multipv=2)
    threading.Timer(0.3, job.cancel).start()
    t = time.time()
    res = job.run()
    assert not res.completed and time.time() - t < 3.0
