"""Build hash-bound transcript replacement proposals from confirmed audio-truth regions."""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256


def normalized_token(word: dict) -> str:
    return re.sub(r"[^a-z0-9']", "", str(word.get("text") or "").casefold())


def stitch_timed_words(window_results: list[dict]) -> list[dict]:
    """Join overlapping timed windows without duplicating their lexical overlap."""

    merged: list[dict] = []
    for result in sorted(window_results, key=lambda item: int(item["job"]["window_index"])):
        incoming = [
            dict(word)
            for segment in result.get("segments", [])
            for word in segment.get("words", [])
            if normalized_token(word)
        ]
        left_tokens = [normalized_token(word) for word in merged]
        right_tokens = [normalized_token(word) for word in incoming]
        overlap = 0
        for size in range(min(len(left_tokens), len(right_tokens)), 0, -1):
            if left_tokens[-size:] == right_tokens[:size]:
                overlap = size
                break
        merged.extend(incoming[overlap:])
    return merged


def mean_probability(results: list[dict]) -> float:
    probabilities = [
        float(word.get("probability") or 0)
        for result in results
        for segment in result.get("segments", [])
        for word in segment.get("words", [])
    ]
    return sum(probabilities) / max(1, len(probabilities))


def extend_outer_word_boundaries(words: list[dict], start: float, end: float) -> list[dict]:
    """Cover the confirmed acoustic region without disturbing internal rhythm.

    Whisper commonly timestamps only the consonant/central vowel of a held
    sung word. Leaving that short timestamp unchanged makes the acoustic audit
    rediscover the same trailing vocal energy forever. Only the first start and
    final end are extended; intermediate word boundaries remain model-derived.
    """

    if not words:
        return words
    adjusted = [dict(word) for word in words]
    adjusted[0]["start"] = min(float(adjusted[0]["start"]), float(start))
    adjusted[-1]["end"] = max(float(adjusted[-1]["end"]), float(end))
    return adjusted


def normalized_reading(text: str) -> tuple[str, ...]:
    """Return the lexical identity used only for exact independent support."""

    return tuple(re.findall(r"[a-z0-9']+", str(text).casefold()))


def sustained_vocalization_label(text: str) -> str | None:
    """Classify an ASR reading that contains only one held non-lexical vowel.

    Whisper often serializes a sung held vowel as hundreds of repeated
    letters or dozens of identical interjections. This recognizes only that
    narrow shape; readings containing any other lexical token remain
    unresolved.
    """

    tokens = normalized_reading(text)
    if not tokens or len(set(tokens)) != 1:
        return None
    token = tokens[0]
    if re.fullmatch(r"o+h+", token) or token in {"oh", "ooh", "oo"}:
        return "Oh"
    if re.fullmatch(r"a+h+", token) or token in {"ah", "aah", "aa"}:
        return "Ah"
    if len(token) >= 4 and re.fullmatch(r"[aeiou]+", token):
        return "Vocalization"
    return None


def independently_supported_vocalization(readings: dict[str, str]) -> tuple[str | None, int]:
    """Return a held-vowel label only when at least two models agree."""

    labels: dict[str, set[str]] = {}
    for model, text in readings.items():
        label = sustained_vocalization_label(text)
        if label:
            labels.setdefault(label, set()).add(model)
    if not labels:
        return None, 0
    label, models = max(labels.items(), key=lambda item: (len(item[1]), item[0]))
    return (label, len(models)) if len(models) >= 2 else (None, len(models))


def proposal_quality(words: list[dict], probability: float, exact_support: int = 0) -> dict:
    lexical = [normalized_token(word) for word in words if normalized_token(word)]
    failures = []
    if not lexical:
        failures.append("insufficient_lexical_content")
    # Short pickups and interjections often receive low Whisper probability.
    # They may pass only when two independently identified models produce the
    # exact same lexical reading. Disputed text still requires >= 0.65.
    if probability < 0.65 and exact_support < 2:
        failures.append("low_mean_word_probability")
    if max((len(token) for token in lexical), default=0) > 30:
        failures.append("pathological_token_length")
    timed_words = [word for word in words if "start" in word and "end" in word]
    durations = [float(word["end"]) - float(word["start"]) for word in timed_words]
    if any(duration <= 0.02 for duration in durations):
        failures.append("collapsed_or_non_positive_word_duration")
    starts = [round(float(word["start"]), 3) for word in timed_words]
    if len(starts) != len(set(starts)):
        failures.append("duplicate_word_starts")
    if lexical and len(lexical) >= 6:
        most_common_ratio = max(lexical.count(token) for token in set(lexical)) / len(lexical)
        if most_common_ratio >= 0.5:
            failures.append("pathological_lexical_repetition")
    return {"failures": failures, "pass": not failures}


