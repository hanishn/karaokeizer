"""Apply only quality-gated audio-truth proposals to a quarantined transcript candidate."""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256
from .remediate_karaoke_regions import normalize_stats, write_json_atomic


def flatten_words(document: dict) -> list[dict]:
    return [dict(word) for segment in document.get("segments", []) for word in segment.get("words", [])]


def words_to_segments(words: list[dict], max_gap: float = 1.2) -> list[dict]:
    """Rebuild stable lyric segments without changing any word timing."""

    groups: list[list[dict]] = []
    for word in sorted(words, key=lambda item: (float(item["start"]), float(item["end"]))):
        if groups and float(word["start"]) - float(groups[-1][-1]["end"]) <= max_gap:
            groups[-1].append(word)
        else:
            groups.append([word])
    return [{
        "start": float(group[0]["start"]),
        "end": float(group[-1]["end"]),
        "text": " ".join(str(word["text"]).strip() for word in group),
        "words": group,
    } for group in groups]


def apply_proposal(document: dict, proposal: dict) -> dict:
    start, end = float(proposal["start"]), float(proposal["end"])
    retained = [
        word for word in flatten_words(document)
        if float(word["end"]) <= start or float(word["start"]) >= end
    ]
    replacements = [dict(word) for word in proposal["replacement_words"]]
    if any(float(word["end"]) <= float(word["start"]) for word in replacements):
        raise ValueError("replacement contains non-positive word duration")
    if any(float(word["start"]) < start - 0.2 or float(word["end"]) > end + 0.2 for word in replacements):
        raise ValueError("replacement word escapes proposal region")
    merged = sorted(retained + replacements, key=lambda item: (float(item["start"]), float(item["end"])))
    for left, right in zip(merged, merged[1:], strict=False):
        if float(right["start"]) < float(left["end"]) - 0.08:
            raise ValueError("merged transcript contains material word overlap")
    document["segments"] = words_to_segments(merged)
    normalize_stats(document)
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposals", required=True, type=Path)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    proposal_document = json.loads(args.proposals.read_text(encoding="utf-8"))
    if proposal_document.get("schema") != "karaoke-audio-truth-remediation-proposals/v1":
        parser.error("unexpected proposal schema")
    if args.output_dir.exists() and any(args.output_dir.glob("*.whisper.json")):
        parser.error("output directory already contains transcript candidates")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for source in args.transcripts.glob("*.whisper.json"):
        shutil.copy2(source, args.output_dir / source.name)
    applied = []
    for proposal in proposal_document["proposals"]:
        if proposal.get("status") != "ready_for_candidate_merge":
            continue
        source = Path(proposal["source_transcript"])
        if sha256(source) != proposal["source_transcript_sha256"]:
            raise ValueError(f"stale source transcript for track {proposal['track']}")
        destination = args.output_dir / source.name
        document = json.loads(destination.read_text(encoding="utf-8"))
        apply_proposal(document, proposal)
        document.setdefault("audio_truth_remediation", []).append({
            "created_utc": datetime.now(UTC).isoformat(),
            "proposal_ledger": str(args.proposals.resolve()),
            "proposal_ledger_sha256": sha256(args.proposals),
            "region_index": proposal["region_index"],
            "start": proposal["start"],
            "end": proposal["end"],
            "selected_model": proposal["selected_model"],
        })
        write_json_atomic(destination, document)
        applied.append({"track": proposal["track"], "region_index": proposal["region_index"]})
    summary = {
        "schema": "karaoke-audio-truth-remediation-run/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "proposal_ledger": str(args.proposals.resolve()),
        "proposal_ledger_sha256": sha256(args.proposals),
        "applied": applied,
        "applied_count": len(applied),
    }
    write_json_atomic(args.output_dir / "audio-truth-remediation-summary.json", summary)
    print(json.dumps({"output": str(args.output_dir), "applied": len(applied)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
