"""Transcribe a separated monophonic bass stem into timed note events."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import librosa
import numpy as np
from scipy.ndimage import median_filter

SCHEMA = "karaokeizer-bass-transcription/v1"


def detect_bass_onsets(audio: np.ndarray, sample_rate: int, hop_length: int) -> np.ndarray:
    """Detect repeated bass attacks, including same-pitch eighth/sixteenth notes.

    Librosa's general-purpose defaults intentionally suppress weaker nearby
    attacks.  That is useful for beat tracking but destructive for bass-note
    transcription: repeated notes at one pitch collapse into a false sustain.
    The shorter peak window and lower adaptive threshold retain those attacks
    while the 6-frame wait prevents sub-70 ms duplicate triggers.
    """
    onset_envelope = librosa.onset.onset_strength(
        y=audio,
        sr=sample_rate,
        hop_length=hop_length,
        n_fft=1024,
    )
    onset_frames = librosa.onset.onset_detect(
        onset_envelope=onset_envelope,
        sr=sample_rate,
        hop_length=hop_length,
        backtrack=True,
        units="frames",
        pre_max=3,
        post_max=3,
        pre_avg=12,
        post_avg=12,
        delta=0.03,
        wait=6,
    )
    return librosa.frames_to_time(onset_frames, sr=sample_rate, hop_length=hop_length)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def midi_name(midi: int) -> str:
    """Return an ASCII scientific-pitch name without loading librosa's notation stack."""
    pitch_classes = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return f"{pitch_classes[midi % 12]}{midi // 12 - 1}"


def _events_from_frames(
    midi: np.ndarray,
    voiced: np.ndarray,
    confidence: np.ndarray,
    times: np.ndarray,
    frame_seconds: float,
    onsets: np.ndarray,
) -> list[dict]:
    """Collapse stable pitch frames while respecting detected attacks."""
    events: list[dict] = []
    start: int | None = None
    current: int | None = None
    onset_frames = {int(np.argmin(np.abs(times - onset))) for onset in onsets}

    def finish(end: int) -> None:
        nonlocal start, current
        if start is None or current is None:
            return
        duration = (end - start) * frame_seconds
        if duration >= 0.075:
            score = float(np.median(confidence[start:end]))
            events.append(
                {
                    "start": round(float(times[start]), 6),
                    "end": round(float(times[end - 1] + frame_seconds), 6),
                    "midi": current,
                    "note": midi_name(current),
                    "confidence": round(score, 4),
                }
            )
        start = current = None

    for index, value in enumerate(midi):
        valid = bool(voiced[index]) and np.isfinite(value)
        pitch = int(round(float(value))) if valid else None
        attack = index in onset_frames and start is not None and index - start >= 2
        if not valid:
            finish(index)
        elif start is None:
            start, current = index, pitch
        elif pitch != current or attack:
            finish(index)
            start, current = index, pitch
    finish(len(midi))

    # Merge detector flicker that returns to the same note after a tiny gap.
    merged: list[dict] = []
    for event in events:
        gap = event["start"] - merged[-1]["end"] if merged else 0.0
        if merged and event["midi"] == merged[-1]["midi"] and 0 < gap <= 0.055:
            merged[-1]["end"] = event["end"]
            merged[-1]["confidence"] = round((merged[-1]["confidence"] + event["confidence"]) / 2, 4)
        else:
            merged.append(event)
    return merged


