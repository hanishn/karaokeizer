"""Build a high-tier ASR queue only for disputed or untranscribed vocal regions."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256

ESCALATION_STATUSES = {"disputed_transcription", "untranscribed_vocal_activity"}


def build_escalation(
    source_queue: dict,
    adjudication: dict,
    model: str,
    *,
    all_regions: bool = False,
) -> dict:
    selected_regions = {
        (int(region["track"]), int(region["region_index"]))
        for region in adjudication.get("regions", [])
        if all_regions or region.get("status") in ESCALATION_STATUSES
    }
    jobs = []
    seen = set()
    for source in source_queue["jobs"]:
        key = (int(source["track"]), int(source["region_index"]), int(source["window_index"]))
        if key[:2] not in selected_regions or key in seen:
            continue
        seen.add(key)
        job = {**source, "model": model, "status": "pending"}
        job["id"] = f"t{key[0]:02d}-r{key[1]:03d}-w{key[2]:02d}-{model.replace('.', '-')}"
        jobs.append(job)
    return {
        "schema": "karaoke-audio-truth-queue/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "purpose": (
            "terminal-cross-architecture-coverage"
            if all_regions
            else "high-tier-dispute-escalation"
        ),
        "policy": {
            "condition_on_previous_text": False,
            "word_timestamps": True,
            "temperature": 0,
            "immutable_job_ids": True,
        },
        "models": [model],
        "selected_region_count": len(selected_regions),
        "jobs": jobs,
        "job_count": len(jobs),
        "completed_jobs": 0,
        "pass": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--adjudication", required=True, type=Path)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument(
        "--all-regions",
        action="store_true",
        help=(
            "Queue every adjudicated region. Required by the terminal CTC lane, "
            "whose closure rule requires independent evidence for every region."
        ),
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source_queue = json.loads(args.queue.read_text(encoding="utf-8"))
    adjudication = json.loads(args.adjudication.read_text(encoding="utf-8"))
    if source_queue.get("schema") != "karaoke-audio-truth-queue/v1":
        parser.error("unexpected source queue schema")
    if adjudication.get("schema") != "karaoke-audio-truth-adjudication/v1":
        parser.error("unexpected adjudication schema")
    if adjudication.get("queue_sha256") != sha256(args.queue):
        parser.error("adjudication is stale for the supplied source queue")
    queue = build_escalation(
        source_queue,
        adjudication,
        args.model,
        all_regions=args.all_regions,
    )
    queue["source_queue"] = str(args.queue.resolve())
    queue["source_queue_sha256"] = sha256(args.queue)
    queue["source_adjudication"] = str(args.adjudication.resolve())
    queue["source_adjudication_sha256"] = sha256(args.adjudication)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "regions": queue["selected_region_count"],
        "jobs": queue["job_count"],
        "model": args.model,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
