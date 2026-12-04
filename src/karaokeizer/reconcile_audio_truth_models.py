"""Reconcile targeted ASR evidence from a third model into an adjudication ledger."""

from __future__ import annotations

import argparse
import copy
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from .adjudicate_audio_truth_queue import stitch_texts
from .audio_truth import consensus_disposition, sha256


def reconcile(
    adjudication: dict,
    queue: dict,
    results: list[dict],
    queue_hash: str,
    suspicious_tracks: set[int] | None = None,
) -> dict:
    """Return a new ledger; never mutate or silently discard the source ledger."""

    suspicious_tracks = suspicious_tracks or set()
    expected = {job["id"]: job for job in queue["jobs"]}
    completed: dict[str, dict] = {}
    for result in results:
        job = result.get("job", {})
        job_id = job.get("id")
        if job_id not in expected or job != expected[job_id]:
            raise ValueError(f"result does not match escalation queue job: {job_id}")
        if result.get("queue_sha256") != queue_hash:
            raise ValueError(f"stale escalation result queue binding: {job_id}")
        completed[job_id] = result

    jobs_by_region: dict[tuple[int, int], list[dict]] = defaultdict(list)
    results_by_region: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for job in expected.values():
        jobs_by_region[(int(job["track"]), int(job["region_index"]))].append(job)
    for job_id, result in completed.items():
        job = expected[job_id]
        results_by_region[(int(job["track"]), int(job["region_index"]))].append(result)

    regions = []
    for source in adjudication["regions"]:
        region = copy.deepcopy(source)
        key = (int(region["track"]), int(region["region_index"]))
        queued = jobs_by_region.get(key, [])
        if not queued:
            regions.append(region)
            continue

        finished = results_by_region.get(key, [])
        region["escalation_jobs_expected"] = len(queued)
        region["escalation_jobs_completed"] = len(finished)
        if len(finished) != len(queued):
            region["status"] = "escalation_incomplete"
            region["resolved"] = False
            region["required_action"] = "complete_hash_bound_escalation_queue"
            regions.append(region)
            continue

        readings = dict(region.get("model_readings", {}))
        by_model: dict[str, list[dict]] = defaultdict(list)
        for result in finished:
            by_model[result["job"]["model"]].append(result)
        for model, items in by_model.items():
            ordered = sorted(items, key=lambda item: int(item["job"]["window_index"]))
            readings[model] = stitch_texts([item.get("text", "") for item in ordered])

        candidates = [
            {
                "name": model,
                "identity": {"backend": "openai-whisper", "model": model},
                "words": [] if not text else [(region["start"], region["end"], text)],
            }
            for model, text in sorted(readings.items())
        ]
        disposition = consensus_disposition(
            {"start": region["start"], "end": region["end"]},
            candidates,
            minimum_support=2,
            max_disagreement=0.5,
        )
        if key[0] in suspicious_tracks:
            disposition["raw_asr_status"] = disposition["status"]
            disposition["status"] = "suspected_asr_hallucination_on_nonlexical_track"
            disposition["required_action"] = (
                "acoustic_vocal_classification_or_bounded_listening_review"
            )
        disposition.update({
            "track": key[0],
            "region_index": key[1],
            "model_readings": readings,
            "jobs_completed": int(region.get("jobs_completed", 0)) + len(finished),
            "jobs_expected": int(region.get("jobs_expected", 0)) + len(queued),
            "escalation_jobs_completed": len(finished),
            "escalation_jobs_expected": len(queued),
        })
        regions.append(disposition)

    missing = sorted(set(expected) - set(completed))
    counts: dict[str, int] = {}
    for region in regions:
        counts[region["status"]] = counts.get(region["status"], 0) + 1
    return {
        "schema": "karaoke-audio-truth-reconciliation/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "source_adjudication_sha256": adjudication.get("source_sha256"),
        "escalation_queue_sha256": queue_hash,
        "escalation_jobs_expected": len(expected),
        "escalation_jobs_completed": len(completed),
        "missing_job_ids": missing,
        "regions": regions,
        "status_counts": counts,
        "pass": not missing and not regions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adjudication", required=True, type=Path)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--results-dir", required=True, type=Path)
    parser.add_argument("--audio-truth-ledger", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    adjudication = json.loads(args.adjudication.read_text(encoding="utf-8"))
    adjudication["source_sha256"] = sha256(args.adjudication)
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
    ledger = reconcile(adjudication, queue, results, queue_hash, suspicious_tracks)
    ledger["source_adjudication"] = str(args.adjudication.resolve())
    ledger["audio_truth_ledger"] = str(args.audio_truth_ledger.resolve())
    ledger["audio_truth_ledger_sha256"] = sha256(args.audio_truth_ledger)
    ledger["suspicious_tracks"] = sorted(suspicious_tracks)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "jobs_completed": ledger["escalation_jobs_completed"],
        "jobs_expected": ledger["escalation_jobs_expected"],
        "status_counts": ledger["status_counts"],
        "pass": ledger["pass"],
    }))
    return 0 if not ledger["missing_job_ids"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
