from __future__ import annotations

import json
import wave
from pathlib import Path

import pytest
from karaokeizer.finish_cleanroom_interface import (
    _publish,
    audit_full_interface,
    drumscript_events_path,
    finish,
    validate_policy,
)
from karaokeizer.multistem import sha256

ROOT = Path(__file__).resolve().parents[1]


def _wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\0\0" * 80)


def test_policy_rejects_partial_album_instrument_scope() -> None:
    policy = json.loads((ROOT / "config" / "full-interface-policy.json").read_text(encoding="utf-8"))
    policy["drum_scope"] = "selected_track"
    with pytest.raises(ValueError, match="all tracks"):
        validate_policy(policy)


def test_full_interface_publication_stages_and_preserves_recovery_backup(tmp_path):
    candidate = tmp_path / "candidate"
    canonical = tmp_path / "canonical"
    (candidate / "karaoke").mkdir(parents=True)
    (canonical / "karaoke").mkdir(parents=True)
    (candidate / "karaoke" / "data.json").write_text("new", encoding="utf-8")
    (canonical / "karaoke" / "data.json").write_text("old", encoding="utf-8")
    _publish(candidate, canonical)
    assert (canonical / "karaoke" / "data.json").read_text(encoding="utf-8") == "new"
    backups = list(canonical.glob(".karaoke.backup-*"))
    assert len(backups) == 1
    assert (backups[0] / "data.json").read_text(encoding="utf-8") == "old"


def test_drumscript_adapter_uses_version_04_output_contract(tmp_path: Path) -> None:
    assert drumscript_events_path(tmp_path) == tmp_path / "outputs" / "drums_transcription.json"


def test_audit_fails_when_even_one_album_track_lacks_full_evidence(tmp_path: Path) -> None:
    policy = json.loads((ROOT / "config" / "full-interface-policy.json").read_text(encoding="utf-8"))
    candidate = tmp_path / "candidate"
    multitrack = candidate / "multitrack"
    rows = []
    for number in (1, 2):
        stems = []
        for name in policy["required_stems"]:
            path = multitrack / "media" / f"{number:02d}" / f"{name}.wav"
            _wav(path)
            stems.append({"name": name, "label": name.title(), "file": path.relative_to(multitrack).as_posix(), "sha256": sha256(path)})
        rows.append({"number": number, "title": f"Track {number}", "stems": stems})
    manifest = multitrack / "multistem-manifest.json"
    manifest.write_text(json.dumps({"schema": "karaokeizer-multistem/v1", "tracks": rows}), encoding="utf-8")

    bass = multitrack / "bass-transcriptions" / "01-bass.json"
    bass.parent.mkdir()
    bass.write_text(json.dumps({"schema": "karaokeizer-bass-transcription/v1", "track_number": 1}), encoding="utf-8")
    parts = multitrack / "media" / "01" / "drum-parts"
    for name in policy["drum_part_names"]:
        _wav(parts / f"{name}.wav")
    sequence = multitrack / "track-01 - Drum Sequence.json"
    sequence.write_text(json.dumps({"schema": "karaokeizer-drum-sequence/v1", "hits": []}), encoding="utf-8")
    player = candidate / "Album - Karaoke.html"
    player.write_text(
        "<style>/* karaokeizer-instrument-workspaces/v1 */</style>"
        + "".join(f'<button data-workspace="{name}"></button>' for name in policy["required_workspaces"])
        + '<div id="operator-shell"></div><section id="party-display"></section>'
        + '<script data-schema="karaokeizer-instrument-workspaces/v1"></script>',
        encoding="utf-8",
    )

    result = audit_full_interface(candidate, player, policy, [1, 2], manifest, [bass], {1: (sequence, parts)}, [])

    assert result["pass"] is False
    assert "bass transcription track set differs" in " ".join(result["failures"])
    assert "drum feature track set differs" in " ".join(result["failures"])
    assert "drum-kit set is incomplete" in " ".join(result["failures"])


def test_ready_receipt_resume_is_idempotent_without_rebuilding(tmp_path: Path) -> None:
    policy_source = ROOT / "config" / "full-interface-policy.json"
    policy = json.loads(policy_source.read_text(encoding="utf-8"))
    policy_path = tmp_path / "full-interface-policy.json"
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    output = tmp_path / "output"
    output.mkdir()
    (output / "pipeline-manifest.json").write_text(
        json.dumps({"tracks": [{"number": 1, "title": "Track"}]}), encoding="utf-8"
    )
    player = output / "Album - Karaoke.html"
    player.write_text("already published", encoding="utf-8")
    receipt = output / "full-interface-verification.json"
    receipt.write_text(
        json.dumps(
            {
                "schema": policy["receipt_schema"],
                "pass": True,
                "policy_sha256": sha256(policy_path),
                "timing_schema": policy["timing_schema"],
                "player": player.name,
                "player_sha256": sha256(player),
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "album-config.json"
    config.write_text("{}", encoding="utf-8")
    state = tmp_path / "cleanroom-state.json"
    state.write_text(
        json.dumps(
            {
                "status": "full_interface_ready_for_validation",
                "work_directory": str(tmp_path),
                "output_directory": str(output),
                "full_interface_receipt": str(receipt),
            }
        ),
        encoding="utf-8",
    )

    assert finish(state, config, policy_path, tmp_path / "unused", tmp_path / "unused", tmp_path / "unused") == player
