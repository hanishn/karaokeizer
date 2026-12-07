"""Atomically promote verified lyric data and rebuild the established full player."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .finish_cleanroom_interface import audit_full_interface, validate_policy
from .multistem import sha256
from .refresh_existing_player import refresh

SCHEMA = "karaokeizer-lyric-refresh-promotion/v1"


def load_passing(path: Path, schema: str) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if payload.get("schema") != schema or payload.get("pass") is not True:
        raise ValueError(f"report is not a passing {schema}: {path}")
    return payload


def write_json_atomic(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def validate_candidate(candidate: Path, canonical: Path, alignment_report: Path) -> tuple[dict, list[int]]:
    verification = load_passing(candidate / "karaoke-verification.json", "karaoke-overlay/v1")
    alignment = load_passing(alignment_report, "karaokeizer-ctc-timing-alignment/v1")
    album = json.loads((canonical / "pipeline-manifest.json").read_text(encoding="utf-8-sig"))
    numbers = [int(row["number"]) for row in album.get("tracks", [])]
    if not numbers or verification.get("tracks_built") != len(numbers) or verification.get("tracks_expected") != len(numbers):
        raise ValueError("candidate track inventory differs from canonical album")
    aligned = {int(row["track"]): row["output_sha256"] for row in alignment.get("tracks", [])}
    if sorted(aligned) != numbers:
        raise ValueError("alignment report track inventory differs from canonical album")
    data_paths = sorted((candidate / "karaoke" / "data").glob("*.karaoke.json"))
    data = [json.loads(path.read_text(encoding="utf-8-sig")) for path in data_paths]
    if [int(row["track"]) for row in data] != numbers:
        raise ValueError("candidate karaoke data track inventory differs from canonical album")
    for row, path in zip(data, data_paths, strict=True):
        number = int(row["track"])
        if row.get("transcript_sha256") != aligned[number]:
            raise ValueError(f"candidate track {number} is not bound to the aligned transcript")
        artifact = next((item for item in verification.get("artifacts", []) if item.get("path") == f"karaoke/data/{number:02d}.karaoke.json"), None)
        if artifact is None or artifact.get("sha256") != sha256(path):
            raise ValueError(f"candidate verification does not bind track {number} data")
    return verification, numbers


def validate_evidence_chain(alignment_report: Path, official_report: Path) -> None:
    alignment = load_passing(alignment_report, "karaokeizer-ctc-timing-alignment/v1")
    official = load_passing(official_report, "karaokeizer-official-lyrics-application/v1")
    aligned_sources = {int(row["track"]): row["source_sha256"] for row in alignment.get("tracks", [])}
    corrected_outputs = {int(row["track"]): row["output_sha256"] for row in official.get("tracks", [])}
    if aligned_sources != corrected_outputs:
        raise ValueError("alignment report is not bound to the official-lyrics application outputs")


def discover_instrument_evidence(canonical: Path, numbers: list[int]) -> tuple[Path, dict[int, tuple[Path, Path]], list[Path], list[Path]]:
    root = canonical / "multitrack"
    stem_manifest = (root / "multistem-manifest.json").resolve(strict=True)
    drum_features = {
        number: (
            (root / f"track-{number:02d} - Drum Sequence.json").resolve(strict=True),
            (root / "media" / f"{number:02d}" / "drum-parts").resolve(strict=True),
        )
        for number in numbers
    }
    bass = [(root / "bass-transcriptions" / f"{number:02d}-bass.json").resolve(strict=True) for number in numbers]
    kits = sorted((root / "drum-kits").glob("*/kit.json"))
    return stem_manifest, drum_features, kits, bass


def promote(candidate: Path, canonical: Path, alignment_report: Path, official_report: Path | None, policy_path: Path, receipt_path: Path) -> dict:
    candidate = candidate.resolve(strict=True)
    canonical = canonical.resolve(strict=True)
    alignment_report = alignment_report.resolve(strict=True)
    verification, numbers = validate_candidate(candidate, canonical, alignment_report)
    if official_report is not None:
        official_report = official_report.resolve(strict=True)
        validate_evidence_chain(alignment_report, official_report)
    policy_path = policy_path.resolve(strict=True)
    policy = json.loads(policy_path.read_text(encoding="utf-8-sig"))
    validate_policy(policy)
    stem_manifest, drum_features, kits, bass = discover_instrument_evidence(canonical, numbers)

    token = uuid.uuid4().hex
    data = canonical / "karaoke" / "data"
    staged_data = data.parent / f".data.stage-{token}"
    backup_data = data.parent / f"data.backup-{token}"
    shutil.copytree(candidate / "karaoke" / "data", staged_data)
    player_name = str(verification["player"])
    player = canonical / player_name
    if not player.is_file():
        raise ValueError(f"canonical player is missing: {player}")
    backup_player = canonical / f"{player.name}.backup-{token}"
    shutil.copy2(player, backup_player)
    old_receipt_path = canonical / "full-interface-verification.json"
    old_receipt = json.loads(old_receipt_path.read_text(encoding="utf-8-sig"))
    backup_full_receipt = canonical / f"full-interface-verification.json.backup-{token}"
    shutil.copy2(old_receipt_path, backup_full_receipt)

    os.replace(data, backup_data)
    try:
        os.replace(staged_data, data)
        refreshed = refresh(
            canonical,
            stem_manifest,
            [(number, *drum_features[number]) for number in numbers],
            kits,
            bass,
        )
        audit = audit_full_interface(canonical, refreshed, policy, numbers, stem_manifest, bass, drum_features, kits)
        if audit.get("pass") is not True:
            raise ValueError(f"refreshed full-interface audit failed: {audit['failures']}")
        full_receipt = {
            **old_receipt,
            "created_utc": datetime.now(UTC).isoformat(),
            "pass": True,
            "player": refreshed.name,
            "player_sha256": sha256(refreshed),
            "audit": audit,
            "lyric_refresh_candidate_sha256": sha256(candidate / "karaoke-verification.json"),
            "lyric_alignment_report_sha256": sha256(alignment_report),
            "official_lyrics_report_sha256": sha256(official_report) if official_report else None,
        }
        write_json_atomic(old_receipt_path, full_receipt)
    except Exception:
        failed_data = data.parent / f".data.failed-{token}"
        if data.exists():
            os.replace(data, failed_data)
        os.replace(backup_data, data)
        shutil.copy2(backup_player, player)
        shutil.copy2(backup_full_receipt, old_receipt_path)
        raise

    receipt = {
        "schema": SCHEMA,
        "pass": True,
        "promoted_utc": datetime.now(UTC).isoformat(),
        "candidate": str(candidate),
        "candidate_verification_sha256": sha256(candidate / "karaoke-verification.json"),
        "alignment_report": str(alignment_report),
        "alignment_report_sha256": sha256(alignment_report),
        "official_report": str(official_report) if official_report else None,
        "official_report_sha256": sha256(official_report) if official_report else None,
        "canonical": str(canonical),
        "player": player.name,
        "player_sha256": sha256(player),
        "karaoke_data": [{"track": number, "sha256": sha256(data / f"{number:02d}.karaoke.json")} for number in numbers],
        "previous_data_backup": str(backup_data),
        "previous_player_backup": str(backup_player),
        "previous_full_interface_receipt_backup": str(backup_full_receipt),
        "full_interface_verification_sha256": sha256(old_receipt_path),
    }
    write_json_atomic(receipt_path, receipt)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", required=True, type=Path)
    parser.add_argument("--canonical-dir", required=True, type=Path)
    parser.add_argument("--alignment-report", required=True, type=Path)
    parser.add_argument("--official-report", type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args()
    try:
        receipt = promote(args.candidate_dir, args.canonical_dir, args.alignment_report, args.official_report, args.policy, args.receipt)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps({"receipt": str(args.receipt.resolve()), "player_sha256": receipt["player_sha256"], "pass": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
