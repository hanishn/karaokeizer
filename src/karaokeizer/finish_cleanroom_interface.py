"""Build, audit, and publish the established full Karaokeizer album interface.

This is the sole readiness transition after audio truth passes.  Every track
must have the policy-required stems, bass data, drum data, and player controls.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .build_karaoke_overlay import build_html
from .drum_kit import generate_kit
from .karaoke_instruments import MARKER, integrate_album_instrument_workspaces
from .multistem import sha256
from .render_cleanroom_player import render

POLICY_SCHEMA = "karaokeizer-full-interface-policy/v1"
READY_STATUS = "full_interface_ready_for_validation"
BUILDING_STATUS = "full_interface_building"
BLOCKED_STATUS = "blocked_full_interface"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json_atomic(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _run(command: list[str], *, cwd: Path | None = None) -> float:
    started = time.perf_counter()
    subprocess.run(command, cwd=cwd, check=True)
    return round(time.perf_counter() - started, 3)


def _version(command: list[str]) -> str:
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    value = (result.stdout or result.stderr).strip()
    if not value:
        raise ValueError(f"version command returned no value: {' '.join(command)}")
    return value


def drumscript_events_path(work_directory: Path) -> Path:
    """Return DrumScript 0.4's declared JSON output location."""
    return work_directory / "outputs" / "drums_transcription.json"


def validate_policy(policy: dict) -> None:
    if policy.get("schema") != POLICY_SCHEMA:
        raise ValueError(f"unsupported full-interface policy schema: {policy.get('schema')}")
    if policy.get("multistem_model") != "htdemucs_6s":
        raise ValueError("full interface requires the six-source htdemucs_6s model")
    if policy.get("bass_scope") != "all_tracks" or policy.get("drum_scope") != "all_tracks":
        raise ValueError("full interface requires bass and drum evidence for all tracks")
    required = {"karaoke", "drums", "bass", "mix"}
    if set(policy.get("required_workspaces", [])) != required:
        raise ValueError("full interface must require Karaoke, Drums, Bass, and Mix")
    if set(policy.get("required_interface_modes", [])) != {"operator", "party"}:
        raise ValueError("full interface must require Operator and Party modes")


def _complete_multistem(path: Path, track_numbers: list[int], required_stems: set[str]) -> bool:
    if not path.is_file():
        return False
    document = _load(path)
    return (
        document.get("schema") == "karaokeizer-multistem/v1"
        and [int(row["number"]) for row in document.get("tracks", [])] == track_numbers
        and all({stem["name"] for stem in row.get("stems", [])} == required_stems for row in document["tracks"])
    )


def audit_full_interface(
    candidate: Path,
    player: Path,
    policy: dict,
    track_numbers: list[int],
    stem_manifest: Path,
    bass_paths: list[Path],
    drum_features: dict[int, tuple[Path, Path]],
    kit_paths: list[Path],
) -> dict:
    failures: list[str] = []
    if player.parent.resolve() != candidate.resolve():
        failures.append("player is outside the policy-bound candidate directory")
    required_stems = set(policy["required_stems"])
    manifest = _load(stem_manifest)
    rows = manifest.get("tracks", [])
    if [int(row.get("number", -1)) for row in rows] != track_numbers:
        failures.append("multistem track set differs from album track set")
    for row in rows:
        stems = row.get("stems", [])
        if {stem.get("name") for stem in stems} != required_stems:
            failures.append(f"track {row.get('number')} does not contain the exact required stem set")
        for stem in stems:
            path = stem_manifest.parent / stem["file"]
            if not path.is_file() or (stem.get("sha256") and sha256(path) != stem["sha256"]):
                failures.append(f"missing or hash-invalid stem: {path}")
    bass_numbers = []
    for path in bass_paths:
        if not path.is_file():
            failures.append(f"missing bass transcription: {path}")
            continue
        document = _load(path)
        if document.get("schema") != "karaokeizer-bass-transcription/v1":
            failures.append(f"invalid bass schema: {path}")
        bass_numbers.append(int(document.get("track_number", -1)))
    if sorted(bass_numbers) != track_numbers:
        failures.append("bass transcription track set differs from album track set")
    if sorted(drum_features) != track_numbers:
        failures.append("drum feature track set differs from album track set")
    part_names = set(policy["drum_part_names"])
    for number, (sequence, parts) in sorted(drum_features.items()):
        if not sequence.is_file() or _load(sequence).get("schema") != "karaokeizer-drum-sequence/v1":
            failures.append(f"track {number} has no valid drum sequence")
        missing = sorted(name for name in part_names if not (parts / f"{name}.wav").is_file())
        if missing:
            failures.append(f"track {number} missing drum parts: {', '.join(missing)}")
    if len(kit_paths) != len(policy["drum_kit_presets"]) or not all(path.is_file() for path in kit_paths):
        failures.append("deterministic drum-kit set is incomplete")
    source = player.read_text(encoding="utf-8") if player.is_file() else ""
    for workspace in policy["required_workspaces"]:
        if f'data-workspace="{workspace}"' not in source:
            failures.append(f"player is missing the {workspace} workspace control")
    required_mode_markers = {"operator": 'id="operator-shell"', "party": 'id="party-display"'}
    for mode in policy["required_interface_modes"]:
        if required_mode_markers[mode] not in source:
            failures.append(f"player is missing the {mode} interface mode")
    if source.count(MARKER) < 2:
        failures.append("player does not contain the established instrument workspace schema")
    return {
        "pass": not failures,
        "failures": failures,
        "track_count": len(track_numbers),
        "multistem_track_count": len(rows),
        "bass_track_count": len(bass_numbers),
        "drum_track_count": len(drum_features),
        "drum_kit_count": len(kit_paths),
    }


