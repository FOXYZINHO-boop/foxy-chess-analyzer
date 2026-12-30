"""Análise da partida inteira em fila (núcleo sem dependência de Qt)."""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
import chess
from .engine import PVLine, PositionAnalysis, StockfishEngine


@dataclass(frozen=True)
class JobProgress:
    done: int
    total: int
    ply: int
    from_cache: bool
    elapsed_s: float
    eta_s: Optional[float]


@dataclass
class GameAnalysis:
    """Resultados da análise de uma partida por ply (preparado para persistência na Fase 4)."""
    target_depth: int
    multipv: int
    time_limit_s: Optional[float] = None
    threads: int = 0
    hash_mb: int = 0
    engine_name: str = ""
    positions: Dict[int, PositionAnalysis] = field(default_factory=dict)
    completed: bool = False
    elapsed_s: float = 0.0

    def to_dict(self) -> dict:
        pos_data = {}
        for ply, a in self.positions.items():
            pos_data[str(ply)] = {
                "fen": a.fen,
                "target_depth": a.target_depth,
                "multipv": a.multipv,
                "finished": a.finished,
                "engine_name": a.engine_name,
                "lines": [
                    {
                        "multipv": ln.multipv,
                        "cp": ln.cp,
                        "mate": ln.mate,
                        "depth": ln.depth,
                        "pv": [m.uci() for m in ln.pv],
                    }
                    for ln in a.lines
                ],
            }
        return {
            "target_depth": self.target_depth,
            "multipv": self.multipv,
            "time_limit_s": self.time_limit_s,
            "threads": self.threads,
            "hash_mb": self.hash_mb,
            "engine_name": self.engine_name,
            "completed": self.completed,
            "elapsed_s": round(self.elapsed_s, 3),
            "positions": pos_data,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GameAnalysis":
        positions: Dict[int, PositionAnalysis] = {}
        for k, p in data.get("positions", {}).items():
            lines = [
                PVLine(
                    multipv=ln["multipv"],
                    cp=ln["cp"],
                    mate=ln["mate"],
                    depth=ln["depth"],
                    pv=tuple(chess.Move.from_uci(u) for u in ln.get("pv", [])),
                )
                for ln in p.get("lines", [])
            ]
            positions[int(k)] = PositionAnalysis(
                fen=p["fen"],
                target_depth=p["target_depth"],
                multipv=p.get("multipv", 1),
                lines=lines,
                finished=p.get("finished", True),
                from_cache=True,
                engine_name=p.get("engine_name", ""),
            )
        return cls(
            target_depth=data["target_depth"],
            multipv=data.get("multipv", 1),
            time_limit_s=data.get("time_limit_s"),
            threads=data.get("threads", 0),
            hash_mb=data.get("hash_mb", 0),
            engine_name=data.get("engine_name", ""),
            positions=positions,
            completed=data.get("completed", False),
            elapsed_s=data.get("elapsed_s", 0.0),
        )


def format_duration(seconds: Optional[float]) -> str:
    """Formata segundos em mm:ss (ou '--:--' se desconhecido)."""
    if seconds is None or seconds < 0:
        return "--:--"
    s = int(round(seconds))
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


class AnalysisJob:
    """Analisa sequencialmente todas as posições de uma partida usando o cache do motor."""

    def __init__(
        self,
        engine: StockfishEngine,
        boards: List[chess.Board],
        depth: int,
        multipv: int = 1,
        time_limit: Optional[float] = None,
    ):
        self.engine = engine
        self.boards = [b.copy() for b in boards]
        self.depth = depth
        self.multipv = multipv
        self.time_limit = time_limit
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(
        self,
        on_position: Optional[Callable[[int, PositionAnalysis], None]] = None,
        on_progress: Optional[Callable[[JobProgress], None]] = None,
    ) -> GameAnalysis:
        total = len(self.boards)
        result = GameAnalysis(
            target_depth=self.depth,
            multipv=self.multipv,
            time_limit_s=self.time_limit,
            threads=self.engine.threads,
            hash_mb=self.engine.hash_mb,
            engine_name=self.engine.name,
        )
        t0 = time.monotonic()
        computed_n = 0
        computed_s = 0.0

        if self._cancel.is_set():
            result.elapsed_s = time.monotonic() - t0
            return result

        epds = [b.epd() for b in self.boards]
        game_over = [b.is_game_over() for b in self.boards]

        for ply, board in enumerate(self.boards):
            if self._cancel.is_set():
                result.elapsed_s = time.monotonic() - t0
                return result

            t_pos = time.monotonic()
            an = self.engine.analyse(
                board,
                depth=self.depth,
                multipv=self.multipv,
                time_limit=self.time_limit,
                cancel=self._cancel,
            )
            dt = time.monotonic() - t_pos

            if self._cancel.is_set():
                if an.finished:
                    if an.engine_name and not result.engine_name:
                        result.engine_name = an.engine_name
                    result.positions[ply] = an
                result.elapsed_s = time.monotonic() - t0
                return result

            if an.engine_name and not result.engine_name:
                result.engine_name = an.engine_name
            result.positions[ply] = an

            if not an.from_cache and not game_over[ply]:
                computed_n += 1
                computed_s += dt

            done = ply + 1
            elapsed = time.monotonic() - t0
            eta = self._estimate_eta(ply + 1, computed_n, computed_s, epds=epds, game_over=game_over)

            if on_position:
                on_position(ply, an)
            if on_progress:
                on_progress(JobProgress(done, total, ply, an.from_cache, elapsed, eta))

        result.completed = not self._cancel.is_set()
        result.elapsed_s = time.monotonic() - t0
        return result

    def _estimate_eta(
        self,
        next_ply: int,
        computed_n: int,
        computed_s: float,
        epds: Optional[List[str]] = None,
        game_over: Optional[List[bool]] = None,
    ) -> Optional[float]:
        if next_ply >= len(self.boards):
            return 0.0
        if epds is not None and game_over is not None:
            active_epds = [
                epds[i] for i in range(next_ply, len(self.boards)) if not game_over[i]
            ]
            if not active_epds:
                return 0.0
            to_compute = self.engine.count_uncached_epds(active_epds, self.depth, self.multipv)
        else:
            remaining = self.boards[next_ply:]
            to_compute = sum(
                1 for b in remaining
                if not b.is_game_over() and not self.engine.is_cached(b, self.depth, self.multipv)
            )
        if to_compute == 0:
            return 0.0
        if computed_n == 0:
            return None
        return (computed_s / computed_n) * to_compute
