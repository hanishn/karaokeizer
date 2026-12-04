"""Run a hash-bound audio-truth queue with an independent Wav2Vec2 CTC ASR.

This lane is deliberately separate from the Whisper runners.  It supplies
architecturally independent lexical evidence for disputed vocal regions and
writes the same checkpoint envelope consumed by the reconciliation stage.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import soundfile as sf
import torch
import torchaudio

from .audio_truth import sha256


def greedy_decode(indices: list[int], labels: tuple[str, ...], blank: int = 0) -> str:
    """Collapse CTC repeats/blanks and turn label separators into spaces."""

    collapsed: list[int] = []
    previous: int | None = None
    for index in indices:
        if index != previous and index != blank:
            collapsed.append(index)
        previous = index
    return "".join(labels[index] for index in collapsed).replace("|", " ").strip()


def load_window(path: Path, start: float, end: float, target_rate: int) -> torch.Tensor:
    audio, sample_rate = sf.read(path, start=max(0, int(start * sf.info(path).samplerate)),
                                 stop=max(0, int(end * sf.info(path).samplerate)),
                                 dtype="float32", always_2d=True)
    waveform = torch.from_numpy(audio.mean(axis=1)).unsqueeze(0)
    if sample_rate != target_rate:
        waveform = torchaudio.functional.resample(waveform, sample_rate, target_rate)
    return waveform


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    queue = json.loads(args.queue.read_text(encoding="utf-8"))
    queue_hash = sha256(args.queue)
    jobs = list(queue.get("jobs", []))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    job_dir = args.output_dir / "jobs"
    job_dir.mkdir(exist_ok=True)

    bundle = torchaudio.pipelines.WAV2VEC2_ASR_BASE_960H
    model = bundle.get_model().eval()
    labels = bundle.get_labels()
    completed = 0
    for position, job in enumerate(jobs, 1):
        output = job_dir / f"{job['id']}.json"
        if args.resume and output.exists():
            saved = json.loads(output.read_text(encoding="utf-8"))
            if saved.get("queue_sha256") == queue_hash and saved.get("job") == job:
                completed += 1
                continue
        vocal = Path(job["vocal_path"])
        if sha256(vocal) != job["vocal_sha256"]:
            raise ValueError(f"vocal hash mismatch: {vocal}")
        waveform = load_window(vocal, float(job["start"]), float(job["end"]), bundle.sample_rate)
        with torch.inference_mode():
            emissions, _ = model(waveform)
        indices = emissions[0].argmax(dim=-1).tolist()
        text = greedy_decode(indices, labels)
        payload = {
            "schema": "karaoke-audio-truth-window-result/v1",
            "created_utc": datetime.now(UTC).isoformat(),
            "job": job,
            "queue_sha256": queue_hash,
            "decode_identity": {
                "backend": "torchaudio-wav2vec2-ctc",
                "model": "WAV2VEC2_ASR_BASE_960H",
                "torchaudio_version": torchaudio.__version__,
                "greedy_decode": True,
            },
            "text": text,
            "segments": [],
            "word_count": len(text.split()),
            "status": "completed",
        }
        output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        completed += 1
        print(f"wav2vec2 {position}/{len(jobs)} {job['id']}", flush=True)

    summary = {
        "schema": "karaoke-audio-truth-run/v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "queue": str(args.queue.resolve()),
        "queue_sha256": queue_hash,
        "jobs_selected": len(jobs),
        "jobs_completed_this_run": completed,
        "total_checkpoints": len(list(job_dir.glob("*.json"))),
        "backend": "torchaudio-wav2vec2-ctc",
    }
    (args.output_dir / "run-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
