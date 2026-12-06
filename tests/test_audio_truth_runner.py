import pytest

from karaokeizer.run_audio_truth_queue import build_rebound_checkpoint, normalize_result


def test_window_result_is_shifted_to_album_time() -> None:
    job = {"id": "job", "model": "base.en", "start": 100, "end": 108}
    result = {
        "text": "hello world",
        "segments": [{
            "start": 1,
            "end": 3,
            "text": "hello world",
            "words": [
                {"word": " hello", "start": 1, "end": 1.5, "probability": 0.9},
                {"word": " world", "start": 2, "end": 3, "probability": 0.8},
            ],
        }],
    }
    normalized = normalize_result(job, result, "queue-hash", "version")
    assert normalized["segments"][0]["words"][0]["start"] == 101
    assert normalized["segments"][0]["words"][1]["end"] == 103
    assert normalized["word_count"] == 2
    assert normalized["queue_sha256"] == "queue-hash"


def test_empty_window_is_preserved_as_evidence_not_dropped() -> None:
    job = {"id": "job", "model": "base.en", "start": 10, "end": 18}
    normalized = normalize_result(job, {"text": "", "segments": []}, "hash", "version")
    assert normalized["status"] == "completed"
    assert normalized["word_count"] == 0
    assert normalized["segments"] == []


def test_exact_job_checkpoint_can_be_rebound_with_provenance() -> None:
    job = {
        "id": "job",
        "model": "base.en",
        "start": 10,
        "end": 18,
        "vocal_sha256": "audio-hash",
    }
    checkpoint = normalize_result(job, {"text": "hello", "segments": []}, "old-queue", "version")
    rebound = build_rebound_checkpoint(checkpoint, job, "new-queue", "checkpoint-hash")

    assert rebound["queue_sha256"] == "new-queue"
    assert rebound["queue_rebindings"] == [{
        "schema": "karaoke-audio-truth-queue-rebinding/v1",
        "rebound_utc": rebound["queue_rebindings"][0]["rebound_utc"],
        "reason": "exact job identity and vocal SHA-256 match after queue regeneration",
        "previous_queue_sha256": "old-queue",
        "current_queue_sha256": "new-queue",
        "previous_checkpoint_sha256": "checkpoint-hash",
    }]
    assert checkpoint["queue_sha256"] == "old-queue"
    assert "queue_rebindings" not in checkpoint


def test_rebinding_rejects_changed_job() -> None:
    job = {"id": "job", "model": "base.en", "start": 10, "end": 18}
    checkpoint = normalize_result(job, {"text": "", "segments": []}, "old-queue", "version")

    with pytest.raises(ValueError, match="does not match"):
        build_rebound_checkpoint(
            checkpoint,
            {**job, "end": 19},
            "new-queue",
            "checkpoint-hash",
        )