def _publish(candidate: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staged: list[tuple[Path, Path, Path]] = []
    for source in sorted(candidate.iterdir()):
        target = destination / source.name
        stage = destination / f".{source.name}.stage-{token}"
        if source.is_dir():
            shutil.copytree(source, stage)
        else:
            shutil.copy2(source, stage)
        staged.append((source, stage, target))

    swapped: list[tuple[Path, Path | None]] = []
    try:
        for source, stage, target in staged:
            backup = destination / f".{source.name}.backup-{token}" if target.exists() else None
            if backup is not None:
                os.replace(target, backup)
            swapped.append((target, backup))
            os.replace(stage, target)
    except Exception:
        for target, backup in reversed(swapped):
            if target.exists():
                failed = destination / f".{target.name}.failed-{token}"
                os.replace(target, failed)
            if backup is not None and backup.exists():
                os.replace(backup, target)
        raise


def _rerender_persisted_karaoke(candidate: Path, album_manifest: Path) -> Path:
    """Refresh shared UI code without recomputing or hand-editing audio evidence."""
    album = _load(album_manifest)
    data_paths = sorted((candidate / "karaoke" / "data").glob("*.karaoke.json"))
    tracks = [_load(path) for path in data_paths]
    expected = [int(row["number"]) for row in album.get("tracks", [])]
    actual = [int(row["track"]) for row in tracks]
    if actual != expected:
        raise ValueError(f"persisted karaoke evidence track set differs from album manifest: {actual} != {expected}")
    return build_html(candidate, album, tracks)


def finish(
    state_path: Path,
    album_config: Path,
    policy_path: Path,
    ssli_root: Path,
    drum_python: Path,
    drumscript: Path,
    *,
    device: str = "auto",
) -> Path:
    state_path = state_path.resolve(strict=True)
    state = _load(state_path)
    allowed = {"audio_truth_passed", BUILDING_STATUS, BLOCKED_STATUS, READY_STATUS}
    if state.get("status") not in allowed:
        raise ValueError("full interface requires a passed audio-truth checkpoint")
    policy_path = policy_path.resolve(strict=True)
    policy = _load(policy_path)
    validate_policy(policy)
    config_path = album_config.resolve(strict=True)
    config = _load(config_path)
    work_root = Path(str(state["work_directory"])).resolve(strict=True)
    output_root = Path(str(state["output_directory"])).resolve(strict=True)
    album_manifest = output_root / "pipeline-manifest.json"
    album_rows = _load(album_manifest).get("tracks", [])
    track_numbers = [int(row["number"]) for row in album_rows]
    if not track_numbers or track_numbers != list(range(1, len(track_numbers) + 1)):
        raise ValueError("album manifest must contain contiguous ordered tracks")

    if state.get("status") == READY_STATUS:
        receipt_path = Path(str(state.get("full_interface_receipt", "")))
        if not receipt_path.is_file():
            raise ValueError("ready state has no materialized full-interface receipt")
        receipt = _load(receipt_path)
        published_player = output_root / str(receipt.get("player", ""))
        if receipt.get("schema") != policy["receipt_schema"] or receipt.get("pass") is not True:
            raise ValueError("ready state has no passing full-interface receipt")
        if not published_player.is_file() or receipt.get("player_sha256") != sha256(published_player):
            raise ValueError("ready receipt no longer matches the published player")
        if (
            receipt.get("policy_sha256") == sha256(policy_path)
            and receipt.get("timing_schema") == policy["timing_schema"]
        ):
            return published_player

    candidate = work_root / str(policy["candidate_directory"])
    if not state.get("karaoke_preview_directory"):
        player = render(state_path, ssli_root.resolve(strict=True), str(policy["candidate_directory"]))
        state = _load(state_path)
    else:
        preview = Path(str(state["karaoke_preview_directory"])).resolve(strict=True)
        players = list(preview.glob("* - Karaoke.html"))
        if len(players) != 1:
            raise ValueError("recorded candidate does not contain exactly one Karaoke player")
        player = players[0]
        candidate = preview

    # Reaching this point means the passing receipt did not match the current
    # renderer policy. Rebuild the HTML from immutable per-track evidence so
    # overlay fixes propagate along with instrument-workspace fixes.
    player = _rerender_persisted_karaoke(candidate, album_manifest)

    state["status"] = BUILDING_STATUS
    state["stage"] = "full-interface"
    state["blocker"] = None
    state["full_interface_policy"] = str(policy_path)
    state["full_interface_policy_sha256"] = sha256(policy_path)
    _write_json_atomic(state_path, state)

    resolved_drum_python = drum_python.resolve(strict=True)
    resolved_drumscript = drumscript.resolve(strict=True)
    if resolved_drum_python.parent != resolved_drumscript.parent:
        raise ValueError("DrumScript and drumsep Python must come from the same pinned environment")
    versions = {
        "drumscript": _version([
            str(resolved_drum_python),
            "-c",
            "import importlib.metadata; print(importlib.metadata.version('drumscript'))",
        ]),
        "drumsep": _version([
            str(resolved_drum_python),
            "-c",
            "import importlib.metadata; print(importlib.metadata.version('drumsep'))",
        ]),
    }
    for tool, expected in (("drumscript", policy["drumscript_version"]), ("drumsep", policy["drumsep_version"])):
        if str(expected) not in versions[tool]:
            raise ValueError(f"{tool} version mismatch: expected {expected}, got {versions[tool]}")

    timing_path = work_root / "full-interface-timings.json"
    timings: dict[str, object] = (
        _load(timing_path)
        if timing_path.is_file()
        else {"schema": policy["timing_schema"], "tracks": {}}
    )
    if timings.get("schema") != policy["timing_schema"]:
        raise ValueError("unsupported full-interface timing checkpoint schema")
    derived = dict(config)
    derived["output_dir"] = str(candidate)
    derived["work_dir"] = str(work_root / "full-interface-work" / "multistem")
    derived_path = work_root / "full-interface-config.json"
    _write_json_atomic(derived_path, derived)
    multitrack = candidate / "multitrack"
    stem_manifest = multitrack / "multistem-manifest.json"
    if not _complete_multistem(stem_manifest, track_numbers, set(policy["required_stems"])):
        timings["multistem_seconds"] = _run([
            sys.executable, "-m", "karaokeizer.multistem", "--config", str(derived_path),
            "--model", policy["multistem_model"], "--device", device,
        ])
    manifest = _load(stem_manifest)
    for row in manifest["tracks"]:
        timings["tracks"].setdefault(str(int(row["number"])), {})["six_stem_seconds"] = row.get("processing_seconds")

    bass_root = multitrack / "bass-transcriptions"
    bass_paths = [bass_root / f"{number:02d}-bass.json" for number in track_numbers]
    if not all(path.is_file() for path in bass_paths):
        timings["bass_transcription_seconds"] = _run([
            sys.executable, "-m", "karaokeizer.bass_transcription",
            "--album-manifest", str(stem_manifest), "--output-dir", str(bass_root),
        ])
    for path in bass_paths:
        document = _load(path)
        timings["tracks"].setdefault(str(int(document["track_number"])), {})["bass_transcription_seconds"] = document.get("processing_seconds")

    kit_paths = []
    for preset in policy["drum_kit_presets"]:
        kit_path = multitrack / "drum-kits" / preset / "kit.json"
        if not kit_path.is_file():
            generate_kit(kit_path.parent, preset)
        kit_paths.append(kit_path)

    drum_features: dict[int, tuple[Path, Path]] = {}
    for row in manifest["tracks"]:
        number = int(row["number"])
        stem_by_name = {stem["name"]: multitrack / stem["file"] for stem in row["stems"]}
        drum_work = work_root / "full-interface-work" / "drums" / f"{number:02d}"
        drum_work.mkdir(parents=True, exist_ok=True)
        events = drumscript_events_path(drum_work)
        track_timing = timings["tracks"].setdefault(str(number), {})
        if "drum_stage_started_epoch" not in track_timing:
            track_timing["drum_stage_started_epoch"] = min(
                drum_work.stat().st_ctime,
                events.stat().st_mtime if events.is_file() else time.time(),
            )
            _write_json_atomic(timing_path, timings)
        if not events.is_file():
            _run([str(drumscript.resolve(strict=True)), str(stem_by_name["drums"])], cwd=drum_work)
        if not events.is_file():
            raise FileNotFoundError(f"DrumScript did not materialize its declared JSON output: {events}")
        parts = multitrack / "media" / f"{number:02d}" / "drum-parts"
        required_parts = [parts / f"{name}.wav" for name in policy["drum_part_names"] if name != "residual"]
        if not all(path.is_file() for path in required_parts):
            _run([
                str(drum_python.resolve(strict=True)), "-m", "drumsep", "separate",
                str(stem_by_name["drums"]), "--bass", str(stem_by_name["bass"]),
                "--output", str(parts), "--quiet",
            ])
        if not (parts / "residual.wav").is_file():
            _run([
                sys.executable, "-m", "karaokeizer.drum_reconstruction",
                "--original", str(stem_by_name["drums"]), "--parts-dir", str(parts),
            ])
        sequence = multitrack / f"track-{number:02d} - Drum Sequence.json"
        if not sequence.is_file():
            karaoke_data = _load(candidate / "karaoke" / "data" / f"{number:02d}.karaoke.json")
            command = [
                sys.executable, "-m", "karaokeizer.drum_sequencer", "--events", str(events),
                "--audio", str(stem_by_name["drums"]), "--output-dir", str(multitrack),
                "--title", f"track-{number:02d}", "--tempo", str(karaoke_data["rhythm"]["tempo_bpm"]),
                "--drum-parts", str(parts),
            ]
            for kit in kit_paths:
                command.extend(["--sample-kit", str(kit)])
            _run(command)
        drum_features[number] = (sequence, parts)
        track_timing["full_drum_stage_seconds"] = round(
            max(0.0, sequence.stat().st_mtime - float(track_timing["drum_stage_started_epoch"])), 3
        )
        track_timing["drum_timing_basis"] = "artifact completion minus persisted stage start"
        _write_json_atomic(timing_path, timings)

    integration_started = time.perf_counter()
    integrate_album_instrument_workspaces(
        player, stem_manifest, drum_features, kit_paths, bass_transcription=bass_paths
    )
    timings["interface_integration_seconds"] = round(time.perf_counter() - integration_started, 3)
    for track_timing in timings["tracks"].values():
        measured = [
            track_timing.get(key)
            for key in ("six_stem_seconds", "bass_transcription_seconds", "full_drum_stage_seconds")
            if isinstance(track_timing.get(key), int | float)
        ]
        track_timing["full_interface_measured_seconds"] = round(sum(measured), 3)
    timings["album_measured_seconds"] = round(
        sum(track["full_interface_measured_seconds"] for track in timings["tracks"].values()), 3
    )
    _write_json_atomic(timing_path, timings)
    audit = audit_full_interface(
        candidate, player, policy, track_numbers, stem_manifest, bass_paths, drum_features, kit_paths
    )
    if not audit["pass"]:
        raise ValueError("full-interface audit failed: " + "; ".join(audit["failures"]))

    receipt = {
        "schema": policy["receipt_schema"],
        "created_utc": datetime.now(UTC).isoformat(),
        "pass": True,
        "instrument_schema": MARKER,
        "timing_schema": policy["timing_schema"],
        "policy_sha256": sha256(policy_path),
        "cleanroom_policy_sha256": state["policy_sha256"],
        "album_manifest_sha256": sha256(album_manifest),
        "terminal_coverage_sha256": sha256(Path(state["terminal_coverage"])),
        "player": player.name,
        "player_sha256": sha256(player),
        "tool_versions": versions,
        "tool_identity": {
            "drum_python": {"path": str(resolved_drum_python), "sha256": sha256(resolved_drum_python)},
            "drumscript": {"path": str(resolved_drumscript), "sha256": sha256(resolved_drumscript)},
        },
        "audit": audit,
        "timings_seconds": timings,
    }
    receipt_path = candidate / "full-interface-verification.json"
    _write_json_atomic(receipt_path, receipt)
    _publish(candidate, output_root)

    state = _load(state_path)
    state["status"] = READY_STATUS
    state["stage"] = "full-interface-complete"
    state["blocker"] = None
    state["full_interface_directory"] = str(output_root)
    state["full_interface_receipt"] = str(output_root / receipt_path.name)
    _write_json_atomic(state_path, state)
    return output_root / player.name


def _record_blocker(state_path: Path, message: str) -> None:
    try:
        state = _load(state_path)
        if state.get("status") in {"audio_truth_passed", BUILDING_STATUS, BLOCKED_STATUS, READY_STATUS}:
            state["status"] = BLOCKED_STATUS
            state["stage"] = "full-interface"
            state["blocker"] = message
            _write_json_atomic(state_path, state)
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--album-config", required=True, type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--ssli-root", required=True, type=Path)
    parser.add_argument("--drum-python", required=True, type=Path)
    parser.add_argument("--drumscript", required=True, type=Path)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args()
    try:
        player = finish(
            args.state, args.album_config, args.policy, args.ssli_root,
            args.drum_python, args.drumscript, device=args.device,
        )
    except (OSError, ValueError, KeyError, StopIteration, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        _record_blocker(args.state, str(error))
        parser.error(str(error))
    print(player)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
