"""Tests for dual sound packs (clean ElevenLabs + classic legacy) and Settings UI."""
from __future__ import annotations

import ast
import math
import os
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from foxy.config import Settings
from foxy.paths import app_root
from foxy.sound import (
    CAPTURE_SOUND_MODES,
    DEFAULT_CAPTURE_SOUND,
    DEFAULT_SOUND_PACK,
    SOUND_KINDS,
    SOUND_PACKS,
    SoundPlayer,
    resolve_sound_file,
    sounds_dir,
)
from foxy.storage import Storage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _read_wav_pcm(path: Path) -> tuple[int, int, int, np.ndarray]:
    with wave.open(str(path), "rb") as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype="<i2")
    return nch, sw, sr, samples


# ---------------------------------------------------------------------------
# 1. Classic legacy WAVs untouched + Clean ElevenLabs WAVs quality checks
# ---------------------------------------------------------------------------
def test_classic_legacy_wavs_exist_and_valid():
    base = sounds_dir()
    for kind in SOUND_KINDS:
        wav_path = base / f"{kind}.wav"
        assert wav_path.is_file(), f"Classic WAV missing: {wav_path}"
        assert wav_path.stat().st_size > 1000
        nch, sw, sr, samples = _read_wav_pcm(wav_path)
        assert nch == 1
        assert sw == 2
        assert sr >= 16000
        assert len(samples) > 0


def test_clean_elevenlabs_wavs_valid_and_low_noise_floor():
    clean_dir = sounds_dir() / "clean"
    assert clean_dir.is_dir(), f"Missing clean sounds folder: {clean_dir}"

    for kind in SOUND_KINDS:
        wav_path = clean_dir / f"{kind}.wav"
        assert wav_path.is_file(), f"Clean WAV missing: {wav_path}"
        nch, sw, sr, samples = _read_wav_pcm(wav_path)
        assert nch == 1, f"{kind}: expected mono"
        assert sw == 2, f"{kind}: expected 16-bit PCM"
        assert sr == 44100, f"{kind}: expected 44.1 kHz"
        assert len(samples) > 0

        duration_s = len(samples) / float(sr)
        assert 0.12 <= duration_s <= 0.75, f"{kind}: unexpected duration {duration_s:.3f}s"

        floats = samples.astype(np.float64) / 32768.0
        peak = float(np.max(np.abs(floats)))
        assert peak > 0.35, f"{kind}: peak too quiet ({peak})"
        assert int(np.sum(np.abs(samples) >= 32767)) == 0, f"{kind}: clipped samples found"

        # Trailing 25 ms noise floor should be very quiet (<= -38 dBFS)
        tail_n = max(1, int(round(sr * 0.025)))
        tail_rms = float(np.sqrt(np.mean(floats[-tail_n:] ** 2)))
        tail_dbfs = 20.0 * math.log10(max(tail_rms, 1e-12))
        assert tail_dbfs <= -38.0, f"{kind}: trailing noise floor too high ({tail_dbfs:.1f} dBFS)"

        # Boundary samples fade cleanly to near-zero (no click/pop)
        assert abs(int(samples[0])) <= 2
        assert abs(int(samples[-1])) <= 2


# ---------------------------------------------------------------------------
# 2. Dual-pack resolution and SoundPlayer live pack / capture switching
# ---------------------------------------------------------------------------
def test_resolve_sound_file_and_capture_overrides():
    assert SOUND_PACKS == ("clean", "classic")
    assert DEFAULT_SOUND_PACK == "clean"
    assert CAPTURE_SOUND_MODES == ("default", "clean", "classic")
    assert DEFAULT_CAPTURE_SOUND == "default"

    base = sounds_dir()
    for kind in SOUND_KINDS:
        assert resolve_sound_file(kind, "clean", "default") == base / "clean" / f"{kind}.wav"
        assert resolve_sound_file(kind, "classic", "default") == base / f"{kind}.wav"

    # Capture override: clean pack + classic capture
    assert resolve_sound_file("move", "clean", "classic") == base / "clean" / "move.wav"
    assert resolve_sound_file("capture", "clean", "classic") == base / "capture.wav"

    # Capture override: classic pack + clean capture
    assert resolve_sound_file("move", "classic", "clean") == base / "move.wav"
    assert resolve_sound_file("capture", "classic", "clean") == base / "clean" / "capture.wav"

    # Invalid values fall back cleanly to defaults
    assert resolve_sound_file("move", "unknown_pack", "bad_mode") == base / "clean" / "move.wav"


