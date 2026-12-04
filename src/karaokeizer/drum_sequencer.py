"""Normalize DrumScript events and build a synchronized sequencer."""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from .drum_patterns import label_patterns
from .drum_sections import infer_sections, validate_sections
from .html_safety import json_for_script

SCHEMA = "karaokeizer-drum-sequence/v1"
LANES = ("crash", "ride", "hi_hat_open", "hi_hat_closed", "tom_high", "tom_mid", "tom_low", "snare", "kick")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def estimate_grid_phase(times: list[float], unit: float) -> float:
    if not times:
        return 0.0
    candidates, values = np.linspace(0.0, unit, 240, endpoint=False), np.asarray(times)
    losses = []
    for phase in candidates:
        residual = np.abs(((values - phase + unit / 2) % unit) - unit / 2)
        losses.append(float(np.mean(np.minimum(residual, unit * 0.35))))
    return float(candidates[int(np.argmin(losses))])


def normalize_events(raw: list[dict], *, tempo: float, numerator: int = 4, denominator: int = 4) -> dict:
    unit = 60 / tempo / 4
    phase = estimate_grid_phase([float(row["time_sec"]) for row in raw], unit)
    hits = []
    for row in raw:
        time = float(row["time_sec"])
        index = round((time - phase) / unit)
        quantized = phase + index * unit
        for instrument in row["instruments"]:
            hits.append(
                {
                    "time": round(time, 6),
                    "instrument": instrument,
                    "grid_index": index,
                    "quantized_time": round(quantized, 6),
                    "quantization_error_ms": round((time - quantized) * 1000, 2),
                    "measure": math.floor(index / (numerator * 4)) + 1,
                    "beat": math.floor((index % (numerator * 4)) / 4) + 1,
                    "subdivision": index % 4 + 1,
                    "classification_evidence": row.get("debug_features", {}),
                }
            )
    result = {
        "tempo_bpm": round(tempo, 6),
        "meter": {"numerator": numerator, "denominator": denominator},
        "grid": {"division": "sixteenth", "phase_seconds": round(phase, 6), "subdivision_seconds": round(unit, 6)},
        "hits": hits,
    }
    result["sections"] = infer_sections(result)
    result["section_analysis"] = {
        "backend": "recurring-drum-patterns/v1",
        "status": "provisional_editable",
        "phrase_measures": 4,
    }
    result["patterns"] = label_patterns(result)
    result["pattern_analysis"] = {
        "backend": "measure-rhythm-fingerprint/v1",
        "scope": "section_local",
        "near_variants": "prime_suffix",
    }
    return result


