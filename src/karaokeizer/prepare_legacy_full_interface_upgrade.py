"""Materialize a hash-bound clean-room state for upgrading a legacy full player."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_passing(path: Path, schema: str) -> dict:
    payload = json.loads(path.resolve(strict=True).read_text(encoding="utf-8-sig"))
    if payload.get("schema") != schema or payload.get("pass") is not True:
        raise ValueError(f"required evidence is not a passing {schema}: {path}")
    return payload


def write_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def prepare(
    canonical: Path,
    candidate: Path,
    work_root: Path,
    alignment_report: Path,
    lyrics_report: Path,
    cleanroom_policy: Path,
) -> tuple[Path, Path]:
    canonical = canonical.resolve(strict=True)
    candidate = candidate.resolve(strict=True)
    work_root = work_root.resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    album_manifest = canonical / "pipeline-manifest.json"
    album = json.loads(album_manifest.read_text(encoding="utf-8-sig"))
    numbers = [int(row["number"]) for row in album.get("tracks", [])]
    candidate_receipt = load_passing(candidate / "karaoke-verification.json", "karaoke-overlay/v1")
    alignment = load_passing(alignment_report, "karaokeizer-ctc-timing-alignment/v1")
    lyrics = load_passing(lyrics_report, "karaokeizer-official-lyrics-application/v1")
    if candidate_receipt.get("tracks_built") != len(numbers):
        raise ValueError("candidate track count differs from the canonical album")
    if sorted(int(row["track"]) for row in alignment.get("tracks", [])) != numbers:
        raise ValueError("alignment report track inventory differs from the canonical album")
    if sorted(int(row["track"]) for row in lyrics.get("tracks", [])) != numbers:
        raise ValueError("lyric report track inventory differs from the canonical album")

    source_multitrack = canonical / "multitrack"
    target_multitrack = candidate / "multitrack"
    if target_multitrack.exists():
        raise ValueError(f"legacy upgrade candidate already contains multitrack assets: {target_multitrack}")
    shutil.copytree(source_multitrack.resolve(strict=True), target_multitrack)

    policy = cleanroom_policy.resolve(strict=True)
    evidence = {
        "schema": "karaokeizer-legacy-full-interface-upgrade/v1",
        "pass": True,
        "canonical": str(canonical),
        "album_manifest_sha256": sha256(album_manifest),
        "candidate": str(candidate),
        "candidate_verification_sha256": sha256(candidate / "karaoke-verification.json"),
        "alignment_report": str(alignment_report.resolve(strict=True)),
        "alignment_report_sha256": sha256(alignment_report),
        "lyrics_report": str(lyrics_report.resolve(strict=True)),
        "lyrics_report_sha256": sha256(lyrics_report),
    }
    evidence_path = work_root / "legacy-upgrade-evidence.json"
    write_json(evidence_path, evidence)

    config = dict(album["config"])
    config["output_dir"] = str(canonical)
    config_path = work_root / "album-config.json"
    write_json(config_path, config)
    state = {
        "schema": "karaokeizer-cleanroom-run/v1",
        "source_album": str(Path(str(config["source_dir"])).resolve(strict=True)),
        "work_directory": str(work_root),
        "output_directory": str(canonical),
        "artist": config["artist"],
        "album": config["album"],
        "policy": str(policy),
        "policy_sha256": sha256(policy),
        "status": "audio_truth_passed",
        "stage": "legacy-full-interface-upgrade",
        "blocker": None,
        "terminal_coverage": str(alignment_report.resolve(strict=True)),
        "final_transcripts": str(Path(str(alignment["output_directory"])).resolve(strict=True)),
        "karaoke_preview_directory": str(candidate),
        "legacy_upgrade_evidence": str(evidence_path),
        "legacy_upgrade_evidence_sha256": sha256(evidence_path),
    }
    state_path = work_root / "cleanroom-state.json"
    write_json(state_path, state)
    return state_path, config_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canonical", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--work-root", required=True, type=Path)
    parser.add_argument("--alignment-report", required=True, type=Path)
    parser.add_argument("--lyrics-report", required=True, type=Path)
    parser.add_argument("--cleanroom-policy", required=True, type=Path)
    args = parser.parse_args()
    try:
        state, config = prepare(
            args.canonical,
            args.candidate,
            args.work_root,
            args.alignment_report,
            args.lyrics_report,
            args.cleanroom_policy,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps({"state": str(state), "config": str(config), "pass": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