def test_sound_player_pack_switching_and_cache_isolation(tmp_path):
    base = sounds_dir()
    sp = SoundPlayer(enabled=True, volume=0.75, sound_pack="clean", capture_sound="default")
    sp._cache_dir = tmp_path
    sp._file_cache.clear()

    assert sp.sound_pack == "clean"
    assert sp.capture_sound == "default"
    assert sp._sounds["move"].path == base / "clean" / "move.wav"
    assert sp._sounds["capture"].path == base / "clean" / "capture.wav"

    clean_move_wav = sp._get_wav_path("move")
    assert clean_move_wav is not None
    assert clean_move_wav.parent.name == "clean"
    assert clean_move_wav.name == "move_75.wav"

    # Switch to classic pack: cached sounds & disk cache path must update immediately
    sp.set_sound_pack("classic")
    assert sp.sound_pack == "classic"
    assert sp._sounds["move"].path == base / "move.wav"
    assert sp._sounds["capture"].path == base / "capture.wav"

    classic_move_wav = sp._get_wav_path("move")
    assert classic_move_wav is not None
    assert classic_move_wav.parent.name == "classic"
    assert classic_move_wav.name == "move_75.wav"
    assert classic_move_wav != clean_move_wav
    assert classic_move_wav.read_bytes() != clean_move_wav.read_bytes()

    # Override capture sound back to clean while staying on classic pack
    sp.set_capture_sound("clean")
    assert sp.capture_sound == "clean"
    assert sp._sounds["move"].path == base / "move.wav"
    assert sp._sounds["capture"].path == base / "clean" / "capture.wav"
    cap_wav = sp._get_wav_path("capture")
    assert cap_wav is not None
    assert cap_wav.parent.name == "clean"
    assert cap_wav.name == "capture_75.wav"

    # Switch back to clean pack + classic capture
    sp.set_sound_pack("clean")
    sp.set_capture_sound("classic")
    assert sp._sounds["move"].path == base / "clean" / "move.wav"
    assert sp._sounds["capture"].path == base / "capture.wav"
    cap_classic_wav = sp._get_wav_path("capture")
    assert cap_classic_wav is not None
    assert cap_classic_wav.parent.name == "classic"
    assert cap_classic_wav.name == "capture_75.wav"
    assert cap_classic_wav.read_bytes() != cap_wav.read_bytes()

    # Changing volume prunes stale WAVs inside pack cache subdirectories
    sp.set_volume(0.9)
    assert not clean_move_wav.exists()
    assert not classic_move_wav.exists()


def test_sound_and_config_remain_qt_free():
    root = app_root()
    for rel in ("foxy/sound.py", "foxy/config.py"):
        path = root / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt"))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith(("PySide6", "PyQt"))


