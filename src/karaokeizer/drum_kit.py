"""Generate redistributable electronic practice kits without bundled samples."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

SAMPLE_RATE = 44_100
PRESETS = ("808", "909", "707", "neutral")


def _write(path: Path, audio: np.ndarray) -> dict:
    peak = max(float(np.max(np.abs(audio))), 1e-9)
    sf.write(path, np.asarray(audio / peak * 0.88, dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"file": path.name, "sha256": digest}


def _tone(duration: float, start_hz: float, end_hz: float, decay: float, sweep: float = 35) -> np.ndarray:
    time = np.arange(int(duration * SAMPLE_RATE)) / SAMPLE_RATE
    frequency = end_hz + (start_hz - end_hz) * np.exp(-time * sweep)
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    return np.sin(phase) * np.exp(-time / decay)


def _envelope(seconds: float, decay: float) -> np.ndarray:
    time = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return np.exp(-time / decay)


def _high(values: np.ndarray) -> np.ndarray:
    return np.concatenate(([0.0], np.diff(values)))


def _metal(seconds: float, frequencies: tuple[float, ...], decay: float) -> np.ndarray:
    time = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    signal = sum(np.sign(np.sin(2 * np.pi * frequency * time)) for frequency in frequencies)
    return _high(signal / len(frequencies)) * _envelope(seconds, decay)


def _samples(preset: str) -> dict[str, np.ndarray]:
    rng = np.random.default_rng({"808": 808, "909": 909, "707": 707, "neutral": 404}[preset])

    def noise(seconds: float) -> np.ndarray:
        return rng.standard_normal(int(seconds * SAMPLE_RATE))

    if preset == "808":
        kick = _tone(0.7, 170, 45, 0.19)
        snare = 0.7 * _high(noise(0.42)) * _envelope(0.42, 0.12) + 0.3 * _tone(0.42, 210, 165, 0.11)
        hat_decay, open_decay, metal = 0.025, 0.19, (3970, 5290, 6470, 8210)
        toms = ((0.55, 220, 150, 0.18), (0.65, 170, 110, 0.23), (0.8, 125, 72, 0.3))
    elif preset == "909":
        kick = _tone(0.48, 190, 52, 0.13, 48) + 0.16 * _high(noise(0.48)) * _envelope(0.48, 0.008)
        snare = 0.82 * _high(noise(0.34)) * _envelope(0.34, 0.095) + 0.25 * _tone(0.34, 240, 185, 0.07)
        hat_decay, open_decay, metal = 0.032, 0.24, (4100, 5630, 6810, 8430, 9970)
        toms = ((0.44, 250, 170, 0.14), (0.5, 190, 125, 0.17), (0.6, 145, 82, 0.21))
    elif preset == "707":
        kick = 0.8 * _tone(0.38, 135, 61, 0.105, 55) + 0.2 * _high(noise(0.38)) * _envelope(0.38, 0.006)
        gated = _high(noise(0.25)) * (_envelope(0.25, 0.075) > 0.08)
        snare = 0.78 * gated + 0.28 * _tone(0.25, 205, 175, 0.06)
        hat_decay, open_decay, metal = 0.019, 0.135, (4320, 6110, 7330, 9050)
        toms = ((0.34, 235, 165, 0.105), (0.4, 180, 120, 0.13), (0.48, 135, 80, 0.16))
    else:
        kick = _tone(0.5, 155, 50, 0.15) + 0.08 * _high(noise(0.5)) * _envelope(0.5, 0.006)
        snare = 0.72 * _high(noise(0.36)) * _envelope(0.36, 0.105) + 0.28 * _tone(0.36, 220, 175, 0.085)
        hat_decay, open_decay, metal = 0.028, 0.2, (4050, 5520, 7020, 8620)
        toms = ((0.48, 235, 160, 0.15), (0.56, 180, 115, 0.19), (0.68, 132, 76, 0.25))

    hat_closed = 0.7 * _metal(0.12, metal, hat_decay) + 0.3 * _high(noise(0.12)) * _envelope(0.12, hat_decay)
    hat_open = 0.7 * _metal(0.72, metal, open_decay) + 0.3 * _high(noise(0.72)) * _envelope(0.72, open_decay)
    crash = _high(noise(1.5)) * _envelope(1.5, 0.48) + 0.25 * _metal(1.5, metal, 0.55)
    ride = _metal(0.9, metal, 0.28) + 0.2 * _tone(0.9, 690, 690, 0.35)
    return {
        "kick": kick,
        "snare": snare,
        "hi_hat_closed": hat_closed,
        "hi_hat_open": hat_open,
        "crash": crash,
        "ride": ride,
        "tom_high": _tone(*toms[0]),
        "tom_mid": _tone(*toms[1]),
        "tom_low": _tone(*toms[2]),
    }


def generate_kit(output: Path, preset: str = "808") -> Path:
    if preset not in PRESETS:
        raise ValueError(f"unknown drum-kit preset: {preset}")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "karaokeizer-drum-kit/v1",
        "id": preset,
        "name": f"{preset.upper()}-style synthesized" if preset != "neutral" else "Neutral electronic synthesized",
        "license": "CC0-1.0",
        "provenance": "Original deterministic synthesis; no sampled drum-machine recordings.",
        "samples": {},
    }
    for name, audio in _samples(preset).items():
        manifest["samples"][name] = _write(output / f"{name}.wav", audio)
    path = output / "kit.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--preset", choices=PRESETS, default="808")
    args = parser.parse_args()
    generate_kit(args.output_dir, args.preset)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
