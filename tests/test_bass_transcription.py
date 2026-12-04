import numpy as np
from karaokeizer.bass_transcription import _events_from_frames


def test_stable_frames_collapse_and_onsets_rearticulate_notes():
    midi = np.array([40.0] * 10)
    voiced = np.ones(10, dtype=bool)
    confidence = np.full(10, 0.9)
    times = np.arange(10) * 0.05
    events = _events_from_frames(midi, voiced, confidence, times, 0.05, np.array([0.25]))
    assert len(events) == 2
    assert [event["midi"] for event in events] == [40, 40]
    assert events[0]["note"] == "E2"


def test_short_unvoiced_gap_is_merged():
    midi = np.array([45.0, 45.0, np.nan, 45.0, 45.0])
    voiced = np.array([True, True, False, True, True])
    confidence = np.full(5, 0.8)
    times = np.arange(5) * 0.05
    events = _events_from_frames(midi, voiced, confidence, times, 0.05, np.array([]))
    assert len(events) == 1
    assert events[0]["note"] == "A2"


def test_repeated_eighth_notes_at_one_pitch_remain_separate():
    midi = np.array([40.0] * 32)
    voiced = np.ones(32, dtype=bool)
    confidence = np.full(32, 0.9)
    times = np.arange(32) * 0.025
    onsets = np.array([0.0, 0.2, 0.4, 0.6])
    events = _events_from_frames(midi, voiced, confidence, times, 0.025, onsets)
    assert len(events) == 4
    assert [event["start"] for event in events] == [0.0, 0.2, 0.4, 0.6]
    assert all(event["midi"] == 40 for event in events)
