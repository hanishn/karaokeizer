from __future__ import annotations

import json
from pathlib import Path

import pytest
from karaokeizer.render_cleanroom_player import render


def test_render_refuses_run_before_audio_truth_passes(tmp_path: Path) -> None:
    state = tmp_path / "cleanroom-state.json"
    state.write_text(json.dumps({"status": "running"}), encoding="utf-8")

    with pytest.raises(ValueError, match="audio_truth_passed"):
        render(state, tmp_path, "preview")


def test_render_reuses_recorded_full_player(tmp_path: Path) -> None:
    preview = tmp_path / "preview"
    preview.mkdir()
    player = preview / "Album - Karaoke.html"
    player.write_text("full", encoding="utf-8")
    state = tmp_path / "cleanroom-state.json"
    state.write_text(
        json.dumps({"status": "audio_truth_passed", "karaoke_preview_directory": str(preview), "cycles": []}),
        encoding="utf-8",
    )

    assert render(state, tmp_path, "unused") == player
