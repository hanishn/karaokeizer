from karaokeizer.apply_audio_truth_remediation import apply_proposal


def test_apply_replaces_only_words_inside_region() -> None:
    document = {"segments": [{"words": [
        {"text": "before", "start": 1, "end": 2},
        {"text": "wrong", "start": 3, "end": 4},
        {"text": "after", "start": 5, "end": 6},
    ]}]}
    proposal = {
        "start": 2.5,
        "end": 4.5,
        "replacement_words": [
            {"text": "right", "start": 3, "end": 3.5, "probability": 0.9},
            {"text": "words", "start": 3.5, "end": 4, "probability": 0.9},
        ],
    }
    result = apply_proposal(document, proposal)
    words = [word["text"] for segment in result["segments"] for word in segment["words"]]
    assert words == ["before", "right", "words", "after"]


def test_apply_rejects_replacement_outside_region() -> None:
    document = {"segments": []}
    proposal = {
        "start": 10,
        "end": 12,
        "replacement_words": [{"text": "escape", "start": 9, "end": 11}],
    }
    try:
        apply_proposal(document, proposal)
    except ValueError as error:
        assert "escapes" in str(error)
    else:
        raise AssertionError("out-of-region replacement was accepted")
