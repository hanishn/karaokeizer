import json

from karaokeizer.audit_karaoke_transcripts import audit_phrase_assertions, audit_transcript
from karaokeizer.compare_karaoke_transcripts import edit_distance, normalized_words


def test_reviewed_phrase_assertion_catches_a_whole_missing_lyric_region() -> None:
    transcript = {
        "segments": [
            {"words": [{"text": "wherever", "start": 139.0, "end": 141.5}]},
            {"words": [{"text": "waiting", "start": 144.7, "end": 145.5}]},
        ]
    }

    failures = audit_phrase_assertions(
        transcript,
        [{"start": 141.5, "end": 144.7, "text": "red white and bruised"}],
    )

    assert failures == [{
        "type": "missing_reviewed_phrase",
        "start": 141.5,
        "end": 144.7,
        "expected": "red white and bruised",
        "observed": "",
    }]


def test_reviewed_phrase_assertion_accepts_timed_reviewed_words() -> None:
    transcript = {
        "segments": [{"words": [
            {"text": "Red,", "start": 141.5, "end": 142.2},
            {"text": "white", "start": 142.2, "end": 143.0},
            {"text": "and", "start": 143.0, "end": 143.8},
            {"text": "bruised", "start": 143.8, "end": 144.6},
        ]}]
    }

    assert audit_phrase_assertions(
        transcript,
        [{"start": 141.5, "end": 144.7, "text": "red white and bruised"}],
    ) == []
def write_transcript(path, segments):
    path.write_text(json.dumps({"track": 1, "title": "Fixture", "segments": segments}), encoding="utf-8")


def test_audit_reports_duplicate_and_collapsed_timing(tmp_path):
    path = tmp_path / "01 - Fixture.whisper.json"
    write_transcript(
        path,
        [{
            "start": 0.0,
            "end": 1.0,
            "words": [
                {"text": "one", "start": 0.2, "end": 0.2},
                {"text": "two", "start": 0.2, "end": 0.8},
            ],
        }],
    )
    result = audit_transcript(path)
    kinds = {failure["type"] for failure in result["failures"]}
    assert {"collapsed_word", "duplicate_word_start"} <= kinds
    assert not result["pass"]


def test_audit_rejects_non_ascii_and_runaway_music_hallucinations(tmp_path):
    path = tmp_path / "01 - Fixture.whisper.json"
    write_transcript(
        path,
        [{
            "start": 0.0,
            "end": 3.0,
            "words": [
                {"text": "Привет", "start": 0.1, "end": 1.0},
                {"text": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "start": 1.1, "end": 2.9},
            ],
        }],
    )
    result = audit_transcript(path)
    kinds = {failure["type"] for failure in result["failures"]}
    assert {"unexpected_script_word", "probable_hallucination_token"} <= kinds
    assert not result["pass"]


def test_normalized_words_are_case_and_punctuation_insensitive():
    data = {"segments": [{"words": [{"text": "Hello!", "start": 0, "end": 1}, {"text": "WORLD", "start": 1, "end": 2}]}]}
    assert normalized_words(data) == ["hello", "world"]


def test_edit_distance_has_expected_insert_delete_substitute_costs():
    assert edit_distance(["a", "b"], ["a", "b"]) == 0
    assert edit_distance(["a", "b"], ["a", "c"]) == 1
    assert edit_distance(["a"], ["a", "b"]) == 1
