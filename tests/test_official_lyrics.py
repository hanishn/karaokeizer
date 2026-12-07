import json

import pytest
from karaokeizer.apply_official_lyrics_evidence import (
    best_official_window,
    correct_document,
    evidence_track_pass,
    lyric_lines,
    source_token_coverage,
)
from karaokeizer.materialize_lrclib_lyrics import materialize
from karaokeizer.materialize_official_lyrics import extract_bandcamp_lyrics
from karaokeizer.materialize_official_lyrics import materialize as materialize_official


def test_bandcamp_lyrics_parser_extracts_only_lyrics_block():
    source = b'<div>ignore</div><div class="tralbumData lyricsText">First line<br>Second &amp; line</div><div>after</div>'
    assert extract_bandcamp_lyrics(source) == "First line\nSecond & line"


def test_official_manifest_can_explicitly_declare_an_instrumental(monkeypatch, tmp_path):
    manifest = tmp_path / "official.json"
    manifest.write_text(json.dumps({
        "tracks": [{
            "track": 1,
            "title": "Instrumental",
            "url": "https://artist.bandcamp.com/track/instrumental",
            "instrumental": True,
        }],
    }), encoding="utf-8")

    class Response:
        url = "https://artist.bandcamp.com/track/instrumental"
        content = b"<html><body>No lyric block</body></html>"

        def raise_for_status(self):
            return None

    monkeypatch.setattr("requests.get", lambda *args, **kwargs: Response())
    evidence = materialize_official(manifest, tmp_path / "evidence.json")
    assert evidence["tracks"][0]["instrumental"] is True
    assert evidence["tracks"][0]["lyrics"] == ""


def test_official_window_repairs_corrupted_asr_phrase():
    lines = lyric_lines("You were a wild thing\nPretending to be tame\nI was a wild thing")
    match = best_official_window("You were a I'll pray but ten to be tame I was a wild thing".split(), lines)
    assert match is not None
    assert match["distance"] < 0.4
    assert match["words"] == [
        "You", "were", "a", "wild", "thing", "Pretending", "to", "be", "tame", "I", "was", "a", "wild", "thing",
    ]


def test_official_correction_drops_unsupported_asr_hallucinations():
    document = {
        "segments": [{
            "start": 1.0,
            "end": 4.0,
            "text": "Thank you",
            "words": [{"text": "Thank", "start": 1.0, "end": 2.0}, {"text": "you", "start": 2.0, "end": 4.0}],
        }],
    }
    corrected, decisions = correct_document(document, "A completely different lyric line")
    assert corrected["segments"] == []
    assert decisions[0]["status"] == "rejected_unsupported_asr_text"


def test_source_backed_replacement_clears_stale_hallucination_disposition():
    document = {
        "quality_status": "rejected_probable_hallucination",
        "segments": [{
            "start": 1.0,
            "end": 3.0,
            "text": "hello world",
            "words": [
                {"text": "hello", "start": 1.0, "end": 2.0},
                {"text": "world", "start": 2.0, "end": 3.0},
            ],
        }],
    }
    corrected, decisions = correct_document(document, "Hello world")
    assert decisions[0]["status"] == "official_text_applied"
    assert corrected["quality_status"] == "source_backed_pending_ctc"
    assert corrected["segments"]


def test_declared_instrumental_evidence_passes_with_no_applied_chunks():
    assert evidence_track_pass({"instrumental": True}, []) is True
    assert evidence_track_pass({"instrumental": False}, []) is False


def test_sparse_source_match_fails_lexical_completeness_gate():
    lyrics = "one two three four five six seven eight nine ten eleven twelve"
    decisions = [{
        "status": "official_text_applied",
        "official_token_start": 0,
        "official_token_end": 2,
    }]
    covered, total, ratio = source_token_coverage(lyrics, decisions)
    assert (covered, total) == (2, 12)
    assert ratio < 0.25
    assert evidence_track_pass({"instrumental": False, "lyrics": lyrics}, decisions) is False


def test_lrclib_materializer_binds_exact_album_identity(monkeypatch, tmp_path):
    manifest = tmp_path / "album.json"
    manifest.write_text(json.dumps({
        "config": {"artist": "The Midnight", "album": "Days of Thunder"},
        "tracks": [{
            "number": 1,
            "title": "The Years (prologue)",
            "source_audio": {"duration_seconds": 368.68},
        }],
    }), encoding="utf-8")
    payload = {
        "id": 275199,
        "trackName": "The Years (Prologue)",
        "artistName": "The Midnight",
        "albumName": "Days of Thunder",
        "duration": 369.0,
        "instrumental": False,
        "plainLyrics": "One line\nAnother line",
    }

    class Response:
        url = "https://lrclib.net/api/get?track=bound"
        content = json.dumps(payload).encode()

        def raise_for_status(self):
            return None

        def json(self):
            return payload

    monkeypatch.setattr("requests.get", lambda *args, **kwargs: Response())
    evidence = materialize(manifest, tmp_path / "evidence.json")
    assert evidence["pass"] is True
    assert evidence["tracks"][0]["source_record_id"] == 275199
    assert evidence["tracks"][0]["source_role"] == "community-maintained-lrclib-lyrics"


def test_lrclib_materializer_rejects_identity_mismatch(monkeypatch, tmp_path):
    manifest = tmp_path / "album.json"
    manifest.write_text(json.dumps({
        "config": {"artist": "Expected Artist", "album": "Expected Album"},
        "tracks": [{"number": 1, "title": "Expected Song", "source_audio": {"duration_seconds": 180}}],
    }), encoding="utf-8")
    payload = {
        "id": 1,
        "trackName": "Wrong Song",
        "artistName": "Expected Artist",
        "albumName": "Expected Album",
        "duration": 180,
        "instrumental": False,
        "plainLyrics": "text",
    }

    class Response:
        url = "https://lrclib.net/api/get?id=1"
        content = json.dumps(payload).encode()

        def raise_for_status(self):
            return None

        def json(self):
            return payload

    monkeypatch.setattr("requests.get", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match="track identity mismatch"):
        materialize(manifest, tmp_path / "evidence.json")
