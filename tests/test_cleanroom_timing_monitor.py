from pathlib import Path

from tools.monitor_cleanroom_timings import summarize, track_from_path


def test_track_number_is_recovered_from_album_paths() -> None:
    assert track_from_path(Path("stems/htdemucs/Artist - Album - 07 Song/no_vocals.wav")) == 7
    assert track_from_path(Path("output/03 - Song (Instrumental).flac")) == 3


def test_summary_reports_sequential_per_track_stage_durations() -> None:
    events = [
        {"type": "artifact", "stage": "separation_complete", "track": 1, "artifact_mtime_epoch": 110.0},
        {"type": "artifact", "stage": "separation_complete", "track": 2, "artifact_mtime_epoch": 125.5},
        {
            "type": "state",
            "status": "full_interface_ready_for_validation",
            "stage": "full-interface-complete",
            "terminal": True,
            "observed_epoch": 130.0,
        },
    ]

    summary = summarize(events, 100.0)
    assert summary["elapsed_wall_seconds"] == 30.0
    assert summary["sequential_track_seconds"]["stem_separation"] == {"1": 10.0, "2": 15.5}
    assert summary["terminal_status"] == "full_interface_ready_for_validation"
    assert summary["resources"]["samples"] == 0


def test_summary_reports_model_completion_throughput() -> None:
    events = [
        {"type": "artifact", "stage": "targeted_asr_complete", "track": 1, "model": "small.en", "artifact_mtime_epoch": 100.0},
        {"type": "artifact", "stage": "targeted_asr_complete", "track": 2, "model": "small.en", "artifact_mtime_epoch": 112.0},
        {"type": "artifact", "stage": "targeted_asr_complete", "track": 3, "model": "small.en", "artifact_mtime_epoch": 130.0},
    ]

    summary = summarize(events, 90.0)
    assert summary["model_throughput"]["small.en"] == {
        "completed_jobs": 3,
        "completion_span_seconds": 30.0,
        "mean_completion_gap_seconds": 15.0,
    }
