import numpy as np
from karaokeizer.role_classifier import classify_audio, summarize


def test_classifier_finds_monophonic_lead(tmp_path, monkeypatch):
    sample_rate = 22_050
    time = np.arange(sample_rate * 3) / sample_rate
    audio = 0.3 * np.sin(2 * np.pi * 440 * time)
    monkeypatch.setattr("librosa.load", lambda *_args, **_kwargs: (audio, sample_rate))
    windows = classify_audio(tmp_path / "unused.wav")
    assert summarize(windows)["dominant_role"] in {"lead", "mixed"}
    assert all(row["end"] > row["start"] for row in windows)


def test_summary_handles_silence():
    assert summarize([])["dominant_role"] == "rest"
