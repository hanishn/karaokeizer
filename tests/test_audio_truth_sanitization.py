from karaokeizer.sanitize_audio_truth_transcripts import sanitize_words


def test_sanitizer_keeps_neighbors_and_drops_only_collapsed_word() -> None:
    document = {"segments": [{"words": [
        {"text": "before", "start": 1, "end": 2, "probability": 0.9},
        {"text": "broken", "start": 3, "end": 3, "probability": 0.9},
        {"text": "after", "start": 4, "end": 5, "probability": 0.9},
    ]}]}
    accepted, rejected = sanitize_words(document)
    assert [word["text"] for word in accepted] == ["before", "after"]
    assert rejected[0]["reason"] == "collapsed_word"


def test_sanitizer_prefers_higher_confidence_duplicate() -> None:
    document = {"segments": [{"words": [
        {"text": "wrong", "start": 1, "end": 2, "probability": 0.3},
        {"text": "right", "start": 1, "end": 2, "probability": 0.9},
    ]}]}
    accepted, rejected = sanitize_words(document)
    assert [word["text"] for word in accepted] == ["right"]
    assert rejected[0]["reason"] == "duplicate_word_start"


def test_sanitizer_rejects_lower_confidence_material_overlap() -> None:
    document = {"segments": [{"words": [
        {"text": "keep", "start": 1, "end": 2, "probability": 0.9},
        {"text": "drop", "start": 1.5, "end": 2.5, "probability": 0.4},
    ]}]}
    accepted, rejected = sanitize_words(document)
    assert [word["text"] for word in accepted] == ["keep"]
    assert rejected[0]["reason"] == "material_word_overlap"


def test_sanitizer_quarantines_unexpected_script_and_runaway_tokens() -> None:
    document = {"segments": [{"words": [
        {"text": "Привет", "start": 1, "end": 2, "probability": 0.9},
        {"text": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "start": 3, "end": 4, "probability": 0.9},
        {"text": "valid", "start": 5, "end": 6, "probability": 0.9},
    ]}]}
    accepted, rejected = sanitize_words(document)
    assert [word["text"] for word in accepted] == ["valid"]
    assert {item["reason"] for item in rejected} == {"unexpected_script_word", "probable_hallucination_token"}
