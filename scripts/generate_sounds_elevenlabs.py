#!/usr/bin/env python3
"""Generate clean, studio-dry wooden chess sound effects via ElevenLabs API.

Reads ``ELEVENLABS_API_KEY`` strictly from the environment (never hardcoded or
printed). Writes post-processed 16-bit mono 44.1 kHz WAV files to
``assets/sounds/clean/{kind}.wav`` while leaving legacy ``assets/sounds/*.wav``
completely untouched.
"""
from __future__ import annotations

import argparse
import io
import math
import os
import sys
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import requests
from scipy import signal

TARGET_SR = 44100
TARGET_PEAK_DBFS = -1.5
TARGET_PEAK_LINEAR = 0.84  # ~ -1.5 dBFS (0.84 * 32767)
API_URL = "https://api.elevenlabs.io/v1/sound-generation"
MODELS_TO_TRY = ("eleven_text_to_sound_v3", "eleven_text_to_sound_v2")
FORMATS_TO_TRY = ("wav_44100", "pcm_44100")


@dataclass(frozen=True)
class SoundSpec:
    kind: str
    prompt: str
    duration_seconds: float
    prompt_influence: float
    min_duration: float
    max_duration: float
    fade_out_ms: float = 35.0
    target_peak_linear: float = TARGET_PEAK_LINEAR


SOUND_SPECS: tuple[SoundSpec, ...] = (
    SoundSpec(
        kind="move",
        prompt=(
            "Soft gentle warm wooden chess piece set down lightly onto a solid "
            "walnut wooden chessboard, subtle mellow hollow wood tap, intimate "
            "dry close-mic studio foley, zero background noise, no harsh click, "
            "no reverb"
        ),
        duration_seconds=0.5,
        prompt_influence=0.82,
        min_duration=0.14,
        max_duration=0.25,
        fade_out_ms=35.0,
        target_peak_linear=0.45,
    ),
    SoundSpec(
        kind="capture",
        prompt=(
            "Crisp solid wooden chess piece knocking and replacing another "
            "wooden piece on a hardwood chessboard, sharp clean double-wood "
            "clack impact, dry studio close-mic foley, no hiss, no reverb"
        ),
        duration_seconds=0.55,
        prompt_influence=0.80,
        min_duration=0.22,
        max_duration=0.38,
        fade_out_ms=35.0,
    ),
    SoundSpec(
        kind="castle",
        prompt=(
            "Rapid quick double tap-tap of two wooden chess pieces placed "
            "tightly together on a solid hardwood chessboard, immediate crisp "
            "two-click wooden rhythm, dry studio close-mic foley, zero "
            "background noise"
        ),
        duration_seconds=0.55,
        prompt_influence=0.85,
        min_duration=0.30,
        max_duration=0.45,
        fade_out_ms=35.0,
    ),
    SoundSpec(
        kind="check",
        prompt=(
            "Firm resonant wooden chess piece thud immediately followed by a "
            "distinct crisp wooden knock alert on a solid hardwood chessboard, "
            "two-part dry studio foley, no hiss, no harsh buzz"
        ),
        duration_seconds=0.9,
        prompt_influence=0.82,
        min_duration=0.25,
        max_duration=0.42,
        fade_out_ms=35.0,
    ),
    SoundSpec(
        kind="promote",
        prompt=(
            "Crisp wooden chess piece placement followed by a short subtle "
            "bright warm wooden marimba-like harmonic chime, clean dry studio "
            "sound, zero background noise"
        ),
        duration_seconds=0.65,
        prompt_influence=0.80,
        min_duration=0.32,
        max_duration=0.50,
        fade_out_ms=40.0,
    ),
    SoundSpec(
        kind="game_end",
        prompt=(
            "Clean warm two-note mellow wooden marimba resolution chime, soft "
            "pleasant descending wooden chord ending a chess game, gentle dry "
            "studio recording, zero hiss, no harsh reverb"
        ),
        duration_seconds=1.2,
        prompt_influence=0.82,
        min_duration=0.40,
        max_duration=0.65,
        fade_out_ms=45.0,
    ),
)


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _decode_audio(raw: bytes, output_format: str) -> tuple[np.ndarray, int]:
    """Decode WAV or raw 16-bit PCM bytes into mono float64 samples in [-1, 1]."""
    if raw[:4] == b"RIFF":
        with wave.open(io.BytesIO(raw), "rb") as wf:
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
        if sw == 2:
            data = np.frombuffer(frames, dtype="<i2").astype(np.float64) / 32768.0
        elif sw == 4:
            data = np.frombuffer(frames, dtype="<i4").astype(np.float64) / 2147483648.0
        elif sw == 1:
            data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
        else:
            raise ValueError(f"Unsupported WAV sample width: {sw}")
        if nch > 1:
            data = data.reshape(-1, nch).mean(axis=1)
        return data, sr

    if output_format.startswith("pcm_"):
        sr = int(output_format.split("_", 1)[1])
        # Ensure even byte count for int16
        usable = len(raw) - (len(raw) % 2)
        data = np.frombuffer(raw[:usable], dtype="<i2").astype(np.float64) / 32768.0
        return data, sr

    raise ValueError(
        f"Unexpected audio format (first 16 bytes={raw[:16]!r}, requested={output_format})"
    )


