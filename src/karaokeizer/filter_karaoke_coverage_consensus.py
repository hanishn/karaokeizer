"""Keep uncovered-vocal regions only when transcript candidates contain words there.

The acoustic coverage detector intentionally over-reports held vowels, breaths,
and stem leakage.  This second-stage gate prevents those regions from being sent
to Whisper as though they necessarily contained missing lyrics.
"""

from __future__ import annotations

import argparse
import json
import re
from copy import deepcopy
from pathlib import Path

from .compare_karaoke_transcripts import edit_distance


def timed_words(document: dict) -> list[tuple[float, float, str]]:
    words: list[tuple[float, float, str]] = []
    for segment in document.get("segments", []):
        for word in segment.get("words") or []:
            text = str(word.get("text") or word.get("word") or "").strip()
            try:
                start, end = float(word["start"]), float(word["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if text and end > start:
                words.append((start, end, text))
    return words


def classify_regions(
    regions: list[dict], candidate_words: list[list[tuple[float, float, str]]],
    minimum_support: int, padding: float, max_disagreement: float = 0.5,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Classify every acoustic gap without silently clearing shared ASR omissions."""

    retained: list[dict] = []
    unresolved: list[dict] = []
    evidence: list[dict] = []
    for region in regions:
        start, end = float(region["start"]), float(region["end"])
        readings = []
        for words in candidate_words:
            text = " ".join(text for left, right, text in words if left < end and right > start)
            if text:
                readings.append(text)
        tokenized = [re.findall(r"[a-z0-9']+", reading.casefold()) for reading in readings]
        pair_disagreements = [
            edit_distance(tokenized[left], tokenized[right]) / max(1, len(tokenized[left]), len(tokenized[right]))
            for left in range(len(tokenized)) for right in range(left + 1, len(tokenized))
        ]
        agreement = minimum_support == 1 or any(score <= max_disagreement for score in pair_disagreements)
        evidence.append({
            "start": start, "end": end, "support": len(readings), "readings": readings,
            "pair_disagreements": [round(score, 4) for score in pair_disagreements],
            "agreement": agreement,
        })
        if len(readings) >= minimum_support and agreement:
            retained.append({
                "start": max(0.0, start - padding),
                "end": end + padding,
                "reason": "candidate-supported-uncovered-vocal-activity",
                "action": "retranscribe",
            })
        else:
            unresolved.append({
                "start": start,
                "end": end,
                "reason": "acoustic-vocal-gap-not-cleared-by-candidate-silence",
                "required_action": "targeted_transcription_or_reviewed_dismissal",
                "support": len(readings),
                "candidate_text_disagreement": bool(readings) and not agreement,
            })
    return retained, unresolved, evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage-ledger", required=True, type=Path)
    parser.add_argument("--candidate-dir", required=True, action="append", type=Path)
    parser.add_argument("--minimum-support", type=int, default=2)
    parser.add_argument("--padding", type=float, default=0.8)
    parser.add_argument("--max-disagreement", type=float, default=0.5)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.minimum_support < 1:
        parser.error("--minimum-support must be at least 1")
    if len(args.candidate_dir) < args.minimum_support:
        parser.error("candidate directory count is below --minimum-support")

    source = json.loads(args.coverage_ledger.read_text(encoding="utf-8"))
    result = deepcopy(source)
    total = 0
    unresolved_total = 0
    for track in result["tracks"]:
        filename = f"{int(track['track']):02d} - {track['title']}.whisper.json"
        candidate_words = []
        for directory in args.candidate_dir:
            path = directory / filename
            candidate_words.append(
                timed_words(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else []
            )
        retained, unresolved, evidence = classify_regions(
            track.get("alignment", {}).get("uncovered_vocal_regions", []),
            candidate_words, args.minimum_support, args.padding, args.max_disagreement,
        )
        track["remediation_regions"] = retained
        track["unresolved_vocal_regions"] = unresolved
        track["candidate_word_evidence"] = evidence
        total += len(retained)
        unresolved_total += len(unresolved)
    result["purpose"] = "consensus-supported-uncovered-vocal-remediation"
    result["candidate_directories"] = [str(path.resolve()) for path in args.candidate_dir]
    result["minimum_support"] = args.minimum_support
    result["unresolved_regions"] = unresolved_total
    result["pass"] = total == 0 and unresolved_total == 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "regions": total, "unresolved": unresolved_total, "pass": result["pass"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
