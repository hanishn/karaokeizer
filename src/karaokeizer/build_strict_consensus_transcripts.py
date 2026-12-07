"""Build a conservative transcript baseline from the strongest full-track model.

The audio-truth loop previously patched disputed regions into the initial draft.
That could retain weak draft hallucinations and insert low-confidence agreement
from smaller models.  This stage starts from the pinned large-v3-turbo full
transcript and applies only independently supported, high-confidence proposals.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .apply_audio_truth_remediation import apply_proposal, words_to_segments
from .audio_truth import sha256
from .remediate_karaoke_regions import normalize_stats, write_json_atomic
from .sanitize_audio_truth_transcripts import sanitize_words

SCHEMA = "karaokeizer-strict-transcript-consensus/v1"


def proposal_is_strict(proposal: dict[str, Any], *, minimum_probability: float = 0.55) -> bool:
    return (
        proposal.get("status") == "ready_for_candidate_merge"
        and proposal.get("quality", {}).get("pass") is True
        and int(proposal.get("exact_independent_support") or 0) >= 2
        and float(proposal.get("selected_mean_word_probability") or 0.0) >= minimum_probability
    )


def build_consensus(
    primary_dir: Path,
    proposal_path: Path,
    output_dir: Path,
    report_path: Path,
    *,
    minimum_probability: float = 0.55,
) -> dict[str, Any]:
    primary_dir = primary_dir.resolve(strict=True)
    proposal_path = proposal_path.resolve(strict=True)
    proposal_document = json.loads(proposal_path.read_text(encoding="utf-8"))
    if proposal_document.get("schema") != "karaoke-audio-truth-remediation-proposals/v1":
        raise ValueError("unexpected proposal schema")
    sources = sorted(primary_dir.glob("*.whisper.json"))
    if not sources:
        raise ValueError(f"no primary transcripts in {primary_dir}")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"consensus output is not empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    source_rows: dict[int, dict[str, Any]] = {}
    for source in sources:
        document = json.loads(source.read_text(encoding="utf-8"))
        track = int(document["track"])
        destination = output_dir / source.name
        accepted, rejected = sanitize_words(document)
        document["segments"] = words_to_segments(accepted)
        normalize_stats(document)
        document.setdefault("strict_consensus_sanitization", []).append({
            "schema": SCHEMA,
            "accepted_words": len(accepted),
            "rejected_words": len(rejected),
        })
        write_json_atomic(destination, document)
        source_rows[track] = {
            "track": track,
            "title": document.get("title"),
            "primary": str(source),
            "primary_sha256": sha256(source),
            "output": str(destination.resolve()),
            "sanitized_word_rejections": len(rejected),
            "applied_regions": [],
            "rejected_regions": [],
        }
    for proposal in proposal_document.get("proposals", []):
        track = int(proposal["track"])
        if track not in source_rows:
            raise ValueError(f"proposal track {track} has no primary transcript")
        source_evidence = Path(str(proposal["source_transcript"])).resolve(strict=True)
        if sha256(source_evidence) != proposal["source_transcript_sha256"]:
            raise ValueError(f"stale proposal source evidence for track {track}")
        summary = {
            "region_index": proposal.get("region_index"),
            "start": proposal.get("start"),
            "end": proposal.get("end"),
            "selected_model": proposal.get("selected_model"),
            "exact_independent_support": proposal.get("exact_independent_support"),
            "selected_mean_word_probability": proposal.get("selected_mean_word_probability"),
        }
        row = source_rows[track]
        if not proposal_is_strict(proposal, minimum_probability=minimum_probability):
            row["rejected_regions"].append(summary)
            continue
        destination = Path(row["output"])
        document = json.loads(destination.read_text(encoding="utf-8"))
        apply_proposal(document, proposal)
        document.setdefault("strict_consensus", []).append({
            "schema": SCHEMA,
            "proposal_ledger": str(proposal_path),
            "proposal_ledger_sha256": sha256(proposal_path),
            **summary,
        })
        write_json_atomic(destination, document)
        row["applied_regions"].append(summary)
    for row in source_rows.values():
        row["output_sha256"] = sha256(Path(row["output"]))
        row["pass"] = True
    report = {
        "schema": SCHEMA,
        "primary_directory": str(primary_dir),
        "proposal_ledger": str(proposal_path),
        "proposal_ledger_sha256": sha256(proposal_path),
        "minimum_probability": minimum_probability,
        "tracks": [source_rows[number] for number in sorted(source_rows)],
        "summary": {
            "tracks": len(source_rows),
            "applied_regions": sum(len(row["applied_regions"]) for row in source_rows.values()),
            "rejected_regions": sum(len(row["rejected_regions"]) for row in source_rows.values()),
        },
        "pass": all(bool(row["pass"]) for row in source_rows.values()),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary-dir", required=True, type=Path)
    parser.add_argument("--proposals", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--minimum-probability", type=float, default=0.55)
    args = parser.parse_args()
    try:
        report = build_consensus(
            args.primary_dir,
            args.proposals,
            args.output_dir,
            args.report,
            minimum_probability=args.minimum_probability,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps({"report": str(args.report.resolve()), **report["summary"], "pass": report["pass"]}))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