def _resample_to_44100(x: np.ndarray, sr: int) -> np.ndarray:
    if sr == TARGET_SR:
        return x
    g = math.gcd(TARGET_SR, sr)
    return signal.resample_poly(x, TARGET_SR // g, sr // g)


def _spectral_denoise(x: np.ndarray, sr: int) -> np.ndarray:
    """Gentle stationary broadband hiss cleanup via soft STFT Wiener gating."""
    if len(x) < 1024:
        return x
    nperseg = 512
    noverlap = 384
    _, _, Z = signal.stft(x, fs=sr, window="hann", nperseg=nperseg, noverlap=noverlap)
    mag = np.abs(Z)
    psd = mag ** 2

    # Estimate noise floor PSD from the quietest 20% of time frames
    frame_energy = np.mean(psd, axis=0)
    n_quiet = max(2, int(round(len(frame_energy) * 0.20)))
    quiet_idx = np.argsort(frame_energy)[:n_quiet]
    noise_psd = np.median(psd[:, quiet_idx], axis=1, keepdims=True)
    # Protect against zero noise estimate
    noise_psd = np.maximum(noise_psd, 1e-14)

    # Soft Wiener-like spectral gain (over-subtraction alpha=2.2, smooth floor)
    alpha = 2.2
    snr = psd / (noise_psd + 1e-14)
    gain = np.clip((snr - alpha) / (snr + 1e-14), 0.04, 1.0)

    # Light 3-frame temporal smoothing to eliminate musical artifacts
    if gain.shape[1] >= 3:
        kernel = np.array([[0.2, 0.6, 0.2]], dtype=np.float64)
        gain = signal.convolve2d(gain, kernel, mode="same", boundary="symm")

    Z_clean = Z * gain
    _, y = signal.istft(Z_clean, fs=sr, window="hann", nperseg=nperseg, noverlap=noverlap)
    return y[: len(x)]


def _downward_expander(x: np.ndarray, sr: int) -> np.ndarray:
    """Smooth downward expander so quiet tails and silence are dead-quiet."""
    n = len(x)
    if n == 0:
        return x

    peak = float(np.max(np.abs(x)))
    if peak < 1e-9:
        return x

    # Short-window RMS envelope (8 ms)
    win = max(16, int(round(sr * 0.008)))
    sq = x * x
    csum = np.cumsum(np.insert(sq, 0, 0.0))
    # Centered moving RMS
    half = win // 2
    padded = np.pad(sq, (half, win - 1 - half), mode="edge")
    cs = np.cumsum(np.insert(padded, 0, 0.0))
    rms = np.sqrt(np.maximum((cs[win:] - cs[:-win]) / win, 0.0))

    # Smooth envelope with zero-phase lowpass (~35 Hz) to avoid modulation ripple
    sos_env = signal.butter(2, 35.0, btype="lowpass", fs=sr, output="sos")
    if len(rms) > 30:
        env = np.maximum(signal.sosfiltfilt(sos_env, rms), 1e-12)
    else:
        env = np.maximum(rms, 1e-12)

    env_peak = float(np.max(env))
    env_db = 20.0 * np.log10(env / max(env_peak, 1e-12))

    # Below -44 dB (relative to envelope peak), expand smoothly downward (ratio 2.5:1)
    # so gentle secondary taps/chimes remain intact while quiet hiss drops to silence.
    thresh_db = -44.0
    ratio = 2.5
    gain_db = np.zeros_like(env_db)
    below = env_db < thresh_db
    gain_db[below] = (env_db[below] - thresh_db) * (ratio - 1.0)
    gain_db = np.clip(gain_db, -96.0, 0.0)

    gain = np.power(10.0, gain_db / 20.0)
    return x * gain


def _trim_and_fade(x: np.ndarray, sr: int, spec: SoundSpec) -> np.ndarray:
    """Tightly trim leading/trailing silence and apply click-free fades."""
    peak = float(np.max(np.abs(x)))
    if peak < 1e-9:
        raise ValueError(f"Generated audio for {spec.kind!r} is silent!")

    # Compute fast envelope (3 ms) for onset & tail detection
    win = max(8, int(round(sr * 0.003)))
    env = np.sqrt(
        np.convolve(x * x, np.ones(win, dtype=np.float64) / win, mode="same")
    )
    env_peak = float(np.max(env))

    # Leading onset: first sample exceeding -30 dB of peak (or instant amplitude > -26 dB)
    onset_thresh_env = env_peak * (10.0 ** (-30.0 / 20.0))
    onset_thresh_abs = peak * (10.0 ** (-26.0 / 20.0))
    active = np.where((env >= onset_thresh_env) | (np.abs(x) >= onset_thresh_abs))[0]
    if len(active) == 0:
        start_idx = 0
    else:
        lead_samples = int(round(sr * 0.003))  # keep 3 ms before first transient
        start_idx = max(0, int(active[0]) - lead_samples)

    x = x[start_idx:]
    env = env[start_idx:]

    # Trailing end: last sample where envelope is above -46 dB of peak + 25 ms margin
    tail_thresh = env_peak * (10.0 ** (-46.0 / 20.0))
    tail_active = np.where(env >= tail_thresh)[0]
    min_samples = int(round(sr * spec.min_duration))
    max_samples = int(round(sr * spec.max_duration))

    if len(tail_active) > 0:
        natural_end = int(tail_active[-1]) + int(round(sr * 0.025))
    else:
        natural_end = min_samples

    end_idx = max(min_samples, min(natural_end, max_samples))
    if end_idx <= len(x):
        x = x[:end_idx].copy()
    else:
        # Natural sound ended cleanly before min_duration; pad dead silence
        pad = np.zeros(end_idx - len(x), dtype=np.float64)
        x = np.concatenate([x, pad])

    # Apply 2 ms linear/cosine micro fade-in
    fade_in_n = min(len(x) // 4, int(round(sr * 0.002)))
    if fade_in_n > 1:
        t = np.linspace(0.0, math.pi / 2.0, fade_in_n)
        x[:fade_in_n] *= np.sin(t) ** 2

    # Apply smooth cosine fade-out (30-45 ms)
    fade_out_n = min(len(x) // 2, int(round(sr * (spec.fade_out_ms / 1000.0))))
    if fade_out_n > 1:
        t = np.linspace(0.0, math.pi / 2.0, fade_out_n)
        x[-fade_out_n:] *= np.cos(t) ** 2

    # Guarantee exact zero at boundaries
    x[0] = 0.0
    x[-1] = 0.0
    return x


def postprocess_audio(raw: bytes, output_format: str, spec: SoundSpec) -> np.ndarray:
    """Full DSP cleanup pipeline returning int16 mono 44.1 kHz samples."""
    x, sr = _decode_audio(raw, output_format)
    x = _resample_to_44100(x, sr)

    # Remove DC offset
    x = x - np.mean(x)

    # 2nd-order Butterworth high-pass at 90 Hz (zero-phase)
    sos_hp = signal.butter(2, 90.0, btype="highpass", fs=TARGET_SR, output="sos")
    if len(x) > 30:
        x = signal.sosfiltfilt(sos_hp, x)

    # Spectral stationary hiss removal + smooth downward expander
    x = _spectral_denoise(x, TARGET_SR)
    x = _downward_expander(x, TARGET_SR)

    # Tight onset/tail trim + smooth micro fade-in and cosine fade-out
    x = _trim_and_fade(x, TARGET_SR, spec)

    # Normalize peak to spec target
    peak = float(np.max(np.abs(x)))
    if peak < 1e-9:
        raise ValueError(f"Post-processed audio for {spec.kind!r} is silent!")
    x = x * (spec.target_peak_linear / peak)

    pcm = np.round(x * 32767.0).astype(np.int64)
    pcm = np.clip(pcm, -32767, 32767).astype(np.int16)
    return pcm


def write_wav_mono16(path: Path, samples: np.ndarray, sr: int = TARGET_SR) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.astype("<i2").tobytes())


def read_wav_metrics(path: Path) -> dict[str, float]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    if nch > 1:
        samples = samples.reshape(-1, nch).mean(axis=1)
    duration = nframes / float(sr)
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    peak_dbfs = 20.0 * math.log10(max(peak, 1e-12))
    # Trailing noise floor: last 30 ms RMS
    tail_n = max(1, min(len(samples), int(round(sr * 0.030))))
    tail_rms = float(np.sqrt(np.mean(samples[-tail_n:] ** 2)))
    tail_dbfs = 20.0 * math.log10(max(tail_rms, 1e-12))
    clipped = int(np.sum(np.abs(np.frombuffer(raw, dtype="<i2")) >= 32767))
    return {
        "sr": sr,
        "channels": nch,
        "sampwidth": sw,
        "duration_s": duration,
        "peak_dbfs": peak_dbfs,
        "tail_rms_dbfs": tail_dbfs,
        "clipped": clipped,
    }


def call_elevenlabs_sfx(
    api_key: str,
    spec: SoundSpec,
    timeout: float = 60.0,
) -> tuple[bytes, str, str]:
    """Call ElevenLabs Sound Effects API with automatic model/format fallback."""
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "application/octet-stream",
    }
    last_error: Optional[str] = None
    for model_id in MODELS_TO_TRY:
        for output_format in FORMATS_TO_TRY:
            payload = {
                "text": spec.prompt,
                "model_id": model_id,
                "duration_seconds": spec.duration_seconds,
                "prompt_influence": spec.prompt_influence,
            }
            resp = requests.post(
                API_URL,
                params={"output_format": output_format},
                headers=headers,
                json=payload,
                timeout=timeout,
            )
            if resp.status_code == 200 and len(resp.content) > 100:
                return resp.content, model_id, output_format
            # Sanitize error message (never expose api_key)
            detail = resp.text[:300].replace("\n", " ")
            last_error = f"HTTP {resp.status_code} ({model_id}, {output_format}): {detail}"
            # Quota/auth errors won't be fixed by retrying formats/models
            if resp.status_code in (401, 403, 429):
                raise RuntimeError(f"ElevenLabs API rejected request: {last_error}")
    raise RuntimeError(f"All ElevenLabs model/format attempts failed: {last_error}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="Optional subset of sound kinds to generate (e.g. move capture).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=repo_root() / "assets" / "sounds" / "clean",
        help="Output directory for clean WAV files.",
    )
    args = parser.parse_args(argv)

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("ERROR: ELEVENLABS_API_KEY environment variable is not set.", file=sys.stderr)
        return 1

    wanted = set(args.only) if args.only else None
    specs = [s for s in SOUND_SPECS if wanted is None or s.kind in wanted]
    if not specs:
        print("ERROR: No matching sound kinds specified.", file=sys.stderr)
        return 1

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    classic_dir = repo_root() / "assets" / "sounds"

    print(f"Generating {len(specs)} clean wooden chess sounds -> {out_dir}")
    print("-" * 88)
    print(
        f"{'Kind':<10} {'Model':<24} {'Fmt':<10} {'Dur(s)':>7} "
        f"{'Peak(dB)':>9} {'Tail(dB)':>9} {'OldTail':>9} {'Clip':>5}"
    )
    print("-" * 88)

    for spec in specs:
        raw, model_id, fmt = call_elevenlabs_sfx(api_key, spec)
        pcm = postprocess_audio(raw, fmt, spec)
        out_path = out_dir / f"{spec.kind}.wav"
        write_wav_mono16(out_path, pcm, TARGET_SR)

        m = read_wav_metrics(out_path)
        old_path = classic_dir / f"{spec.kind}.wav"
        old_tail = "n/a"
        if old_path.is_file():
            old_m = read_wav_metrics(old_path)
            old_tail = f"{old_m['tail_rms_dbfs']:6.1f}"

        print(
            f"{spec.kind:<10} {model_id:<24} {fmt:<10} {m['duration_s']:7.3f} "
            f"{m['peak_dbfs']:9.2f} {m['tail_rms_dbfs']:9.1f} {old_tail:>9} {m['clipped']:5d}"
        )

    print("-" * 88)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
