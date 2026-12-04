"""Quarantine malformed timed words before any transcript may reach rendering."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .apply_audio_truth_remediation import words_to_segments
from .remediate_karaoke_regions import normalize_stats, write_json_atomic


def score(word: dict) -> tuple[float, float]:
    return float(word.get("probability") or 0), float(word["end"]) - float(word["start"])


def sanitize_words(document: dict) -> tuple[list[dict], list[dict]]:
    candidates = []
    rejected = []
    for segment_index, segment in enumerate(document.get("segments", [])):
        for word_index, raw in enumerate(segment.get("words") or []):
            word = dict(raw)
            token = str(word.get("text", "")).strip()
            normalized_token = re.sub(r"[^a-z0-9']", "", token.casefold())
            if any(ord(character) > 127 for character in token):
                rejected.append({"segment": segment_index, "word": word_index, "reason": "unexpected_script_word", "text": token})
                continue
            if len(normalized_token) > 40 or re.search(r"(.)\1{9,}", normalized_token):
                rejected.append({"segment": segment_index, "word": word_index, "reason": "probable_hallucination_token", "text": token})
                continue
            try:
                start, end = float(word["start"]), float(word["end"])
            except (KeyError, TypeError, ValueError):
                rejected.append({"segment": segment_index, "word": word_index, "reason": "invalid_timing"})
                continue
            word["start"], word["end"] = start, end
            if end - start <= 0.02:
                rejected.append({**word, "segment": segment_index, "word": word_index, "reason": "collapsed_word"})
                continue
            candidates.append(word)
    candidates.sort(key=lambda item: (float(item["start"]), float(item["end"])))
    deduplicated = []
    for word in candidates:
        if deduplicated and abs(float(word["start"]) - float(deduplicated[-1]["start"])) <= 0.02:
            if score(word) > score(deduplicated[-1]):
                rejected.append({**deduplicated.pop(), "reason": "duplicate_word_start"})
                deduplicated.append(word)
            else:
                rejected.append({**word, "reason": "duplicate_word_start"})
            continue
        deduplicated.append(word)
    accepted = []
    for word in deduplicated:
        if accepted and float(accepted[-1]["end"]) - float(word["start"]) > 0.12:
            if score(word) > score(accepted[-1]):
                rejected.append({**accepted.pop(), "reason": "material_word_overlap"})
                accepted.append(word)
            else:
                rejected.append({**word, "reason": "material_word_overlap"})
            continue
        accepted.append(word)
    return accepted, rejected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.output_dir.exists() and any(args.output_dir.glob("*.whisper.json")):
        parser.error("output directory already contains transcript candidates")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    reports = []
    for source in sorted(args.transcripts.glob("*.whisper.json")):
        document = json.loads(source.read_text(encoding="utf-8"))
        accepted, rejected = sanitize_words(document)
        document["segments"] = words_to_segments(accepted)
        normalize_stats(document)
        document.setdefault("audio_truth_sanitization", []).append({
            "created_utc": datetime.now(UTC).isoformat(),
            "accepted_words": len(accepted),
            "rejected_words": len(rejected),
        })
        write_json_atomic(args.output_dir / source.name, document)
        reports.append({
            "file": source.name,
            "accepted_words": len(accepted),
            "rejected_words": len(rejected),
            "rejections": rejected,
        })
    for auxiliary in args.transcripts.iterdir():
        if auxiliary.is_file() and not auxiliary.name.endswith(".whisper.json"):
            shutil.copy2(auxiliary, args.output_dir / auxiliary.name)
    summary = {
        "schema": "karaoke-audio-truth-sanitization/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "files": len(reports),
        "accepted_words": sum(item["accepted_words"] for item in reports),
        "rejected_words": sum(item["rejected_words"] for item in reports),
        "reports": reports,
    }
    write_json_atomic(args.output_dir / "sanitization-summary.json", summary)
    print(json.dumps({
        "output": str(args.output_dir),
        "files": summary["files"],
        "accepted_words": summary["accepted_words"],
        "rejected_words": summary["rejected_words"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
