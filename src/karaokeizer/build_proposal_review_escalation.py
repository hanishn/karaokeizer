"""Build a high-tier queue for confirmed proposals that failed auto-merge quality gates."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256


def build_queue(source_queue: dict, proposals: dict, model: str) -> dict:
    selected = {
        (int(item["track"]), int(item["region_index"]))
        for item in proposals.get("proposals", [])
        if item.get("status") == "requires_bounded_review"
    }
    jobs = []
    seen = set()
    for source in source_queue["jobs"]:
        key = (int(source["track"]), int(source["region_index"]), int(source["window_index"]))
        if key[:2] not in selected or key in seen:
            continue
        seen.add(key)
        job = {**source, "model": model, "status": "pending"}
        job["id"] = f"t{key[0]:02d}-r{key[1]:03d}-w{key[2]:02d}-{model.replace('.', '-')}"
        jobs.append(job)
    return {
        "schema": "karaoke-audio-truth-queue/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "purpose": "proposal-quality-escalation",
        "policy": {
            "condition_on_previous_text": False,
            "word_timestamps": True,
            "temperature": 0,
            "immutable_job_ids": True,
        },
        "models": [model],
        "selected_region_count": len(selected),
        "jobs": jobs,
        "job_count": len(jobs),
        "completed_jobs": 0,
        "pass": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--proposals", required=True, type=Path)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source_queue = json.loads(args.queue.read_text(encoding="utf-8"))
    proposals = json.loads(args.proposals.read_text(encoding="utf-8"))
    if source_queue.get("schema") != "karaoke-audio-truth-queue/v1":
        parser.error("unexpected source queue schema")
    if proposals.get("schema") != "karaoke-audio-truth-remediation-proposals/v1":
        parser.error("unexpected proposal schema")
    queue = build_queue(source_queue, proposals, args.model)
    queue["source_queue_sha256"] = sha256(args.queue)
    queue["proposal_ledger_sha256"] = sha256(args.proposals)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "regions": queue["selected_region_count"],
        "jobs": queue["job_count"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
