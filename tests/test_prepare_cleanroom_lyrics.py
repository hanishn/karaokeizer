import json
import sys

import karaokeizer.prepare_cleanroom_lyrics as module


def test_prepare_cli_uses_exact_source_provider_by_default(monkeypatch, tmp_path, capsys):
    captured = {}

    def fake_prepare(state, revision, official_manifest, *, lyrics_provider, resume, activate):
        captured.update({
            "state": state,
            "lyrics_provider": lyrics_provider,
            "official_manifest": official_manifest,
        })
        return {"pass": True, "transcript_directory": str(tmp_path / "aligned")}

    monkeypatch.setattr(module, "prepare", fake_prepare)
    monkeypatch.setattr(sys, "argv", ["prepare_cleanroom_lyrics", "--state", str(tmp_path / "state.json")])
    assert module.main() == 0
    assert captured["lyrics_provider"] == "auto"
    assert captured["official_manifest"] is None
    assert json.loads(capsys.readouterr().out)["pass"] is True


def test_lyric_failure_materializes_resumable_blocker(tmp_path):
    state_path = tmp_path / "cleanroom-state.json"
    state_path.write_text(json.dumps({
        "schema": "karaokeizer-cleanroom-run/v1",
        "status": "audio_truth_passed",
        "stage": "audio_truth",
    }), encoding="utf-8")
    module.mark_blocked(state_path, ValueError("source evidence unavailable"))
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["status"] == "blocked_lyric_preparation"
    assert state["stage"] == "lyric_preparation"
    assert state["blocker"] == "source evidence unavailable"


def test_lyric_evidence_must_cover_the_complete_album(tmp_path):
    album = tmp_path / "pipeline-manifest.json"
    album.write_text(json.dumps({"tracks": [{"number": 1}, {"number": 2}]}), encoding="utf-8")
    evidence = {"tracks": [{"track": 1}]}
    try:
        module.validate_evidence_inventory(evidence, album)
    except ValueError as error:
        assert "inventory mismatch" in str(error)
    else:
        raise AssertionError("partial lyric evidence was accepted")
