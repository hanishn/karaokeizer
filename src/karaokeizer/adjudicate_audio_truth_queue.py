"""Adjudicate completed targeted-ASR jobs without treating model silence as clearance."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import consensus_disposition, sha256, tokens


def stitch_texts(texts: list[str]) -> str:
    """Join overlapping-window readings while removing their token overlap."""

    merged: list[str] = []
    for text in texts:
        incoming = tokens(text)
        if not incoming:
            continue
        overlap = 0
        for size in range(min(len(merged), len(incoming)), 0, -1):
            if merged[-size:] == incoming[:size]:
                overlap = size
                break
        merged.extend(incoming[overlap:])
    return " ".join(merged)


def adjudicate(
    queue: dict,
    results: list[dict],
    queue_hash: str,
    suspicious_tracks: set[int] | None = None,
) -> dict:
    suspicious_tracks = suspicious_tracks or set()
    expected = {job["id"]: job for job in queue["jobs"]}
    completed = {}
    for result in results:
        job = result.get("job", {})
        job_id = job.get("id")
        if job_id not in expected or job != expected[job_id]:
            raise ValueError(f"result does not match queue job: {job_id}")
        if result.get("queue_sha256") != queue_hash:
            raise ValueError(f"stale result queue binding: {job_id}")
        completed[job_id] = result
    grouped: dict[tuple[int, int], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for job_id, result in completed.items():
        job = expected[job_id]
        grouped[(int(job["track"]), int(job["region_index"]))][job["model"]].append(result)
    regions = []
    for (track, region_index), model_results in sorted(grouped.items()):
        source_jobs = [
            job for job in expected.values()
            if int(job["track"]) == track and int(job["region_index"]) == region_index
        ]
        start = min(float(job["start"]) for job in source_jobs)
        end = max(float(job["end"]) for job in source_jobs)
        candidates = []
        model_readings = {}
        for model, items in sorted(model_results.items()):
            ordered = sorted(items, key=lambda item: int(item["job"]["window_index"]))
            text = stitch_texts([item.get("text", "") for item in ordered])
            model_readings[model] = text
            candidates.append({
                "name": model,
                "identity": {"backend": "openai-whisper", "model": model},
                "words": [] if not text else [(start, end, text)],
            })
        disposition = consensus_disposition(
            {"start": start, "end": end}, candidates, minimum_support=2, max_disagreement=0.5,
        )
        if track in suspicious_tracks:
            disposition["raw_asr_status"] = disposition["status"]
            disposition["status"] = "suspected_asr_hallucination_on_nonlexical_track"
            disposition["required_action"] = "acoustic_vocal_classification_or_bounded_listening_review"
        disposition.update({
            "track": track,
            "region_index": region_index,
            "model_readings": model_readings,
            "jobs_completed": sum(len(items) for items in model_results.values()),
            "jobs_expected": len(source_jobs),
        })
        regions.append(disposition)
    missing = sorted(set(expected) - set(completed))
    counts: dict[str, int] = {}
    for region in regions:
        counts[region["status"]] = counts.get(region["status"], 0) + 1
    return {
        "schema": "karaoke-audio-truth-adjudication/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "queue_sha256": queue_hash,
        "jobs_expected": len(expected),
        "jobs_completed": len(completed),
        "missing_job_ids": missing,
        "regions": regions,
        "status_counts": counts,
        "unresolved_regions": len(regions),
        "pass": not missing and not regions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--results-dir", required=True, type=Path)
    parser.add_argument("--audio-truth-ledger", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    queue = json.loads(args.queue.read_text(encoding="utf-8"))
    queue_hash = sha256(args.queue)
    results = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((args.results_dir / "jobs").glob("*.json"))
    ]
    truth = json.loads(args.audio_truth_ledger.read_text(encoding="utf-8"))
    suspicious_tracks = {
        int(track["track"])
        for track in truth.get("tracks", [])
        if not track.get("transcript_quality", {}).get("pass", True)
    }
    ledger = adjudicate(queue, results, queue_hash, suspicious_tracks)
    ledger["audio_truth_ledger"] = str(args.audio_truth_ledger.resolve())
    ledger["audio_truth_ledger_sha256"] = sha256(args.audio_truth_ledger)
    ledger["suspicious_tracks"] = sorted(suspicious_tracks)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "jobs_completed": ledger["jobs_completed"],
        "jobs_expected": ledger["jobs_expected"],
        "regions": len(ledger["regions"]),
        "status_counts": ledger["status_counts"],
        "pass": ledger["pass"],
    }))
    return 0 if ledger["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