def build_proposals(adjudication: dict, results: list[dict], transcript_dir: Path) -> list[dict]:
    by_region_model: dict[tuple[int, int, str], list[dict]] = {}
    for result in results:
        job = result["job"]
        key = (int(job["track"]), int(job["region_index"]), job["model"])
        by_region_model.setdefault(key, []).append(result)
    proposals = []
    for region in adjudication.get("regions", []):
        if region.get("status") != "confirmed_missing_lyric":
            continue
        track, region_index = int(region["track"]), int(region["region_index"])
        models = {
            model: items
            for (candidate_track, candidate_region, model), items in by_region_model.items()
            if candidate_track == track and candidate_region == region_index
        }
        if len(models) < 2:
            raise ValueError(f"confirmed region lacks two result sets: track {track} region {region_index}")
        # The adjudication snapshot contains the readings available when it was
        # created. Proposal-review escalation may add another model afterward,
        # so rebuild/extend the readings from every supplied result directory.
        # Otherwise an escalation run can complete successfully yet remain
        # invisible to both exact-support and held-vowel classification.
        model_readings = dict(region.get("model_readings", {}))
        for model, items in models.items():
            words_for_model = stitch_timed_words(items)
            model_readings[model] = " ".join(
                str(word.get("text") or word.get("word") or "").strip()
                for word in words_for_model
                if str(word.get("text") or word.get("word") or "").strip()
            )
        reading_groups: dict[tuple[str, ...], set[str]] = {}
        for model, text in model_readings.items():
            key = normalized_reading(text)
            if key:
                reading_groups.setdefault(key, set()).add(model)
        supported_groups = [
            (key, names) for key, names in reading_groups.items() if len(names) >= 2
        ]
        supported_groups.sort(key=lambda item: (len(item[1]), len(item[0]), item[0]), reverse=True)
        exact_models = supported_groups[0][1] if supported_groups else set()
        selectable = {
            model: items for model, items in models.items() if model in exact_models
        } or models
        selected_model, selected_results = max(
            selectable.items(), key=lambda item: (mean_probability(item[1]), item[0]),
        )
        words = stitch_timed_words(selected_results)
        if not words:
            raise ValueError(f"confirmed region produced no timed replacement words: track {track} region {region_index}")
        words = extend_outer_word_boundaries(words, float(region["start"]), float(region["end"]))
        title = selected_results[0]["job"]["title"]
        transcript_path = transcript_dir / f"{track:02d} - {title}.whisper.json"
        if not transcript_path.exists():
            raise ValueError(f"source transcript missing: {transcript_path}")
        probability = mean_probability(selected_results)
        exact_support = len(exact_models) if selected_model in exact_models else 0
        quality = proposal_quality(words, probability, exact_support)
        classification = "lexical"
        vocalization_label, vocalization_support = independently_supported_vocalization(
            model_readings,
        )
        vocalization_failures = {
            "pathological_token_length",
            "collapsed_or_non_positive_word_duration",
            "duplicate_word_starts",
            "pathological_lexical_repetition",
        }
        if (
            vocalization_label
            and set(quality["failures"]) <= vocalization_failures
        ):
            words = [{
                "text": vocalization_label,
                "start": float(region["start"]),
                "end": float(region["end"]),
                "probability": round(probability, 6),
                "kind": "nonlexical_vocalization",
            }]
            exact_support = vocalization_support
            classification = "nonlexical_vocalization"
            quality = proposal_quality(words, probability, exact_support)
        proposals.append({
            "track": track,
            "title": title,
            "region_index": region_index,
            "start": region["start"],
            "end": region["end"],
            "selected_model": selected_model,
            "selected_mean_word_probability": round(probability, 6),
            "exact_independent_support": exact_support,
            "classification": classification,
            "model_readings": model_readings,
            "replacement_words": words,
            "source_transcript": str(transcript_path.resolve()),
            "source_transcript_sha256": sha256(transcript_path),
            "vocal_sha256": selected_results[0]["job"].get("vocal_sha256"),
            "quality": quality,
            "status": "ready_for_candidate_merge" if quality["pass"] else "requires_bounded_review",
        })
    return proposals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adjudication", required=True, type=Path)
    parser.add_argument(
        "--results-dir",
        required=True,
        type=Path,
        action="append",
        help="Result directory; repeat for each independently run model queue.",
    )
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    adjudication = json.loads(args.adjudication.read_text(encoding="utf-8"))
    result_paths = [
        path
        for directory in args.results_dir
        for path in sorted((directory / "jobs").glob("*.json"))
    ]
    results = [json.loads(path.read_text(encoding="utf-8")) for path in result_paths]
    proposals = build_proposals(adjudication, results, args.transcripts)
    payload = {
        "schema": "karaoke-audio-truth-remediation-proposals/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "adjudication": str(args.adjudication.resolve()),
        "adjudication_sha256": sha256(args.adjudication),
        "result_directories": [str(path.resolve()) for path in args.results_dir],
        "proposal_count": len(proposals),
        "ready_for_candidate_merge": sum(item["status"] == "ready_for_candidate_merge" for item in proposals),
        "requires_bounded_review": sum(item["status"] == "requires_bounded_review" for item in proposals),
        "proposals": proposals,
        "pass": bool(proposals),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "proposals": len(proposals),
        "ready_for_candidate_merge": payload["ready_for_candidate_merge"],
        "requires_bounded_review": payload["requires_bounded_review"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
