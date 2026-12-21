"""Generate crisp wooden chess sound effects via ElevenLabs Sound Effects API.

Usage:
    python scripts/generate_wood_sounds.py

Reads ``ELEVENLABS_API_KEY`` from the environment (or a local ``.env`` file at
the repository root). Never hardcode API keys in source files.
"""
from __future__ import annotations

import array
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
SOUNDS_DIR = ROOT / "assets" / "sounds"
API_URL = "https://api.elevenlabs.io/v1/sound-generation"

# Try highest-quality raw PCM first; fall back to lower PCM rates if tier-gated.
PCM_FORMATS: tuple[tuple[str, int], ...] = (
    ("pcm_44100", 44100),
    ("pcm_22050", 22050),
    ("pcm_16000", 16000),
)

SILENCE_DB = -42.0
TARGET_PEAK_DB = -2.0


@dataclass(frozen=True)
class SoundSpec:
    name: str
    prompt: str
    request_duration: float
    min_duration: float
    max_duration: float
    prompt_influence: float = 0.55


SOUND_SPECS: tuple[SoundSpec, ...] = (
    SoundSpec(
        name="move",
        prompt=(
            "Single wooden chess piece placed gently and crisply on a solid wood "
            "chessboard, dry studio close-mic foley, clean wooden tap, no background noise"
        ),
        request_duration=0.5,
        min_duration=0.15,
        max_duration=0.35,
        prompt_influence=0.6,
    ),
    SoundSpec(
        name="capture",
        prompt=(
            "Crisp wooden chess piece capture clack on a solid wood chessboard, "
            "sharp firm wood-on-wood impact, dry studio close-mic foley, no background noise"
        ),
        request_duration=0.5,
        min_duration=0.15,
        max_duration=0.40,
        prompt_influence=0.6,
    ),
    SoundSpec(
        name="castle",
        prompt=(
            "Quick double wooden chess piece placement tap-tap on a solid wood "
            "chessboard, two rapid crisp wooden taps, dry studio foley, no background noise"
        ),
        request_duration=0.6,
        min_duration=0.20,
        max_duration=0.45,
        prompt_influence=0.6,
    ),
    SoundSpec(
        name="check",
        prompt=(
            "Sharp resonant wooden chess tap with a subtle tense click for chess check, "
            "crisp dry studio foley, no background noise"
        ),
        request_duration=0.5,
        min_duration=0.15,
        max_duration=0.42,
        prompt_influence=0.6,
    ),
    SoundSpec(
        name="promote",
        prompt=(
            "Crisp wooden chess piece placement followed immediately by a short subtle "
            "warm chime for pawn promotion, clean dry studio sound, no background noise"
        ),
        request_duration=0.6,
        min_duration=0.20,
        max_duration=0.45,
        prompt_influence=0.55,
    ),
    SoundSpec(
        name="game_end",
        prompt=(
            "Dignified short wooden chessboard thud with a subtle soft concluding warm "
            "tone, clean dry studio sound, no background noise"
        ),
        request_duration=0.8,
        min_duration=0.25,
        max_duration=0.70,
        prompt_influence=0.55,
    ),
)


