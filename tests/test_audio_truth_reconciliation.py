from karaokeizer.reconcile_audio_truth_models import reconcile


def test_third_model_reconciles_region_without_mutating_source():
    adjudication = {
        "regions": [{
            "track": 2, "region_index": 1, "start": 10.0, "end": 12.0,
            "status": "disputed_transcription", "resolved": False,
            "model_readings": {"base.en": "hello world", "small.en": "yellow world"},
            "jobs_completed": 2, "jobs_expected": 2,
        }]
    }
    job = {
        "id": "j1", "track": 2, "region_index": 1, "window_index": 1,
        "start": 10.0, "end": 12.0, "model": "large-v3", "status": "pending",
    }
    queue = {"jobs": [job]}
    result = {"job": job, "queue_sha256": "hash", "text": "hello world"}
    ledger = reconcile(adjudication, queue, [result], "hash")
    assert ledger["regions"][0]["status"] == "confirmed_missing_lyric"
    assert ledger["regions"][0]["model_readings"]["large-v3"] == "hello world"
    assert adjudication["regions"][0]["model_readings"] == {
        "base.en": "hello world", "small.en": "yellow world"
    }


def test_incomplete_escalation_stays_fail_closed():
    adjudication = {
        "regions": [{
            "track": 3, "region_index": 4, "start": 20.0, "end": 24.0,
            "status": "untranscribed_vocal_activity", "resolved": False,
            "model_readings": {}, "jobs_completed": 0, "jobs_expected": 2,
        }]
    }
    queue = {"jobs": [{
        "id": "j1", "track": 3, "region_index": 4, "window_index": 1,
        "start": 20.0, "end": 24.0, "model": "large-v3", "status": "pending",
    }]}
    ledger = reconcile(adjudication, queue, [], "hash")
    assert ledger["regions"][0]["status"] == "escalation_incomplete"
    assert ledger["missing_job_ids"] == ["j1"]


def test_suspicious_track_cannot_be_cleared_by_three_model_agreement():
    adjudication = {
        "regions": [{
            "track": 1, "region_index": 1, "start": 1.0, "end": 2.0,
            "status": "suspected_asr_hallucination_on_nonlexical_track", "resolved": False,
            "model_readings": {"base.en": "same words", "small.en": "same words"},
            "jobs_completed": 2, "jobs_expected": 2,
        }]
    }
    job = {
        "id": "j1", "track": 1, "region_index": 1, "window_index": 1,
        "start": 1.0, "end": 2.0, "model": "large-v3", "status": "pending",
    }
    ledger = reconcile(
        adjudication, {"jobs": [job]},
        [{"job": job, "queue_sha256": "hash", "text": "same words"}],
        "hash", {1},
    )
    assert ledger["regions"][0]["status"] == "suspected_asr_hallucination_on_nonlexical_track"
    assert ledger["regions"][0]["raw_asr_status"] == "confirmed_missing_lyric"
