"""Run a targeted-ASR queue with one atomic checkpoint per immutable job."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .audio_truth import sha256


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False,
    ) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        temporary = Path(stream.name)
    temporary.replace(path)


def normalize_result(job: dict, result: dict, queue_hash: str, package_version: str) -> dict:
    """Shift window-local Whisper timing onto the album timeline."""

    offset = float(job["start"])
    words = []
    segments = []
    for segment in result.get("segments", []):
        segment_words = []
        for word in segment.get("words") or []:
            text = str(word.get("word") or "").strip()
            if not text:
                continue
            normalized = {
                "text": text,
                "start": round(offset + float(word["start"]), 3),
                "end": round(offset + float(word["end"]), 3),
                "probability": round(float(word.get("probability") or 0), 6),
            }
            words.append(normalized)
            segment_words.append(normalized)
        if segment_words:
            segments.append({
                "start": round(offset + float(segment["start"]), 3),
                "end": round(offset + float(segment["end"]), 3),
                "text": str(segment.get("text") or "").strip(),
                "words": segment_words,
            })
    return {
        "schema": "karaoke-audio-truth-window-result/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "job": job,
        "queue_sha256": queue_hash,
        "decode_identity": {
            "backend": "openai-whisper",
            "model": job["model"],
            "package_version": package_version,
            "condition_on_previous_text": False,
            "word_timestamps": True,
            "temperature": 0,
        },
        "text": str(result.get("text") or "").strip(),
        "segments": segments,
        "word_count": len(words),
        "status": "completed",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--tracks", default="", help="Optional comma-separated track numbers")
    parser.add_argument("--limit", type=int, default=0, help="Optional maximum pending jobs for this run")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    queue = json.loads(args.queue.read_text(encoding="utf-8"))
    if queue.get("schema") != "karaoke-audio-truth-queue/v1":
        parser.error("unexpected queue schema")
    queue_hash = sha256(args.queue)
    selected_tracks = {int(value) for value in args.tracks.split(",") if value.strip()}
    jobs = [job for job in queue["jobs"] if not selected_tracks or int(job["track"]) in selected_tracks]
    if args.limit > 0:
        pending = [job for job in jobs if not (args.output_dir / "jobs" / f"{job['id']}.json").exists()]
        allowed = {job["id"] for job in pending[: args.limit]}
        jobs = [job for job in jobs if job["id"] in allowed]
    existing = list((args.output_dir / "jobs").glob("*.json")) if args.output_dir.exists() else []
    if existing and not args.resume:
        parser.error("output contains job checkpoints; pass --resume or use a fresh directory")

    import whisper

    package_version = importlib.metadata.version("openai-whisper")
    completed = 0
    for model_name in sorted({job["model"] for job in jobs}):
        model_jobs = [job for job in jobs if job["model"] == model_name]
        if not model_jobs:
            continue
        model = whisper.load_model(model_name, device="cpu")
        audio_cache: dict[str, object] = {}
        for index, job in enumerate(model_jobs, 1):
            destination = args.output_dir / "jobs" / f"{job['id']}.json"
            if destination.exists():
                checkpoint = json.loads(destination.read_text(encoding="utf-8"))
                if checkpoint.get("queue_sha256") != queue_hash or checkpoint.get("job") != job:
                    raise ValueError(f"stale or mismatched checkpoint: {destination}")
                print(f"{job['id']}: checkpointed", flush=True)
                continue
            vocal_path = Path(job["vocal_path"])
            if sha256(vocal_path) != job["vocal_sha256"]:
                raise ValueError(f"vocal hash mismatch for {job['id']}")
            cache_key = str(vocal_path)
            if cache_key not in audio_cache:
                audio_cache[cache_key] = whisper.load_audio(cache_key)
            audio = audio_cache[cache_key]
            sample_rate = whisper.audio.SAMPLE_RATE
            clip = audio[int(float(job["start"]) * sample_rate): int(float(job["end"]) * sample_rate)]
            print(f"{model_name} {index}/{len(model_jobs)} {job['id']}", flush=True)
            result = model.transcribe(
                clip,
                language="en",
                word_timestamps=True,
                condition_on_previous_text=False,
                fp16=False,
                temperature=0,
                best_of=1,
            )
            write_json_atomic(destination, normalize_result(job, result, queue_hash, package_version))
            completed += 1
    checkpoints = list((args.output_dir / "jobs").glob("*.json"))
    summary = {
        "schema": "karaoke-audio-truth-run/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "queue": str(args.queue.resolve()),
        "queue_sha256": queue_hash,
        "selected_tracks": sorted(selected_tracks),
        "jobs_selected": len(jobs),
        "jobs_completed_this_run": completed,
        "total_checkpoints": len(checkpoints),
    }
    write_json_atomic(args.output_dir / "run-summary.json", summary)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
