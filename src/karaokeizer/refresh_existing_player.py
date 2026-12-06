"""Repeatably refresh a verified legacy player with the current shared renderers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .build_karaoke_overlay import build_html
from .karaoke_instruments import integrate_album_instrument_workspaces


def refresh(
    output: Path,
    stem_manifest: Path,
    drum_features: list[tuple[int, Path, Path]],
    sample_kits: list[Path],
    bass_transcriptions: list[Path],
    bass_track: int | None = None,
) -> Path:
    """Re-render from persisted evidence, then reapply the shared instrument workspace."""
    output = output.resolve(strict=True)
    album = json.loads((output / "pipeline-manifest.json").read_text(encoding="utf-8-sig"))
    data_paths = sorted((output / "karaoke" / "data").glob("*.karaoke.json"))
    tracks = [json.loads(path.read_text(encoding="utf-8-sig")) for path in data_paths]
    expected = [int(row["number"]) for row in album.get("tracks", [])]
    actual = [int(row["track"]) for row in tracks]
    if actual != expected:
        raise ValueError(f"karaoke evidence track set differs from the album manifest: {actual} != {expected}")
    player = build_html(output, album, tracks)
    feature_map: dict[int, tuple[Path, Path]] = {}
    for number, sequence, parts in drum_features:
        if number in feature_map:
            raise ValueError(f"duplicate drum feature track: {number}")
        feature_map[number] = (sequence.resolve(strict=True), parts.resolve(strict=True))
    return integrate_album_instrument_workspaces(
        player,
        stem_manifest.resolve(strict=True),
        feature_map,
        [path.resolve(strict=True) for path in sample_kits],
        bass_track=bass_track,
        bass_transcription=[path.resolve(strict=True) for path in bass_transcriptions],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--stem-manifest", required=True, type=Path)
    parser.add_argument("--drum-feature", action="append", nargs=3, metavar=("TRACK", "SEQUENCE", "PARTS"), default=[])
    parser.add_argument("--sample-kit", action="append", type=Path, default=[])
    parser.add_argument("--bass-transcription", action="append", type=Path, default=[])
    parser.add_argument("--bass-track", type=int, help="Track number for one legacy transcription without track_number")
    args = parser.parse_args()
    player = refresh(
        args.output_dir,
        args.stem_manifest,
        [(int(number), Path(sequence), Path(parts)) for number, sequence, parts in args.drum_feature],
        args.sample_kit,
        args.bass_transcription,
        args.bass_track,
    )
    print(player)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
