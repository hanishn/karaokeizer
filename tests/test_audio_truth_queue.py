from pathlib import Path

from karaokeizer.build_audio_truth_queue import build_queue


def test_queue_expands_every_window_across_independent_models(tmp_path: Path) -> None:
    vocal = tmp_path / "vocals.wav"
    vocal.write_bytes(b"audio")
    manifest = {"tracks": [{"number": 1, "title": "Song", "vocal_stem": str(vocal)}]}
    ledger = {
        "tracks": [{
            "track": 1,
            "evidence": {},
            "regions": [{"target_windows": [
                {"start": 1, "end": 9},
                {"start": 7.5, "end": 12},
            ]}],
        }],
    }
    queue = build_queue(ledger, manifest, tmp_path, ["base.en", "small.en"])
    assert queue["job_count"] == 4
    assert len({job["id"] for job in queue["jobs"]}) == 4
    assert all(job["status"] == "pending" for job in queue["jobs"])


def test_queue_rejects_stale_vocal_hash(tmp_path: Path) -> None:
    vocal = tmp_path / "vocals.wav"
    vocal.write_bytes(b"audio")
    manifest = {"tracks": [{"number": 1, "title": "Song", "vocal_stem": str(vocal)}]}
    ledger = {"tracks": [{"track": 1, "evidence": {"vocal_sha256": "stale"}, "regions": []}]}
    try:
        build_queue(ledger, manifest, tmp_path, ["base.en", "small.en"])
    except ValueError as error:
        assert "stale vocal evidence" in str(error)
    else:
        raise AssertionError("stale vocal evidence was accepted")
