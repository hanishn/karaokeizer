"""Observe a live clean-room run and materialize reproducible timing metrics."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

try:
    import psutil
except ImportError:  # pragma: no cover - optional runtime telemetry
    psutil = None


TERMINAL_STATUSES = {
    "full_interface_ready_for_validation",
    "blocked_full_interface",
    "blocked_terminal_audio_truth",
    "blocked_no_progress",
    "blocked_maximum_cycles",
}

FILE_GROUPS = {
    "separation_complete": "stems/**/no_vocals.wav",
    "vocal_stem_complete": "stems/**/vocals.wav",
    "package_complete": None,
    "draft_raw_complete": "draft-raw/*.whisper.json",
    "draft_sanitized_complete": "draft-sanitized/*.whisper.json",
    "candidate_transcript_complete": "cycle-*/candidate-*/*.whisper.json",
    "targeted_asr_complete": "cycle-*/targeted-results/jobs/*.json",
    "escalation_asr_complete": "cycle-*/escalation-results/jobs/*.json",
    "proposal_review_asr_complete": "cycle-*/proposal-review-results/jobs/*.json",
    "terminal_ctc_complete": "cycle-*/ctc-escalation-results/jobs/*.json",
    "proposal_review_ctc_complete": "cycle-*/proposal-review-ctc-results/jobs/*.json",
    "candidate_merge_complete": "cycle-*/candidate-next/*.whisper.json",
    "terminal_ledger_complete": "cycle-*/terminal-coverage.json",
}


def utc_iso(timestamp: float | None = None) -> str:
    return datetime.fromtimestamp(timestamp or time.time(), UTC).isoformat()


def track_from_path(path: Path) -> int | None:
    for part in reversed(path.parts):
        match = re.search(r"(?:^| - )(\d{2})(?:\s| -)", part)
        if match:
            return int(match.group(1))
    return None


def result_identity(path: Path) -> tuple[int | None, str | None]:
    if path.suffix.casefold() != ".json":
        return track_from_path(path), None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return track_from_path(path), None
    job = payload.get("job") or {}
    track = job.get("track", payload.get("track"))
    model = job.get("model") or payload.get("model")
    return (int(track) if track is not None else track_from_path(path), str(model) if model else None)


def append_event(path: Path, event: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def file_events(work: Path, output: Path) -> dict[Path, str]:
    found: dict[Path, str] = {}
    for stage, pattern in FILE_GROUPS.items():
        paths = output.glob("*.flac") if stage == "package_complete" else work.glob(str(pattern))
        for path in paths:
            if path.is_file():
                found[path.resolve()] = stage
    return found


def resource_sample(work: Path) -> dict:
    processes = []
    if psutil is not None:
        for process in psutil.process_iter(["pid", "name", "cmdline", "memory_info", "cpu_times"]):
            try:
                command = " ".join(process.info.get("cmdline") or [])
                if process.pid == os.getpid() or str(work).casefold() not in command.casefold():
                    continue
                memory = process.info["memory_info"]
                cpu = process.info["cpu_times"]
                processes.append({
                    "pid": process.pid,
                    "name": process.info.get("name"),
                    "rss_bytes": int(memory.rss),
                    "cpu_seconds": round(float(cpu.user + cpu.system), 3),
                })
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                continue
    return {
        "type": "resource_sample",
        "observed_utc": utc_iso(),
        "observed_epoch": time.time(),
        "process_count": len(processes),
        "rss_bytes": sum(row["rss_bytes"] for row in processes),
        "cpu_seconds": round(sum(row["cpu_seconds"] for row in processes), 3),
        "processes": processes,
        "collector": "psutil" if psutil is not None else "unavailable",
    }


def summarize(events: list[dict], run_started_at: float) -> dict:
    completions = [event for event in events if event["type"] == "artifact"]
    by_stage: dict[str, list[dict]] = {}
    by_track: dict[int, dict[str, list[dict]]] = {}
    for event in completions:
        by_stage.setdefault(event["stage"], []).append(event)
        if event.get("track") is not None:
            by_track.setdefault(int(event["track"]), {}).setdefault(event["stage"], []).append(event)

    def sequential_seconds(stage: str) -> dict[str, float]:
        rows = sorted(by_stage.get(stage, []), key=lambda row: row["artifact_mtime_epoch"])
        previous = run_started_at
        values: dict[str, float] = {}
        for row in rows:
            track = row.get("track")
            if track is not None:
                values[str(track)] = round(max(0.0, row["artifact_mtime_epoch"] - previous), 3)
            previous = row["artifact_mtime_epoch"]
        return values

    terminal = next((event for event in reversed(events) if event["type"] == "state" and event.get("terminal")), None)
    end_epoch = terminal["observed_epoch"] if terminal else time.time()
    samples = [event for event in events if event["type"] == "resource_sample"]
    model_rows: dict[str, list[dict]] = {}
    for event in completions:
        if event.get("model"):
            model_rows.setdefault(event["model"], []).append(event)
    model_throughput = {}
    for model, rows in sorted(model_rows.items()):
        ordered = sorted(rows, key=lambda row: row["artifact_mtime_epoch"])
        span = max(0.0, ordered[-1]["artifact_mtime_epoch"] - ordered[0]["artifact_mtime_epoch"])
        model_throughput[model] = {
            "completed_jobs": len(ordered),
            "completion_span_seconds": round(span, 3),
            "mean_completion_gap_seconds": round(span / max(1, len(ordered) - 1), 3),
        }
    return {
        "schema": "karaokeizer-cleanroom-timing-summary/v1",
        "generated_utc": utc_iso(),
        "run_started_utc": utc_iso(run_started_at),
        "elapsed_wall_seconds": round(max(0.0, end_epoch - run_started_at), 3),
        "terminal_status": terminal.get("status") if terminal else None,
        "terminal_stage": terminal.get("stage") if terminal else None,
        "artifact_counts": {stage: len(rows) for stage, rows in sorted(by_stage.items())},
        "sequential_track_seconds": {
            "stem_separation": sequential_seconds("separation_complete"),
            "flac_packaging": sequential_seconds("package_complete"),
        },
        "model_throughput": model_throughput,
        "resources": {
            "samples": len(samples),
            "peak_rss_bytes": max((row["rss_bytes"] for row in samples), default=None),
            "latest_aggregate_cpu_seconds": samples[-1]["cpu_seconds"] if samples else None,
            "collector": samples[-1]["collector"] if samples else ("psutil" if psutil is not None else "unavailable"),
        },
        "per_track": {str(track): stages for track, stages in sorted(by_track.items())},
        "method_notes": [
            "Artifact timestamps are filesystem completion times observed during the live run.",
            "Sequential per-track durations are deltas between consecutive completions; the first includes stage startup overhead.",
            "ASR job evidence retains model and track identity so model/track throughput can be computed without lyric inference.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    work = args.work.resolve()
    output = args.output.resolve()
    state_path = work / "cleanroom-state.json"
    event_path = work / "timing-observations.jsonl"
    summary_path = work / "timing-summary.json"
    run_started_at = min(
        path.stat().st_ctime
        for path in (work, state_path)
        if path.exists()
    )
    events: list[dict] = []
    if event_path.exists():
        for line in event_path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    seen = {
        str(event["path"]).casefold()
        for event in events
        if event.get("type") == "artifact" and event.get("path")
    }
    prior_states = [event for event in events if event.get("type") == "state"]
    last_state = (
        (prior_states[-1].get("status"), prior_states[-1].get("stage"), prior_states[-1].get("blocker"))
        if prior_states else None
    )
    next_resource_sample = 0.0

    while True:
        observed = time.time()
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state_key = (state.get("status"), state.get("stage"), state.get("blocker"))
            if state_key != last_state:
                event = {
                    "type": "state",
                    "observed_utc": utc_iso(observed),
                    "observed_epoch": observed,
                    "status": state_key[0],
                    "stage": state_key[1],
                    "blocker": state_key[2],
                    "terminal": state_key[0] in TERMINAL_STATUSES,
                }
                append_event(event_path, event)
                events.append(event)
                last_state = state_key

        for path, stage in file_events(work, output).items():
            key = str(path).casefold()
            if key in seen:
                continue
            stat = path.stat()
            track, model = result_identity(path)
            event = {
                "type": "artifact",
                "stage": stage,
                "track": track,
                "model": model,
                "path": str(path),
                "bytes": stat.st_size,
                "artifact_mtime_utc": utc_iso(stat.st_mtime),
                "artifact_mtime_epoch": stat.st_mtime,
                "observed_utc": utc_iso(observed),
                "observed_epoch": observed,
            }
            append_event(event_path, event)
            events.append(event)
            seen.add(key)

        if observed >= next_resource_sample:
            event = resource_sample(work)
            append_event(event_path, event)
            events.append(event)
            next_resource_sample = observed + 60.0

        summary_path.write_text(
            json.dumps(summarize(events, run_started_at), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if last_state and last_state[0] in TERMINAL_STATUSES:
            break
        time.sleep(max(0.25, args.interval))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
