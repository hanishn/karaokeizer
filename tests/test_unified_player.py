import hashlib
import json
import wave
from pathlib import Path

from karaokeizer.unified_player import build_unified_player, load_drum_feature


def _wav(path: Path) -> str:
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\0\0" * 80)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_unified_player_exposes_shared_shell_and_instrument_modules(tmp_path: Path):
    tracks = [
        {
            "number": 1,
            "title": "Song",
            "stems": [
                {"name": name, "label": name.title(), "file": f"media/{name}.flac"}
                for name in ("vocals", "drums", "bass", "guitar", "piano", "other")
            ],
        }
    ]
    player = build_unified_player(tmp_path, "Album", tracks, {})
    text = player.read_text(encoding="utf-8")
    assert "Perform" in text and "Instrument" in text and "Mix" in text
    assert "Bass (coming next)" in text and "Keys (coming next)" in text
    assert "function setView" in text
    assert "const DATA=" in text
    assert "Math.abs(x.audio.currentTime-master.currentTime)>.035" in text


def test_drum_feature_verifies_and_embeds_kits(tmp_path: Path):
    output = tmp_path / "out"
    parts = output / "media" / "01" / "drum-parts"
    parts.mkdir(parents=True)
    for name in ("kick", "snare", "hihat", "toms", "cymbals", "residual"):
        _wav(parts / f"{name}.wav")
    kit = tmp_path / "kit"
    kit.mkdir()
    digest = _wav(kit / "kick.wav")
    (kit / "kit.json").write_text(
        json.dumps(
            {
                "id": "test-kit",
                "name": "Test Kit",
                "samples": {"kick": {"file": "kick.wav", "sha256": digest}},
            }
        ),
        encoding="utf-8",
    )
    sequence = tmp_path / "sequence.json"
    sequence.write_text(json.dumps({"schema": "karaokeizer-drum-sequence/v1", "hits": []}), encoding="utf-8")
    feature = load_drum_feature(output, sequence, [kit / "kit.json"], parts)
    assert feature["kits"]["test-kit"]["samples"]["kick"].startswith("data:audio/wav;base64,")
    assert feature["original_parts"]["hats"].endswith("hihat.wav")
