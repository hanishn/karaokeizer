"""Create a hash-bound, resumable targeted-ASR work queue from an audio-truth ledger."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256


def build_queue(ledger: dict, manifest: dict, stem_root: Path, models: list[str]) -> dict:
    tracks = {int(track["number"]): track for track in manifest["tracks"]}
    jobs = []
    for truth_track in ledger.get("tracks", []):
        number = int(truth_track["track"])
        track = tracks[number]
        vocal = (stem_root / track["vocal_stem"]).resolve(strict=True)
        if not vocal.is_relative_to(stem_root):
            raise ValueError(f"vocal stem escapes root for track {number}")
        expected_hash = truth_track.get("evidence", {}).get("vocal_sha256")
        actual_hash = sha256(vocal)
        if expected_hash and expected_hash != actual_hash:
            raise ValueError(f"stale vocal evidence for track {number}")
        for region_index, region in enumerate(truth_track.get("regions", []), 1):
            for window_index, window in enumerate(region.get("target_windows", []), 1):
                for model in models:
                    job_id = (
                        f"t{number:02d}-r{region_index:03d}-w{window_index:02d}-"
                        f"{model.replace('.', '-') }"
                    )
                    jobs.append({
                        "id": job_id,
                        "track": number,
                        "title": track["title"],
                        "region_index": region_index,
                        "window_index": window_index,
                        "start": window["start"],
                        "end": window["end"],
                        "model": model,
                        "vocal_path": str(vocal),
                        "vocal_sha256": actual_hash,
                        "status": "pending",
                    })
    return {
        "schema": "karaoke-audio-truth-queue/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "policy": {
            "condition_on_previous_text": False,
            "word_timestamps": True,
            "temperature": 0,
            "immutable_job_ids": True,
        },
        "models": models,
        "jobs": jobs,
        "job_count": len(jobs),
        "completed_jobs": 0,
        "pass": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio-truth-ledger", required=True, type=Path)
    parser.add_argument("--album-manifest", required=True, type=Path)
    parser.add_argument("--stem-root", required=True, type=Path)
    parser.add_argument("--models", default="base.en,small.en")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    ledger = json.loads(args.audio_truth_ledger.read_text(encoding="utf-8"))
    manifest = json.loads(args.album_manifest.read_text(encoding="utf-8"))
    if ledger.get("schema") != "karaoke-audio-truth/v1":
        parser.error("unexpected audio-truth ledger schema")
    if ledger.get("coverage_ledger_sha256") is None:
        parser.error("audio-truth ledger is not hash-bound to coverage evidence")
    models = [model.strip() for model in args.models.split(",") if model.strip()]
    if len(set(models)) < 2:
        parser.error("at least two different model names are required")
    stem_root = args.stem_root.resolve(strict=True)
    queue = build_queue(ledger, manifest, stem_root, models)
    queue["audio_truth_ledger"] = str(args.audio_truth_ledger.resolve())
    queue["audio_truth_ledger_sha256"] = sha256(args.audio_truth_ledger)
    queue["album_manifest"] = str(args.album_manifest.resolve())
    queue["album_manifest_sha256"] = sha256(args.album_manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "jobs": queue["job_count"], "models": models}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
