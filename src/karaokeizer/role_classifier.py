"""Classify time-varying musical roles inside separated harmonic stems.

This baseline backend uses transparent MIR features already shipped with
Karaokeizer.  Its output is explicitly provisional: a later Basic Pitch or
Essentia backend can emit the same timeline schema with stronger note evidence.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import librosa
import numpy as np

SCHEMA = "karaokeizer-role-timeline/v1"
HARMONIC_STEMS = ("guitar", "piano", "other")


def _bounded(value: float) -> float:
    return round(float(np.clip(value, 0.0, 1.0)), 4)


def classify_audio(path: Path, *, window_seconds: float = 2.0, hop_seconds: float = 0.5) -> list[dict]:
    """Return overlapping lead/chords/rest evidence windows for one stem."""
    audio, sample_rate = librosa.load(path, sr=22_050, mono=True)
    frame_length, frame_hop = 2048, 512
    rms = librosa.feature.rms(y=audio, frame_length=frame_length, hop_length=frame_hop)[0]
    harmonic = librosa.effects.harmonic(audio)
    chroma = librosa.feature.chroma_cqt(y=harmonic, sr=sample_rate, hop_length=frame_hop)
    onset = librosa.onset.onset_strength(y=audio, sr=sample_rate, hop_length=frame_hop)
    times = librosa.frames_to_time(np.arange(rms.size), sr=sample_rate, hop_length=frame_hop)
    if not rms.size:
        return []
    # A relative peak floor works for sustained passages; quantile-derived
    # floors incorrectly classify a steady held note as silence.
    energy_floor = max(1e-6, float(np.max(rms)) * 0.015)
    onset_scale = max(float(np.quantile(onset, 0.95)), 1e-9)
    duration = len(audio) / sample_rate
    windows = []
    start = 0.0
    while start < duration:
        end = min(duration, start + window_seconds)
        indices = np.flatnonzero((times >= start) & (times < end))
        if not indices.size:
            start += hop_seconds
            continue
        energy = float(np.mean(rms[indices]))
        if energy < energy_floor:
            role, lead_score, chord_score, confidence = "rest", 0.0, 0.0, 1.0 - energy / max(energy_floor, 1e-9)
            active_classes = 0.0
        else:
            local = chroma[:, indices]
            relative = local / np.maximum(np.max(local, axis=0, keepdims=True), 1e-9)
            active_classes = float(np.mean(np.sum(relative >= 0.55, axis=0)))
            chord_score = _bounded((active_classes - 1.35) / 2.65)
            melodic_focus = _bounded((2.6 - active_classes) / 1.8)
            attack_score = _bounded(float(np.mean(onset[indices])) / onset_scale)
            lead_score = _bounded(0.75 * melodic_focus + 0.25 * attack_score)
            margin = abs(lead_score - chord_score)
            role = "mixed" if margin < 0.12 else "lead" if lead_score > chord_score else "chords"
            confidence = _bounded(0.45 + 0.55 * margin)
        windows.append(
            {
                "start": round(start, 3), "end": round(end, 3), "role": role,
                "confidence": _bounded(confidence), "lead_score": _bounded(lead_score),
                "chord_score": _bounded(chord_score), "mean_active_pitch_classes": round(active_classes, 3),
            }
        )
        start += hop_seconds
    return windows


def summarize(windows: list[dict]) -> dict:
    active = [row for row in windows if row["role"] != "rest"]
    counts = {role: sum(row["role"] == role for row in active) for role in ("lead", "chords", "mixed")}
    dominant = max(counts, key=counts.get) if active else "rest"
    return {"dominant_role": dominant, "active_windows": len(active), "role_windows": counts}


def classify_manifest(manifest_path: Path, output_path: Path) -> dict:
    root = manifest_path.resolve().parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tracks = []
    for track in manifest["tracks"]:
        stems = []
        by_name = {stem["name"]: stem for stem in track["stems"]}
        for name in HARMONIC_STEMS:
            if name not in by_name:
                continue
            path = (root / by_name[name]["file"]).resolve(strict=True)
            if not path.is_relative_to(root):
                raise ValueError("stem path escapes manifest root")
            timeline = classify_audio(path)
            stems.append({"stem": name, "summary": summarize(timeline), "timeline": timeline})
        tracks.append({"number": track["number"], "title": track["title"], "stems": stems})
    result = {
        "schema": SCHEMA, "created_utc": datetime.now(UTC).isoformat(),
        "backend": "librosa-chroma-baseline/v1", "status": "provisional_requires_listening_review",
        "tracks": tracks,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    classify_manifest(args.manifest, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
