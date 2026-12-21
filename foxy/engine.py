"""Wrapper UCI do Stockfish, sem dependência de Qt. Thread-safe (uma análise por vez)."""
from __future__ import annotations
import atexit, sys, threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple
import chess, chess.engine


class EngineError(RuntimeError):
    pass


@dataclass(frozen=True)
class PVLine:
    multipv: int
    cp: Optional[int]      # centipeões do ponto de vista das brancas (None se mate)
    mate: Optional[int]    # lances até o mate (+ brancas dão mate, - pretas dão mate)
    depth: int
    pv: Tuple[chess.Move, ...]

    @property
    def best(self) -> Optional[chess.Move]:
        return self.pv[0] if self.pv else None


@dataclass
class PositionAnalysis:
    fen: str
    target_depth: int
    multipv: int = 1
    lines: List[PVLine] = field(default_factory=list)
    finished: bool = False
    from_cache: bool = False
    engine_name: str = ""

    @property
    def depth(self) -> int:
        return max((l.depth for l in self.lines), default=0)

    @property
    def top(self) -> Optional[PVLine]:
        return self.lines[0] if self.lines else None


def _to_line(info: chess.engine.InfoDict) -> Optional[PVLine]:
    if "score" not in info or "pv" not in info:
        return None
    if info.get("lowerbound") or info.get("upperbound"):
        return None
    s = info["score"].white()
    mate = s.mate() if s.is_mate() else None
    return PVLine(info.get("multipv", 1), None if s.is_mate() else s.score(), mate,
                  info.get("depth", 0), tuple(info["pv"]))


class StockfishEngine:
    def __init__(self, path: str, threads: int = 2, hash_mb: int = 64, cache_size: int = 50000):
        self.path = path
        self.threads, self.hash_mb = threads, hash_mb
        self._engine: Optional[chess.engine.SimpleEngine] = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._dirty = True
        self._cache: "OrderedDict[tuple, PositionAnalysis]" = OrderedDict()
        self._cache_size = cache_size
        self.name = ""
        atexit.register(self.close)

    # ---- ciclo de vida ----
    def start(self) -> None:
        with self._lock:
            if self._engine is not None:
                return
            kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # sem janela de console
            try:
                self._engine = chess.engine.SimpleEngine.popen_uci(self.path, timeout=15, **kw)
            except (OSError, chess.engine.EngineError, chess.engine.EngineTerminatedError) as e:
                self._engine = None
                raise EngineError(f"Não foi possível iniciar o Stockfish: {e}") from e
            self.name = str(self._engine.id.get("name", "Stockfish"))
            self._dirty = True
            self._apply_options()

    def _apply_options(self) -> None:
        if self._engine is None or not self._dirty:
            return
        try:
            self._engine.configure({"Threads": int(self.threads), "Hash": int(self.hash_mb)})
            self._dirty = False
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError) as e:
            raise EngineError(f"Falha ao configurar o motor: {e}") from e

    def set_options(self, threads: int, hash_mb: int) -> None:
        """Aplicado antes da próxima análise (não bloqueia durante uma análise em curso)."""
        self.threads, self.hash_mb, self._dirty = threads, hash_mb, True

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            eng, self._engine = self._engine, None
            if eng is not None:
                try:
                    eng.quit()
                except Exception:
                    try:
                        eng.close()
                    except Exception:
                        pass
        self._stop.clear()

    # ---- análise ----
    def analyse(self, board: chess.Board, depth: int, multipv: int = 1,
                time_limit: Optional[float] = None,
                on_update: Optional[Callable[[PositionAnalysis], None]] = None,
                cancel: Optional[threading.Event] = None) -> PositionAnalysis:
        key = (board.epd(), multipv)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and hit.target_depth >= depth:
                self._cache.move_to_end(key)
                return PositionAnalysis(hit.fen, hit.target_depth, hit.multipv, list(hit.lines),
                                        True, True, hit.engine_name)
            res = PositionAnalysis(board.fen(), depth, multipv)
            if board.is_game_over():
                res.finished = True
                return res
            for attempt in (1, 2):  # uma tentativa extra após falha do motor
                try:
                    self.start()
                    self._apply_options()
                    return self._run(board, res, key, depth, multipv, time_limit, on_update, cancel)
                except (chess.engine.EngineTerminatedError, BrokenPipeError, ConnectionError) as e:
                    self._engine = None
                    if attempt == 2:
                        raise EngineError(f"O Stockfish encerrou inesperadamente: {e}") from e
                except chess.engine.EngineError as e:
                    raise EngineError(f"Erro do motor: {e}") from e
            raise EngineError("Falha desconhecida do motor")  # pragma: no cover

    def is_cached(self, board: chess.Board, depth: int, multipv: int = 1) -> bool:
        key = (board.epd(), multipv)
        with self._lock:
            hit = self._cache.get(key)
            return hit is not None and hit.target_depth >= depth

    def _run(self, board, res, key, depth, multipv, time_limit, on_update, cancel):
        limit = chess.engine.Limit(depth=depth, time=time_limit or None)
        res.engine_name = self.name
        by_pv: dict[int, PVLine] = {}
        cancelled = False
        done_ev = threading.Event()

        with self._engine.analysis(board, limit, multipv=multipv) as an:
            def _watch():
                while not done_ev.wait(0.05):
                    if self._stop.is_set() or (cancel is not None and cancel.is_set()):
                        try:
                            an.stop()
                        except Exception:
                            pass
                        return

            watcher = threading.Thread(target=_watch, name="foxy-cancel-watch", daemon=True)
            watcher.start()
            try:
                for info in an:
                    if self._stop.is_set() or (cancel is not None and cancel.is_set()):
                        cancelled = True
                        break
                    line = _to_line(info)
                    if line is None:
                        continue
                    by_pv[line.multipv] = line
                    res.lines = [by_pv[k] for k in sorted(by_pv)]
                    if on_update:
                        on_update(PositionAnalysis(res.fen, depth, multipv, list(res.lines), False, False, self.name))
            finally:
                done_ev.set()
                watcher.join(timeout=1.0)
        if self._stop.is_set() or (cancel is not None and cancel.is_set()):
            cancelled = True
        res.lines = [by_pv[k] for k in sorted(by_pv)]
        if not cancelled:
            res.finished = True
            self._cache[key] = res
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return res

    def cache_len(self) -> int:
        return len(self._cache)