# ---------------------------------------------------------------------------
# 3. Settings persistence & legacy SQLite compatibility
# ---------------------------------------------------------------------------
def test_settings_sqlite_roundtrip_and_legacy_defaults(tmp_path):
    st = Storage(tmp_path / "settings.db")

    # Fresh defaults
    fresh = Settings.load(st)
    assert fresh.sound_pack == "clean"
    assert fresh.capture_sound == "default"

    # Save custom audio pack settings and reload
    fresh.sound_pack = "classic"
    fresh.capture_sound = "clean"
    fresh.save(st)

    reloaded = Settings.load(st)
    assert reloaded.sound_pack == "classic"
    assert reloaded.capture_sound == "clean"

    # Old settings dict lacking sound_pack / capture_sound loads cleanly
    legacy_payload = {
        "preset": "rapida",
        "sound_enabled": True,
        "sound_volume": 0.65,
        "language": "en",
    }
    st.save_settings_dict(legacy_payload)
    migrated = Settings.load(st)
    assert migrated.preset == "rapida"
    assert migrated.sound_volume == pytest.approx(0.65)
    assert migrated.sound_pack == DEFAULT_SOUND_PACK
    assert migrated.capture_sound == DEFAULT_CAPTURE_SOUND

    # Invalid / non-string values are sanitized in __post_init__
    sanitized = Settings(sound_pack="bogus", capture_sound=123)  # type: ignore[arg-type]
    assert sanitized.sound_pack == DEFAULT_SOUND_PACK
    assert sanitized.capture_sound == DEFAULT_CAPTURE_SOUND


# ---------------------------------------------------------------------------
# 4. SettingsDialog audio pack controls, enable sync, preview & apply_to
# ---------------------------------------------------------------------------
def test_settings_dialog_audio_pack_controls(app, monkeypatch):
    from foxy.ui.settings_dialog import SettingsDialog

    s = Settings(
        sound_enabled=True,
        sound_volume=0.7,
        sound_pack="classic",
        capture_sound="clean",
    )
    dlg = SettingsDialog(s)
    try:
        assert dlg.height() <= 680
        assert dlg.sound_chk_lbl.wordWrap() is True
        assert dlg.sound_chk_lbl.text() != ""
        assert dlg.sound_pack_cb.currentData() == "classic"
        assert dlg.capture_sound_cb.currentData() == "clean"
        assert dlg.sound_pack_cb.isEnabled() is True
        assert dlg.capture_sound_cb.isEnabled() is True
        assert dlg.test_move_btn.isEnabled() is True
        assert dlg.test_capture_btn.isEnabled() is True

        # Disabling sound disables all audio controls including pack/capture/test
        dlg.sound_chk.setChecked(False)
        assert dlg.volume_slider.isEnabled() is False
        assert dlg.sound_pack_cb.isEnabled() is False
        assert dlg.capture_sound_cb.isEnabled() is False
        assert dlg.test_move_btn.isEnabled() is False
        assert dlg.test_capture_btn.isEnabled() is False

        # Re-enabling sound re-enables them
        dlg.sound_chk.setChecked(True)
        assert dlg.sound_pack_cb.isEnabled() is True
        assert dlg.capture_sound_cb.isEnabled() is True
        assert dlg.test_move_btn.isEnabled() is True
        assert dlg.test_capture_btn.isEnabled() is True

        # Verify preview buttons invoke SoundPlayer with currently selected options
        played: list[tuple[str, str, str, float]] = []

        def _fake_play(self: SoundPlayer, kind: str) -> None:
            played.append((kind, self.sound_pack, self.capture_sound, self.volume))

        monkeypatch.setattr(SoundPlayer, "play", _fake_play)

        dlg.sound_pack_cb.setCurrentIndex(dlg.sound_pack_cb.findData("clean"))
        dlg.capture_sound_cb.setCurrentIndex(dlg.capture_sound_cb.findData("classic"))
        dlg.volume_slider.setValue(60)
        dlg.test_move_btn.click()
        dlg.test_capture_btn.click()

        assert played == [
            ("move", "clean", "classic", pytest.approx(0.6)),
            ("capture", "clean", "classic", pytest.approx(0.6)),
        ]

        # Apply updates to Settings object
        target = Settings()
        dlg.apply_to(target)
        assert target.sound_pack == "clean"
        assert target.capture_sound == "classic"
        assert target.sound_volume == pytest.approx(0.6)
        assert target.sound_enabled is True
    finally:
        dlg.close()
