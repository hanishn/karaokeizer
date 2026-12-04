"""Build the fail-closed, audio-only lyric evidence ledger.

The vocal waveform is the only source of truth.  ASR output is treated as a
hypothesis about an acoustically detected interval, never as evidence that an
interval is silent.  Every interval therefore receives an explicit disposition
and unresolved intervals block promotion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .compare_karaoke_transcripts import edit_distance, independence_signature
from .filter_karaoke_coverage_consensus import timed_words


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def tokens(text: str) -> list[str]:
    """Normalize an ASR reading for model-independent lexical comparison."""

    return re.findall(r"[a-z0-9']+", text.casefold())


def normalized_distance(left: str, right: str) -> float:
    left_tokens, right_tokens = tokens(left), tokens(right)
    return edit_distance(left_tokens, right_tokens) / max(1, len(left_tokens), len(right_tokens))


def reading_in_region(words: list[tuple[float, float, str]], start: float, end: float) -> str:
    return " ".join(text for left, right, text in words if left < end and right > start).strip()


def target_windows(start: float, end: float, *, width: float = 8.0, overlap: float = 1.5) -> list[dict]:
    """Split a region into deterministic overlapping ASR windows.

    Whisper phrase-boundary omissions are common when a region is decoded as a
    single clip.  Overlap ensures that each internal boundary appears away from
    an edge in at least one pass.
    """

    if width <= 0 or overlap < 0 or overlap >= width:
        raise ValueError("target window width must be positive and exceed overlap")
    if end <= start:
        return []
    windows = []
    cursor = start
    while cursor < end:
        right = min(end, cursor + width)
        windows.append({"start": round(cursor, 3), "end": round(right, 3)})
        if right >= end:
            break
        cursor = right - overlap
    return windows


def transcript_quality(document: dict | None) -> dict:
    """Detect album-scale ASR hallucination patterns without external lyrics."""

    document = document or {}
    raw_words = [
        str(word.get("text") or word.get("word") or "").strip()
        for segment in document.get("segments", [])
        for word in segment.get("words") or []
    ]
    lexical = [token for word in raw_words for token in tokens(word)]
    counts = {token: lexical.count(token) for token in set(lexical)}
    dominant_fraction = max(counts.values(), default=0) / max(1, len(lexical))
    unique_fraction = len(counts) / max(1, len(lexical))
    nonlexical_fraction = (len(raw_words) - len([word for word in raw_words if tokens(word)])) / max(1, len(raw_words))
    probabilities = [
        float(word.get("probability") or 0)
        for segment in document.get("segments", [])
        for word in segment.get("words") or []
    ]
    mean_probability = sum(probabilities) / max(1, len(probabilities))
    failures = []
    if len(lexical) >= 10 and dominant_fraction > 0.35:
        failures.append("dominant_token_repetition")
    if len(lexical) >= 20 and unique_fraction < 0.15:
        failures.append("abnormally_low_lexical_diversity")
    if len(raw_words) >= 10 and nonlexical_fraction > 0.25:
        failures.append("excessive_nonlexical_asr_tokens")
    if 0 < len(lexical) < 50 and mean_probability < 0.60:
        failures.append("sparse_low_confidence_transcript")
    return {
        "raw_words": len(raw_words),
        "lexical_tokens": len(lexical),
        "unique_token_fraction": round(unique_fraction, 4),
        "dominant_token_fraction": round(dominant_fraction, 4),
        "nonlexical_token_fraction": round(nonlexical_fraction, 4),
        "mean_word_probability": round(mean_probability, 4),
        "failures": failures,
        "pass": not failures,
    }


def consensus_disposition(
    region: dict,
    candidates: list[dict],
    *,
    minimum_support: int = 2,
    max_disagreement: float = 0.5,
) -> dict:
    """Classify one acoustic interval without allowing shared ASR silence to clear it."""

    start, end = float(region["start"]), float(region["end"])
    readings = [
        {
            "candidate": candidate["name"],
            "text": reading_in_region(candidate["words"], start, end),
            "identity": candidate.get("identity", {}),
        }
        for candidate in candidates
    ]
    readings = [reading for reading in readings if reading["text"]]
    pairs = []
    for left in range(len(readings)):
        for right in range(left + 1, len(readings)):
            distance = normalized_distance(readings[left]["text"], readings[right]["text"])
            left_signature = independence_signature(readings[left]["identity"])
            right_signature = independence_signature(readings[right]["identity"])
            independent = bool(left_signature and right_signature and left_signature != right_signature)
            pairs.append({
                "left": readings[left]["candidate"],
                "right": readings[right]["candidate"],
                "distance": round(distance, 4),
                "independent": independent,
            })
    agreeing_pairs = [
        pair for pair in pairs
        if pair["independent"] and pair["distance"] <= max_disagreement
    ]
    agreeing_candidates = {
        name for pair in agreeing_pairs for name in (pair["left"], pair["right"])
    }
    if len(agreeing_candidates) >= minimum_support:
        status = "confirmed_missing_lyric"
        required_action = "targeted_retranscription_then_acoustic_alignment"
    elif readings:
        status = "disputed_transcription"
        required_action = "higher_tier_targeted_asr_or_listening_review"
    else:
        status = "untranscribed_vocal_activity"
        required_action = "targeted_asr_required"
    return {
        "start": start,
        "end": end,
        "duration": round(end - start, 3),
        "status": status,
        "required_action": required_action,
        "readings": readings,
        "pairwise_lexical_distance": pairs,
        "acoustic_source": region,
        "target_windows": target_windows(start, end),
        "resolved": False,
    }


def build_audio_truth_ledger(
    coverage: dict,
    candidate_documents: dict[int, list[dict]],
    *,
    minimum_support: int = 2,
    max_disagreement: float = 0.5,
    primary_documents: dict[int, dict] | None = None,
) -> dict:
    """Materialize a complete album ledger from an acoustic coverage ledger."""

    tracks = []
    status_counts: dict[str, int] = {}
    suspicious_tracks = 0
    primary_documents = primary_documents or {}
    for track in coverage.get("tracks", []):
        number = int(track["track"])
        dispositions = [
            consensus_disposition(
                region,
                candidate_documents.get(number, []),
                minimum_support=minimum_support,
                max_disagreement=max_disagreement,
            )
            for region in track.get("alignment", {}).get("uncovered_vocal_regions", [])
        ]
        for item in dispositions:
            status_counts[item["status"]] = status_counts.get(item["status"], 0) + 1
        quality = transcript_quality(primary_documents.get(number))
        if not quality["pass"]:
            suspicious_tracks += 1
        tracks.append({
            "track": number,
            "title": track["title"],
            "acoustic_regions": len(dispositions),
            "regions": dispositions,
            "transcript_quality": quality,
            "pass": not dispositions and quality["pass"],
            "evidence": track.get("evidence", {}),
        })
    unresolved = sum(len(track["regions"]) for track in tracks)
    return {
        "schema": "karaoke-audio-truth/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "policy": {
            "source_of_truth": "isolated_vocal_audio",
            "asr_role": "fallible_hypothesis",
            "shared_asr_silence_clears_acoustic_activity": False,
            "minimum_support": minimum_support,
            "max_lexical_disagreement": max_disagreement,
        },
        "tracks": tracks,
        "status_counts": status_counts,
        "unresolved_regions": unresolved,
        "suspicious_transcript_tracks": suspicious_tracks,
        "pass": unresolved == 0 and suspicious_tracks == 0,
    }


def load_candidates(directories: list[Path], coverage: dict) -> dict[int, list[dict]]:
    result: dict[int, list[dict]] = {}
    for track in coverage.get("tracks", []):
        number, title = int(track["track"]), track["title"]
        filename = f"{number:02d} - {title}.whisper.json"
        for directory in directories:
            path = directory / filename
            if not path.exists():
                continue
            document = json.loads(path.read_text(encoding="utf-8"))
            result.setdefault(number, []).append({
                "name": directory.name,
                "path": str(path.resolve()),
                "sha256": sha256(path),
                "identity": document.get("decode_identity") or document.get("whisper") or {},
                "words": timed_words(document),
            })
    return result


def load_primary_documents(directory: Path, coverage: dict) -> dict[int, dict]:
    documents = {}
    for track in coverage.get("tracks", []):
        number, title = int(track["track"]), track["title"]
        path = directory / f"{number:02d} - {title}.whisper.json"
        if path.exists():
            documents[number] = json.loads(path.read_text(encoding="utf-8"))
    return documents


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage-ledger", required=True, type=Path)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--candidate-dir", required=True, action="append", type=Path)
    parser.add_argument("--minimum-support", type=int, default=2)
    parser.add_argument("--max-disagreement", type=float, default=0.5)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.minimum_support < 2:
        parser.error("audio-truth confirmation requires at least two supporting candidates")
    if len(args.candidate_dir) < args.minimum_support:
        parser.error("candidate directory count is below --minimum-support")
    coverage = json.loads(args.coverage_ledger.read_text(encoding="utf-8"))
    ledger = build_audio_truth_ledger(
        coverage,
        load_candidates(args.candidate_dir, coverage),
        minimum_support=args.minimum_support,
        max_disagreement=args.max_disagreement,
        primary_documents=load_primary_documents(args.transcripts, coverage),
    )
    ledger["coverage_ledger"] = str(args.coverage_ledger.resolve())
    ledger["coverage_ledger_sha256"] = sha256(args.coverage_ledger)
    ledger["candidate_directories"] = [str(path.resolve()) for path in args.candidate_dir]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "unresolved_regions": ledger["unresolved_regions"],
        "status_counts": ledger["status_counts"],
        "suspicious_transcript_tracks": ledger["suspicious_transcript_tracks"],
        "pass": ledger["pass"],
    }))
    return 0 if ledger["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
