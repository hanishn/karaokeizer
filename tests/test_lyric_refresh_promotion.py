import json

import pytest
from karaokeizer.multistem import sha256
from karaokeizer.promote_lyric_refresh import validate_candidate, validate_evidence_chain


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def lyric_refresh_fixture(tmp_path):
    candidate = tmp_path / "candidate"
    canonical = tmp_path / "canonical"
    transcript_hash = "a" * 64
    data_path = candidate / "karaoke" / "data" / "01.karaoke.json"
    write_json(data_path, {"track": 1, "transcript_sha256": transcript_hash})
    write_json(canonical / "pipeline-manifest.json", {"tracks": [{"number": 1}]})
    write_json(candidate / "karaoke-verification.json", {
        "schema": "karaoke-overlay/v1",
        "pass": True,
        "tracks_built": 1,
        "tracks_expected": 1,
        "player": "Album - Karaoke.html",
        "artifacts": [{"path": "karaoke/data/01.karaoke.json", "sha256": sha256(data_path)}],
    })
    alignment = tmp_path / "alignment.json"
    write_json(alignment, {
        "schema": "karaokeizer-ctc-timing-alignment/v1",
        "pass": True,
        "tracks": [{"track": 1, "output_sha256": transcript_hash}],
    })
    return candidate, canonical, alignment, data_path


def test_lyric_refresh_candidate_is_bound_to_aligned_transcript(tmp_path):
    candidate, canonical, alignment, _ = lyric_refresh_fixture(tmp_path)
    _, numbers = validate_candidate(candidate, canonical, alignment)
    assert numbers == [1]


def test_lyric_refresh_rejects_unbound_karaoke_data(tmp_path):
    candidate, canonical, alignment, data_path = lyric_refresh_fixture(tmp_path)
    write_json(data_path, {"track": 1, "transcript_sha256": "b" * 64})
    verification_path = candidate / "karaoke-verification.json"
    verification = json.loads(verification_path.read_text(encoding="utf-8"))
    verification["artifacts"][0]["sha256"] = sha256(data_path)
    write_json(verification_path, verification)
    with pytest.raises(ValueError, match="not bound"):
        validate_candidate(candidate, canonical, alignment)


def test_lyric_refresh_rejects_unbound_official_text_report(tmp_path):
    alignment = tmp_path / "alignment.json"
    official = tmp_path / "official.json"
    write_json(alignment, {
        "schema": "karaokeizer-ctc-timing-alignment/v1",
        "pass": True,
        "tracks": [{"track": 1, "source_sha256": "a" * 64}],
    })
    write_json(official, {
        "schema": "karaokeizer-official-lyrics-application/v1",
        "pass": True,
        "tracks": [{"track": 1, "output_sha256": "b" * 64}],
    })
    with pytest.raises(ValueError, match="not bound"):
        validate_evidence_chain(alignment, official)
