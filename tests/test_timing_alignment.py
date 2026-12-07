
import hashlib
import json

from karaokeizer.align_karaoke_transcript_timings import (
    WordRef,
    align_directory,
    alignment_track_pass,
    apply_alignment,
    normalized_token,
    timing_chunks,
)


def test_normalized_token_preserves_only_supported_ctc_lexical_characters():
    assert normalized_token("  Don’t—stop! ") == "DON'TSTOP"
    assert normalized_token("♪") == ""


def test_timing_chunks_prefer_a_pause_after_the_target_window():
    refs = [
        WordRef(0, 0, "one", 0.0, 0.5),
        WordRef(0, 1, "two", 10.0, 10.5),
        WordRef(0, 2, "three", 33.0, 33.5),
        WordRef(0, 3, "four", 33.6, 34.0),
    ]
    chunks = timing_chunks(refs, preferred_seconds=32.0, hard_seconds=45.0)
    assert [[word.text for word in chunk] for chunk in chunks] == [["one"], ["two"], ["three", "four"]]


def test_apply_alignment_changes_only_timing_and_records_provenance():
    transcript = {
        "track": 1,
        "title": "Song",
        "segments": [{
            "start": 1.0,
            "end": 3.0,
            "text": "hello world",
            "words": [
                {"text": "hello", "start": 1.0, "end": 2.0, "probability": 0.9},
                {"text": "world", "start": 2.0, "end": 3.0, "probability": 0.8},
            ],
        }],
    }
    rows = [
        {"segment_index": 0, "word_index": 0, "start": 1.6, "end": 2.1, "ctc_confidence": 0.7},
        {"segment_index": 0, "word_index": 1, "start": 2.2, "end": 3.1, "ctc_confidence": 0.8},
    ]
    aligned = apply_alignment(transcript, rows, {"schema": "test"})
    assert transcript["segments"][0]["words"][0]["start"] == 1.0
    assert aligned["segments"][0]["start"] == 1.6
    assert aligned["segments"][0]["end"] == 3.1
    assert aligned["segments"][0]["text"] == "hello world"
    assert aligned["segments"][0]["words"][0]["probability"] == 0.9
    assert aligned["segments"][0]["words"][0]["timing_source"] == "ctc_forced_alignment"
    assert aligned["timing_alignment"] == {"schema": "test"}


def test_apply_alignment_removes_every_rejected_hallucination_word():
    transcript = {
        "track": 2,
        "quality_status": "rejected_probable_hallucination",
        "segments": [{
            "start": 1.0,
            "end": 2.0,
            "text": "Thank you.",
            "words": [{"text": "Thank you.", "start": 1.0, "end": 2.0}],
        }],
    }
    aligned = apply_alignment(transcript, [], {"schema": "test"}, {(0, 0)})
    assert aligned["segments"] == []
    assert aligned["timing_alignment"] == {"schema": "test"}


def test_alignment_rejects_a_vocal_payload_when_every_word_lacks_ctc_support():
    refs = [WordRef(0, 0, "hello", 1.0, 2.0), WordRef(0, 1, "world", 2.0, 3.0)]
    assert alignment_track_pass(refs, [], {(0, 0), (0, 1)}) is False
    assert alignment_track_pass([], [], set()) is True


def test_alignment_reuses_only_exact_hash_bound_track_checkpoint(tmp_path):
    transcripts = tmp_path / "transcripts"
    stems = tmp_path / "stems" / "htdemucs" / "Album - 01 Song"
    previous = tmp_path / "previous"
    transcripts.mkdir()
    stems.mkdir(parents=True)
    previous.mkdir()
    transcript = transcripts / "01 - Song.whisper.json"
    transcript.write_text(json.dumps({"track": 1, "title": "Song", "segments": []}), encoding="utf-8")
    vocal = stems / "vocals.wav"
    vocal.write_bytes(b"vocal checkpoint")
    prior_output = previous / transcript.name
    prior_output.write_text(json.dumps({"track": 1, "segments": [], "timing_alignment": {}}), encoding="utf-8")

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    reuse_report = tmp_path / "reuse.json"
    reuse_report.write_text(json.dumps({
        "schema": "karaokeizer-ctc-timing-alignment/v1",
        "pass": True,
        "tracks": [{
            "track": 1,
            "source_sha256": digest(transcript),
            "vocal_sha256": digest(vocal),
            "output": str(prior_output),
            "output_sha256": digest(prior_output),
            "word_count": 0,
            "aligned_word_count": 0,
            "rejected_alignment_word_count": 0,
            "large_start_shift_count": 0,
            "pass": True,
        }],
    }), encoding="utf-8")
    report = align_directory(
        transcripts,
        tmp_path / "stems",
        tmp_path / "aligned",
        tmp_path / "report.json",
        reuse_report=reuse_report,
    )
    assert report["pass"] is True
    assert report["summary"]["reused_tracks"] == 1
    assert report["tracks"][0]["reused_exact_checkpoint"] is True
