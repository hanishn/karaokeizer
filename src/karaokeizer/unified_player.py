"""Build the unified album, stem-mixer, and instrument-training interface."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from .drum_sequencer import LANES, sha256
from .html_safety import json_for_script

DRUM_GROUPS = ("kick", "snare", "hats", "toms", "cymbals")


def load_drum_feature(
    output: Path,
    sequence_path: Path,
    kit_manifests: list[Path],
    parts_dir: Path,
) -> dict:
    """Load and verify one track's optional drum-training package."""
    sequence = json.loads(sequence_path.read_text(encoding="utf-8"))
    if sequence.get("schema") != "karaokeizer-drum-sequence/v1":
        raise ValueError("unsupported drum sequence schema")
    kits = {}
    for manifest_path in kit_manifests:
        root = manifest_path.resolve().parent
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        kit_id = manifest.get("id", root.name).lower()
        if kit_id in kits:
            raise ValueError(f"duplicate drum kit id: {kit_id}")
        samples = {}
        for name, row in manifest["samples"].items():
            sample = (root / row["file"]).resolve(strict=True)
            if not sample.is_relative_to(root) or sha256(sample) != row["sha256"]:
                raise ValueError(f"drum kit verification failed: {kit_id}/{name}")
            samples[name] = "data:audio/wav;base64," + base64.b64encode(sample.read_bytes()).decode("ascii")
        kits[kit_id] = {"name": manifest["name"], "samples": samples}

    parts_root = parts_dir.resolve(strict=True)
    parts = {}
    for source_name in ("kick", "snare", "hihat", "toms", "cymbals", "residual"):
        path = (parts_root / f"{source_name}.wav").resolve(strict=True)
        if not path.is_relative_to(parts_root):
            raise ValueError(f"drum part escapes root: {source_name}")
        target_name = "hats" if source_name == "hihat" else source_name
        parts[target_name] = path.relative_to(output.resolve()).as_posix()
    return {"sequence": sequence, "kits": kits, "original_parts": parts}