def transcribe_bass(path: Path, *, sample_rate: int = 22050, hop_length: int = 256) -> dict:
    """Analyze one separated bass stem with bounded, reproducible parameters."""
    audio, sample_rate = librosa.load(path, sr=sample_rate, mono=True)
    # A long, filtered synth bass can defeat pYIN's voiced-state model even
    # when its fundamental is musically obvious. YIN plus an energy/stability
    # gate is both substantially faster and more reliable for separated bass.
    frame_length = 4096
    f0 = librosa.yin(
        audio,
        fmin=librosa.note_to_hz("B0"),
        fmax=librosa.note_to_hz("C5"),
        sr=sample_rate,
        frame_length=frame_length,
        hop_length=hop_length,
        trough_threshold=0.15,
    )
    rms = librosa.feature.rms(y=audio, frame_length=frame_length, hop_length=hop_length)[0]
    size = min(len(f0), len(rms))
    f0, rms = f0[:size], rms[:size]
    positive = rms[rms > 0]
    floor = float(np.percentile(positive, 35)) if len(positive) else 0.0
    ceiling = float(np.percentile(positive, 90)) if len(positive) else 1.0
    midi = librosa.hz_to_midi(f0)
    finite = np.isfinite(midi)
    smoothed = midi.copy()
    if finite.any():
        replacement = float(np.nanmedian(midi))
        smoothed = median_filter(np.where(finite, midi, replacement), size=7, mode="nearest")
        smoothed[~finite] = np.nan
    voiced = finite & (rms >= floor) & (smoothed >= 23) & (smoothed <= 60)
    stability = np.exp(-np.abs(midi - smoothed))
    energy = np.clip((rms - floor) / max(1e-9, ceiling - floor), 0.0, 1.0)
    confidence = np.clip(0.45 + 0.55 * (0.65 * stability + 0.35 * energy), 0.0, 1.0)
    times = librosa.frames_to_time(np.arange(size), sr=sample_rate, hop_length=hop_length)
    onsets = detect_bass_onsets(audio, sample_rate, hop_length)
    events = _events_from_frames(
        smoothed,
        voiced,
        np.nan_to_num(confidence, nan=0.0),
        times,
        hop_length / sample_rate,
        onsets,
    )
    return {
        "schema": SCHEMA,
        "created_utc": datetime.now(UTC).isoformat(),
        "source": {"file": path.name, "sha256": sha256(path)},
        "backend": "librosa.yin+energy+bass-onset/v2",
        "parameters": {
            "sample_rate": sample_rate,
            "hop_length": hop_length,
            "frame_length": frame_length,
            "fmin": "B0",
            "fmax": "C5",
            "yin_trough_threshold": 0.15,
            "rms_floor_percentile": 35,
            "onset_delta": 0.03,
            "onset_wait_frames": 6,
        },
        "duration_seconds": round(len(audio) / sample_rate, 6),
        "notes": events,
        "summary": {
            "note_count": len(events),
            "min_midi": min((event["midi"] for event in events), default=None),
            "max_midi": max((event["midi"] for event in events), default=None),
            "mean_confidence": round(float(np.mean([event["confidence"] for event in events])), 4) if events else 0.0,
        },
        "status": "provisional_requires_listening_review",
    }


def transcribe_album(manifest_path: Path, output_dir: Path) -> list[dict]:
    """Transcribe every separated bass stem named by a multistem manifest."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != "karaokeizer-multistem/v1":
        raise ValueError("unsupported multistem manifest schema")
    output_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    for track in manifest["tracks"]:
        track_started = time.perf_counter()
        stem = next((item for item in track["stems"] if item["name"] == "bass"), None)
        if stem is None:
            raise ValueError(f"track {track['number']} has no bass stem")
        document = transcribe_bass(manifest_path.parent / stem["file"])
        document["track_number"] = track["number"]
        document["track_title"] = track["title"]
        document["processing_seconds"] = round(time.perf_counter() - track_started, 3)
        output = output_dir / f"{track['number']:02d}-bass.json"
        output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        summaries.append({"track": track["number"], "title": track["title"], **document["summary"]})
    return summaries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bass-stem", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--album-manifest", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.album_manifest or args.output_dir:
        if not args.album_manifest or not args.output_dir or args.bass_stem or args.output:
            parser.error("album mode requires --album-manifest and --output-dir only")
        print(json.dumps(transcribe_album(args.album_manifest, args.output_dir), indent=2))
        return 0
    if not args.bass_stem or not args.output:
        parser.error("single-track mode requires --bass-stem and --output")
    result = transcribe_bass(args.bass_stem)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
