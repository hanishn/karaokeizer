"""Build the lossless residual needed for transparent drum-layer remixing."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

PARTS = ("kick", "snare", "hihat", "toms", "cymbals")


def read_padded(stream: sf.SoundFile, frames: int, channels: int) -> np.ndarray:
    """Read a block and zero-pad a separator's harmless short tail."""
    block = stream.read(frames, dtype="float64", always_2d=True)
    if len(block) == frames:
        return block
    padded = np.zeros((frames, channels), dtype=np.float64)
    padded[: len(block)] = block
    return padded


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_residual(original: Path, parts_dir: Path) -> dict:
    """Write FLOAT WAV residual and prove original == residual + parts."""
    paths = [parts_dir / f"{name}.wav" for name in PARTS]
    with sf.SoundFile(original) as source:
        geometry = (source.samplerate, source.channels, source.frames)
    for path in paths:
        with sf.SoundFile(path) as part:
            if (part.samplerate, part.channels) != geometry[:2]:
                raise ValueError(f"drum-part geometry mismatch: {path.name}")
    residual_path = parts_dir / "residual.wav"
    part_streams = [sf.SoundFile(path) for path in paths]
    try:
        with (
            sf.SoundFile(original) as source,
            sf.SoundFile(
                residual_path, "w", samplerate=source.samplerate, channels=source.channels, subtype="FLOAT"
            ) as destination,
        ):
            while True:
                original_block = source.read(65_536, dtype="float64", always_2d=True)
                if not len(original_block):
                    break
                parts = [read_padded(stream, len(original_block), source.channels) for stream in part_streams]
                residual = original_block - np.sum(parts, axis=0)
                destination.write(residual.astype(np.float32))
    finally:
        for stream in part_streams:
            stream.close()

    # Verify the persisted residual, not the in-memory value used to create it.
    total_error_energy = total_source_energy = peak_error = 0.0
    part_streams = [sf.SoundFile(path) for path in paths]
    try:
        with sf.SoundFile(original) as source, sf.SoundFile(residual_path) as residual_stream:
            while True:
                original_block = source.read(65_536, dtype="float64", always_2d=True)
                if not len(original_block):
                    break
                residual_block = residual_stream.read(len(original_block), dtype="float64", always_2d=True)
                parts = [read_padded(stream, len(original_block), source.channels) for stream in part_streams]
                reconstructed = residual_block + np.sum(parts, axis=0)
                error = original_block - reconstructed
                total_error_energy += float(np.sum(error * error))
                total_source_energy += float(np.sum(original_block * original_block))
                peak_error = max(peak_error, float(np.max(np.abs(error))))
    finally:
        for stream in part_streams:
            stream.close()
    relative_rms = (total_error_energy / max(total_source_energy, 1e-30)) ** 0.5
    report = {
        "schema": "karaokeizer-drum-reconstruction/v1",
        "original": {"file": original.name, "sha256": sha256(original)},
        "parts": {name: {"file": path.name, "sha256": sha256(path)} for name, path in zip(PARTS, paths, strict=True)},
        "residual": {"file": residual_path.name, "sha256": sha256(residual_path)},
        "verification": {"relative_rms_error": relative_rms, "peak_error": peak_error, "pass": relative_rms < 1e-7},
    }
    (parts_dir / "reconstruction.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--parts-dir", required=True, type=Path)
    args = parser.parse_args()
    report = build_residual(args.original, args.parts_dir)
    if not report["verification"]["pass"]:
        raise SystemExit("drum reconstruction verification failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
