from karaokeizer.audio_truth import (
    build_audio_truth_ledger,
    consensus_disposition,
    target_windows,
    transcript_quality,
)


def candidate(name: str, text: str | None) -> dict:
    return {
        "name": name,
        "identity": {"model": name},
        "words": [] if text is None else [(10.1, 11.9, text)],
    }


def test_shared_asr_silence_never_clears_audio() -> None:
    result = consensus_disposition(
        {"start": 10, "end": 12},
        [candidate("one", None), candidate("two", None)],
    )
    assert result["status"] == "untranscribed_vocal_activity"
    assert result["resolved"] is False


def test_two_agreeing_readings_confirm_missing_lyric_but_do_not_resolve_it() -> None:
    result = consensus_disposition(
        {"start": 10, "end": 12},
        [candidate("one", "red white and bruised"), candidate("two", "red white and bruised")],
    )
    assert result["status"] == "confirmed_missing_lyric"
    assert result["required_action"] == "targeted_retranscription_then_acoustic_alignment"
    assert result["resolved"] is False


def test_disagreement_is_explicit() -> None:
    result = consensus_disposition(
        {"start": 10, "end": 12},
        [candidate("one", "red white and bruised"), candidate("two", "take me home tonight")],
        max_disagreement=0.25,
    )
    assert result["status"] == "disputed_transcription"


def test_same_model_twice_is_not_independent_confirmation() -> None:
    first = candidate("run-one", "same words")
    second = candidate("run-two", "same words")
    first["identity"] = second["identity"] = {"backend": "openai", "model": "small.en"}
    result = consensus_disposition({"start": 10, "end": 12}, [first, second])
    assert result["status"] == "disputed_transcription"
    assert result["pairwise_lexical_distance"][0]["independent"] is False


def test_every_acoustic_region_survives_into_album_ledger() -> None:
    coverage = {
        "tracks": [{
            "track": 1,
            "title": "Song",
            "alignment": {"uncovered_vocal_regions": [
                {"start": 10, "end": 12},
                {"start": 20, "end": 21},
            ]},
        }],
    }
    ledger = build_audio_truth_ledger(
        coverage,
        {1: [candidate("one", None), candidate("two", None)]},
    )
    assert ledger["unresolved_regions"] == 2
    assert len(ledger["tracks"][0]["regions"]) == 2
    assert ledger["pass"] is False


def test_clean_coverage_passes() -> None:
    coverage = {"tracks": [{"track": 1, "title": "Song", "alignment": {"uncovered_vocal_regions": []}}]}
    ledger = build_audio_truth_ledger(coverage, {})
    assert ledger["pass"] is True


def test_long_regions_generate_overlapping_bounded_windows() -> None:
    windows = target_windows(10, 30, width=8, overlap=2)
    assert windows == [
        {"start": 10, "end": 18},
        {"start": 16, "end": 24},
        {"start": 22, "end": 30},
    ]


def test_repetitive_thank_you_hallucination_blocks_track() -> None:
    words = [
        {"text": word, "start": index, "end": index + 0.5, "probability": 0.52}
        for index, word in enumerate(["Thank", "you"] * 13)
    ]
    quality = transcript_quality({"segments": [{"words": words}]})
    assert quality["pass"] is False
    assert "dominant_token_repetition" in quality["failures"]
    assert "sparse_low_confidence_transcript" in quality["failures"]


def test_suspicious_transcript_blocks_even_when_coverage_has_no_gaps() -> None:
    coverage = {"tracks": [{"track": 1, "title": "Song", "alignment": {"uncovered_vocal_regions": []}}]}
    words = [
        {"text": "Thank", "start": index, "end": index + 0.4, "probability": 0.4}
        for index in range(20)
    ]
    ledger = build_audio_truth_ledger(coverage, {}, primary_documents={1: {"segments": [{"words": words}]}})
    assert ledger["suspicious_transcript_tracks"] == 1
    assert ledger["pass"] is False
