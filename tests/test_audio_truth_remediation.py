import json
from pathlib import Path

from karaokeizer.build_audio_truth_remediation import (
    build_proposals,
    extend_outer_word_boundaries,
    independently_supported_vocalization,
    proposal_quality,
    stitch_timed_words,
    sustained_vocalization_label,
)


def result(model: str, window: int, words: list[tuple[str, float, float, float]]) -> dict:
    return {
        "job": {"track": 1, "title": "Song", "region_index": 1, "window_index": window, "model": model},
        "segments": [{"words": [
            {"text": text, "start": start, "end": end, "probability": probability}
            for text, start, end, probability in words
        ]}],
    }


def test_stitch_timed_words_removes_overlap() -> None:
    joined = stitch_timed_words([
        result("base.en", 1, [("red", 1, 2, 0.8), ("white", 2, 3, 0.8)]),
        result("base.en", 2, [("white", 2, 3, 0.9), ("bruised", 3, 4, 0.9)]),
    ])
    assert [word["text"] for word in joined] == ["red", "white", "bruised"]


def test_confirmed_region_extends_only_outer_word_boundaries() -> None:
    words = [
        {"text": "because", "start": 10.2, "end": 10.6},
        {"text": "I", "start": 10.7, "end": 10.9},
    ]
    adjusted = extend_outer_word_boundaries(words, 10.0, 11.5)
    assert adjusted[0]["start"] == 10.0
    assert adjusted[0]["end"] == 10.6
    assert adjusted[1]["start"] == 10.7
    assert adjusted[1]["end"] == 11.5


def test_proposal_selects_higher_confidence_independent_result(tmp_path: Path) -> None:
    transcript = tmp_path / "01 - Song.whisper.json"
    transcript.write_text(json.dumps({"segments": []}), encoding="utf-8")
    adjudication = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 4,
        "status": "confirmed_missing_lyric",
        "model_readings": {"base.en": "red white", "small.en": "red white"},
    }]}
    results = [
        result("base.en", 1, [("red", 1, 2, 0.7), ("white", 2, 3, 0.7)]),
        result("small.en", 1, [("red", 1, 2, 0.9), ("white", 2, 3, 0.9)]),
    ]
    proposals = build_proposals(adjudication, results, tmp_path)
    assert proposals[0]["selected_model"] == "small.en"
    assert proposals[0]["status"] == "ready_for_candidate_merge"


def test_single_word_requires_exact_independent_support() -> None:
    assert proposal_quality([{"text": "Bye"}], 0.4)["pass"] is False
    assert proposal_quality([{"text": "Bye"}], 0.4, exact_support=2)["pass"] is True


def test_low_confidence_dispute_and_pathological_token_require_review() -> None:
    assert proposal_quality([{"text": "valid"}, {"text": "words"}], 0.4)["pass"] is False
    assert proposal_quality(
        [{"text": "A" * 100}], 0.9, exact_support=3,
    )["pass"] is False


def test_collapsed_repeated_words_can_never_pass_the_proposal_gate() -> None:
    words = [
        {"text": "oh", "start": 1.0, "end": 1.0, "probability": 0.99}
        for _ in range(12)
    ]
    quality = proposal_quality(words, 0.99, exact_support=3)
    assert quality["pass"] is False
    assert "collapsed_or_non_positive_word_duration" in quality["failures"]
    assert "duplicate_word_starts" in quality["failures"]
    assert "pathological_lexical_repetition" in quality["failures"]


def test_sustained_vocalization_requires_two_models_and_no_lexical_words() -> None:
    assert sustained_vocalization_label("ohhhhhhhhhhhhh") == "Oh"
    assert sustained_vocalization_label("oh oh oh") == "Oh"
    assert sustained_vocalization_label("oh goodbye") is None
    assert independently_supported_vocalization({
        "turbo": "ohhhhhhhhhhhhh",
        "small": "oh",
        "large": "oh oh oh",
    }) == ("Oh", 3)
    assert independently_supported_vocalization({"turbo": "ahhhhh", "small": "goodbye"}) == (None, 1)


def test_confirmed_pathological_held_vowel_becomes_one_timed_event(tmp_path: Path) -> None:
    transcript = tmp_path / "01 - Song.whisper.json"
    transcript.write_text(json.dumps({"segments": []}), encoding="utf-8")
    held = "oh" + "h" * 80
    adjudication = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 4,
        "status": "confirmed_missing_lyric",
        "model_readings": {"large-v3-turbo": held, "small.en": "oh"},
    }]}
    results = [
        result("large-v3-turbo", 1, [(held, 1, 4, 0.9)]),
        result("small.en", 1, [("oh", 1, 1, 0.9)]),
    ]
    proposal = build_proposals(adjudication, results, tmp_path)[0]
    assert proposal["classification"] == "nonlexical_vocalization"
    assert proposal["status"] == "ready_for_candidate_merge"
    assert proposal["replacement_words"] == [{
        "text": "Oh", "start": 1.0, "end": 4.0, "probability": 0.9,
        "kind": "nonlexical_vocalization",
    }]


def test_exact_consensus_beats_high_probability_pathological_model(tmp_path: Path) -> None:
    transcript = tmp_path / "01 - Song.whisper.json"
    transcript.write_text(json.dumps({"segments": []}), encoding="utf-8")
    pathological = "a" * 100
    adjudication = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 4,
        "status": "confirmed_missing_lyric",
        "model_readings": {
            "base.en": "you", "small.en": "you", "large-v3": pathological,
        },
    }]}
    results = [
        result("base.en", 1, [("you", 1, 2, 0.3)]),
        result("small.en", 1, [("you", 1, 2, 0.4)]),
        result("large-v3", 1, [(pathological, 1, 4, 0.99)]),
    ]
    proposal = build_proposals(adjudication, results, tmp_path)[0]
    assert proposal["selected_model"] == "small.en"
    assert proposal["exact_independent_support"] == 2
    assert proposal["status"] == "ready_for_candidate_merge"


def test_post_adjudication_model_result_participates_in_consensus(tmp_path: Path) -> None:
    transcript = tmp_path / "01 - Song.whisper.json"
    transcript.write_text(json.dumps({"segments": []}), encoding="utf-8")
    adjudication = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 4,
        "status": "confirmed_missing_lyric",
        # This snapshot predates the medium.en proposal-review run.
        "model_readings": {"large-v3-turbo": "because", "small.en": "because i"},
    }]}
    results = [
        result("large-v3-turbo", 1, [("because", 1, 2, 0.4)]),
        result("small.en", 1, [("because", 1, 1.5, 0.4), ("i", 1.5, 2, 0.4)]),
        result("medium.en", 1, [("because", 1, 2, 0.8)]),
    ]
    proposal = build_proposals(adjudication, results, tmp_path)[0]
    assert proposal["model_readings"]["medium.en"] == "because"
    assert proposal["exact_independent_support"] == 2
    assert proposal["status"] == "ready_for_candidate_merge"
