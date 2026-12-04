from pathlib import Path

from karaokeizer.multistem import STEMS, build_player


def test_player_exposes_honest_stems_and_sync_controls(tmp_path: Path):
    rows = [{"name": name, "label": name.title(), "file": f"media/{name}.flac"} for name in STEMS]
    player = build_player(tmp_path, "Album", [{"number": 1, "title": "Song", "stems": rows}])
    text = player.read_text(encoding="utf-8")
    assert "Mute" in text and "Solo" in text
    assert "Math.abs(x.audio.currentTime-master.currentTime)>.035" in text
    assert "semantic lead/chord splits" in text
    assert all(f"media/{name}.flac" in text for name in STEMS)