def build_unified_player(output: Path, album: str, tracks: list[dict], drum_features: dict[int, dict]) -> Path:
    """Write the single-clock album trainer described by the design plan."""
    output.mkdir(parents=True, exist_ok=True)
    payload = json_for_script({"album": album, "tracks": tracks, "drums": drum_features, "lanes": list(LANES)})
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{album} Trainer</title>
<style>
:root{{--bg:#070916;--panel:#0d1529;--raised:#111a31;--line:#334155;--text:#f8fafc;--muted:#94a3b8;--violet:#8b5cf6;--cyan:#22d3ee;--green:#22c55e;--amber:#f59e0b;color-scheme:dark;font-family:Inter,ui-sans-serif,system-ui,sans-serif}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);overflow:hidden}}button,select,input{{font:inherit}}button,select{{color:var(--text);background:#172033;border:1px solid #52617a;border-radius:.55rem;padding:.45rem .65rem}}button:hover,select:hover{{border-color:#94a3b8}}button:focus-visible,select:focus-visible,input:focus-visible{{outline:3px solid var(--cyan);outline-offset:2px}}button.on,.view.on{{background:#5b21b6;border-color:#c4b5fd}}button:disabled{{opacity:.45}}
#app{{height:100vh;display:grid;grid-template-columns:260px 1fr;grid-template-rows:auto 1fr auto;grid-template-areas:'rail head' 'rail stage' 'rail dock'}}
#rail{{grid-area:rail;background:#090e1d;border-right:1px solid var(--line);padding:1rem .7rem;overflow:auto}}#rail h1{{font-size:1.15rem;margin:.25rem .55rem 1rem}}#track-list{{display:grid;gap:.18rem}}.track{{display:grid;grid-template-columns:2.1rem 1fr;text-align:left;align-items:center;width:100%;border-color:transparent;background:transparent;padding:.55rem}}.track.on{{background:#172554;border-color:#3b82f6}}.track span{{color:var(--muted);font-variant-numeric:tabular-nums}}.track strong{{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
#header{{grid-area:head;display:grid;grid-template-columns:1fr auto;gap:1rem;padding:.8rem 1.1rem;border-bottom:1px solid var(--line);background:#090e1ddd}}#identity small,#metadata{{color:var(--muted)}}#identity h2{{font-size:1.35rem;margin:.15rem 0}}#metadata{{display:flex;gap:.85rem;align-items:center;font-variant-numeric:tabular-nums}}#viewbar{{grid-column:1/-1;display:flex;gap:.5rem;align-items:center}}#instrument-picker{{min-width:10rem}}
#stage{{grid-area:stage;padding:1rem;overflow:hidden}}.view-panel{{display:none;height:100%}}.view-panel.on{{display:block}}.empty{{height:100%;display:grid;place-content:center;text-align:center;color:var(--muted)}}
#perform-panel{{position:relative;border:1px solid var(--line);border-radius:1rem;background:radial-gradient(circle at 50% 20%,#172554,#0b1020 55%);padding:2rem}}#perform-panel .hero{{height:100%;display:grid;place-content:center;text-align:center}}#perform-panel .hero h3{{font-size:clamp(2rem,5vw,5rem);margin:0}}#perform-panel .hero p{{font-size:1.2rem;color:#c4b5fd}}
#mix-panel{{overflow:auto}}#mixer{{max-width:1050px;margin:auto;background:var(--panel);border:1px solid var(--line);border-radius:1rem;overflow:hidden}}.stem{{display:grid;grid-template-columns:minmax(8rem,1fr) auto auto minmax(12rem,2fr) 4rem;align-items:center;gap:.75rem;padding:.8rem 1rem;border-bottom:1px solid var(--line)}}.stem:last-child{{border:0}}.stem output{{text-align:right;font-variant-numeric:tabular-nums}}.stem input{{width:100%;accent-color:var(--violet)}}.mute.on{{background:#7f1d1d}}.solo.on{{background:#0e7490}}
#drums-panel{{display:none;grid-template-rows:auto minmax(260px,1fr) auto;gap:.65rem}}#drums-panel.on{{display:grid}}#drum-readout{{display:flex;align-items:center;gap:.65rem;min-height:2.2rem}}.pill{{border-radius:999px;padding:.25rem .65rem;background:#312e81}}#pattern{{background:#0e7490}}#drum-grid{{min-height:260px;border:1px solid #475569;border-radius:.8rem;background:#0b1020;overflow:hidden}}#drum-grid canvas{{width:100%;height:100%}}
#drum-controls{{background:var(--raised);border:1px solid var(--line);border-radius:.8rem;padding:.7rem;display:grid;gap:.65rem}}#drum-routes{{display:flex;flex-wrap:wrap;gap:.7rem}}#drum-routes label{{display:grid;gap:.25rem;font-size:.78rem;color:var(--muted)}}#drum-levels{{display:flex;flex-wrap:wrap;align-items:center;gap:.75rem}}#drum-levels label{{display:flex;align-items:center;gap:.4rem}}#kit-menu{{max-width:15rem}}#kit-status{{color:var(--muted)}}
#dock{{grid-area:dock;display:grid;grid-template-columns:auto auto 1fr auto auto;gap:.8rem;align-items:center;padding:.75rem 1rem;background:#0a1020;border-top:1px solid var(--line)}}#play{{min-width:3rem;font-size:1.15rem}}#scrub{{width:100%;accent-color:var(--violet)}}#time{{font-variant-numeric:tabular-nums;min-width:9.5rem}}#master-volume{{width:100px}}
@media(max-width:850px){{#app{{grid-template-columns:1fr;grid-template-areas:'head' 'stage' 'dock'}}#rail{{display:none}}#metadata{{display:none}}.stem{{grid-template-columns:1fr auto auto}}.stem input,.stem output{{grid-column:1/-1}}#dock{{grid-template-columns:auto 1fr auto}}#time,#master-volume{{display:none}}}}
@media(prefers-reduced-motion:reduce){{*{{scroll-behavior:auto!important}}}}
</style></head><body><div id="app">
<aside id="rail"><h1>{album}</h1><nav id="track-list" aria-label="Album tracks"></nav></aside>
<header id="header"><div id="identity"><small id="album-label">{album}</small><h2 id="now">Select a track</h2></div><div id="metadata"><span id="section-head">—</span><span id="tempo-head">— BPM</span><span id="meter-head">—</span></div><div id="viewbar"><button class="view on" data-view="perform">Perform</button><label>Instrument <select id="instrument-picker"><option value="drums">Drums</option><option disabled>Bass (coming next)</option><option disabled>Keys (coming next)</option><option disabled>Guitar (coming next)</option><option disabled>Voice (coming next)</option></select></label><button class="view" data-view="mix">Mix</button></div></header>
<main id="stage"><section id="perform-panel" class="view-panel on"><div class="hero"><h3 id="hero-title">{album}</h3><p id="hero-state">Choose a track and press play</p></div></section><section id="mix-panel" class="view-panel"><div id="mixer"></div></section><section id="drums-panel" class="view-panel"><div id="drum-readout"><strong id="position">Measure 1 · beat 1</strong><span class="pill" id="section">Unlabeled</span><span class="pill" id="pattern">No pattern</span></div><div id="drum-grid"><canvas></canvas></div><div id="drum-controls"><div id="drum-routes"></div><div id="drum-levels"><label>Original <input id="original-volume" type="range" min="0" max="100" value="100"><output>100%</output></label><label>Replacement <input id="sample-volume" type="range" min="0" max="150" value="85"><output>85%</output></label><label>Whole kit <select id="kit-menu"><option value="">Choose…</option></select></label><button id="all-original">All original</button><button id="all-off">All off</button><span id="kit-status">Select a drum-enabled track</span></div></div></section></main>
<footer id="dock"><button id="previous" aria-label="Previous track">⏮</button><button id="play" aria-label="Play">▶</button><input id="scrub" aria-label="Position" type="range" min="0" max="1000" value="0"><span id="time">0:00 / 0:00</span><label aria-label="Master volume">🔊 <input id="master-volume" type="range" min="0" max="100" value="100"></label></footer>
<audio id="transport" preload="metadata"></audio>
<script>
const DATA={payload};
const $=s=>document.querySelector(s),master=$('#transport'),mixer=$('#mixer'),canvas=$('#drum-grid canvas'),ctx=canvas.getContext('2d');
let trackIndex=0,slaves=[],stemState={{}},currentDrums=null,partAudio={{}},selectors={{}},audioContext=null,buffers={{}},sampleTimer=null,nextHit=0,frame=0;
const groups={{kick:['kick'],snare:['snare'],hats:['hi_hat_open','hi_hat_closed'],toms:['tom_high','tom_mid','tom_low'],cymbals:['crash','ride']}};
const hitGroup=Object.fromEntries(Object.entries(groups).flatMap(([g,names])=>names.map(n=>[n,g])));
const colors={{kick:'#f97316',snare:'#ec4899',hi_hat_closed:'#22d3ee',hi_hat_open:'#3b82f6',ride:'#a855f7',crash:'#facc15',tom_low:'#22c55e',tom_mid:'#14b8a6',tom_high:'#60a5fa'}};
function fmt(v){{if(!Number.isFinite(v))return '0:00';return `${{Math.floor(v/60)}}:${{String(Math.floor(v%60)).padStart(2,'0')}}`}}
function audible(name){{const solo=Object.values(stemState).some(x=>x.solo);return !stemState[name]?.mute&&(!solo||stemState[name]?.solo)}}
function drumPristine(){{return !currentDrums||Object.values(selectors).every(x=>x.value==='original')}}
function applyMix(){{for(const x of slaves){{let level=audible(x.name)?stemState[x.name].gain:0;if(x.name==='drums'&&!drumPristine())level=0;x.audio.volume=level*Number($('#master-volume').value)/100}}for(const row of mixer.querySelectorAll('[data-stem]')){{const s=stemState[row.dataset.stem];row.querySelector('.mute').classList.toggle('on',s.mute);row.querySelector('.solo').classList.toggle('on',s.solo)}}applyDrumRouting()}}
function align(force=false){{for(const x of [...slaves,...Object.entries(partAudio).map(([name,audio])=>({{name,audio}}))]){{if(force||Math.abs(x.audio.currentTime-master.currentTime)>.035)x.audio.currentTime=master.currentTime;x.audio.playbackRate=master.playbackRate}}}}
function renderMixer(track){{mixer.replaceChildren();for(const s of track.stems){{const row=document.createElement('div');row.className='stem';row.dataset.stem=s.name;row.innerHTML=`<strong>${{s.label}}</strong><button class="mute">Mute</button><button class="solo">Solo</button><input aria-label="${{s.label}} volume" type="range" min="0" max="100" value="100"><output>100%</output>`;row.querySelector('.mute').onclick=()=>{{stemState[s.name].mute=!stemState[s.name].mute;applyMix()}};row.querySelector('.solo').onclick=()=>{{stemState[s.name].solo=!stemState[s.name].solo;applyMix()}};row.querySelector('input').oninput=e=>{{stemState[s.name].gain=e.target.value/100;row.querySelector('output').textContent=e.target.value+'%';applyMix()}};mixer.append(row)}}}}
function renderDrumControls(){{const routes=$('#drum-routes'),menu=$('#kit-menu');routes.replaceChildren();menu.innerHTML='<option value="">Choose…</option>';selectors={{}};if(!currentDrums){{routes.innerHTML='<div class="empty">Drum analysis is not available for this track.</div>';$('#kit-status').textContent='Select a drum-enabled track';return}}const options='<option value="original">Original</option>'+Object.entries(currentDrums.kits).map(([id,k])=>`<option value="kit:${{id}}">${{k.name}}</option>`).join('')+'<option value="off">Off</option>';for(const group of Object.keys(groups)){{const label=document.createElement('label');label.textContent=group[0].toUpperCase()+group.slice(1);label.innerHTML+=`<select data-drum-group="${{group}}">${{options}}</select>`;routes.append(label);selectors[group]=label.querySelector('select');selectors[group].onchange=applyDrumRouting}}for(const [id,k] of Object.entries(currentDrums.kits))menu.insertAdjacentHTML('beforeend',`<option value="${{id}}">${{k.name}}</option>`);partAudio=Object.fromEntries(Object.entries(currentDrums.original_parts).map(([n,p])=>[n,Object.assign(new Audio(p),{{preload:'auto'}})]));$('#kit-status').textContent='Pristine original percussion'}}
function applyDrumRouting(){{if(!currentDrums)return;const original=Number($('#original-volume').value)/100*Number($('#master-volume').value)/100,pristine=drumPristine();for(const [group,audio] of Object.entries(partAudio))audio.volume=!pristine&&(group==='residual'||selectors[group]?.value==='original')?original:0;$('#kit-status').textContent=pristine?'Pristine original percussion':'Transparent residual mix · selected layers replaced';applyStemDrumOnly();if(!master.paused)startSampleClock()}}
function applyStemDrumOnly(){{const drums=slaves.find(x=>x.name==='drums');if(drums)drums.audio.volume=drumPristine()&&audible('drums')?stemState.drums.gain*Number($('#master-volume').value)/100:0}}
function decodeDataUrl(url){{const bytes=Uint8Array.from(atob(url.split(',')[1]),c=>c.charCodeAt(0));return bytes.buffer}}
async function loadSamples(){{if(!currentDrums)return false;audioContext??=new AudioContext();for(const [kitId,kit] of Object.entries(currentDrums.kits)){{buffers[kitId]??={{}};for(const [name,url] of Object.entries(kit.samples))if(!buffers[kitId][name])buffers[kitId][name]=await audioContext.decodeAudioData(decodeDataUrl(url))}}return true}}
function lowerBound(time){{const hits=currentDrums.sequence.hits;let lo=0,hi=hits.length;while(lo<hi){{const mid=(lo+hi)>>1;if(hits[mid].time<time)lo=mid+1;else hi=mid}}return lo}}
function stopSampleClock(){{if(sampleTimer)clearInterval(sampleTimer);sampleTimer=null}}
async function startSampleClock(){{stopSampleClock();if(!currentDrums||!Object.values(selectors).some(x=>x.value.startsWith('kit:'))||!await loadSamples())return;await audioContext.resume();nextHit=lowerBound(master.currentTime-.02);sampleTimer=setInterval(()=>{{if(master.paused)return;const hits=currentDrums.sequence.hits,horizon=master.currentTime+.12;while(nextHit<hits.length&&hits[nextHit].time<=horizon){{const hit=hits[nextHit++],group=hitGroup[hit.instrument],selected=selectors[group]?.value,kitId=selected?.slice(4),buffer=buffers[kitId]?.[hit.instrument];if(!buffer||!selected?.startsWith('kit:')||hit.time<master.currentTime-.035)continue;const source=audioContext.createBufferSource(),gain=audioContext.createGain();source.buffer=buffer;gain.gain.value=Number($('#sample-volume').value)/100*Number($('#master-volume').value)/100;source.connect(gain).connect(audioContext.destination);source.start(audioContext.currentTime+Math.max(.01,hit.time-master.currentTime))}}}},25)}}
function loadTrack(i,autoplay=false){{const wasPlaying=autoplay||!master.paused;stopSampleClock();cancelAnimationFrame(frame);for(const x of slaves)x.audio.pause();for(const x of Object.values(partAudio))x.pause();trackIndex=i;const track=DATA.tracks[i];master.src=track.stems[0].file;master.muted=true;slaves=track.stems.map(s=>({{name:s.name,audio:Object.assign(new Audio(s.file),{{preload:'auto'}})}}));stemState=Object.fromEntries(track.stems.map(s=>[s.name,{{gain:1,mute:false,solo:false}}]));currentDrums=DATA.drums[String(track.number)]||null;$('#now').textContent=`${{String(track.number).padStart(2,'0')}}  ${{track.title}}`;$('#hero-title').textContent=track.title;$('#hero-state').textContent=currentDrums?'Instrument analysis available · Drums':'Multitrack playback';document.querySelectorAll('.track').forEach((x,n)=>x.classList.toggle('on',n===i));renderMixer(track);renderDrumControls();updateMetadata();applyMix();if(wasPlaying)master.play()}}
function updateMetadata(){{const seq=currentDrums?.sequence;$('#tempo-head').textContent=seq?`${{seq.tempo_bpm.toFixed(2)}} BPM`:'— BPM';$('#meter-head').textContent=seq?`${{seq.meter.numerator}}/${{seq.meter.denominator}}`:'—';const section=seq?.sections?.find(s=>master.currentTime>=s.start_time&&master.currentTime<s.end_time);$('#section-head').textContent=section?.label||'—'}}
function setView(name){{document.querySelectorAll('.view-panel').forEach(x=>x.classList.toggle('on',x.id===name+'-panel'));document.querySelectorAll('.view').forEach(x=>x.classList.toggle('on',x.dataset.view===name));if(name==='drums')drawDrums()}}
function drawDrums(){{cancelAnimationFrame(frame);if(!currentDrums)return;const seq=currentDrums.sequence,d=devicePixelRatio||1,w=canvas.clientWidth,h=canvas.clientHeight;canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0);const left=110,rowH=h/DATA.lanes.length,now=master.currentTime,span=seq.grid.subdivision_seconds*32,start=now-span*.25,end=start+span,x=t=>left+(t-start)/(end-start)*(w-left);ctx.clearRect(0,0,w,h);ctx.font='13px system-ui';DATA.lanes.forEach((name,i)=>{{const y=i*rowH;ctx.fillStyle=i%2?'#111a31':'#0d1529';ctx.fillRect(0,y,w,rowH);ctx.fillStyle='#cbd5e1';ctx.fillText(name.replaceAll('_',' '),7,y+rowH*.62)}});const first=Math.floor((start-seq.grid.phase_seconds)/seq.grid.subdivision_seconds);for(let n=first;n<first+40;n++){{const xx=x(seq.grid.phase_seconds+n*seq.grid.subdivision_seconds);ctx.strokeStyle=n%16===0?'#f8fafc':n%4===0?'#64748b':'#26324b';ctx.lineWidth=n%16===0?2:1;ctx.beginPath();ctx.moveTo(xx,0);ctx.lineTo(xx,h);ctx.stroke()}}for(const hit of seq.hits){{if(hit.time<start||hit.time>end)continue;const lane=DATA.lanes.indexOf(hit.instrument);if(lane<0)continue;ctx.beginPath();ctx.arc(x(hit.time),lane*rowH+rowH/2,Math.max(4,rowH*.18),0,Math.PI*2);ctx.fillStyle=colors[hit.instrument]||'#fff';Math.abs(hit.quantization_error_ms)>45?ctx.stroke():ctx.fill()}}ctx.strokeStyle='#ef4444';ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(x(now),0);ctx.lineTo(x(now),h);ctx.stroke();const index=Math.round((now-seq.grid.phase_seconds)/seq.grid.subdivision_seconds),section=seq.sections?.find(s=>now>=s.start_time&&now<s.end_time),pattern=seq.patterns?.find(p=>now>=p.start_time&&now<p.end_time);$('#position').textContent=`Measure ${{Math.max(1,Math.floor(index/16)+1)}} · beat ${{Math.max(1,Math.floor((index%16)/4)+1)}}`;$('#section').textContent=section?.label||'Unlabeled';$('#pattern').textContent=pattern?.label||'No pattern';updateMetadata();if(!master.paused)frame=requestAnimationFrame(drawDrums)}}
DATA.tracks.forEach((track,i)=>{{const button=document.createElement('button');button.className='track';button.innerHTML=`<span>${{String(track.number).padStart(2,'0')}}</span><strong>${{track.title}}</strong>`;button.onclick=()=>loadTrack(i,!master.paused);$('#track-list').append(button)}});
document.querySelectorAll('.view').forEach(x=>x.onclick=()=>setView(x.dataset.view));$('#instrument-picker').onchange=()=>setView('drums');
$('#play').onclick=()=>master.paused?master.play():master.pause();$('#previous').onclick=()=>loadTrack(Math.max(0,trackIndex-1),!master.paused);$('#scrub').oninput=e=>{{if(master.duration)master.currentTime=master.duration*e.target.value/1000}};$('#master-volume').oninput=applyMix;
$('#original-volume').oninput=e=>{{e.target.nextElementSibling.textContent=e.target.value+'%';applyDrumRouting()}};$('#sample-volume').oninput=e=>e.target.nextElementSibling.textContent=e.target.value+'%';$('#kit-menu').onchange=e=>{{if(e.target.value)Object.values(selectors).forEach(x=>x.value='kit:'+e.target.value);applyDrumRouting()}};$('#all-original').onclick=()=>{{Object.values(selectors).forEach(x=>x.value='original');applyDrumRouting()}};$('#all-off').onclick=()=>{{Object.values(selectors).forEach(x=>x.value='off');applyDrumRouting()}};
master.onloadedmetadata=()=>{{$('#scrub').value=0;$('#time').textContent=`0:00 / ${{fmt(master.duration)}}`}};master.ontimeupdate=()=>{{if(master.duration)$('#scrub').value=master.currentTime/master.duration*1000;$('#time').textContent=`${{fmt(master.currentTime)}} / ${{fmt(master.duration)}}`;align();updateMetadata()}};master.onplay=async()=>{{$('#play').textContent='❚❚';align(true);await Promise.allSettled([...slaves.map(x=>x.audio.play()),...Object.values(partAudio).map(x=>x.play())]);applyMix();startSampleClock();drawDrums()}};master.onpause=()=>{{$('#play').textContent='▶';stopSampleClock();slaves.forEach(x=>x.audio.pause());Object.values(partAudio).forEach(x=>x.pause());cancelAnimationFrame(frame)}};master.onseeking=()=>{{stopSampleClock();align(true)}};master.onseeked=()=>{{align(true);if(!master.paused)startSampleClock();drawDrums()}};master.onended=()=>trackIndex+1<DATA.tracks.length&&loadTrack(trackIndex+1,true);addEventListener('resize',()=>drawDrums());addEventListener('keydown',e=>{{if(e.code==='Space'&&!/INPUT|SELECT|BUTTON/.test(e.target.tagName)){{e.preventDefault();$('#play').click()}}}});
loadTrack(0,false);
</script></div></body></html>"""
    # Replace the legacy mixer-only entry point. Keeping the stable filename
    # means album launchers and user bookmarks automatically receive the shell.
    path = output / f"{album} - Multitrack Trainer.html"
    path.write_text(document, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--album", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--drum-track", type=int)
    parser.add_argument("--drum-sequence", type=Path)
    parser.add_argument("--drum-parts", type=Path)
    parser.add_argument("--sample-kit", type=Path, action="append", default=[])
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if manifest.get("schema") != "karaokeizer-multistem/v1":
        raise ValueError("unsupported multistem manifest schema")
    features = {}
    drum_args = (args.drum_track, args.drum_sequence, args.drum_parts)
    if any(drum_args):
        if not all(drum_args) or not args.sample_kit:
            raise ValueError("drum integration requires track, sequence, parts, and at least one kit")
        features[args.drum_track] = load_drum_feature(
            args.output_dir, args.drum_sequence, args.sample_kit, args.drum_parts
        )
    build_unified_player(args.output_dir, args.album, manifest["tracks"], features)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
