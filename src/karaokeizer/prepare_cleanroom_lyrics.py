"""Build a provenance-locked lyric candidate before rendering a clean-room player."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

SCHEMA = "karaokeizer-cleanroom-lyric-preparation/v1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_passing(path: Path, schema: str) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if payload.get("schema") != schema or payload.get("pass") is not True:
        raise ValueError(f"required report is not a passing {schema}: {path}")
    return payload


def run_if_needed(
    command: list[str],
    report: Path,
    schema: str,
    *,
    resume: bool,
    output_dir: Path | None = None,
) -> dict:
    if resume and report.is_file():
        return load_passing(report, schema)
    if output_dir is not None:
        if output_dir.exists():
            raise ValueError(f"unverified stage output already exists: {output_dir}")
        stage_root = output_dir.parent / f".{output_dir.name}.stage-{uuid.uuid4().hex}"
        stage_output = stage_root / "output"
        stage_report = stage_root / "report.json"
        stage_root.mkdir(parents=True)
        staged = [str(stage_output) if item == str(output_dir) else str(stage_report) if item == str(report) else item for item in command]
        subprocess.run(staged, check=True)
        payload = load_passing(stage_report, schema)

        def relocate(value: object) -> object:
            if isinstance(value, str):
                return value.replace(str(stage_output.resolve()), str(output_dir.resolve()))
            if isinstance(value, list):
                return [relocate(item) for item in value]
            if isinstance(value, dict):
                return {key: relocate(item) for key, item in value.items()}
            return value

        payload = relocate(payload)
        assert isinstance(payload, dict)
        write_json_atomic(stage_report, payload)
        stage_output.replace(output_dir)
        stage_report.replace(report)
        stage_root.rmdir()
        return payload
    subprocess.run(command, check=True)
    return load_passing(report, schema)


def write_json_atomic(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def mark_blocked(state_path: Path, error: Exception) -> None:
    """Materialize a resumable blocker without masking the original failure."""
    try:
        state = json.loads(state_path.read_text(encoding="utf-8-sig"))
        if state.get("schema") != "karaokeizer-cleanroom-run/v1":
            return
        state["status"] = "blocked_lyric_preparation"
        state["stage"] = "lyric_preparation"
        state["blocker"] = str(error)
        write_json_atomic(state_path, state)
    except (OSError, KeyError, json.JSONDecodeError):
        return


def validate_evidence_inventory(evidence: dict, album_manifest: Path) -> None:
    album = json.loads(album_manifest.read_text(encoding="utf-8-sig"))
    expected = sorted(int(row["number"]) for row in album.get("tracks", []))
    actual = sorted(int(row["track"]) for row in evidence.get("tracks", []))
    if not expected or actual != expected:
        raise ValueError(f"lyric evidence inventory mismatch: expected {expected}, received {actual}")


def prepare(
    state_path: Path,
    revision: str,
    official_manifest: Path | None,
    *,
    lyrics_provider: str,
    resume: bool,
    activate: bool,
) -> dict:
    state_path = state_path.resolve(strict=True)
    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    if state.get("status") != "audio_truth_passed":
        raise ValueError("lyric preparation requires audio_truth_passed")
    cycles = state.get("cycles") or []
    if not cycles:
        raise ValueError("clean-room state contains no completed audio-truth cycle")
    cycle_number = int(cycles[-1]["cycle"])
    work_root = Path(str(state["work_directory"])).resolve(strict=True)
    policy = json.loads(Path(str(state["policy"])).resolve(strict=True).read_text(encoding="utf-8-sig"))
    minimum_source_coverage = float(policy["minimum_source_lyrics_token_coverage"])
    cycle_root = work_root / f"cycle-{cycle_number:02d}"
    primary = (cycle_root / "candidate-large-v3-turbo").resolve(strict=True)
    proposals = (cycle_root / "proposals-final.json").resolve(strict=True)
    root = work_root / f"lyric-preparation-{revision}"
    if root.exists() and any(root.iterdir()) and not resume:
        raise ValueError(f"lyric preparation target is not empty: {root}")
    root.mkdir(parents=True, exist_ok=True)

    strict_dir = root / "strict-consensus"
    strict_report = root / "strict-consensus.json"
    run_if_needed([
        sys.executable, "-m", "karaokeizer.build_strict_consensus_transcripts",
        "--primary-dir", str(primary), "--proposals", str(proposals),
        "--output-dir", str(strict_dir), "--report", str(strict_report),
    ], strict_report, "karaokeizer-strict-transcript-consensus/v1", resume=resume, output_dir=strict_dir)

    text_dir = strict_dir
    lyrics_evidence = None
    lyrics_report = None
    lyrics_source = ""
    album_manifest = (Path(str(state["output_directory"])) / "pipeline-manifest.json").resolve(strict=True)
    if official_manifest is not None:
        official_manifest = official_manifest.resolve(strict=True)
        lyrics_source = "artist-or-label-published"
        lyrics_evidence = root / "source-lyrics-evidence.json"
        evidence_payload = run_if_needed([
            sys.executable, "-m", "karaokeizer.materialize_official_lyrics",
            "--manifest", str(official_manifest), "--output", str(lyrics_evidence),
        ], lyrics_evidence, "karaokeizer-official-lyrics-evidence/v1", resume=resume)
        validate_evidence_inventory(evidence_payload, album_manifest)
    else:
        lyrics_source = "exact-signature-lrclib"
        lyrics_evidence = root / "source-lyrics-evidence.json"
        evidence_payload = run_if_needed([
            sys.executable, "-m", "karaokeizer.materialize_lrclib_lyrics",
            "--album-manifest", str(album_manifest),
            "--output", str(lyrics_evidence),
        ], lyrics_evidence, "karaokeizer-source-lyrics-evidence/v1", resume=resume)
        validate_evidence_inventory(evidence_payload, album_manifest)

    if lyrics_evidence is not None:
        text_dir = root / "source-corrected"
        lyrics_report = root / "source-lyrics-application.json"
        run_if_needed([
            sys.executable, "-m", "karaokeizer.apply_official_lyrics_evidence",
            "--transcripts", str(strict_dir), "--evidence", str(lyrics_evidence),
            "--output-dir", str(text_dir), "--report", str(lyrics_report),
            "--minimum-source-coverage", str(minimum_source_coverage),
        ], lyrics_report, "karaokeizer-official-lyrics-application/v1", resume=resume, output_dir=text_dir)

    aligned_dir = root / "ctc-aligned"
    alignment_report = root / "ctc-alignment.json"
    run_if_needed([
        sys.executable, "-m", "karaokeizer.align_karaoke_transcript_timings",
        "--transcripts", str(text_dir), "--stem-root", str(work_root / "stems"),
        "--output-dir", str(aligned_dir), "--report", str(alignment_report),
    ], alignment_report, "karaokeizer-ctc-timing-alignment/v1", resume=resume, output_dir=aligned_dir)

    audit_report = root / "transcript-audit.json"
    run_if_needed([
        sys.executable, "-m", "karaokeizer.audit_karaoke_transcripts",
        str(aligned_dir), "--output", str(audit_report), "--strict",
    ], audit_report, "karaoke-transcript-audit/v1", resume=resume)

    transcripts = sorted(aligned_dir.glob("*.whisper.json"))
    receipt = {
        "schema": SCHEMA,
        "pass": True,
        "revision": revision,
        "cycle": cycle_number,
        "primary_directory": str(primary),
        "proposals": str(proposals),
        "strict_consensus_report": str(strict_report.resolve()),
        "strict_consensus_report_sha256": sha256(strict_report),
        "lyrics_provider": lyrics_source,
        "lyrics_evidence": str(lyrics_evidence.resolve()) if lyrics_evidence else None,
        "lyrics_evidence_sha256": sha256(lyrics_evidence) if lyrics_evidence else None,
        "lyrics_application_report": str(lyrics_report.resolve()) if lyrics_report else None,
        "lyrics_application_report_sha256": sha256(lyrics_report) if lyrics_report else None,
        # Retain the v1 names for consumers of older preparation receipts.
        "official_manifest": str(official_manifest) if official_manifest else None,
        "official_evidence": str(lyrics_evidence.resolve()) if official_manifest and lyrics_evidence else None,
        "official_evidence_sha256": sha256(lyrics_evidence) if official_manifest and lyrics_evidence else None,
        "official_application_report": str(lyrics_report.resolve()) if official_manifest and lyrics_report else None,
        "official_application_report_sha256": sha256(lyrics_report) if official_manifest and lyrics_report else None,
        "alignment_report": str(alignment_report.resolve()),
        "alignment_report_sha256": sha256(alignment_report),
        "transcript_audit": str(audit_report.resolve()),
        "transcript_audit_sha256": sha256(audit_report),
        "transcript_directory": str(aligned_dir.resolve()),
        "transcripts": [{"file": path.name, "sha256": sha256(path)} for path in transcripts],
    }
    receipt_path = root / "lyric-preparation.json"
    write_json_atomic(receipt_path, receipt)
    if activate:
        if state.get("karaoke_preview_directory"):
            raise ValueError("cannot activate new lyrics after rendering; create a fresh candidate state")
        state["final_transcripts"] = str(aligned_dir.resolve())
        state["lyric_preparation"] = str(receipt_path.resolve())
        state["lyric_preparation_sha256"] = sha256(receipt_path)
        write_json_atomic(state_path, state)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--revision", default="v1")
    parser.add_argument("--official-manifest", type=Path)
    parser.add_argument("--lyrics-provider", choices=("auto", "lrclib"), default="auto")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    try:
        receipt = prepare(
            args.state,
            args.revision,
            args.official_manifest,
            lyrics_provider=args.lyrics_provider,
            resume=args.resume,
            activate=args.activate,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        mark_blocked(args.state, error)
        parser.error(str(error))
    print(json.dumps({"receipt": receipt["transcript_directory"], "pass": receipt["pass"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
