"""Phase 2 stability & lifecycle regression tests (engine, worker, cancel, config, sound)."""
from __future__ import annotations

import gc
import logging
import os
import subprocess
import sys
import threading
import time
import weakref

import chess
import pytest

from foxy.analysis_job import AnalysisJob
from foxy.config import Settings
from foxy.engine import EngineError, PositionAnalysis, StockfishEngine
from foxy.paths import find_stockfish
from foxy.sound import SoundPlayer

SF = find_stockfish()


def _pid_is_running(pid: int) -> bool:
    """Check whether an OS process with `pid` is still alive."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pump_qt_events(timeout_s: float = 2.0, predicate=None) -> bool:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate is not None and predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate() if predicate is not None else True


def test_core_modules_are_qt_free():
    """Core stability modules (except Qt-based analysis_service) must not import PySide6."""
    code = (
        "import sys; "
        "import foxy.engine, foxy.analysis_job, foxy.config, foxy.sound; "
        "qt = [m for m in sys.modules if m.startswith('PySide6')]; "
        "assert not qt, f'Unexpected Qt imports: {qt}'"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_invalid_board_rejected_without_starting_stockfish():
    """An illegal board (e.g., pawn on 8th rank) must raise EngineError before touching Stockfish."""
    eng = StockfishEngine(SF or "nonexistent-stockfish", threads=1, hash_mb=16)
    try:
        bad = chess.Board("4k2P/8/8/8/8/8/8/4K3 w - - 0 1")
        assert not bad.is_valid()
        with pytest.raises(EngineError):
            eng.analyse(bad, depth=6, multipv=1)
        assert eng._engine is None
    finally:
        eng.close()


def test_closed_engine_not_pinned_by_atexit():
    """Closed StockfishEngine instances must be collectable (no strong atexit leak)."""
    eng = StockfishEngine(SF or "nonexistent-stockfish", threads=1, hash_mb=16)
    ref = weakref.ref(eng)
    eng.close()
    del eng
    gc.collect()
    assert ref() is None


def test_settings_save_logs_warning_on_failure(caplog):
    """Settings.save() must log a warning instead of silently swallowing storage errors."""

    class _FailingStorage:
        def save_settings_dict(self, data):
            raise RuntimeError("disk full")

    s = Settings()
    with caplog.at_level(logging.WARNING, logger="foxy.config"):
        s.save(_FailingStorage())  # type: ignore[arg-type]
    assert any("Failed to persist settings" in rec.message for rec in caplog.records)


def test_sound_volume_change_prunes_stale_cache_files(tmp_path):
    """Changing SoundPlayer volume cleans up WAV cache files from old volume levels."""
    sp = SoundPlayer(enabled=True, volume=0.5)
    sp._cache_dir = tmp_path
    sp._file_cache.clear()

    p50 = sp._get_wav_path("move")
    assert p50 is not None and p50.is_file() and p50.name == "move_50.wav"

    sp.set_volume(0.8)
    p80 = sp._get_wav_path("move")
    assert p80 is not None and p80.is_file() and p80.name == "move_80.wav"
    assert not (tmp_path / "move_50.wav").exists()


@pytest.mark.skipif(not SF, reason="Stockfish not found")
def test_real_stockfish_shutdown_leaves_no_orphan_process():
    """Starting Stockfish, running analysis, and closing must terminate the OS process cleanly."""
    eng = StockfishEngine(SF, threads=1, hash_mb=16)
    pid = 0
    try:
        res = eng.analyse(chess.Board(), depth=6, multipv=1)
        assert res.finished and res.lines
        assert eng._engine is not None
        pid = eng._engine.protocol.transport.get_pid()
        assert _pid_is_running(pid)
    finally:
        eng.close()

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and _pid_is_running(pid):
        time.sleep(0.05)
    assert not _pid_is_running(pid), f"Orphan Stockfish process still alive (PID {pid})"


@pytest.mark.skipif(not SF, reason="Stockfish not found")
def test_real_stockfish_force_close_during_deep_search_no_deadlock():
    """Closing an engine mid-search must stop quickly without deadlocking or leaking the process."""
    eng = StockfishEngine(SF, threads=1, hash_mb=16)
    started = threading.Event()
    result_holder: list[PositionAnalysis] = []

    def _run():
        res = eng.analyse(
            chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"),
            depth=40,
            multipv=2,
            on_update=lambda _a: started.set(),
        )
        result_holder.append(res)

    t = threading.Thread(target=_run)
    t.start()
    assert started.wait(timeout=5.0), "Engine never produced an update"
    assert eng._engine is not None
    pid = eng._engine.protocol.transport.get_pid()

    t0 = time.monotonic()
    eng.close()
    t.join(timeout=3.0)
    elapsed = time.monotonic() - t0

    assert not t.is_alive(), "Worker thread deadlocked after engine.close()"
    assert elapsed < 3.0, f"engine.close() took too long: {elapsed:.2f}s"
    assert not _pid_is_running(pid), f"Orphan Stockfish process still alive (PID {pid})"


@pytest.mark.skipif(not SF, reason="Stockfish not found")
def test_service_stale_token_and_job_invalidation_and_recovery():
    """Verify AnalysisService cancel/cancel_job return bumped IDs, invalid FEN does not kill worker,
    and subsequent real Stockfish analysis succeeds cleanly with zero orphan processes.
    """
    from PySide6.QtWidgets import QApplication
    from foxy.analysis_service import AnalysisService

    _app = QApplication.instance() or QApplication([])
    eng = StockfishEngine(SF, threads=1, hash_mb=16)
    svc = AnalysisService(eng)

    updates: list[tuple[int, PositionAnalysis]] = []
    finished: list[tuple[int, PositionAnalysis]] = []
    failures: list[tuple[int, str]] = []
    job_positions: list[tuple[int, int, PositionAnalysis]] = []
    job_done: list[int] = []
    job_cancelled: list[int] = []

    svc.updated.connect(lambda tok, an: updates.append((tok, an)))
    svc.finished.connect(lambda tok, an: finished.append((tok, an)))
    svc.failed.connect(lambda tok, msg: failures.append((tok, msg)))
    svc.job_position.connect(lambda jid, ply, an: job_positions.append((jid, ply, an)))
    svc.job_finished.connect(lambda jid, _res: job_done.append(jid))
    svc.job_cancelled.connect(lambda jid, _res: job_cancelled.append(jid))

    pid = 0
    try:
        # 1. Stale token invalidation on rapid request + cancel
        t1 = svc.request(chess.Board(), depth=30, multipv=1, time_limit=10.0)
        t_cancel = svc.cancel()
        assert t_cancel > t1
        t2 = svc.request(chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"), depth=8, multipv=1, time_limit=5.0)
        assert t2 > t_cancel

        assert _pump_qt_events(5.0, lambda: any(tok == t2 for tok, _ in finished))
        matching = [an for tok, an in finished if tok == t2]
        assert matching and matching[-1].top is not None and matching[-1].top.mate == 1
        assert eng._engine is not None
        pid = eng._engine.protocol.transport.get_pid()

        # 2. Invalid FEN emits `failed` without killing the worker thread
        bad_board = chess.Board("4k2P/8/8/8/8/8/8/4K3 w - - 0 1")
        t_bad = svc.request(bad_board, depth=6, multipv=1, time_limit=5.0)
        assert _pump_qt_events(3.0, lambda: any(tok == t_bad for tok, _ in failures))
        assert svc._thread.is_alive()

        # 3. Worker recovers and completes a real analysis right after the error
        t3 = svc.request(chess.Board(), depth=6, multipv=1, time_limit=5.0)
        assert _pump_qt_events(5.0, lambda: any(tok == t3 for tok, _ in finished))

        # 4. cancel_job() returns a strictly bumped job_id invalidating old job signals
        boards = [chess.Board(), chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")]
        j1 = svc.start_job(boards, depth=35, multipv=2, time_limit=10.0)
        time.sleep(0.15)
        j_bumped = svc.cancel_job()
        assert j_bumped > j1
        assert not svc.is_job_running()

        # Wait briefly and verify no signal is ever emitted with j_bumped
        _pump_qt_events(0.5)
        assert all(jid != j_bumped for jid, _, _ in job_positions)
    finally:
        svc.shutdown()

    assert not svc._thread.is_alive()
    if pid:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and _pid_is_running(pid):
            time.sleep(0.05)
        assert not _pid_is_running(pid), f"Orphan Stockfish process after shutdown (PID {pid})"


def test_service_worker_recovers_from_unexpected_runtime_error():
    """An unexpected non-EngineError inside analyse() must emit failed/job_failed and keep worker alive."""
    from PySide6.QtWidgets import QApplication
    from foxy.analysis_service import AnalysisService

    _app = QApplication.instance() or QApplication([])

    class _FaultyOnceEngine:
        def __init__(self):
            self.calls = 0
            self.threads = 1
            self.hash_mb = 16
            self.name = "Faulty"
            self._stop = threading.Event()

        def analyse(self, board, depth, multipv=1, time_limit=None, on_update=None, cancel=None):
            self.calls += 1
            if self.calls == 1:
                raise ValueError("simulated unexpected parser failure")
            return PositionAnalysis(board.fen(), depth, multipv, [], finished=True, engine_name=self.name)

        def is_cached(self, board, depth, multipv=1):
            return False

        def count_uncached_epds(self, epds, depth, multipv=1):
            return len(list(epds))

        def close(self, force=False, timeout=2.0):
            self._stop.set()

    fake = _FaultyOnceEngine()
    svc = AnalysisService(fake)  # type: ignore[arg-type]
    failures: list[tuple[int, str]] = []
    finished: list[int] = []
    svc.failed.connect(lambda tok, msg: failures.append((tok, msg)))
    svc.finished.connect(lambda tok, _an: finished.append(tok))

    try:
        t1 = svc.request(chess.Board(), depth=6, multipv=1, time_limit=1.0)
        assert _pump_qt_events(2.0, lambda: any(tok == t1 for tok, _ in failures))
        assert svc._thread.is_alive()

        t2 = svc.request(chess.Board(), depth=6, multipv=1, time_limit=1.0)
        assert _pump_qt_events(2.0, lambda: t2 in finished)
        assert svc._thread.is_alive()
    finally:
        svc.shutdown()


@pytest.mark.skipif(not SF, reason="Stockfish not found")
def test_analysis_job_precomputed_eta_and_early_cancel():
    """AnalysisJob cancels cleanly before starting if already cancelled, and computes ETA smoothly."""
    eng = StockfishEngine(SF, threads=1, hash_mb=16)
    try:
        b0 = chess.Board()
        b1 = b0.copy()
        b1.push_san("e4")
        b2 = b1.copy()
        b2.push_san("e5")

        # Already cancelled before run(): should return immediately with 0 positions
        job_pre = AnalysisJob(eng, [b0, b1, b2], depth=8, multipv=1)
        job_pre.cancel()
        res_pre = job_pre.run()
        assert not res_pre.completed and len(res_pre.positions) == 0

        # Normal run verifies O(N) precomputed ETA reaches 0.0 on final ply
        progs = []
        job_ok = AnalysisJob(eng, [b0, b1, b2], depth=6, multipv=1)
        res_ok = job_ok.run(on_progress=progs.append)
        assert res_ok.completed and len(res_ok.positions) == 3
        assert len(progs) == 3 and progs[-1].eta_s == 0.0
    finally:
        eng.close()