def load_api_key() -> str:
    """Return ELEVENLABS_API_KEY from os.environ or ROOT/.env."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if key:
        return key
    env_path = ROOT / ".env"
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == "ELEVENLABS_API_KEY":
                val = v.strip().strip('"').strip("'")
                if val:
                    return val
    return ""


def call_elevenlabs_pcm(
    api_key: str,
    spec: SoundSpec,
    preferred_format: Optional[tuple[str, int]] = None,
) -> tuple[bytes, int, str]:
    """Call ElevenLabs Sound Effects API and return (raw_pcm_bytes, sample_rate, fmt)."""
    formats = [preferred_format] if preferred_format else list(PCM_FORMATS)
    if preferred_format:
        for item in PCM_FORMATS:
            if item != preferred_format:
                formats.append(item)

    payload = json.dumps(
        {
            "text": spec.prompt,
            "duration_seconds": spec.request_duration,
            "prompt_influence": spec.prompt_influence,
        }
    ).encode("utf-8")

    last_error: Optional[str] = None
    for fmt, sample_rate in formats:
        url = f"{API_URL}?{urllib.parse.urlencode({'output_format': fmt})}"
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/octet-stream",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                if not data:
                    raise RuntimeError(f"Empty response for format {fmt}")
                return data, sample_rate, fmt
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            last_error = f"HTTP {exc.code} ({fmt}): {body}"
            # Retry lower PCM rate only on format/tier/validation errors
            if exc.code in (400, 403, 422):
                continue
            raise RuntimeError(last_error) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error calling ElevenLabs: {exc}") from exc

    raise RuntimeError(last_error or "All ElevenLabs PCM output formats failed")


def process_pcm(
    raw_pcm: bytes,
    sample_rate: int,
    min_duration: float,
    max_duration: float,
) -> array.array:
    """Clean, trim (< -42 dB), duration-clamp, and normalize (~ -2 dB) 16-bit PCM."""
    # Ensure even byte length for 16-bit signed samples
    if len(raw_pcm) % 2:
        raw_pcm = raw_pcm[:-1]
    samples = array.array("h")
    samples.frombytes(raw_pcm)
    if sys.byteorder != "little":
        samples.byteswap()

    n = len(samples)
    if n == 0:
        raise ValueError("Received 0 PCM samples")

    # 1. Remove DC offset
    mean = sum(samples) / n
    floats = [s - mean for s in samples]

    # 2. Trim leading and trailing silence below SILENCE_DB relative to full scale
    threshold = 32767.0 * (10.0 ** (SILENCE_DB / 20.0))
    first = 0
    while first < n and abs(floats[first]) < threshold:
        first += 1
    last = n - 1
    while last > first and abs(floats[last]) < threshold:
        last -= 1

    if first >= last:
        # Signal was very quiet; fall back to relative threshold (-36 dB of peak)
        peak = max(abs(x) for x in floats)
        if peak <= 0.0:
            raise ValueError("PCM waveform is completely silent")
        rel_thresh = peak * (10.0 ** (-36.0 / 20.0))
        first = 0
        while first < n and abs(floats[first]) < rel_thresh:
            first += 1
        last = n - 1
        while last > first and abs(floats[last]) < rel_thresh:
            last -= 1

    pre_roll = int(sample_rate * 0.003)   # 3 ms before attack
    post_roll = int(sample_rate * 0.018)  # 18 ms after tail
    start = max(0, first - pre_roll)
    end = min(n, last + 1 + post_roll)
    trimmed = floats[start:end]

    # 3. Clamp to max_duration with smooth cosine fade-out
    max_samples = int(round(sample_rate * max_duration))
    if len(trimmed) > max_samples:
        trimmed = trimmed[:max_samples]
        fade_len = min(int(sample_rate * 0.030), len(trimmed) // 3)
        for i in range(fade_len):
            idx = len(trimmed) - fade_len + i
            gain = 0.5 * (1.0 + math.cos(math.pi * (i + 1) / fade_len))
            trimmed[idx] *= gain
    else:
        # Short de-click fade-in (1.5 ms) and fade-out (8 ms)
        fade_in = min(int(sample_rate * 0.0015), len(trimmed) // 8)
        for i in range(fade_in):
            trimmed[i] *= (i / max(1, fade_in))
        fade_out = min(int(sample_rate * 0.008), len(trimmed) // 4)
        for i in range(fade_out):
            idx = len(trimmed) - fade_out + i
            gain = 0.5 * (1.0 + math.cos(math.pi * (i + 1) / fade_out))
            trimmed[idx] *= gain

    # 4. Pad to min_duration if shorter
    min_samples = int(round(sample_rate * min_duration))
    if len(trimmed) < min_samples:
        trimmed.extend([0.0] * (min_samples - len(trimmed)))

    # 5. Normalize peak to TARGET_PEAK_DB (~ -2 dB)
    peak = max(abs(x) for x in trimmed)
    if peak <= 0.0:
        raise ValueError("Processed waveform is silent")
    target_peak = 32767.0 * (10.0 ** (TARGET_PEAK_DB / 20.0))
    scale = target_peak / peak

    out = array.array(
        "h",
        (max(-32768, min(32767, int(round(x * scale)))) for x in trimmed),
    )
    return out


def write_wav(path: Path, samples: array.array, sample_rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = array.array("h", samples)
    if sys.byteorder != "little":
        buf.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(buf.tobytes())


def main() -> int:
    api_key = load_api_key()
    if not api_key:
        print(
            "ERROR: ELEVENLABS_API_KEY not found in environment or .env",
            file=sys.stderr,
        )
        return 1

    preferred_fmt: Optional[tuple[str, int]] = None
    for spec in SOUND_SPECS:
        print(f"Generating {spec.name}.wav ...", flush=True)
        raw_pcm, sample_rate, fmt = call_elevenlabs_pcm(
            api_key, spec, preferred_format=preferred_fmt
        )
        preferred_fmt = (fmt, sample_rate)
        processed = process_pcm(
            raw_pcm,
            sample_rate=sample_rate,
            min_duration=spec.min_duration,
            max_duration=spec.max_duration,
        )
        out_path = SOUNDS_DIR / f"{spec.name}.wav"
        write_wav(out_path, processed, sample_rate)
        dur = len(processed) / sample_rate
        peak = max(abs(s) for s in processed)
        peak_db = 20.0 * math.log10(peak / 32767.0) if peak > 0 else -99.0
        print(
            f"  -> {out_path.name}: {dur:.3f}s, {sample_rate}Hz ({fmt}), "
            f"{out_path.stat().st_size} bytes, peak={peak_db:.2f} dB"
        )

    print("All 6 wooden chess sounds generated successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
