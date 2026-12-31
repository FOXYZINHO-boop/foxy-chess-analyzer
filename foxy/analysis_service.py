"""Serviço assíncrono de análise: thread dedicada para análise ao vivo e fila de partida inteira."""
from __future__ import annotations
import logging, threading, time
from dataclasses import dataclass
from typing import List, Optional
import chess
from PySide6.QtCore import QObject, Signal
from .analysis_job import AnalysisJob, GameAnalysis
from .engine import StockfishEngine, EngineError

logger = logging.getLogger(__name__)


@dataclass
class _Request:
    token: int
    board: chess.Board
    depth: int
    multipv: int
    time_limit: Optional[float]


@dataclass
class _JobRequest:
    job_id: int
    boards: List[chess.Board]
    depth: int
    multipv: int
    time_limit: Optional[float]


class AnalysisService(QObject):
    updated = Signal(int, object)          # token, PositionAnalysis (parcial ou final)
    finished = Signal(int, object)         # token, PositionAnalysis final
    failed = Signal(int, str)

    job_progress = Signal(int, object)     # job_id, JobProgress
    job_position = Signal(int, int, object)  # job_id, ply, PositionAnalysis
    job_finished = Signal(int, object)     # job_id, GameAnalysis
    job_cancelled = Signal(int, object)    # job_id, GameAnalysis
    job_failed = Signal(int, str)

    def __init__(self, engine: Optional[StockfishEngine], parent=None):
        super().__init__(parent)
        self.engine = engine
        self._cv = threading.Condition()
        self._pending: Optional[_Request] = None
        self._pending_job: Optional[_JobRequest] = None
        self._active_job: Optional[AnalysisJob] = None
        self._cancel = threading.Event()
        self._quit = False
        self._token = 0
        self._job_id = 0
        self._closing_threads: List[threading.Thread] = []
        self._thread = threading.Thread(target=self._loop, name="foxy-analysis", daemon=True)
        self._thread.start()

    def is_job_running(self) -> bool:
        with self._cv:
            return self._pending_job is not None or (
                self._active_job is not None and not self._active_job.is_cancelled
            )

    def request(self, board: chess.Board, depth: int, multipv: int, time_limit: Optional[float]) -> int:
        with self._cv:
            if self._quit or self._pending_job is not None or (
                self._active_job is not None and not self._active_job.is_cancelled
            ):
                return 0
            self._token += 1
            self._pending = _Request(self._token, board.copy(), depth, multipv, time_limit)
            self._cancel.set()
            self._cv.notify()
            return self._token

    def cancel(self) -> int:
        """Cancel any pending/in-flight live analysis and return the newly bumped token."""
        with self._cv:
            self._token += 1
            self._pending = None
            self._cancel.set()
            return self._token

    def start_job(
        self,
        boards: List[chess.Board],
        depth: int,
        multipv: int,
        time_limit: Optional[float],
    ) -> int:
        with self._cv:
            if self._quit:
                return 0
            self._token += 1
            self._pending = None
            self._cancel.set()
            if self._active_job is not None:
                self._active_job.cancel()
            self._job_id += 1
            self._pending_job = _JobRequest(
                self._job_id, [b.copy() for b in boards], depth, multipv, time_limit
            )
            self._cv.notify()
            return self._job_id

    def cancel_job(self, *, bump_id: bool = True) -> int:
        """Cancel any pending/running full-game job.

        When ``bump_id`` is True (default), also increments ``_job_id`` to drop queued
        signals from a previous game/engine. Pass ``bump_id=False`` when cancelling an
        in-flight job on the same game so ``job_cancelled`` can still be delivered.
        """
        with self._cv:
            if bump_id:
                self._job_id += 1
            self._pending_job = None
            if self._active_job is not None:
                self._active_job.cancel()
            return self._job_id

    def _close_engine_safe(self, eng: StockfishEngine) -> None:
        try:
            eng.close()
        except Exception:
            logger.warning("Error closing replaced StockfishEngine", exc_info=True)

    def set_engine(self, engine: Optional[StockfishEngine]) -> None:
        with self._cv:
            self._token += 1
            self._job_id += 1
            self._pending = None
            self._pending_job = None
            self._cancel.set()
            if self._active_job is not None:
                self._active_job.cancel()
            old, self.engine = self.engine, engine
            self._closing_threads = [t for t in self._closing_threads if t.is_alive()]
        if old is not None and old is not engine:
            old._stop.set()
            closer = threading.Thread(
                target=self._close_engine_safe,
                args=(old,),
                name="foxy-engine-close",
                daemon=True,
            )
            with self._cv:
                self._closing_threads.append(closer)
            closer.start()

    def shutdown(self) -> None:
        with self._cv:
            self._quit = True
            self._token += 1
            self._job_id += 1
            self._pending = None
            self._pending_job = None
            self._cancel.set()
            if self._active_job is not None:
                self._active_job.cancel()
            eng = self.engine
            self.engine = None
            closers = list(self._closing_threads)
            self._closing_threads.clear()
            self._cv.notify()
        if eng is not None:
            eng._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=3.0)
        if eng is not None:
            eng.close(force=self._thread.is_alive())
        for closer in closers:
            if closer.is_alive():
                closer.join(timeout=1.5)

    def _loop(self) -> None:
        while True:
            with self._cv:
                while self._pending is None and self._pending_job is None and not self._quit:
                    self._cv.wait()
                if self._quit:
                    return
                if self._pending_job is not None:
                    job_req, self._pending_job = self._pending_job, None
                    eng = self.engine
                    if eng is None:
                        job = None
                        req = None
                    else:
                        job = AnalysisJob(eng, job_req.boards, job_req.depth, job_req.multipv, job_req.time_limit)
                        self._active_job = job
                        req = None
                else:
                    req, self._pending = self._pending, None
                    self._cancel.clear()
                    job_req, job = None, None
                    eng = self.engine

            if job_req is not None and job is None:
                if not self._quit:
                    self.job_failed.emit(job_req.job_id, "No engine configured")
                continue

            if job is not None and job_req is not None:
                self._run_job(job_req.job_id, job)
                continue

            if req is None or eng is None:
                continue

            last = [0.0]

            def on_update(a, token=req.token):
                if self._quit or self._cancel.is_set():
                    return
                now = time.monotonic()
                if now - last[0] >= 0.08:  # limita atualizações da interface
                    last[0] = now
                    self.updated.emit(token, a)

            try:
                res = eng.analyse(req.board, req.depth, req.multipv, req.time_limit, on_update, self._cancel)
            except EngineError as e:
                if not self._quit and not self._cancel.is_set():
                    self.failed.emit(req.token, str(e))
                continue
            except Exception as e:
                logger.exception("Unexpected error in live analysis worker")
                if not self._quit and not self._cancel.is_set():
                    self.failed.emit(req.token, str(e))
                continue
            if self._quit:
                return
            if not self._cancel.is_set():
                self.updated.emit(req.token, res)
                if res.finished:
                    self.finished.emit(req.token, res)

    def _run_job(self, job_id: int, job: AnalysisJob) -> None:
        try:
            res: GameAnalysis = job.run(
                on_position=lambda ply, an: (
                    None if (self._quit or job.is_cancelled) else self.job_position.emit(job_id, ply, an)
                ),
                on_progress=lambda prog: (
                    None if (self._quit or job.is_cancelled) else self.job_progress.emit(job_id, prog)
                ),
            )
        except EngineError as e:
            if not self._quit:
                self.job_failed.emit(job_id, str(e))
        except Exception as e:
            logger.exception("Unexpected error in full-game analysis job")
            if not self._quit:
                self.job_failed.emit(job_id, str(e))
        else:
            if not self._quit:
                if res.completed:
                    self.job_finished.emit(job_id, res)
                else:
                    self.job_cancelled.emit(job_id, res)
        finally:
            with self._cv:
                if self._active_job is job:
                    self._active_job = None
