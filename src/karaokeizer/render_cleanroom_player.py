"""Render a full karaoke validation player from a passed clean-room run."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _write_json_atomic(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def render(state_path: Path, ssli_root: Path, output_name: str) -> Path:
    state_path = state_path.resolve(strict=True)
    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    if state.get("status") != "audio_truth_passed":
        raise ValueError("full karaoke rendering requires audio_truth_passed")
    existing = state.get("karaoke_preview_directory")
    if existing:
        existing_root = Path(str(existing)).resolve(strict=True)
        players = list(existing_root.glob("* - Karaoke.html"))
        if len(players) == 1:
            return players[0]
        raise ValueError("recorded karaoke preview does not contain exactly one full player")
    cycles = state.get("cycles")
    transcript_directory = state.get("timing_aligned_transcripts") or state.get("final_transcripts")
    if not transcript_directory and isinstance(cycles, list) and cycles:
        transcript_directory = cycles[-1].get("output_transcripts")
    if not transcript_directory:
        raise ValueError("clean-room state does not identify the terminal transcript generation")

    work_root = Path(str(state["work_directory"])).resolve(strict=True)
    media_root = Path(str(state["output_directory"])).resolve(strict=True)
    output = work_root / output_name
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"render target is not empty: {output}")
    command = [
        sys.executable,
        "-m",
        "karaokeizer.build_karaoke_overlay",
        "--album-manifest",
        str(media_root / "pipeline-manifest.json"),
        "--transcripts",
        str(Path(str(transcript_directory)).resolve(strict=True)),
        "--output-dir",
        str(output),
        "--media-root",
        str(media_root),
        "--stem-root",
        str(work_root / "stems"),
        "--ssli-root",
        str(ssli_root.resolve(strict=True)),
    ]
    subprocess.run(command, check=True)
    players = list(output.glob("* - Karaoke.html"))
    if len(players) != 1:
        raise ValueError("render did not produce exactly one full karaoke player")
    state["karaoke_preview_directory"] = str(output.resolve())
    state["karaoke_player"] = players[0].name
    _write_json_atomic(state_path, state)
    return players[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--ssli-root", required=True, type=Path)
    parser.add_argument("--output-name", default="karaoke-preview-current")
    args = parser.parse_args()
    try:
        player = render(args.state, args.ssli_root, args.output_name)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    print(player)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
