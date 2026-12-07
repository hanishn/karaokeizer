"""Correct ASR phrase text with provenance-locked published lyric evidence."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .align_karaoke_transcript_timings import normalized_token, timing_chunks, word_refs
from .apply_audio_truth_remediation import words_to_segments
from .compare_karaoke_transcripts import edit_distance
from .materialize_lrclib_lyrics import SCHEMA as LRCLIB_EVIDENCE_SCHEMA
from .materialize_official_lyrics import SCHEMA as EVIDENCE_SCHEMA
from .remediate_karaoke_regions import normalize_stats, write_json_atomic

SCHEMA = "karaokeizer-official-lyrics-application/v1"
MINIMUM_SOURCE_TOKEN_COVERAGE = 0.5
LABEL = re.compile(r"^(?:verse|chorus|bridge|pre[- ]?chorus|outro|intro|ch)\b", re.I)
TOKEN = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lyric_lines(text: str) -> list[list[str]]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or LABEL.match(line):
            continue
        tokens = TOKEN.findall(line)
        if tokens:
            lines.append(tokens)
    return lines


def normalized_words(words: list[str]) -> list[str]:
    return [token for word in words if (token := normalized_token(word).casefold())]


def best_official_window(observed: list[str], lines: list[list[str]]) -> dict[str, Any] | None:
    observed_tokens = normalized_words(observed)
    if not observed_tokens:
        return None
    official_words = [word for line in lines for word in line]
    if not official_words:
        return None
    official_tokens = normalized_words(official_words)
    candidates = []
    minimum = max(1, round(len(observed_tokens) * 0.55))
    maximum = min(len(official_words), max(minimum, round(len(observed_tokens) * 1.65)))
    # Exact shared words provide inexpensive candidate offsets.  Evaluating
    # every possible substring with dynamic-programming edit distance becomes
    # cubic on long chorus blocks and made album runs needlessly slow.
    starts = {0, max(0, len(official_words) - len(observed_tokens))}
    positions: dict[str, list[int]] = {}
    for index, token in enumerate(official_tokens):
        positions.setdefault(token, []).append(index)
    for observed_index, token in enumerate(observed_tokens):
        for official_index in positions.get(token, []):
            projected = official_index - observed_index
            for offset in (-2, -1, 0, 1, 2):
                starts.add(max(0, min(len(official_words) - 1, projected + offset)))
    radius = min(10, max(4, round(len(observed_tokens) * 0.15)))
    lengths = {
        max(minimum, min(maximum, len(observed_tokens) + delta))
        for delta in range(-radius, radius + 1)
    }
    lengths.update(
        max(minimum, min(maximum, round(len(observed_tokens) * ratio)))
        for ratio in (0.7, 0.85, 1.0, 1.15, 1.3)
    )
    for start in sorted(starts):
        for length in sorted(lengths):
            end = start + length
            if end > len(official_words):
                continue
            combined = official_words[start:end]
            candidate_tokens = normalized_words(combined)
            ratio = len(candidate_tokens) / len(observed_tokens)
            distance = edit_distance(observed_tokens, candidate_tokens) / max(len(observed_tokens), len(candidate_tokens), 1)
            candidates.append((distance, abs(1.0 - ratio), start, end, list(combined)))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1], row[2]))
    distance, _, start, end, words = candidates[0]
    return {"distance": round(distance, 5), "token_start": start, "token_end": end, "words": words}


def timed_replacement(words: list[str], start: float, end: float) -> list[dict[str, Any]]:
    weights = [max(1, len(normalized_token(word))) for word in words]
    total = sum(weights)
    cursor = start
    result = []
    for index, (word, weight) in enumerate(zip(words, weights, strict=True)):
        word = word.replace("’", "'").replace("‘", "'")
        word_end = end if index == len(words) - 1 else cursor + (end - start) * weight / total
        result.append({"text": word, "start": round(cursor, 3), "end": round(max(cursor + 0.04, word_end), 3), "probability": 1.0})
        cursor = word_end
    return result


def correct_document(document: dict[str, Any], lyrics: str, *, maximum_distance: float = 0.65) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    source = copy.deepcopy(document)
    lines = lyric_lines(lyrics)
    replacements: dict[tuple[int, int], list[dict[str, Any]]] = {}
    decisions = []
    for chunk_index, chunk in enumerate(timing_chunks(word_refs(source)), 1):
        observed = [ref.text for ref in chunk]
        match = best_official_window(observed, lines)
        accepted = bool(match and float(match["distance"]) <= maximum_distance)
        decision = {
            "chunk": chunk_index,
            "start": chunk[0].start,
            "end": chunk[-1].end,
            "observed": " ".join(observed),
            "normalized_edit_distance": match["distance"] if match else None,
            "status": "official_text_applied" if accepted else "rejected_unsupported_asr_text",
        }
        if accepted and match:
            replacement = timed_replacement(match["words"], chunk[0].start, chunk[-1].end)
            replacements[(chunk[0].segment_index, chunk[0].word_index)] = replacement
            decision["official_token_start"] = match["token_start"]
            decision["official_token_end"] = match["token_end"]
            decision["replacement_word_count"] = len(replacement)
        decisions.append(decision)
    flattened = []
    chunks = timing_chunks(word_refs(source))
    for chunk in chunks:
        key = (chunk[0].segment_index, chunk[0].word_index)
        if key in replacements:
            flattened.extend(replacements[key])
    # Source-backed tracks are fail-closed: unmatched ASR fragments are not
    # allowed back into the rendered payload.  They may be real ad-libs, but
    # without source support they are not safe karaoke text.
    result = copy.deepcopy(source)
    result["segments"] = words_to_segments(flattened)
    if flattened:
        # Source-backed replacement text supersedes an earlier ASR-only
        # hallucination disposition, but remains pending acoustic CTC proof.
        result["quality_status"] = "source_backed_pending_ctc"
    normalize_stats(result)
    return result, decisions


def source_token_coverage(lyrics: str, decisions: list[dict[str, Any]]) -> tuple[int, int, float]:
    total = len([word for line in lyric_lines(lyrics) for word in line])
    covered: set[int] = set()
    for decision in decisions:
        if decision["status"] == "official_text_applied":
            covered.update(range(int(decision["official_token_start"]), int(decision["official_token_end"])))
    ratio = len(covered) / total if total else 0.0
    return len(covered), total, round(ratio, 5)


def evidence_track_pass(
    row: dict[str, Any] | None,
    decisions: list[dict[str, Any]],
    minimum_source_coverage: float = MINIMUM_SOURCE_TOKEN_COVERAGE,
) -> bool:
    if row is None:
        return False
    if bool(row.get("instrumental")):
        return True
    _, total, ratio = source_token_coverage(str(row.get("lyrics") or ""), decisions)
    return total > 0 and ratio >= minimum_source_coverage


def apply_evidence(
    transcripts: Path,
    evidence_path: Path,
    output_dir: Path,
    report_path: Path,
    *,
    minimum_source_coverage: float = MINIMUM_SOURCE_TOKEN_COVERAGE,
) -> dict[str, Any]:
    transcripts = transcripts.resolve(strict=True)
    evidence_path = evidence_path.resolve(strict=True)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    if evidence.get("schema") not in {EVIDENCE_SCHEMA, LRCLIB_EVIDENCE_SCHEMA} or evidence.get("pass") is not True:
        raise ValueError("published lyric evidence is not passing")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"official lyric output is not empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    evidence_by_track = {int(row["track"]): row for row in evidence["tracks"]}
    results = []
    for source in sorted(transcripts.glob("*.whisper.json")):
        document = json.loads(source.read_text(encoding="utf-8"))
        track = int(document["track"])
        row = evidence_by_track.get(track)
        if row:
            corrected, decisions = correct_document(document, row["lyrics"])
            if row.get("instrumental"):
                corrected["quality_status"] = "declared_instrumental"
                corrected["segments"] = []
                normalize_stats(corrected)
            corrected["official_lyrics_evidence"] = {
                "schema": SCHEMA,
                "evidence": str(evidence_path),
                "evidence_sha256": file_sha256(evidence_path),
                "source_url": row["source_url"],
                "source_role": row.get("source_role"),
                "source_document_sha256": row["source_document_sha256"],
                "lyrics_sha256": row["lyrics_sha256"],
            }
        else:
            corrected, decisions = copy.deepcopy(document), []
        destination = output_dir / source.name
        write_json_atomic(destination, corrected)
        covered_tokens, source_tokens, coverage_ratio = source_token_coverage(row["lyrics"], decisions) if row else (0, 0, 0.0)
        results.append({
            "track": track,
            "title": document.get("title"),
            "source": str(source),
            "source_sha256": file_sha256(source),
            "official_source": row["source_url"] if row else None,
            "decisions": decisions,
            "applied_chunks": sum(decision["status"] == "official_text_applied" for decision in decisions),
            "rejected_chunks": sum(decision["status"] == "rejected_unsupported_asr_text" for decision in decisions),
            "source_lyric_token_count": source_tokens,
            "covered_source_token_count": covered_tokens,
            "source_token_coverage_ratio": coverage_ratio,
            "output": str(destination.resolve()),
            "output_sha256": file_sha256(destination),
            "pass": evidence_track_pass(row, decisions, minimum_source_coverage),
        })
    report = {
        "schema": SCHEMA,
        "evidence": str(evidence_path),
        "evidence_sha256": file_sha256(evidence_path),
        "evidence_schema": evidence["schema"],
        "source_roles": sorted({str(row.get("source_role")) for row in evidence["tracks"]}),
        "minimum_source_token_coverage": minimum_source_coverage,
        "tracks": results,
        "summary": {
            "tracks": len(results),
            "official_tracks": sum(row["official_source"] is not None for row in results),
            "applied_chunks": sum(row["applied_chunks"] for row in results),
            "rejected_chunks": sum(row["rejected_chunks"] for row in results),
        },
        "pass": all(bool(row["pass"]) for row in results),
    }
    write_json_atomic(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--minimum-source-coverage", type=float, default=MINIMUM_SOURCE_TOKEN_COVERAGE)
    args = parser.parse_args()
    try:
        report = apply_evidence(
            args.transcripts,
            args.evidence,
            args.output_dir,
            args.report,
            minimum_source_coverage=args.minimum_source_coverage,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps({"report": str(args.report.resolve()), **report["summary"], "pass": report["pass"]}))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
