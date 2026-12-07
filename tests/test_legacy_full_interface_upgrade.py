import json

from karaokeizer.prepare_legacy_full_interface_upgrade import prepare


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_legacy_upgrade_state_is_bound_to_complete_lyric_evidence(tmp_path):
    source = tmp_path / "source"
    canonical = tmp_path / "canonical"
    candidate = tmp_path / "candidate"
    source.mkdir()
    (canonical / "multitrack").mkdir(parents=True)
    candidate.mkdir()
    (canonical / "multitrack" / "multistem-manifest.json").write_text("{}", encoding="utf-8")
    write_json(canonical / "pipeline-manifest.json", {
        "config": {"artist": "Artist", "album": "Album", "source_dir": str(source)},
        "tracks": [{"number": 1, "title": "Song"}],
    })
    write_json(candidate / "karaoke-verification.json", {
        "schema": "karaoke-overlay/v1",
        "pass": True,
        "tracks_built": 1,
    })
    aligned_dir = tmp_path / "aligned"
    aligned_dir.mkdir()
    alignment = tmp_path / "alignment.json"
    write_json(alignment, {
        "schema": "karaokeizer-ctc-timing-alignment/v1",
        "pass": True,
        "output_directory": str(aligned_dir),
        "tracks": [{"track": 1}],
    })
    lyrics = tmp_path / "lyrics.json"
    write_json(lyrics, {
        "schema": "karaokeizer-official-lyrics-application/v1",
        "pass": True,
        "tracks": [{"track": 1}],
    })
    policy = tmp_path / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    state_path, config_path = prepare(
        canonical,
        candidate,
        tmp_path / "work",
        alignment,
        lyrics,
        policy,
    )
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["status"] == "audio_truth_passed"
    assert state["karaoke_preview_directory"] == str(candidate.resolve())
    assert state["terminal_coverage"] == str(alignment.resolve())
    assert (candidate / "multitrack" / "multistem-manifest.json").is_file()
    assert json.loads(config_path.read_text(encoding="utf-8"))["output_dir"] == str(canonical.resolve())
