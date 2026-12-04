import numpy as np
import soundfile as sf
from karaokeizer.audit_karaoke_album import lyric_metrics, pitch_metrics, sha256, sonic_metrics, vocal_alignment


def write_audio(path, audio, sample_rate=8000):
    sf.write(path, audio, sample_rate, subtype="FLOAT")


def test_degenerate_silent_vocal_stem_cannot_pass_as_vocal_track(tmp_path):
    time = np.arange(8000) / 8000
    source_audio = (0.2 * np.sin(2 * np.pi * 220 * time)).astype(np.float32)
    source, vocal, accompaniment = (tmp_path / name for name in ("source.wav", "vocal.wav", "music.wav"))
    write_audio(source, source_audio)
    write_audio(vocal, np.zeros_like(source_audio))
    write_audio(accompaniment, source_audio)
    metrics = sonic_metrics(source, vocal, accompaniment, {"status": "pass", "track_type": "vocal"})
    assert "degenerate_or_silent_vocal_stem" in metrics["failures"]
    assert not metrics["pass"]


def test_separation_review_is_bound_to_exact_audio_hashes(tmp_path):
    time = np.arange(8000) / 8000
    source_audio = (0.2 * np.sin(2 * np.pi * 220 * time)).astype(np.float32)
    source, vocal, accompaniment = (tmp_path / name for name in ("source.wav", "vocal.wav", "music.wav"))
    write_audio(source, source_audio)
    write_audio(vocal, source_audio * 0.5)
    write_audio(accompaniment, source_audio * 0.5)
    stale_review = {
        "status": "pass",
        "track_type": "vocal",
        "source_sha256": sha256(source),
        "vocal_sha256": "0" * 64,
        "accompaniment_sha256": sha256(accompaniment),
    }

    metrics = sonic_metrics(source, vocal, accompaniment, stale_review)
    assert "separation_review_hash_mismatch" in metrics["failures"]
    assert not metrics["pass"]


def test_empty_lyrics_require_explicit_instrumental_classification(tmp_path):
    vocal = tmp_path / "vocal.wav"
    write_audio(vocal, np.ones(8000, dtype=np.float32) * 0.05)
    audit = {"failures": [], "warnings": []}
    assert not lyric_metrics({"segments": []}, audit)["pass"]
    assert not vocal_alignment(vocal, [], 1.0)["pass"]
    assert not pitch_metrics({"words": [], "note_events": []})["pass"]
    assert lyric_metrics({"segments": []}, audit, allow_empty=True)["pass"]


def test_sustained_vocal_phrase_without_words_blocks_promotion(tmp_path):
    sample_rate = 8000
    time = np.arange(sample_rate * 4) / sample_rate
    vocal = tmp_path / "vocal.wav"
    write_audio(vocal, (0.2 * np.sin(2 * np.pi * 220 * time)).astype(np.float32), sample_rate)
    segments = [{
        "start": 0.0,
        "end": 1.0,
        "words": [{"text": "covered", "start": 0.0, "end": 1.0}],
    }]

    metrics = vocal_alignment(vocal, segments, 4.0)

    assert "sustained_vocal_regions_have_no_lyrics" in metrics["failures"]
    assert metrics["uncovered_vocal_regions"]
    assert not metrics["pass"]


def test_short_missing_phrase_blocks_even_when_album_coverage_is_high(tmp_path):
    """Regression for a chorus-sized omission inside an otherwise covered song."""

    sample_rate = 8000
    duration = 180.0
    time = np.arange(int(sample_rate * duration)) / sample_rate
    vocal = tmp_path / "vocal.wav"
    write_audio(vocal, (0.2 * np.sin(2 * np.pi * 220 * time)).astype(np.float32), sample_rate)
    segments = [{
        "start": 0.0,
        "end": duration,
        "words": [
            {"text": "before", "start": 0.0, "end": 141.5},
            {"text": "after", "start": 144.7, "end": duration},
        ],
    }]

    metrics = vocal_alignment(vocal, segments, duration)

    assert metrics["active_vocal_coverage"] > 0.95
    assert any(
        region["start"] <= 141.6 and region["end"] >= 144.6
        for region in metrics["uncovered_vocal_regions"]
    )
    assert "sustained_vocal_regions_have_no_lyrics" in metrics["failures"]
    assert not metrics["pass"]
