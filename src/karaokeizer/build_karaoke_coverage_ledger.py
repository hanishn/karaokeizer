"""Build a hash-bound remediation ledger for sustained uncovered vocal regions."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import soundfile as sf

from .audit_karaoke_album import merge_remediation_regions, sha256, vocal_alignment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--album-manifest", required=True, type=Path)
    parser.add_argument("--stem-root", required=True, type=Path)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--tracks", default="", help="Optional comma-separated track numbers")
    parser.add_argument("--padding", type=float, default=0.8)
    args = parser.parse_args()

    album = json.loads(args.album_manifest.read_text(encoding="utf-8"))
    selected = {int(value) for value in args.tracks.split(",") if value.strip()}
    stem_root = args.stem_root.resolve(strict=True)
    rows = []
    for track in album["tracks"]:
        number = int(track["number"])
        if selected and number not in selected:
            continue
        # Album titles may legally end in punctuation (for example
        # ``Brooklyn. Friday. Love.``).  Validate the complete filename/path,
        # rather than rejecting a title that is only unsafe as a *directory*
        # component on Windows.
        transcript_root = args.transcripts.resolve(strict=True)
        transcript_path = (
            transcript_root / f"{number:02d} - {track['title']}.whisper.json"
        ).resolve(strict=True)
        if not transcript_path.is_relative_to(transcript_root):
            raise ValueError(f"transcript escapes --transcripts: {transcript_path}")
        transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        vocal_path = (stem_root / track["vocal_stem"]).resolve(strict=True)
        if not vocal_path.is_relative_to(stem_root):
            raise ValueError(f"vocal stem escapes --stem-root: {track['vocal_stem']}")
        info = sf.info(vocal_path)
        alignment = vocal_alignment(vocal_path, transcript.get("segments", []), info.duration)
        regions = merge_remediation_regions([{
            "start": max(0.0, float(region["start"]) - args.padding),
            "end": min(info.duration, float(region["end"]) + args.padding),
            "reason": "uncovered_vocal_activity",
            "action": "retranscribe",
        } for region in alignment.get("uncovered_vocal_regions", [])])
        rows.append({
            "track": number,
            "title": track["title"],
            "alignment": alignment,
            "remediation_regions": [{**region, "action": "retranscribe"} for region in regions],
            "evidence": {
                "transcript_sha256": sha256(transcript_path),
                "vocal_sha256": sha256(vocal_path),
            },
        })

    payload = {
        "schema": "karaoke-album-qa/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "purpose": "uncovered-vocal-coverage-remediation",
        "album_manifest_sha256": sha256(args.album_manifest),
        "tracks": rows,
        "pass": not any(row["remediation_regions"] for row in rows),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "tracks": len(rows), "regions": sum(len(row["remediation_regions"]) for row in rows)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