def build_html(output: Path, title: str, audio: str, sequence: dict, sample_kit: dict | None = None) -> Path:
    data, lanes = json_for_script(sequence), json_for_script(list(LANES))
    document = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} Drum Sequencer</title><style>:root{{color-scheme:dark;font-family:system-ui,sans-serif}}body{{margin:0;background:#070916;color:#f8fafc}}main{{max-width:1200px;margin:1rem auto;padding:0 1rem}}audio{{width:100%}}#readout{{display:flex;gap:1rem;margin:.6rem 0;color:#c4b5fd}}#grid{{height:560px;overflow:hidden;background:#0b1020;border:1px solid #475569;border-radius:10px}}canvas{{width:100%;height:100%}}.note{{color:#94a3b8}}</style></head><body><main><h1>{title} · drum sequencer</h1><p class="note">Raw timing against a sixteenth-note grid. Hollow hits exceed 45 ms quantization error.</p><audio id="audio" src="{audio}" controls preload="metadata"></audio><div id="readout"><strong>{sequence['tempo_bpm']:.2f} BPM</strong><span>4/4</span><span id="position">Measure 1 · beat 1</span></div><div id="grid"><canvas></canvas></div><script>const sequence={data},lanes={lanes},audio=document.querySelector('#audio'),canvas=document.querySelector('canvas'),ctx=canvas.getContext('2d'),position=document.querySelector('#position');let frame;const colors={{kick:'#f97316',snare:'#ec4899',hi_hat_closed:'#22d3ee',hi_hat_open:'#3b82f6',ride:'#a855f7',crash:'#facc15',tom_low:'#22c55e',tom_mid:'#14b8a6',tom_high:'#60a5fa'}};function draw(){{const d=devicePixelRatio||1,w=canvas.clientWidth,h=canvas.clientHeight;canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h);const left=125,rowH=h/lanes.length,now=audio.currentTime,span=sequence.grid.subdivision_seconds*32,start=now-span*.25,end=start+span,x=t=>left+(t-start)/(end-start)*(w-left);ctx.font='14px system-ui';lanes.forEach((name,i)=>{{const y=i*rowH;ctx.fillStyle=i%2?'#111a31':'#0d1529';ctx.fillRect(0,y,w,rowH);ctx.fillStyle='#cbd5e1';ctx.fillText(name.replaceAll('_',' '),8,y+rowH*.6)}});const first=Math.floor((start-sequence.grid.phase_seconds)/sequence.grid.subdivision_seconds);for(let n=first;n<first+40;n++){{const xx=x(sequence.grid.phase_seconds+n*sequence.grid.subdivision_seconds);ctx.strokeStyle=n%16===0?'#f8fafc':n%4===0?'#64748b':'#26324b';ctx.lineWidth=n%16===0?2:1;ctx.beginPath();ctx.moveTo(xx,0);ctx.lineTo(xx,h);ctx.stroke()}}ctx.strokeStyle='#ef4444';ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(x(now),0);ctx.lineTo(x(now),h);ctx.stroke();for(const hit of sequence.hits){{if(hit.time<start||hit.time>end)continue;const lane=lanes.indexOf(hit.instrument);if(lane<0)continue;ctx.beginPath();ctx.arc(x(hit.time),lane*rowH+rowH/2,Math.max(5,rowH*.18),0,Math.PI*2);ctx.fillStyle=colors[hit.instrument]||'#fff';if(Math.abs(hit.quantization_error_ms)>45){{ctx.strokeStyle=ctx.fillStyle;ctx.lineWidth=2;ctx.stroke()}}else ctx.fill()}}const idx=Math.round((now-sequence.grid.phase_seconds)/sequence.grid.subdivision_seconds);position.textContent=`Measure ${{Math.max(1,Math.floor(idx/16)+1)}} · beat ${{Math.max(1,Math.floor((idx%16)/4)+1)}}`;if(!audio.paused)frame=requestAnimationFrame(draw)}}audio.onplay=()=>{{cancelAnimationFrame(frame);draw()}};audio.onpause=draw;audio.onseeking=draw;addEventListener('resize',draw);draw();</script></main></body></html>"""
    document = (
        document.replace(
            "#grid{",
            "#section,#pattern{color:#f8fafc;border-radius:999px;padding:0 .65rem}#section{background:#312e81}#pattern{background:#0e7490}#grid{",
        )
        .replace(
            '<span id="position">Measure 1 · beat 1</span>',
            '<span id="position">Measure 1 · beat 1</span><strong id="section">Intro</strong>',
        )
        .replace(
            '</strong></div><div id="grid">',
            '</strong><strong id="pattern">Pattern A</strong></div><div id="grid">',
        )
        .replace(
            "position=document.querySelector('#position');let frame;",
            "position=document.querySelector('#position'),sectionReadout=document.querySelector('#section'),patternReadout=document.querySelector('#pattern');let frame;",
        )
        .replace(
            "ctx.strokeStyle='#ef4444';",
            "for(const [i,s] of sequence.sections.entries()){if(s.end_time<start||s.start_time>end)continue;const x1=Math.max(left,x(s.start_time)),x2=Math.min(w,x(s.end_time));ctx.fillStyle=i%2?'#312e81cc':'#164e63cc';ctx.fillRect(x1,0,Math.max(0,x2-x1),25);ctx.fillStyle='#fff';ctx.font='bold 13px system-ui';ctx.fillText(s.label,x1+6,17)}for(const p of sequence.patterns){if(p.end_time<start||p.start_time>end)continue;const x1=Math.max(left,x(p.start_time)),x2=Math.min(w,x(p.end_time));ctx.fillStyle='#0e7490cc';ctx.fillRect(x1,25,Math.max(0,x2-x1),22);ctx.fillStyle='#ecfeff';ctx.font='12px system-ui';ctx.fillText(p.label,x1+5,40)}ctx.strokeStyle='#ef4444';",
        )
        .replace(
            ";if(!audio.paused)frame=requestAnimationFrame(draw)",
            ";const current=sequence.sections.find(s=>now>=s.start_time&&now<s.end_time),currentPattern=sequence.patterns.find(p=>now>=p.start_time&&now<p.end_time);sectionReadout.textContent=current?.label||'Unlabeled';patternReadout.textContent=currentPattern?.label||'No pattern';if(!audio.paused)frame=requestAnimationFrame(draw)",
        )
        .replace(
            "Hollow hits exceed 45 ms quantization error.",
            "Hollow hits exceed 45 ms quantization error. Section names are provisional drum-pattern inferences.",
        )
    )
    if sample_kit and not sample_kit.get("original_parts"):
        controls = """<section id="drum-mixer"><label>Drum sound <select id="drum-mode"><option value="original">Original percussion</option><option value="replacement">808 replacement</option><option value="both">Original + 808</option><option value="mute">Drums off</option></select></label><label>Original volume <input id="original-volume" type="range" min="0" max="100" value="100"><output id="original-volume-value">100%</output></label><label>808 volume <input id="sample-volume" type="range" min="0" max="150" value="85"><output id="sample-volume-value">85%</output></label><span id="kit-status">808 kit loads on play</span></section>"""
        document = document.replace('</audio><div id="readout">', f'</audio>{controls}<div id="readout">')
        document = document.replace(
            "</style>",
            "#drum-mixer{display:flex;flex-wrap:wrap;gap:.8rem 1.25rem;align-items:center;margin:.65rem 0;padding:.7rem;background:#111a31;border:1px solid #475569;border-radius:10px}#drum-mixer label{display:flex;align-items:center;gap:.45rem}#drum-mixer input{width:130px}#kit-status{color:#94a3b8}</style>",
        )
        scheduler = f"""<script>const sampleKit={json_for_script(sample_kit)},mode=document.querySelector('#drum-mode'),originalVolume=document.querySelector('#original-volume'),sampleVolume=document.querySelector('#sample-volume'),kitStatus=document.querySelector('#kit-status');let audioContext=null,buffers={{}},timer=null,nextHit=0,generation=0;function applyDrumMode(){{audio.muted=mode.value==='replacement'||mode.value==='mute';audio.volume=Number(originalVolume.value)/100;if(mode.value==='original'||mode.value==='mute')stopSampleClock();else if(!audio.paused)startSampleClock()}}async function loadSamples(){{if(Object.keys(buffers).length)return true;audioContext??=new AudioContext();kitStatus.textContent='Loading 808 kit…';try{{await Promise.all(Object.entries(sampleKit.samples).map(async([name,url])=>{{const response=await fetch(url);if(!response.ok)throw new Error(`${{response.status}} ${{url}}`);buffers[name]=await audioContext.decodeAudioData(await response.arrayBuffer())}}));kitStatus.textContent='808 kit ready';return true}}catch(error){{kitStatus.textContent=`808 unavailable: ${{error.message}}`;return false}}}}function lowerBound(time){{let lo=0,hi=sequence.hits.length;while(lo<hi){{const mid=(lo+hi)>>1;if(sequence.hits[mid].time<time)lo=mid+1;else hi=mid}}return lo}}function stopSampleClock(){{if(timer)clearInterval(timer);timer=null;generation++}}async function startSampleClock(){{stopSampleClock();if(mode.value==='original'||mode.value==='mute'||!await loadSamples())return;await audioContext.resume();const token=++generation;nextHit=lowerBound(audio.currentTime-.02);timer=setInterval(()=>{{if(token!==generation||audio.paused)return;const horizon=audio.currentTime+.12;while(nextHit<sequence.hits.length&&sequence.hits[nextHit].time<=horizon){{const hit=sequence.hits[nextHit++],buffer=buffers[hit.instrument];if(!buffer||hit.time<audio.currentTime-.035)continue;const source=audioContext.createBufferSource(),gain=audioContext.createGain();source.buffer=buffer;gain.gain.value=Number(sampleVolume.value)/100;source.connect(gain).connect(audioContext.destination);source.start(audioContext.currentTime+Math.max(.01,hit.time-audio.currentTime))}}}},25)}}mode.onchange=applyDrumMode;originalVolume.oninput=()=>{{document.querySelector('#original-volume-value').textContent=originalVolume.value+'%';applyDrumMode()}};sampleVolume.oninput=()=>document.querySelector('#sample-volume-value').textContent=sampleVolume.value+'%';audio.addEventListener('play',()=>{{applyDrumMode();if(mode.value==='replacement'||mode.value==='both')startSampleClock()}});audio.addEventListener('pause',stopSampleClock);audio.addEventListener('seeking',stopSampleClock);audio.addEventListener('seeked',()=>{{if(!audio.paused)startSampleClock()}});applyDrumMode();</script>"""
        document = document.replace("</main></body>", f"{scheduler}</main></body>")
    if sample_kit and sample_kit.get("original_parts"):
        kit_options = "".join(
            f'<option value="kit:{html.escape(kit_id)}">{html.escape(kit["name"])}</option>'
            for kit_id, kit in sample_kit["kits"].items()
        )
        kit_buttons = "".join(
            f'<button data-all-kit="{html.escape(kit_id)}">All {html.escape(kit_id.upper())}</button>'
            for kit_id in sample_kit["kits"]
        )
        rows = "".join(
            f'<label>{label}<select data-drum-group="{group}"><option value="original">Original</option>{kit_options}<option value="off">Off</option></select></label>'
            for group, label in (
                ("kick", "Kick"),
                ("snare", "Snare"),
                ("hats", "Hats"),
                ("toms", "Toms"),
                ("cymbals", "Cymbals"),
            )
        )
        controls = f"""<section id="drum-mixer"><div id="layer-controls">{rows}</div><div id="mix-levels"><label>Original level <input id="original-volume" type="range" min="0" max="100" value="100"><output id="original-volume-value">100%</output></label><label>Replacement level <input id="sample-volume" type="range" min="0" max="150" value="85"><output id="sample-volume-value">85%</output></label><button id="all-original">All original</button>{kit_buttons}<button id="all-off">All off</button><span id="kit-status">Embedded synthesized kits ready</span></div></section>"""
        document = document.replace('</audio><div id="readout">', f'</audio>{controls}<div id="readout">')
        document = document.replace(
            "</style>",
            "#drum-mixer{margin:.65rem 0;padding:.75rem;background:#111a31;border:1px solid #475569;border-radius:10px}#layer-controls,#mix-levels{display:flex;flex-wrap:wrap;gap:.65rem 1rem;align-items:center}#layer-controls{margin-bottom:.7rem}#drum-mixer label{display:flex;align-items:center;gap:.4rem}#drum-mixer input{width:120px}#drum-mixer button{background:#172033;color:#f8fafc;border:1px solid #64748b;border-radius:.4rem;padding:.35rem .55rem}#kit-status{color:#94a3b8}</style>",
        )
        scheduler = f"""<script>const sampleKit={json_for_script(sample_kit)},selectors=Object.fromEntries([...document.querySelectorAll('[data-drum-group]')].map(x=>[x.dataset.drumGroup,x])),originalVolume=document.querySelector('#original-volume'),sampleVolume=document.querySelector('#sample-volume'),kitStatus=document.querySelector('#kit-status'),partAudio=Object.fromEntries(Object.entries(sampleKit.original_parts).map(([name,url])=>[name,new Audio(url)]));const hitGroup={{kick:'kick',snare:'snare',hi_hat_closed:'hats',hi_hat_open:'hats',tom_low:'toms',tom_mid:'toms',tom_high:'toms',ride:'cymbals',crash:'cymbals'}};let audioContext=null,buffers={{}},timer=null,nextHit=0,generation=0;audio.muted=true;function decodeDataUrl(url){{const encoded=url.slice(url.indexOf(',')+1),binary=atob(encoded),bytes=new Uint8Array(binary.length);for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);return bytes.buffer}}async function loadSamples(){{if(Object.keys(buffers).length)return true;audioContext??=new AudioContext();try{{await Promise.all(Object.entries(sampleKit.samples).map(async([name,url])=>buffers[name]=await audioContext.decodeAudioData(decodeDataUrl(url))));kitStatus.textContent='Embedded 808 kit ready';return true}}catch(error){{kitStatus.textContent=`808 decode failed: ${{error.message}}`;return false}}}}function alignParts(force=false){{for(const part of Object.values(partAudio)){{if(force||Math.abs(part.currentTime-audio.currentTime)>.035)part.currentTime=audio.currentTime;part.playbackRate=audio.playbackRate}}}}function applyModes(){{const level=Number(originalVolume.value)/100;for(const [group,part] of Object.entries(partAudio))part.volume=selectors[group].value==='original'?level:0;if(!audio.paused)startSampleClock()}}function lowerBound(time){{let lo=0,hi=sequence.hits.length;while(lo<hi){{const mid=(lo+hi)>>1;if(sequence.hits[mid].time<time)lo=mid+1;else hi=mid}}return lo}}function stopSampleClock(){{if(timer)clearInterval(timer);timer=null;generation++}}async function startSampleClock(){{stopSampleClock();if(!Object.values(selectors).some(x=>x.value==='replacement')||!await loadSamples())return;await audioContext.resume();const token=++generation;nextHit=lowerBound(audio.currentTime-.02);timer=setInterval(()=>{{if(token!==generation||audio.paused)return;const horizon=audio.currentTime+.12;while(nextHit<sequence.hits.length&&sequence.hits[nextHit].time<=horizon){{const hit=sequence.hits[nextHit++],group=hitGroup[hit.instrument],buffer=buffers[hit.instrument];if(!buffer||selectors[group]?.value!=='replacement'||hit.time<audio.currentTime-.035)continue;const source=audioContext.createBufferSource(),gain=audioContext.createGain();source.buffer=buffer;gain.gain.value=Number(sampleVolume.value)/100;source.connect(gain).connect(audioContext.destination);source.start(audioContext.currentTime+Math.max(.01,hit.time-audio.currentTime))}}}},25)}}Object.values(selectors).forEach(x=>x.onchange=applyModes);originalVolume.oninput=()=>{{document.querySelector('#original-volume-value').textContent=originalVolume.value+'%';applyModes()}};sampleVolume.oninput=()=>document.querySelector('#sample-volume-value').textContent=sampleVolume.value+'%';function setAll(value){{Object.values(selectors).forEach(x=>x.value=value);applyModes()}}document.querySelector('#all-original').onclick=()=>setAll('original');document.querySelector('#all-808').onclick=()=>setAll('replacement');document.querySelector('#all-off').onclick=()=>setAll('off');audio.addEventListener('play',async()=>{{alignParts(true);applyModes();await Promise.allSettled(Object.values(partAudio).map(x=>x.play()))}});audio.addEventListener('pause',()=>{{stopSampleClock();Object.values(partAudio).forEach(x=>x.pause())}});audio.addEventListener('timeupdate',()=>alignParts());audio.addEventListener('ratechange',()=>alignParts());audio.addEventListener('seeking',()=>{{stopSampleClock();alignParts(true)}});audio.addEventListener('seeked',()=>{{alignParts(true);if(!audio.paused)startSampleClock()}});applyModes();</script>"""
        scheduler = (
            scheduler.replace(
                "Promise.all(Object.entries(sampleKit.samples).map(async([name,url])=>buffers[name]=await audioContext.decodeAudioData(decodeDataUrl(url))))",
                "Promise.all(Object.entries(sampleKit.kits).flatMap(([kitId,kit])=>Object.entries(kit.samples).map(async([name,url])=>{buffers[kitId]??={};buffers[kitId][name]=await audioContext.decodeAudioData(decodeDataUrl(url))})))",
            )
            .replace("Embedded 808 kit ready", "Embedded synthesized kits ready")
            .replace("808 decode failed", "Kit decode failed")
            .replace(
                "Object.values(selectors).some(x=>x.value==='replacement')",
                "Object.values(selectors).some(x=>x.value.startsWith('kit:'))",
            )
            .replace(
                "const hit=sequence.hits[nextHit++],group=hitGroup[hit.instrument],buffer=buffers[hit.instrument];if(!buffer||selectors[group]?.value!=='replacement'",
                "const hit=sequence.hits[nextHit++],group=hitGroup[hit.instrument],selected=selectors[group]?.value,kitId=selected?.slice(4),buffer=buffers[kitId]?.[hit.instrument];if(!buffer||!selected?.startsWith('kit:')",
            )
            .replace(
                "document.querySelector('#all-808').onclick=()=>setAll('replacement');",
                "document.querySelectorAll('[data-all-kit]').forEach(button=>button.onclick=()=>setAll('kit:'+button.dataset.allKit));",
            )
        )
        scheduler = scheduler.replace("audio.muted=true;", "").replace(
            "function applyModes(){const level=Number(originalVolume.value)/100;for(const [group,part] of Object.entries(partAudio))part.volume=selectors[group].value==='original'?level:0;if(!audio.paused)startSampleClock()}",
            "function applyModes(){const level=Number(originalVolume.value)/100,pristine=Object.values(selectors).every(x=>x.value==='original');audio.muted=!pristine;audio.volume=level;for(const [group,part] of Object.entries(partAudio))part.volume=!pristine&&(group==='residual'||selectors[group]?.value==='original')?level:0;kitStatus.textContent=pristine?'Pristine original stem · no sub-stem processing':'Transparent residual mix · selected layers replaced';if(!audio.paused)startSampleClock()}",
        )
        document = document.replace("</main></body>", f"{scheduler}</main></body>")
    path = output / f"{title} - Drum Sequencer.html"
    path.write_text(document, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--tempo", required=True, type=float)
    parser.add_argument(
        "--sample-kit", type=Path, action="append", help="Generated kit.json to offer; repeat for multiple kits"
    )
    parser.add_argument("--drum-parts", type=Path, help="Directory containing kick/snare/hihat/toms/cymbals WAVs")
    parser.add_argument("--sections", type=Path, help="Reviewed section-map JSON that overrides provisional inference")
    args = parser.parse_args()
    raw = json.loads(args.events.read_text(encoding="utf-8"))
    # Accept the normalized sidecar produced by an earlier run as an input too.
    # This makes adding or changing embedded sample kits reproducible without
    # requiring the transient DrumScript detector output to be retained.
    if isinstance(raw, dict) and raw.get("schema") == SCHEMA and isinstance(raw.get("hits"), list):
        sequence = {
            key: raw[key]
            for key in ("tempo_bpm", "meter", "grid", "hits", "sections", "section_analysis", "patterns")
            if key in raw
        }
    else:
        sequence = normalize_events(raw, tempo=args.tempo)
    if args.sections:
        section_document = json.loads(args.sections.read_text(encoding="utf-8"))
        sequence["sections"] = validate_sections(section_document["sections"])
        sequence["section_analysis"] = {
            "backend": section_document.get("backend", "reviewed-sidecar/v1"),
            "status": section_document.get("status", "reviewed"),
            "source": args.sections.name,
        }
        sequence["patterns"] = label_patterns(sequence)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audio = args.audio.resolve().relative_to(args.output_dir.resolve()).as_posix()
    artifact = {
        "schema": SCHEMA,
        "created_utc": datetime.now(UTC).isoformat(),
        "backend": "drumscript/0.4.0",
        "status": "provisional_requires_listening_review",
        "source": {"file": audio, "sha256": sha256(args.audio)},
        **sequence,
    }
    (args.output_dir / f"{args.title} - Drum Sequence.json").write_text(
        json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
    )
    kit_payload = None
    if args.sample_kit:
        kit_payload = {"kits": {}}
        for manifest_path in args.sample_kit:
            kit_root = manifest_path.resolve().parent
            kit = json.loads(manifest_path.read_text(encoding="utf-8"))
            kit_id = kit.get("id", manifest_path.parent.name).lower()
            if kit_id in kit_payload["kits"]:
                raise ValueError(f"duplicate sample-kit id: {kit_id}")
            samples = {}
            for name, row in kit["samples"].items():
                sample = (kit_root / row["file"]).resolve(strict=True)
                if not sample.is_relative_to(kit_root) or sha256(sample) != row["sha256"]:
                    raise ValueError(f"sample kit hash/path failure: {kit_id}/{name}")
                samples[name] = "data:audio/wav;base64," + base64.b64encode(sample.read_bytes()).decode("ascii")
            kit_payload["kits"][kit_id] = {"name": kit["name"], "samples": samples}
        if args.drum_parts:
            parts_root = args.drum_parts.resolve(strict=True)
            parts = {}
            for name in ("kick", "snare", "hihat", "toms", "cymbals", "residual"):
                part = (parts_root / f"{name}.wav").resolve(strict=True)
                if not part.is_relative_to(parts_root):
                    raise ValueError(f"drum part escapes root: {name}")
                group = "hats" if name == "hihat" else name
                parts[group] = part.relative_to(args.output_dir.resolve()).as_posix()
            kit_payload["original_parts"] = parts
        elif len(kit_payload["kits"]) == 1:
            kit_payload = next(iter(kit_payload["kits"].values()))
        else:
            raise ValueError("multiple sample kits require --drum-parts for independent layer replacement")
    build_html(args.output_dir, args.title, audio, artifact, kit_payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
