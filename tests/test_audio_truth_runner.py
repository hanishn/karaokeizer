from karaokeizer.run_audio_truth_queue import normalize_result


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
