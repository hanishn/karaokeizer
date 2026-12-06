from karaokeizer.build_audio_truth_escalation import build_escalation


def test_escalation_excludes_confirmed_and_suspicious_regions() -> None:
    jobs = []
    for region in range(1, 5):
        for model in ("base.en", "small.en"):
            jobs.append({
                "id": f"{region}-{model}", "track": 1, "region_index": region,
                "window_index": 1, "model": model,
            })
    adjudication = {"regions": [
        {"track": 1, "region_index": 1, "status": "confirmed_missing_lyric"},
        {"track": 1, "region_index": 2, "status": "disputed_transcription"},
        {"track": 1, "region_index": 3, "status": "untranscribed_vocal_activity"},
        {"track": 1, "region_index": 4, "status": "suspected_asr_hallucination_on_nonlexical_track"},
    ]}
    queue = build_escalation({"jobs": jobs}, adjudication, "large-v3")
    assert queue["selected_region_count"] == 2
    assert queue["job_count"] == 2
    assert {job["region_index"] for job in queue["jobs"]} == {2, 3}
    assert all(job["model"] == "large-v3" for job in queue["jobs"])


def test_terminal_escalation_includes_every_adjudicated_region() -> None:
    jobs = []
    for region in range(1, 5):
        for model in ("base.en", "small.en"):
            jobs.append({
                "id": f"{region}-{model}", "track": 1, "region_index": region,
                "window_index": 1, "model": model,
            })
    adjudication = {"regions": [
        {"track": 1, "region_index": 1, "status": "confirmed_missing_lyric"},
        {"track": 1, "region_index": 2, "status": "disputed_transcription"},
        {"track": 1, "region_index": 3, "status": "untranscribed_vocal_activity"},
        {"track": 1, "region_index": 4, "status": "suspected_asr_hallucination_on_nonlexical_track"},
    ]}

    queue = build_escalation(
        {"jobs": jobs}, adjudication, "wav2vec2", all_regions=True,
    )

    assert queue["purpose"] == "terminal-cross-architecture-coverage"
    assert queue["selected_region_count"] == 4
    assert queue["job_count"] == 4
    assert {job["region_index"] for job in queue["jobs"]} == {1, 2, 3, 4}
