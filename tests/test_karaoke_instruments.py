import hashlib
import json
import wave
from pathlib import Path

from karaokeizer.karaoke_instruments import MARKER, integrate_instrument_workspaces


def _wav(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\0\0" * 80)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_instruments_are_injected_into_primary_karaoke_structure(tmp_path: Path):
    player = tmp_path / "Album - Karaoke.html"
    player.write_text(
        '<html><head><style></style></head><body><main><audio id="audio" controls preload="metadata"></audio>'
        '<div class="performance-status"></div><details id="track-picker" open></details><script>'
        "const tracks=[{track:1}],audio=document.querySelector('#audio');let current=0;"
        "</script></main></body></html>",
        encoding="utf-8",
    )
    multitrack = tmp_path / "multitrack"
    manifest = multitrack / "multistem-manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(
        json.dumps(
            {
                "schema": "karaokeizer-multistem/v1",
                "tracks": [
                    {
                        "number": 1,
                        "title": "Song",
                        "stems": [
                            {"name": name, "label": name.title(), "file": f"media/01/{name}.flac"}
                            for name in ("vocals", "drums", "bass", "guitar", "piano", "other")
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    parts = multitrack / "media" / "01" / "drum-parts"
    for name in ("kick", "snare", "hihat", "toms", "cymbals", "residual"):
        _wav(parts / f"{name}.wav")
    kit = tmp_path / "kit"
    digest = _wav(kit / "kick.wav")
    (kit / "kit.json").write_text(
        json.dumps(
            {
                "id": "fixture",
                "name": "Fixture Kit",
                "samples": {"kick": {"file": "kick.wav", "sha256": digest}},
            }
        ),
        encoding="utf-8",
    )
    sequence = tmp_path / "sequence.json"
    sequence.write_text(json.dumps({"schema": "karaokeizer-drum-sequence/v1", "hits": []}), encoding="utf-8")

    integrate_instrument_workspaces(player, manifest, 1, sequence, parts, [kit / "kit.json"])
    text = player.read_text(encoding="utf-8")
    assert MARKER in text
    assert 'id="karaoke-stage"' in text
    assert 'id="drums-stage"' in text
    assert 'id="mix-stage"' in text
    assert "instrumentSetWorkspace" in text
    assert "More instruments" in text and "Bass" in text
    assert "multitrack/media/01/bass.flac" in text

    # Re-running upgrades the generated integration instead of duplicating it.
    integrate_instrument_workspaces(player, manifest, 1, sequence, parts, [kit / "kit.json"])
    upgraded = player.read_text(encoding="utf-8")
    assert upgraded.count('id="workspace-nav"') == 1
    assert upgraded.count('id="drums-stage"') == 1
