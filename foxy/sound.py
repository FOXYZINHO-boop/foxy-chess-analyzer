"""Lightweight asynchronous chess sound playback (100% Qt-free)."""
from __future__ import annotations

import array
import io
import os
import sys
import tempfile
import wave
from pathlib import Path
from typing import Optional

import chess

from .paths import app_root, data_dir

if sys.platform == "win32":
    import winsound
else:  # pragma: no cover
    winsound = None

SOUND_KINDS: tuple[str, ...] = (
    "move",
    "capture",
    "castle",
    "check",
    "promote",
    "game_end",
)


def sounds_dir() -> Path:
    return app_root() / "assets" / "sounds"


def sound_kind_for_move(
    board_before: chess.Board,
    move: chess.Move,
    board_after: Optional[chess.Board] = None,
) -> str:
    """Return sound kind for a move with priority:
    game_end > check > promote > castle > capture > move.
    """
    after = board_after
    if after is None:
        after = board_before.copy()
        after.push(move)
    if after.is_game_over():
        return "game_end"
    if after.is_check():
        return "check"
    if move.promotion is not None:
        return "promote"
    if board_before.is_castling(move):
        return "castle"
    if board_before.is_capture(move):
        return "capture"
    return "move"


def _clamp_volume(value: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.8
    if v != v:  # NaN guard
        return 0.8
    return max(0.0, min(1.0, v))


def _sound_cache_dir() -> Optional[Path]:
    for getter in (
        lambda: data_dir() / "sound_cache",
        lambda: Path(tempfile.gettempdir()) / "foxy_sound_cache",
    ):
        try:
            candidate = getter()
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            continue
    return None


class _CachedSound:
    __slots__ = (
        "path",
        "mtime_ns",
        "size",
        "raw_bytes",
        "nchannels",
        "sampwidth",
        "framerate",
        "samples",
    )

    def __init__(
        self,
        path: Path,
        mtime_ns: int,
        size: int,
        raw_bytes: bytes,
        nchannels: int,
        sampwidth: int,
        framerate: int,
        samples: Optional[array.array],
    ) -> None:
        self.path = path
        self.mtime_ns = mtime_ns
        self.size = size
        self.raw_bytes = raw_bytes
        self.nchannels = nchannels
        self.sampwidth = sampwidth
        self.framerate = framerate
        self.samples = samples


class SoundPlayer:
    def __init__(self, enabled: bool = True, volume: float = 0.8) -> None:
        self.enabled: bool = bool(enabled)
        self.volume: float = _clamp_volume(volume)
        self._dir: Path = sounds_dir()
        self._cache_dir: Optional[Path] = None
        self._sounds: dict[str, _CachedSound] = {}
        self._scaled_cache: dict[tuple[str, int], bytes] = {}
        self._file_cache: dict[tuple[str, int, int, int], Path] = {}
        self._preload()

    def _preload(self) -> None:
        for kind in SOUND_KINDS:
            self._load_kind(kind)
        vol_pct = int(round(self.volume * 100))
        if 1 <= vol_pct < 100:
            for kind in SOUND_KINDS:
                self._get_wav_path(kind)

    def _ensure_cache_dir(self) -> Optional[Path]:
        if self._cache_dir is not None and self._cache_dir.is_dir():
            return self._cache_dir
        self._cache_dir = _sound_cache_dir()
        return self._cache_dir

    def _load_kind(self, kind: str) -> Optional[_CachedSound]:
        cached = self._sounds.get(kind)
        if cached is not None:
            return cached
        wav_path = self._dir / f"{kind}.wav"
        if not wav_path.is_file():
            return None
        try:
            st = wav_path.stat()
            raw_bytes = wav_path.read_bytes()
            with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
                nchannels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                framerate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
            samples: Optional[array.array] = None
            if sampwidth == 2:
                samples = array.array("h")
                samples.frombytes(frames)
                if sys.byteorder != "little":
                    samples.byteswap()
            entry = _CachedSound(
                path=wav_path,
                mtime_ns=st.st_mtime_ns,
                size=st.st_size,
                raw_bytes=raw_bytes,
                nchannels=nchannels,
                sampwidth=sampwidth,
                framerate=framerate,
                samples=samples,
            )
            self._sounds[kind] = entry
            return entry
        except (OSError, wave.Error, EOFError):
            return None

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def set_volume(self, volume: float) -> None:
        self.volume = _clamp_volume(volume)

    def _get_wav_bytes(self, kind: str) -> Optional[bytes]:
        vol_pct = int(round(self.volume * 100))
        if vol_pct <= 0:
            return None

        entry = self._load_kind(kind)
        if entry is None:
            return None

        if vol_pct >= 100 or entry.samples is None:
            return entry.raw_bytes

        cache_key = (kind, vol_pct)
        scaled_wav = self._scaled_cache.get(cache_key)
        if scaled_wav is not None:
            return scaled_wav

        gain = vol_pct / 100.0
        scaled_samples = array.array(
            "h",
            (max(-32768, min(32767, int(round(s * gain)))) for s in entry.samples),
        )
        if sys.byteorder != "little":
            scaled_samples.byteswap()

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(entry.nchannels)
            wf.setsampwidth(entry.sampwidth)
            wf.setframerate(entry.framerate)
            wf.writeframes(scaled_samples.tobytes())
        scaled_wav = buf.getvalue()
        self._scaled_cache[cache_key] = scaled_wav
        return scaled_wav

    def _get_wav_path(self, kind: str) -> Optional[Path]:
        vol_pct = int(round(self.volume * 100))
        if vol_pct <= 0:
            return None

        entry = self._load_kind(kind)
        if entry is None:
            return None

        if vol_pct >= 100 or entry.samples is None:
            return entry.path

        file_key = (kind, vol_pct, entry.mtime_ns, entry.size)
        cached_path = self._file_cache.get(file_key)
        if cached_path is not None and cached_path.is_file():
            return cached_path

        cache_dir = self._ensure_cache_dir()
        if cache_dir is None:
            return entry.path

        target = cache_dir / f"{kind}_{vol_pct}.wav"
        expected_size = 44 + len(entry.samples) * entry.sampwidth
        try:
            st = target.stat()
            if st.st_mtime_ns == entry.mtime_ns and st.st_size == expected_size:
                self._file_cache[file_key] = target
                return target
        except OSError:
            pass

        wav_bytes = self._get_wav_bytes(kind)
        if not wav_bytes:
            return None

        tmp_path: Optional[Path] = None
        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(cache_dir),
                prefix=f".{kind}_{vol_pct}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                os.write(fd, wav_bytes)
            finally:
                os.close(fd)
            try:
                os.utime(tmp_path, ns=(entry.mtime_ns, entry.mtime_ns))
            except OSError:
                pass
            os.replace(tmp_path, target)
            tmp_path = None
            self._file_cache[file_key] = target
            return target
        except OSError:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if target.is_file():
                self._file_cache[file_key] = target
                return target
            return entry.path

    def play(self, kind: str) -> None:
        if not self.enabled or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        if winsound is None:
            return
        wav_path = self._get_wav_path(kind)
        if wav_path is None:
            return
        try:
            winsound.PlaySound(
                str(wav_path),
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
        except (RuntimeError, OSError):
            pass

    def play_move(
        self,
        board_before: chess.Board,
        move: chess.Move,
        board_after: Optional[chess.Board] = None,
    ) -> str:
        kind = sound_kind_for_move(board_before, move, board_after)
        self.play(kind)
        return kind
