from karaokeizer.build_terminal_audio_truth_ledger import (
    build_terminal_ledger,
    cross_architecture_support,
)


def test_cross_architecture_support_requires_lexical_similarity() -> None:
    assert cross_architecture_support("because i", {"large": "because i", "small": "goodbye"}) == [
        {"model": "large", "distance": 0.0, "text": "because i"},
    ]
    assert cross_architecture_support("", {"large": "because i"}) == []


def test_terminal_ledger_closes_only_exhausted_uncorroborated_region() -> None:
    coverage = {
        "schema": "karaoke-album-qa/v1", "tracks": [{
            "track": 1, "remediation_regions": [{"start": 1, "end": 2}],
        }],
    }
    reconciliation = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 2,
        "status": "disputed_transcription",
        "model_readings": {"turbo": "oh", "small": "bye", "large": ""},
    }]}
    result = build_terminal_ledger(coverage, reconciliation, {"proposals": []}, {(1, 1): ""})
    assert result["pass"] is True
    assert result["closed_regions"] == 1
    assert result["tracks"][0]["remediation_regions"] == []
    assert result["tracks"][0]["terminal_dispositions"][0]["resolved"] is True


def test_terminal_ledger_keeps_cross_architecture_support_unresolved() -> None:
    coverage = {
        "schema": "karaoke-album-qa/v1", "tracks": [{
            "track": 1, "remediation_regions": [{"start": 1, "end": 2}],
        }],
    }
    reconciliation = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 2,
        "status": "disputed_transcription",
        "model_readings": {"turbo": "because i", "small": "bye", "large": ""},
    }]}
    result = build_terminal_ledger(
        coverage, reconciliation, {"proposals": []}, {(1, 1): "because i"},
    )
    assert result["pass"] is False
    assert result["unresolved_regions"] == 1
    assert result["tracks"][0]["remediation_regions"]


def test_terminal_ledger_fails_closed_when_nonlexical_region_lacks_ctc() -> None:
    coverage = {
        "schema": "karaoke-album-qa/v1", "tracks": [{
            "track": 1, "remediation_regions": [{"start": 1, "end": 2}],
        }],
    }
    reconciliation = {"regions": [{
        "track": 1, "region_index": 1, "start": 1, "end": 2,
        "status": "suspected_asr_hallucination_on_nonlexical_track",
        "model_readings": {"turbo": "you", "small": "", "large": ""},
    }]}

    result = build_terminal_ledger(coverage, reconciliation, {"proposals": []}, {})

    assert result["pass"] is False
    disposition = result["tracks"][0]["terminal_dispositions"][0]
    assert disposition["resolved"] is False
    assert disposition["failures"] == ["missing_ctc_result"]
