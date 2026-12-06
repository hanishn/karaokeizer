"""Create a verifiable multi-stem practice player from owner-supplied audio.

Demucs' six-source model yields honest source labels: vocals, drums, bass,
guitar, piano, and other.  The player may present friendlier trainer roles,
but the manifest always retains the model's original labels and hashes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from .html_safety import json_for_script
from .instrumental_album_pipeline import audio_probe, source_tracks

STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
ROLES = {
    "vocals": ("Voice", "voice"),
    "drums": ("Percussion", "rhythm"),
    "bass": ("Bass", "bass"),
    "guitar": ("Guitar", "lead_or_chords"),
    "piano": ("Keys", "chords_or_lead"),
    "other": ("Other", "unclassified"),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_stems(paths: dict[str, Path], source: Path, ffprobe: str) -> dict[str, dict]:
    """Require every stem to match the source transport geometry."""
    source_info = audio_probe(source, ffprobe)
    result = {}
    for name in STEMS:
        path = paths[name]
        info = audio_probe(path, ffprobe)
        if info["sample_rate"] != source_info["sample_rate"] or info["channels"] != source_info["channels"]:
            raise ValueError(f"{name} geometry differs from source")
        if abs(info["duration_seconds"] - source_info["duration_seconds"]) > 0.05:
            raise ValueError(f"{name} duration differs from source")
        result[name] = info
    return result


def separate_track(source: Path, work_dir: Path, model: str, device: str) -> dict[str, Path]:
    destination = work_dir / model / source.stem
    paths = {name: destination / f"{name}.wav" for name in STEMS}
    if not all(path.exists() for path in paths.values()):
        args = [sys.executable, "-m", "demucs", "-n", model, "--float32", "-o", str(work_dir)]
        if device != "auto":
            args += ["-d", device]
        subprocess.run([*args, str(source)], check=True)
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("missing separated stems: " + ", ".join(missing))
    return paths


def encode_stem(source: Path, destination: Path, ffmpeg: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-i", str(source), "-map", "0:a:0", "-c:a", "flac", "-compression_level", "8", str(destination)],
        check=True,
    )


def build_player(output: Path, album: str, tracks: list[dict]) -> Path:
    """Build a synchronized transport with mute, solo, and per-stem gain."""
    payload = json_for_script(tracks)
    document = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{album} Multitrack Trainer</title><style>:root{{color-scheme:dark;font-family:system-ui,sans-serif}}body{{margin:0;background:#070916;color:#f8fafc}}main{{max-width:980px;margin:1.5rem auto;padding:0 1rem}}button,input{{font:inherit}}#transport{{width:100%}}.track,.stem{{display:grid;align-items:center;gap:.7rem;padding:.65rem;border-bottom:1px solid #334155}}.track{{grid-template-columns:3rem 1fr}}.stem{{grid-template-columns:minmax(8rem,1fr) auto auto minmax(10rem,2fr) 4rem}}.stem output{{text-align:right}}button{{color:inherit;background:#172033;border:1px solid #64748b;border-radius:.45rem;padding:.4rem .65rem}}button.on{{background:#7c3aed;border-color:#c4b5fd}}.note{{color:#94a3b8}}@media(max-width:650px){{.stem{{grid-template-columns:1fr auto auto}}.stem input,.stem output{{grid-column:1/-1;width:100%}}}}</style></head>
<body><main><h1>{album} multitrack trainer</h1><p class="note">All parts share one master clock. “Guitar”, “Keys”, and “Other” are source stems—not guaranteed semantic lead/chord splits.</p><audio id="transport" controls preload="metadata"></audio><h2 id="now">Select a track</h2><section id="mixer"></section><h2>Tracks</h2><section id="tracks"></section>
<script>const tracks={payload},master=document.querySelector('#transport'),mixer=document.querySelector('#mixer'),trackList=document.querySelector('#tracks'),now=document.querySelector('#now');let index=0,slaves=[],state={{}};
function audible(name){{const solo=Object.values(state).some(x=>x.solo);return !state[name].mute&&(!solo||state[name].solo)}}
function apply(){{slaves.forEach(x=>x.audio.volume=audible(x.name)?state[x.name].gain:0);mixer.querySelectorAll('[data-stem]').forEach(r=>{{const s=state[r.dataset.stem];r.querySelector('.mute').classList.toggle('on',s.mute);r.querySelector('.solo').classList.toggle('on',s.solo)}})}}
function align(force=false){{for(const x of slaves){{if(force||Math.abs(x.audio.currentTime-master.currentTime)>.035)x.audio.currentTime=master.currentTime;x.audio.playbackRate=master.playbackRate}}}}
function load(i,play=false){{slaves.forEach(x=>x.audio.pause());index=i;const t=tracks[i];master.src=t.stems[0].file;master.muted=true;now.textContent=`${{i+1}}. ${{t.title}}`;slaves=t.stems.map(s=>({{name:s.name,audio:Object.assign(new Audio(s.file),{{preload:'auto'}})}}));state=Object.fromEntries(t.stems.map(s=>[s.name,{{gain:1,mute:false,solo:false}}]));mixer.replaceChildren();for(const s of t.stems){{const row=document.createElement('div');row.className='stem';row.dataset.stem=s.name;row.innerHTML=`<strong>${{s.label}}</strong><button class="mute">Mute</button><button class="solo">Solo</button><input aria-label="${{s.label}} volume" type="range" min="0" max="100" value="100"><output>100%</output>`;row.querySelector('.mute').onclick=()=>{{state[s.name].mute=!state[s.name].mute;apply()}};row.querySelector('.solo').onclick=()=>{{state[s.name].solo=!state[s.name].solo;apply()}};row.querySelector('input').oninput=e=>{{state[s.name].gain=e.target.value/100;row.querySelector('output').textContent=e.target.value+'%';apply()}};mixer.append(row)}}apply();if(play)master.play()}}
master.onplay=()=>{{align(true);Promise.allSettled(slaves.map(x=>x.audio.play()))}};master.onpause=()=>slaves.forEach(x=>x.audio.pause());master.onseeking=()=>align(true);master.onseeked=()=>align(true);master.onratechange=()=>align();master.ontimeupdate=()=>align();master.onended=()=>{{slaves.forEach(x=>x.audio.pause());if(index+1<tracks.length)load(index+1,true)}};
tracks.forEach((t,i)=>{{const row=document.createElement('div');row.className='track';row.innerHTML=`<span>${{i+1}}</span><button>${{t.title}}</button>`;row.querySelector('button').onclick=()=>load(i,true);trackList.append(row)}});load(0);</script></main></body></html>'''
    path = output / f"{album} - Multitrack Trainer.html"
    path.write_text(document, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--track", action="append", type=int, help="Track number; repeat or omit for whole album")
    parser.add_argument("--model", default="htdemucs_6s")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    output = Path(config["output_dir"]).resolve() / "multitrack"
    work = Path(config["work_dir"]).resolve() / "multistem"
    selected = set(args.track or [])
    manifest_tracks = []
    for track in source_tracks(config):
        if selected and track["number"] not in selected:
            continue
        track_started = time.perf_counter()
        paths = separate_track(track["source"], work, args.model, args.device)
        probes = validate_stems(paths, track["source"], args.ffprobe)
        rows = []
        # vocals is the visible transport; every other source follows its clock.
        for name in STEMS:
            target = output / "media" / f"{track['number']:02d}" / f"{name}.flac"
            encode_stem(paths[name], target, args.ffmpeg)
            label, role = ROLES[name]
            rows.append({"name": name, "label": label, "trainer_role": role, "file": target.relative_to(output).as_posix(), "sha256": sha256(target), "audio": probes[name]})
        manifest_tracks.append({
            "number": track["number"],
            "title": track["title"],
            "source_sha256": sha256(track["source"]),
            "processing_seconds": round(time.perf_counter() - track_started, 3),
            "stems": rows,
        })
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"schema": "karaokeizer-multistem/v1", "created_utc": datetime.now(UTC).isoformat(), "model": args.model, "tracks": manifest_tracks}
    (output / "multistem-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    build_player(output, config["album"], manifest_tracks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
