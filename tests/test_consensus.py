import json
import sys
from pathlib import Path

import pytest
from karaokeizer.compare_karaoke_transcripts import main
from karaokeizer.filter_karaoke_coverage_consensus import classify_regions


def test_shared_asr_silence_cannot_clear_an_acoustically_detected_gap() -> None:
    retained, unresolved, evidence = classify_regions(
        [{"start": 141.5, "end": 144.6}], [[], []], minimum_support=2, padding=0.8,
    )

    assert retained == []
    assert unresolved[0]["required_action"] == "targeted_transcription_or_reviewed_dismissal"
    assert unresolved[0]["support"] == 0
    assert evidence[0]["support"] == 0


def test_candidate_supported_gap_is_routed_to_targeted_remediation() -> None:
    retained, unresolved, _ = classify_regions(
        [{"start": 156.0, "end": 158.3}],
        [
            [(156.1, 158.1, "Like there's a chance worth taking")],
            [(156.2, 158.2, "Like there's a chance worth taking")],
        ],
        minimum_support=2,
        padding=0.8,
    )

    assert unresolved == []
    assert retained[0]["action"] == "retranscribe"


def test_two_unrelated_hallucinations_do_not_count_as_confirmation() -> None:
    retained, unresolved, evidence = classify_regions(
        [{"start": 50.0, "end": 53.0}],
        [
            [(50.1, 52.9, "music forever tonight")],
            [(50.2, 52.8, "thank you")],
        ],
        minimum_support=2,
        padding=0.8,
    )

    assert retained == []
    assert unresolved[0]["candidate_text_disagreement"] is True
    assert evidence[0]["agreement"] is False


def write_transcript(path: Path, words: list[str], identity: dict, remediation: bool = False) -> None:
    """Write a minimal timed transcript accepted by the consensus command."""

    timed = [
        {"text": word, "start": index * 0.5, "end": index * 0.5 + 0.4}
        for index, word in enumerate(words)
    ]
    payload = {
        "decode_identity": identity,
        "segments": [{"start": 0, "end": max(1, len(words)), "words": timed}],
    }
    if remediation:
        payload["qa_remediation"] = [{"regions": [{"start": 0, "end": 0.5, "action": "retranscribe"}]}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def invoke(monkeypatch: pytest.MonkeyPatch, primary: Path, candidate: Path, output: Path) -> int:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "karaokeizer-compare-transcripts",
            "--primary", str(primary),
            "--candidate", str(candidate),
            "--output", str(output),
            "--max-disagreement", "0.1",
        ],
    )
    return main()


def test_regions_cannot_hide_album_wide_disagreement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    primary, candidate = tmp_path / "primary", tmp_path / "candidate"
    write_transcript(primary / "01 - Song.whisper.json", ["same", "one", "two", "three"], {"model": "a"})
    write_transcript(candidate / "01 - Song.whisper.json", ["same", "wrong", "wrong", "wrong"], {"model": "b"}, True)

    assert invoke(monkeypatch, primary, candidate, tmp_path / "report.json") == 1
    row = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["tracks"][0]
    assert row["failure"] == "global_disagreement_exceeds_threshold"


def test_identical_run_identity_is_not_independent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    primary, candidate = tmp_path / "primary", tmp_path / "candidate"
    identity = {"backend": "openai", "model": "large-v3"}
    write_transcript(primary / "01 - Song.whisper.json", ["matching", "words"], identity)
    write_transcript(candidate / "01 - Song.whisper.json", ["matching", "words"], identity)

    assert invoke(monkeypatch, primary, candidate, tmp_path / "report.json") == 1
    row = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["tracks"][0]
    assert row["failure"] == "candidates_not_independent"


def test_device_only_difference_is_not_independent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    primary, candidate = tmp_path / "primary", tmp_path / "candidate"
    write_transcript(
        primary / "01 - Song.whisper.json", ["matching", "words"],
        {"backend": "openai", "model": "large-v3", "model_revision": "abc", "device": "cpu"},
    )
    write_transcript(
        candidate / "01 - Song.whisper.json", ["matching", "words"],
        {"backend": "openai", "model": "large-v3", "model_revision": "abc", "device": "cuda"},
    )

    assert invoke(monkeypatch, primary, candidate, tmp_path / "report.json") == 1
