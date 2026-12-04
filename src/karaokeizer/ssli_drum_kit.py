"""Render a drum kit from a pinned Super Synth Lab Instrument distribution."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from .drum_kit import SAMPLE_RATE
from .prepare_ssli import PINNED_SSLI_COMMIT

SCHEMA = "karaokeizer-ssli-drum-map/v1"
REQUIRED_SAMPLES = {
    "kick",
    "snare",
    "hi_hat_closed",
    "hi_hat_open",
    "crash",
    "ride",
    "tom_high",
    "tom_mid",
    "tom_low",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_mapping(document: dict) -> dict:
    if document.get("schema") != SCHEMA:
        raise ValueError(f"expected mapping schema {SCHEMA}")
    missing = REQUIRED_SAMPLES - document.get("samples", {}).keys()
    if missing:
        raise ValueError(f"SSLI kit mapping lacks samples: {sorted(missing)}")
    for name, row in document["samples"].items():
        required = {"engine", "category", "preset", "midi", "held_ms", "tail_ms"}
        absent = required - row.keys()
        if absent:
            raise ValueError(f"SSLI mapping {name} lacks fields: {sorted(absent)}")
        if not 0 <= int(row["midi"]) <= 127 or not 10 <= int(row["held_ms"]) <= 5_000:
            raise ValueError(f"SSLI mapping {name} has an invalid MIDI note or hold time")
    return document


def _commit(source: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=source, check=True, capture_output=True, text=True
    ).stdout.strip()


def _capture(page, row: dict) -> np.ndarray:
    encoded = page.evaluate(
        """async row => {
          const SL = window.SynthLab;
          const presets = SL.presets.getPresetsForEngineCategory(row.engine, row.category);
          const preset = presets.find(item => item.name === row.preset);
          if (!preset) throw new Error(`Preset not found: ${row.engine}/${row.category}/${row.preset}`);
          preset.engine = SL.presets.engineNameToType(row.engine);
          SL.presets.apply(preset);
          await new Promise(resolve => setTimeout(resolve, row.init_ms || 650));
          const context = SL.audio.getCtx(), analyser = SL.audio.getAnalyser();
          const processor = context.createScriptProcessor(2048, 1, 1), chunks = [];
          processor.onaudioprocess = event => chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
          analyser.connect(processor); processor.connect(context.destination);
          SL.audio.startSustainedNote(row.midi, row.velocity || 115);
          await new Promise(resolve => setTimeout(resolve, row.held_ms));
          SL.audio.stopSustainedNote(row.midi);
          await new Promise(resolve => setTimeout(resolve, row.tail_ms));
          processor.onaudioprocess = null; analyser.disconnect(processor); processor.disconnect();
          const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
          const audio = new Float32Array(length); let offset = 0;
          for (const chunk of chunks) { audio.set(chunk, offset); offset += chunk.length; }
          const bytes = new Uint8Array(audio.buffer); let binary = '';
          for (let start = 0; start < bytes.length; start += 32768)
            binary += String.fromCharCode(...bytes.subarray(start, start + 32768));
          return btoa(binary);
        }""",
        row,
    )
    audio = np.frombuffer(base64.b64decode(encoded), dtype="<f4").astype(np.float64)
    active = np.flatnonzero(np.abs(audio) > 1e-5)
    if not len(active):
        raise ValueError(f"SSLI preset rendered silence: {row['engine']}/{row['preset']}")
    start = max(0, int(active[0]) - int(0.01 * SAMPLE_RATE))
    return audio[start:]


def render_kit(source: Path, distribution: Path, mapping: Path, output: Path) -> Path:
    """Capture mapped presets as normalized PCM and write a hash-bound kit."""
    source, distribution = source.resolve(strict=True), distribution.resolve(strict=True)
    if _commit(source) != PINNED_SSLI_COMMIT:
        raise ValueError(f"SSLI source must be pinned to {PINNED_SSLI_COMMIT}")
    index = distribution / "index.html"
    if not index.is_file():
        raise ValueError(f"SSLI distribution lacks index.html: {distribution}")
    document = validate_mapping(json.loads(mapping.read_text(encoding="utf-8")))
    output.mkdir(parents=True, exist_ok=True)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError("install Karaokeizer's visual-qa dependency to render SSLI kits") from error

    rows = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        page.goto(index.as_uri(), wait_until="load", timeout=60_000)
        page.wait_for_timeout(2_500)
        page.evaluate("()=>{const node=document.getElementById('ssliLoadingScreen');if(node)node.style.display='none'}")
        page.click("#ssliPlayBtn")
        page.wait_for_timeout(1_500)
        for name, mapping_row in document["samples"].items():
            audio = _capture(page, mapping_row)
            source_peak = float(np.max(np.abs(audio)))
            normalized = audio / max(source_peak, 1e-9) * 0.88
            destination = output / f"{name}.wav"
            sf.write(destination, normalized.astype(np.float32), SAMPLE_RATE, subtype="PCM_24")
            rows[name] = {
                "file": destination.name,
                "sha256": sha256(destination),
                "source_peak": round(source_peak, 8),
                "source": mapping_row,
            }
        browser.close()

    manifest = {
        "schema": "karaokeizer-drum-kit/v1",
        "id": document["id"],
        "name": document["name"],
        "license": "Apache-2.0",
        "provenance": "Rendered locally from the pinned SSLI synthesis engine and named presets; no samples bundled.",
        "ssli": {
            "commit": PINNED_SSLI_COMMIT,
            "distribution_index_sha256": sha256(index),
            "mapping_sha256": sha256(mapping),
        },
        "samples": rows,
    }
    destination = output / "kit.json"
    destination.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssli-source", required=True, type=Path)
    parser.add_argument("--ssli-distribution", required=True, type=Path)
    parser.add_argument("--mapping", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    render_kit(args.ssli_source, args.ssli_distribution, args.mapping, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
