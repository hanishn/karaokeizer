from karaokeizer.adjudicate_audio_truth_queue import adjudicate, stitch_texts


def test_stitch_texts_removes_overlapping_window_tokens() -> None:
    assert stitch_texts(["red white and bruised", "and bruised again"]) == "red white and bruised again"


def test_adjudication_preserves_shared_silence_as_unresolved() -> None:
    jobs = []
    results = []
    for model in ("base.en", "small.en"):
        job = {
            "id": model,
            "track": 1,
            "region_index": 1,
            "window_index": 1,
            "start": 10,
            "end": 12,
            "model": model,
        }
        jobs.append(job)
        results.append({"job": job, "queue_sha256": "hash", "text": ""})
    ledger = adjudicate({"jobs": jobs}, results, "hash")
    assert ledger["regions"][0]["status"] == "untranscribed_vocal_activity"
    assert ledger["pass"] is False


def test_adjudication_records_independent_agreement() -> None:
    jobs = []
    results = []
    for model in ("base.en", "small.en"):
        job = {
            "id": model,
            "track": 1,
            "region_index": 1,
            "window_index": 1,
            "start": 10,
            "end": 12,
            "model": model,
        }
        jobs.append(job)
        results.append({"job": job, "queue_sha256": "hash", "text": "red white and bruised"})
    ledger = adjudicate({"jobs": jobs}, results, "hash")
    assert ledger["regions"][0]["status"] == "confirmed_missing_lyric"
    assert ledger["regions"][0]["resolved"] is False


def test_suspicious_track_cannot_gain_confidence_from_model_agreement() -> None:
    jobs = []
    results = []
    for model in ("base.en", "small.en"):
        job = {
            "id": model,
            "track": 10,
            "region_index": 1,
            "window_index": 1,
            "start": 10,
            "end": 12,
            "model": model,
        }
        jobs.append(job)
        results.append({"job": job, "queue_sha256": "hash", "text": "thank you"})
    ledger = adjudicate({"jobs": jobs}, results, "hash", suspicious_tracks={10})
    region = ledger["regions"][0]
    assert region["raw_asr_status"] == "confirmed_missing_lyric"
    assert region["status"] == "suspected_asr_hallucination_on_nonlexical_track"
