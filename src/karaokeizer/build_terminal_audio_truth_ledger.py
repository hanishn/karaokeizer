"""Close exhausted acoustic regions with explicit cross-architecture evidence.

This stage never invents lyric text. A region closes only after the normal
Whisper ensemble and an independent Wav2Vec2 CTC lane have both completed,
no lyric proposal passed the quality gate, and CTC does not corroborate any
Whisper lexical hypothesis. The original acoustic regions remain preserved in
the ledger as terminal dispositions for auditability.
"""

from __future__ import annotations

import argparse
import copy
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from .adjudicate_audio_truth_queue import stitch_texts
from .audio_truth import normalized_distance, sha256


def load_ctc_results(directories: list[Path]) -> dict[tuple[int, int], str]:
    grouped: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for directory in directories:
        summary_path = directory / "run-summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        expected_hash = summary["queue_sha256"]
        for path in sorted((directory / "jobs").glob("*.json")):
            result = json.loads(path.read_text(encoding="utf-8"))
            if result.get("queue_sha256") != expected_hash:
                raise ValueError(f"stale CTC result: {path}")
            identity = result.get("decode_identity", {})
            if identity.get("backend") != "torchaudio-wav2vec2-ctc":
                raise ValueError(f"result is not from the independent CTC backend: {path}")
            job = result["job"]
            grouped[(int(job["track"]), int(job["region_index"]))].append(result)
    readings = {}
    for key, items in grouped.items():
        ordered = sorted(items, key=lambda item: int(item["job"]["window_index"]))
        readings[key] = stitch_texts([str(item.get("text") or "") for item in ordered])
    return readings


def cross_architecture_support(ctc_text: str, whisper_readings: dict[str, str]) -> list[dict]:
    if not ctc_text.strip():
        return []
    support = []
    for model, text in whisper_readings.items():
        if not str(text).strip():
            continue
        distance = normalized_distance(ctc_text, str(text))
        if distance <= 0.5:
            support.append({"model": model, "distance": round(distance, 4), "text": text})
    return support


def build_terminal_ledger(
    coverage: dict,
    reconciliation: dict,
    proposals: dict,
    ctc_readings: dict[tuple[int, int], str],
) -> dict:
    proposal_by_region = {
        (int(item["track"]), int(item["region_index"])): item
        for item in proposals.get("proposals", [])
    }
    dispositions_by_track: dict[int, list[dict]] = defaultdict(list)
    unresolved_by_track: dict[int, list[dict]] = defaultdict(list)
    for region in reconciliation.get("regions", []):
        key = (int(region["track"]), int(region["region_index"]))
        whisper = dict(region.get("model_readings", {}))
        ctc_present = key in ctc_readings
        ctc_text = ctc_readings.get(key, "")
        support = cross_architecture_support(ctc_text, whisper)
        proposal = proposal_by_region.get(key)
        ready = bool(proposal and proposal.get("status") == "ready_for_candidate_merge")
        whisper_models = len(whisper)
        reasons = []
        if whisper_models < 3:
            reasons.append("fewer_than_three_whisper_models")
        if not ctc_present:
            reasons.append("missing_ctc_result")
        if ready:
            reasons.append("quality_gated_lyric_proposal_exists")
        if support:
            reasons.append("cross_architecture_lexical_support")
        closed = not reasons
        disposition = {
            "track": key[0],
            "region_index": key[1],
            "start": region["start"],
            "end": region["end"],
            "source_status": region.get("status"),
            "status": "closed_no_reproducible_lyric_evidence" if closed else "unresolved",
            "whisper_models_observed": whisper_models,
            "whisper_readings": whisper,
            "ctc_reading": ctc_text,
            "cross_architecture_support": support,
            "proposal_status": proposal.get("status") if proposal else "none",
            "closure_rule": (
                "three_or_more_whisper_models_plus_ctc; no passing proposal; "
                "no cross-architecture lexical corroboration"
            ),
            "failures": reasons,
            "resolved": closed,
        }
        dispositions_by_track[key[0]].append(disposition)
        if not closed:
            unresolved_by_track[key[0]].append(disposition)

    result = copy.deepcopy(coverage)
    total_unresolved = 0
    total_closed = 0
    for track in result.get("tracks", []):
        number = int(track["track"])
        dispositions = dispositions_by_track.get(number, [])
        unresolved = unresolved_by_track.get(number, [])
        track["original_remediation_regions"] = track.get("remediation_regions", [])
        track["terminal_dispositions"] = dispositions
        track["unresolved_vocal_regions"] = unresolved
        if not unresolved:
            track["remediation_regions"] = []
        total_closed += sum(item["resolved"] for item in dispositions)
        total_unresolved += len(unresolved)
    result.update({
        "created_utc": datetime.now(UTC).isoformat(),
        "purpose": "terminal-cross-architecture-audio-truth-disposition",
        "closed_regions": total_closed,
        "unresolved_regions": total_unresolved,
        "pass": total_unresolved == 0 and total_closed == len(reconciliation.get("regions", [])),
    })
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage-ledger", required=True, type=Path)
    parser.add_argument("--reconciliation", required=True, type=Path)
    parser.add_argument("--proposals", required=True, type=Path)
    parser.add_argument("--ctc-results-dir", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    coverage = json.loads(args.coverage_ledger.read_text(encoding="utf-8"))
    reconciliation = json.loads(args.reconciliation.read_text(encoding="utf-8"))
    proposals = json.loads(args.proposals.read_text(encoding="utf-8"))
    result = build_terminal_ledger(
        coverage, reconciliation, proposals, load_ctc_results(args.ctc_results_dir),
    )
    result["evidence"] = {
        "coverage_ledger": str(args.coverage_ledger.resolve()),
        "coverage_ledger_sha256": sha256(args.coverage_ledger),
        "reconciliation": str(args.reconciliation.resolve()),
        "reconciliation_sha256": sha256(args.reconciliation),
        "proposals": str(args.proposals.resolve()),
        "proposals_sha256": sha256(args.proposals),
        "ctc_result_directories": [str(path.resolve()) for path in args.ctc_results_dir],
        "ctc_run_summary_sha256": [sha256(path / "run-summary.json") for path in args.ctc_results_dir],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "closed_regions": result["closed_regions"],
        "unresolved_regions": result["unresolved_regions"],
        "pass": result["pass"],
    }))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
