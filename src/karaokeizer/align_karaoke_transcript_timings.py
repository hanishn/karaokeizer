"""Derive word timings from accepted transcript text and the isolated vocal audio.

Whisper word timestamps can assign a long quiet lead-in to the first word of a
phrase.  This stage keeps the accepted transcript text immutable and uses a
pinned CTC acoustic model to force-align that text to the vocal stem.  Outputs
are derived artifacts with source hashes and a machine-readable audit report.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import shutil
import statistics
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
import torchaudio

SCHEMA = "karaokeizer-ctc-timing-alignment/v1"
MODEL_NAME = "wav2vec2-asr-base-960h"
REJECTED_STATUS = "rejected_probable_hallucination"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_token(text: str) -> str:
    value = unicodedata.normalize("NFKD", str(text)).replace("’", "'").replace("‘", "'")
    return re.sub(r"[^A-Z']", "", value.upper())


@dataclass(frozen=True)
class WordRef:
    segment_index: int
    word_index: int
    text: str
    start: float
    end: float


def word_refs(transcript: dict[str, Any]) -> list[WordRef]:
    refs: list[WordRef] = []
    for segment_index, segment in enumerate(transcript.get("segments", [])):
        for word_index, word in enumerate(segment.get("words", [])):
            refs.append(WordRef(
                segment_index=segment_index,
                word_index=word_index,
                text=str(word.get("text") or word.get("word") or ""),
                start=float(word["start"]),
                end=float(word["end"]),
            ))
    return refs


def timing_chunks(refs: Iterable[WordRef], *, preferred_seconds: float = 32.0, hard_seconds: float = 45.0) -> list[list[WordRef]]:
    """Make phrase-sized alignment windows from lexical pauses."""
    chunks: list[list[WordRef]] = []
    current: list[WordRef] = []
    for ref in refs:
        if not normalized_token(ref.text):
            continue
        if current:
            span = ref.end - current[0].start
            gap = ref.start - current[-1].end
            if gap >= 0.8 or span > hard_seconds or (span > preferred_seconds and gap >= 0.35):
                chunks.append(current)
                current = []
        current.append(ref)
    if current:
        chunks.append(current)
    return chunks


def vocal_paths(stem_root: Path) -> dict[int, Path]:
    model_root = stem_root / "htdemucs"
    if not model_root.is_dir():
        raise ValueError(f"missing htdemucs stem directory: {model_root}")
    resolved: dict[int, Path] = {}
    for directory in sorted(path for path in model_root.iterdir() if path.is_dir()):
        match = re.search(r"(?:^| - )(\d{2})\s", directory.name)
        if not match:
            continue
        number = int(match.group(1))
        vocal = directory / "vocals.wav"
        if not vocal.is_file():
            raise ValueError(f"missing vocal stem for track {number}: {vocal}")
        if number in resolved:
            raise ValueError(f"duplicate vocal stem for track {number}")
        resolved[number] = vocal.resolve(strict=True)
    if not resolved:
        raise ValueError(f"no numbered vocal stems found under {model_root}")
    return resolved


def _token_spans(path: torch.Tensor, scores: torch.Tensor, labels: tuple[str, ...]) -> list[tuple[str, int, int, float]]:
    token_path = path.tolist()
    probabilities = scores.exp().tolist()
    spans: list[tuple[str, int, int, float]] = []
    index = 0
    while index < len(token_path):
        end = index + 1
        while end < len(token_path) and token_path[end] == token_path[index]:
            end += 1
        token = int(token_path[index])
        if token != 0:
            spans.append((labels[token], index, end, statistics.fmean(probabilities[index:end])))
        index = end
    return spans


def align_chunk(
    waveform: torch.Tensor,
    sample_rate: int,
    refs: list[WordRef],
    model: torch.nn.Module,
    labels: tuple[str, ...],
    target_sample_rate: int,
    *,
    padding_seconds: float = 2.5,
) -> list[dict[str, Any]]:
    dictionary = {character: index for index, character in enumerate(labels)}
    tokens = [normalized_token(ref.text) for ref in refs]
    target_text = "|".join(tokens)
    missing = sorted(set(target_text) - set(dictionary))
    if missing:
        raise ValueError(f"unsupported alignment characters: {missing}")
    clip_start = max(0.0, refs[0].start - padding_seconds)
    duration = waveform.shape[-1] / sample_rate
    clip_end = min(duration, refs[-1].end + padding_seconds)
    clip = waveform[:, round(clip_start * sample_rate):round(clip_end * sample_rate)]
    if sample_rate != target_sample_rate:
        clip = torchaudio.functional.resample(clip, sample_rate, target_sample_rate)
    targets = torch.tensor([[dictionary[character] for character in target_text]], dtype=torch.int32)
    with torch.inference_mode():
        emissions, _ = model(clip)
        emissions = torch.log_softmax(emissions, dim=-1)
        path, scores = torchaudio.functional.forced_align(emissions, targets, blank=0)
    spans = _token_spans(path[0], scores[0], labels)
    observed = "".join(character for character, *_ in spans)
    if observed != target_text:
        raise ValueError("CTC alignment path did not preserve the complete target text")
    seconds_per_frame = (clip_end - clip_start) / emissions.shape[1]
    aligned: list[list[tuple[float, float, float]]] = [[] for _ in refs]
    target_word = 0
    for character, start_frame, end_frame, confidence in spans:
        if character == "|":
            target_word += 1
            continue
        aligned[target_word].append((
            clip_start + start_frame * seconds_per_frame,
            clip_start + end_frame * seconds_per_frame,
            confidence,
        ))
    if any(not characters for characters in aligned):
        raise ValueError("CTC alignment left one or more words without acoustic spans")
    rows: list[dict[str, Any]] = []
    for ref, characters in zip(refs, aligned, strict=True):
        start = max(0.0, characters[0][0] - 0.03)
        end = min(duration, characters[-1][1] + 0.06)
        rows.append({
            "segment_index": ref.segment_index,
            "word_index": ref.word_index,
            "text": ref.text,
            "original_start": ref.start,
            "original_end": ref.end,
            "start": round(start, 3),
            "end": round(max(start + 0.04, end), 3),
            "start_shift_seconds": round(start - ref.start, 3),
            "end_shift_seconds": round(end - ref.end, 3),
            "ctc_confidence": round(statistics.fmean(value[2] for value in characters), 5),
        })
    for left, right in zip(rows, rows[1:], strict=False):
        if left["end"] > right["start"]:
            boundary = round((left["end"] + right["start"]) / 2, 3)
            left["end"] = boundary
            right["start"] = boundary
    return rows


def apply_alignment(
    transcript: dict[str, Any],
    rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    rejected_words: set[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    result = copy.deepcopy(transcript)
    rejected_words = rejected_words or set()
    for row in rows:
        word = result["segments"][row["segment_index"]]["words"][row["word_index"]]
        word["start"] = row["start"]
        word["end"] = row["end"]
        word["timing_source"] = "ctc_forced_alignment"
        word["timing_confidence"] = row["ctc_confidence"]
    for segment_index, segment in enumerate(result.get("segments", [])):
        words = [
            word for word_index, word in enumerate(segment.get("words", []))
            if (segment_index, word_index) not in rejected_words
        ]
        segment["words"] = words
        if words:
            segment["start"] = min(float(word["start"]) for word in words)
            segment["end"] = max(float(word["end"]) for word in words)
            segment["text"] = " ".join(str(word.get("text") or word.get("word") or "").strip() for word in words)
        elif rejected_words:
            segment["timing_alignment_status"] = "rejected_acoustic_silence"
    result["segments"] = [segment for segment in result.get("segments", []) if segment.get("words")]
    result["timing_alignment"] = metadata
    return result


def alignment_track_pass(refs: list[WordRef], rows: list[dict[str, Any]], rejected_words: set[tuple[int, int]]) -> bool:
    lexical_count = len([ref for ref in refs if normalized_token(ref.text)])
    if lexical_count == 0:
        return True
    # Accounting for every word is necessary but not sufficient: a vocal
    # payload rejected in full has no usable karaoke lyrics.
    return bool(rows) and len(rows) + len(rejected_words) == lexical_count


def align_directory(
    transcripts: Path,
    stem_root: Path,
    output_dir: Path,
    report_path: Path,
    *,
    reuse_report: Path | None = None,
) -> dict[str, Any]:
    transcripts = transcripts.resolve(strict=True)
    stem_root = stem_root.resolve(strict=True)
    transcript_paths = sorted(transcripts.glob("*.whisper.json"))
    if not transcript_paths:
        raise ValueError(f"no Whisper transcripts in {transcripts}")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"alignment output is not empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    vocals = vocal_paths(stem_root)
    reusable: dict[int, dict[str, Any]] = {}
    if reuse_report is not None:
        reuse_payload = json.loads(reuse_report.resolve(strict=True).read_text(encoding="utf-8-sig"))
        if reuse_payload.get("schema") != SCHEMA or reuse_payload.get("pass") is not True:
            raise ValueError(f"reuse report is not a passing {SCHEMA}: {reuse_report}")
        reusable = {int(row["track"]): row for row in reuse_payload.get("tracks", [])}
    bundle = torchaudio.pipelines.WAV2VEC2_ASR_BASE_960H
    labels = tuple(bundle.get_labels())
    model: torch.nn.Module | None = None
    results: list[dict[str, Any]] = []
    started = time.perf_counter()
    for position, transcript_path in enumerate(transcript_paths, 1):
        transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        number = int(transcript["track"])
        if number not in vocals:
            raise ValueError(f"transcript track {number} has no vocal stem")
        source_hash = sha256(transcript_path)
        vocal_hash = sha256(vocals[number])
        reuse = reusable.get(number)
        if reuse and reuse.get("source_sha256") == source_hash and reuse.get("vocal_sha256") == vocal_hash:
            previous_output = Path(str(reuse["output"])).resolve(strict=True)
            if sha256(previous_output) != reuse.get("output_sha256"):
                raise ValueError(f"reused alignment output hash mismatch for track {number}")
            output_path = output_dir / transcript_path.name
            shutil.copy2(previous_output, output_path)
            results.append({
                **reuse,
                "source": str(transcript_path),
                "output": str(output_path.resolve()),
                "output_sha256": sha256(output_path),
                "reused_exact_checkpoint": True,
            })
            print(f"CTC timing {position}/{len(transcript_paths)} track {number:02d}: exact checkpoint reused", flush=True)
            continue
        refs = word_refs(transcript)
        rejected = transcript.get("quality_status") == REJECTED_STATUS or not refs
        rows: list[dict[str, Any]] = []
        chunk_rows: list[dict[str, Any]] = []
        rejected_words: set[tuple[int, int]] = set()
        if rejected:
            # A transcript already rejected as a probable hallucination must
            # materialize as an empty display payload.  Leaving its original
            # words in place would resurrect the exact text this stage is
            # supposed to quarantine (commonly "Thank you" on instrumentals).
            rejected_words.update((ref.segment_index, ref.word_index) for ref in refs)
        else:
            if model is None:
                model = bundle.get_model().eval()
            waveform, sample_rate = torchaudio.load(vocals[number])
            waveform = waveform.mean(dim=0, keepdim=True)
            for chunk_index, chunk in enumerate(timing_chunks(refs)):
                activity_start = max(0, round((chunk[0].start - 0.15) * sample_rate))
                activity_end = min(waveform.shape[-1], round((chunk[-1].end + 0.15) * sample_rate))
                activity = waveform[:, activity_start:activity_end]
                rms = float(torch.sqrt(torch.mean(activity * activity) + 1e-12)) if activity.numel() else 0.0
                rms_dbfs = 20 * math.log10(max(rms, 1e-9))
                if rms_dbfs < -52.0:
                    rejected_words.update((ref.segment_index, ref.word_index) for ref in chunk)
                    chunk_rows.append({
                        "chunk": chunk_index + 1,
                        "words": len(chunk),
                        "original_start": chunk[0].start,
                        "original_end": chunk[-1].end,
                        "vocal_rms_dbfs": round(rms_dbfs, 3),
                        "status": "rejected_acoustic_silence",
                    })
                    continue
                aligned = align_chunk(waveform, sample_rate, chunk, model, labels, bundle.sample_rate)
                confidence = statistics.fmean(row["ctc_confidence"] for row in aligned)
                if confidence < 0.08:
                    rejected_words.update((ref.segment_index, ref.word_index) for ref in chunk)
                    chunk_rows.append({
                        "chunk": chunk_index + 1,
                        "words": len(chunk),
                        "original_start": chunk[0].start,
                        "original_end": chunk[-1].end,
                        "vocal_rms_dbfs": round(rms_dbfs, 3),
                        "mean_ctc_confidence": round(confidence, 5),
                        "status": "rejected_low_ctc_support",
                    })
                    continue
                rows.extend(aligned)
                chunk_rows.append({
                    "chunk": chunk_index + 1,
                    "words": len(aligned),
                    "original_start": chunk[0].start,
                    "original_end": chunk[-1].end,
                    "aligned_start": aligned[0]["start"],
                    "aligned_end": aligned[-1]["end"],
                    "mean_ctc_confidence": round(confidence, 5),
                    "vocal_rms_dbfs": round(rms_dbfs, 3),
                    "status": "aligned",
                })
        metadata = {
            "schema": SCHEMA,
            "model": MODEL_NAME,
            "source_transcript_sha256": source_hash,
            "vocal_sha256": vocal_hash,
            "aligned_word_count": len(rows),
        }
        aligned_transcript = apply_alignment(transcript, rows, metadata, rejected_words)
        output_path = output_dir / transcript_path.name
        output_path.write_text(json.dumps(aligned_transcript, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        shifts = [float(row["start_shift_seconds"]) for row in rows]
        results.append({
            "track": number,
            "title": transcript.get("title"),
            "source": str(transcript_path),
            "source_sha256": source_hash,
            "vocal": str(vocals[number]),
            "vocal_sha256": vocal_hash,
            "output": str(output_path.resolve()),
            "output_sha256": sha256(output_path),
            "quality_status": transcript.get("quality_status"),
            "skipped_rejected_or_empty": rejected,
            "word_count": len(refs),
            "aligned_word_count": len(rows),
            "rejected_alignment_word_count": len(rejected_words),
            "median_start_shift_seconds": round(statistics.median(shifts), 3) if shifts else None,
            "large_start_shift_count": sum(abs(value) >= 0.5 for value in shifts),
            "chunks": chunk_rows,
            "pass": alignment_track_pass(refs, rows, rejected_words),
        })
        print(f"CTC timing {position}/{len(transcript_paths)} track {number:02d}: {len(rows)} words", flush=True)
    report = {
        "schema": SCHEMA,
        "model": MODEL_NAME,
        "torchaudio_version": torchaudio.__version__,
        "source_directory": str(transcripts),
        "stem_root": str(stem_root),
        "output_directory": str(output_dir.resolve()),
        "processing_seconds": round(time.perf_counter() - started, 3),
        "tracks": results,
        "summary": {
            "tracks": len(results),
            "passing": sum(bool(row["pass"]) for row in results),
            "aligned_words": sum(int(row["aligned_word_count"]) for row in results),
            "rejected_words": sum(int(row["rejected_alignment_word_count"]) for row in results),
            "large_start_shifts": sum(int(row["large_start_shift_count"]) for row in results),
            "reused_tracks": sum(bool(row.get("reused_exact_checkpoint")) for row in results),
        },
        "pass": all(bool(row["pass"]) for row in results),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--stem-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--reuse-report", type=Path, help="Reuse exact source/vocal hash-bound passing track checkpoints")
    args = parser.parse_args()
    try:
        report = align_directory(
            args.transcripts,
            args.stem_root,
            args.output_dir,
            args.report,
            reuse_report=args.reuse_report,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps({"report": str(args.report.resolve()), **report["summary"], "pass": report["pass"]}))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
