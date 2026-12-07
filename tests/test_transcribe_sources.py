from pathlib import Path

import pytest
from karaokeizer.transcribe_karaoke_vocals import resolve_track_audio


def test_original_mix_failover_uses_manifest_source_file(tmp_path):
    stems = tmp_path / "stems"
    sources = tmp_path / "sources"
    stems.mkdir()
    sources.mkdir()
    source = sources / "01 Song.wav"
    source.write_bytes(b"audio")
    resolved, role, manifest_value = resolve_track_audio(
        {"source_file": source.name, "vocal_stem": "htdemucs/01 Song/vocals.wav"},
        stems,
        sources,
    )
    assert resolved == source.resolve()
    assert role == "original_mix"
    assert manifest_value == source.name


def test_original_mix_failover_rejects_source_escape(tmp_path):
    stems = tmp_path / "stems"
    sources = tmp_path / "sources"
    stems.mkdir()
    sources.mkdir()
    escaped = tmp_path / "escape.wav"
    escaped.write_bytes(b"audio")
    with pytest.raises(ValueError, match="escapes its trusted root"):
        resolve_track_audio({"source_file": str(Path("..") / escaped.name)}, stems, sources)
