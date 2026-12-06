"""Add instrument workspaces to an existing verified Karaokeizer player."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from .html_safety import json_for_script
from .unified_player import load_drum_feature, sha256

MARKER = "karaokeizer-instrument-workspaces/v1"


def strip_instrument_workspaces(source: str) -> str:
    """Remove a prior generated integration so upgrades remain repeatable."""
    source = re.sub(rf"/\* {re.escape(MARKER)} \*/.*?(?=</style>)", "", source, count=1, flags=re.S)
    source = re.sub(
        r'<nav id="workspace-nav".*?<section id="karaoke-stage" class="workspace-stage active">',
        "",
        source,
        count=1,
        flags=re.S,
    )
    source = re.sub(
        r'</section>\s*<section id="drums-stage".*?(?=<details id="track-picker")',
        "",
        source,
        count=1,
        flags=re.S,
    )
    source = re.sub(rf'<script data-schema="{re.escape(MARKER)}">.*?</script>', "", source, count=1, flags=re.S)
    return source


def _relative_stem_tracks(manifest: dict) -> list[dict]:
    """Keep the honest Demucs labels while rebasing paths for the karaoke root."""
    return [
        {
            "number": track["number"],
            "title": track["title"],
            "stems": [
                {
                    "name": stem["name"],
                    "label": stem["label"],
                    "file": f"multitrack/{stem['file']}",
                }
                for stem in track["stems"]
            ],
        }
        for track in manifest["tracks"]
    ]


def integrate_instrument_workspaces(
    player: Path,
    stem_manifest: Path,
    drum_track: int,
    drum_sequence: Path,
    drum_parts: Path,
    sample_kits: list[Path],
    bass_track: int | None = None,
    bass_transcription: Path | list[Path] | None = None,
) -> Path:
    """Backward-compatible single-drum-track integration wrapper."""
    return integrate_album_instrument_workspaces(
        player,
        stem_manifest,
        {drum_track: (drum_sequence, drum_parts)},
        sample_kits,
        bass_track=bass_track,
        bass_transcription=bass_transcription,
    )


def integrate_album_instrument_workspaces(
    player: Path,
    stem_manifest: Path,
    drum_tracks: dict[int, tuple[Path, Path]],
    sample_kits: list[Path],
    bass_track: int | None = None,
    bass_transcription: Path | list[Path] | None = None,
) -> Path:
    """Inject the established Karaoke/Drums/Bass/Mix UI for every supplied track."""
    source = player.read_text(encoding="utf-8")
    if MARKER in source:
        source = strip_instrument_workspaces(source)
        if MARKER in source:
            raise ValueError("could not cleanly replace the existing instrument integration")
    stem_data = json.loads(stem_manifest.read_text(encoding="utf-8"))
    if stem_data.get("schema") != "karaokeizer-multistem/v1":
        raise ValueError("unsupported multistem manifest schema")
    multitrack_root = stem_manifest.resolve().parent
    drums = {}
    for track_number, (drum_sequence, drum_parts) in sorted(drum_tracks.items()):
        key = str(int(track_number))
        if key in drums:
            raise ValueError(f"duplicate drum feature for track {track_number}")
        drum = load_drum_feature(multitrack_root, drum_sequence, sample_kits, drum_parts)
        drum["original_parts"] = {name: f"multitrack/{path}" for name, path in drum["original_parts"].items()}
        drums[key] = drum
    bass = {}
    bass_paths = (
        []
        if bass_transcription is None
        else ([bass_transcription] if isinstance(bass_transcription, Path) else bass_transcription)
    )
    for path in bass_paths:
        bass_document = json.loads(path.read_text(encoding="utf-8"))
        if bass_document.get("schema") != "karaokeizer-bass-transcription/v1":
            raise ValueError("unsupported bass transcription schema")
        track_number = bass_document.get("track_number", bass_track if len(bass_paths) == 1 else None)
        if track_number is None:
            raise ValueError(f"bass transcription lacks track_number: {path}")
        if str(track_number) in bass:
            raise ValueError(f"duplicate bass transcription for track {track_number}")
        bass[str(track_number)] = bass_document
    payload = json_for_script(
        {
            "schema": MARKER,
            "stem_tracks": _relative_stem_tracks(stem_data),
            "drums": drums,
            "bass": bass,
        }
    )

    css = """
/* karaokeizer-instrument-workspaces/v1 */
#workspace-nav{display:flex;gap:.55rem;align-items:center;margin:.65rem 0;padding:.45rem;background:#0b1020;border:1px solid #334155;border-radius:12px}
#workspace-nav button,#workspace-nav select{color:#f8fafc;background:#172033;border:1px solid #52617a;border-radius:.55rem;padding:.45rem .7rem;min-height:42px;font:inherit}
#workspace-nav button.active{background:#5b21b6;border-color:#c4b5fd}
#audio-mix-bar{display:flex;justify-content:flex-end;align-items:center;gap:.65rem;min-height:30px;margin:-.35rem .45rem .35rem}#musical-position{margin-right:auto;color:#f8fafc;font-size:.84rem;font-weight:750;font-variant-numeric:tabular-nums}#active-audio-mix{color:#67e8f9;font-size:.82rem;font-weight:700}#use-original-audio{color:#f8fafc;background:#172033;border:1px solid #22c55e;border-radius:.45rem;padding:.28rem .55rem}
.workspace-stage{display:none}.workspace-stage.active{display:block}
#drums-stage.active{display:grid;grid-template-rows:auto minmax(260px,45vh) auto;gap:.65rem}
#drum-readout{display:flex;gap:.65rem;align-items:center}.instrument-pill{border-radius:999px;padding:.25rem .65rem;background:#312e81}#drum-pattern{background:#0e7490}
#drum-grid{min-height:260px;background:#10162b;border:1px solid #475569;border-radius:10px;overflow:hidden}#drum-grid canvas{width:100%;height:100%}
#drum-controls{background:#111a31;border:1px solid #475569;border-radius:10px;padding:.75rem;display:grid;gap:.7rem}
#drum-routes,#drum-levels{display:flex;flex-wrap:wrap;gap:.65rem;align-items:center}#drum-routes label{display:grid;gap:.25rem;color:#94a3b8;font-size:.78rem}
#drum-controls select,#drum-controls button{color:#f8fafc;background:#172033;border:1px solid #52617a;border-radius:.45rem;padding:.38rem .55rem}
#drum-levels label{display:flex;gap:.35rem;align-items:center;color:#cbd5e1;font-size:.8rem}#drum-levels input{width:110px;accent-color:#8b5cf6}#drum-status{color:#94a3b8}
#bass-stage.active{display:grid;grid-template-rows:auto minmax(280px,48vh) auto;gap:.65rem}#bass-readout{display:flex;align-items:center;gap:.65rem}#bass-grid{min-height:280px;background:#10162b;border:1px solid #475569;border-radius:10px;overflow:hidden}#bass-grid canvas{width:100%;height:100%}#bass-controls{display:flex;flex-wrap:wrap;align-items:center;gap:.7rem;background:#111a31;border:1px solid #475569;border-radius:10px;padding:.75rem}#bass-controls label{display:grid;gap:.2rem;color:#94a3b8;font-size:.78rem}#bass-controls select,#bass-controls button{color:#f8fafc;background:#172033;border:1px solid #52617a;border-radius:.45rem;padding:.42rem .6rem}#bass-controls input{accent-color:#22d3ee}#bass-status{color:#67e8f9;font-size:.82rem}
#mix-stage{max-height:52vh;overflow:auto;background:#0d1529;border:1px solid #334155;border-radius:12px}.mix-actions{display:flex;align-items:center;gap:.75rem;padding:.7rem 1rem;color:#94a3b8}.mix-actions button{color:#f8fafc;background:#172033;border:1px solid #22d3ee;border-radius:.45rem;padding:.4rem .65rem}.instrument-stem{display:grid;grid-template-columns:minmax(8rem,1fr) auto auto minmax(12rem,2fr) 4rem;align-items:center;gap:.7rem;padding:.7rem 1rem;border-bottom:1px solid #334155}.instrument-stem:last-child{border:0}.instrument-stem input{width:100%;accent-color:#8b5cf6}.instrument-stem output{text-align:right}.instrument-stem button{color:#f8fafc;background:#172033;border:1px solid #52617a;border-radius:.45rem;padding:.4rem .6rem}.instrument-stem .mute.active{background:#7f1d1d}.instrument-stem .solo.active{background:#0e7490}
.instrument-empty{min-height:240px;display:grid;place-content:center;text-align:center;color:#94a3b8}
@media(max-width:700px){#workspace-nav{flex-wrap:wrap}.instrument-stem{grid-template-columns:1fr auto auto}.instrument-stem input,.instrument-stem output{grid-column:1/-1}#drums-stage.active{grid-template-rows:auto minmax(240px,42vh) auto}}
"""
    navigation = """<nav id="workspace-nav" aria-label="Trainer workspace">
<button type="button" class="active" data-workspace="karaoke">Karaoke</button>
<button type="button" data-workspace="drums">Drums</button>
<button type="button" data-workspace="bass">Bass</button>
<label>More instruments <select id="workspace-instrument"><option value="">Coming next…</option><option disabled>Keys</option><option disabled>Guitar</option></select></label>
<button type="button" data-workspace="mix">Mix</button></nav>
<div id="audio-mix-bar"><span id="musical-position">Measure 1 · Beat 1</span><span id="active-audio-mix">Audio: Original accompaniment</span> <button id="use-original-audio" type="button" hidden>Use original accompaniment</button></div>
<section id="karaoke-stage" class="workspace-stage active">"""
    stages = """</section>
<section id="drums-stage" class="workspace-stage"><div id="drum-readout"><strong id="drum-position">Measure 1 · beat 1</strong><span id="drum-section" class="instrument-pill">Unlabeled</span><span id="drum-pattern" class="instrument-pill">No pattern</span></div><div id="drum-grid"><canvas></canvas></div><div id="drum-controls"><div id="drum-routes"></div><div id="drum-levels"><button id="use-drum-mix" type="button">Use drum mix</button><label>Original <input id="drum-original-volume" type="range" min="0" max="100" value="100"><output>100%</output></label><label>Replacement <input id="drum-sample-volume" type="range" min="0" max="150" value="85"><output>85%</output></label><label>Whole kit <select id="drum-kit-menu"><option value="">Choose…</option></select></label><button id="drum-all-original" type="button">All original</button><button id="drum-all-off" type="button">All off</button><span id="drum-status">Select a drum-enabled track</span></div></div></section>
<section id="bass-stage" class="workspace-stage"><div id="bass-readout"><strong id="bass-position">Bass trainer</strong><span id="bass-note" class="instrument-pill">—</span><span id="bass-fret" class="instrument-pill">—</span></div><div id="bass-grid"><canvas></canvas></div><div id="bass-controls"><button id="use-bass-mix" type="button">Use bass mix</button><label>Bass sound <select id="bass-sound"><option value="original">Original bass</option><option value="acid">SSLI Acid Bass · TB-303</option><option value="analog">SSLI Analog Bass · Moog ladder</option><option value="fingered">SSLI Fingered Bass</option><option value="sub">SSLI Sub Bass</option><option value="off">Off</option></select></label><label>Generated level <input id="bass-volume" type="range" min="0" max="200" value="100"><output>100%</output></label><span id="bass-status">Select a bass-enabled track</span></div></section>
<section id="mix-stage" class="workspace-stage"><div class="mix-actions"><button id="use-stem-mix" type="button">Use stem mix</button><span>Opening this view does not change what you hear.</span></div><div id="instrument-mixer"></div></section>
"""
    script = _instrument_script(payload)
    style_marker = "</style>"
    audio_marker = '<audio id="audio" controls preload="metadata"></audio>'
    details_marker = '<details id="track-picker" open>'
    if style_marker not in source or audio_marker not in source or details_marker not in source:
        raise ValueError("karaoke HTML structure is incompatible with instrument integration")
    source = source.replace(style_marker, css + style_marker, 1)
    source = source.replace(audio_marker, audio_marker + navigation, 1)
    source = source.replace(details_marker, stages + details_marker, 1)
    source = source.replace("</main></body>", script + "</main></body>", 1)
    player.write_text(source, encoding="utf-8")
    verification_path = player.parent / "karaoke-verification.json"
    if verification_path.exists():
        # PowerShell and older pipeline revisions may have emitted a UTF-8 BOM.
        verification = json.loads(verification_path.read_text(encoding="utf-8-sig"))
        for artifact in verification.get("artifacts", []):
            if artifact.get("path") == player.name:
                artifact["sha256"] = sha256(player)
                break
        verification["player_sha256"] = sha256(player)
        verification["instrument_workspaces"] = {
            "schema": MARKER,
            "stem_manifest_sha256": sha256(stem_manifest),
            "drum_tracks": sorted(int(number) for number in drums),
            "drum_sequence_sha256": {
                str(number): sha256(sequence)
                for number, (sequence, _parts) in sorted(drum_tracks.items())
            },
            "sample_kit_manifest_sha256": [sha256(path) for path in sample_kits],
            "bass_tracks": sorted(int(track) for track in bass),
            "bass_transcription_sha256": [sha256(path) for path in bass_paths],
        }
        verification_path.write_text(json.dumps(verification, indent=2) + "\n", encoding="utf-8")
    return player


def _instrument_script(payload: str) -> str:
    """Return the isolated workspace controller; the karaoke clock stays canonical."""
    return f"""<script data-schema="{MARKER}">
const instrumentData={payload};
const instrumentGroups={{kick:['kick'],snare:['snare'],hats:['hi_hat_open','hi_hat_closed'],toms:['tom_high','tom_mid','tom_low'],cymbals:['crash','ride']}};
const instrumentHitGroup=Object.fromEntries(Object.entries(instrumentGroups).flatMap(([group,names])=>names.map(name=>[name,group]))),instrumentLanes=['crash','ride','hi_hat_open','hi_hat_closed','tom_high','tom_mid','tom_low','snare','kick'],instrumentColors={{kick:'#f97316',snare:'#ec4899',hi_hat_closed:'#22d3ee',hi_hat_open:'#3b82f6',ride:'#a855f7',crash:'#facc15',tom_low:'#22c55e',tom_mid:'#14b8a6',tom_high:'#60a5fa'}};
let instrumentWorkspace='karaoke',instrumentAudioMode='original',instrumentStemAudios=[],instrumentStemState={{}},instrumentParts={{}},instrumentSelectors={{}},instrumentDrums=null,instrumentBass=null,instrumentAudioContext=null,instrumentBuffers={{}},instrumentTimer=null,instrumentNextHit=0,instrumentFrame=0,bassTimer=null,bassNextNote=0,bassInstrument=1,bassEngineReloaded=false,bassScheduleGeneration=0,bassSelectionGeneration=0,instrumentTransition=0,instrumentFallbackOriginal=false,instrumentPreparing=false,instrumentResumeAttempts=0,instrumentMediaIndex=0,instrumentSeekGeneration=0,instrumentSeekTimer=null,instrumentResumeTimer=null;
const instrumentCanvas=document.querySelector('#drum-grid canvas'),instrumentCtx=instrumentCanvas.getContext('2d'),bassCanvas=document.querySelector('#bass-grid canvas'),bassCtx=bassCanvas.getContext('2d');
function instrumentTrack(){{return instrumentData.stem_tracks.find(track=>track.number===tracks[current].track)}}
function instrumentMusicalPosition(time=audio.currentTime){{const rhythm=tracks[current]?.rhythm,beats=rhythm?.beats||[],meter=rhythm?.meter||{{numerator:4,denominator:4}},tempo=rhythm?.tempo_bpm;if(!beats.length)return {{measure:1,beat:1,meter,tempo,beats}};let index=-1;while(index+1<beats.length&&beats[index+1].time<=time)index++;const currentBeat=index>=0?beats[index].beat:1,firstDownbeat=beats[0]?.beat===1?1:0,downbeats=beats.slice(0,index+1).filter(item=>item.beat===1).length;return {{measure:Math.max(1,1+downbeats-firstDownbeat),beat:currentBeat,meter,tempo,beats}}}}
function instrumentUpdateMusicalPosition(){{const p=instrumentMusicalPosition();document.querySelector('#musical-position').textContent=`Measure ${{p.measure}} · Beat ${{p.beat}} · ${{p.meter.numerator}}/${{p.meter.denominator}}`+(p.tempo?' · '+Math.round(p.tempo)+' BPM':'')}}
function instrumentAudible(name){{const solo=Object.values(instrumentStemState).some(state=>state.solo);return !instrumentStemState[name]?.mute&&(!solo||instrumentStemState[name]?.solo)}}
function instrumentPristine(){{return !instrumentDrums||Object.values(instrumentSelectors).every(select=>select.value==='original')}}
function instrumentStemNeeded(name,mode=instrumentAudioMode){{if(!instrumentAudible(name))return false;if(mode==='mix')return true;if(mode==='drums')return name!=='drums'||instrumentPristine();if(mode==='bass')return true;return false}}
function instrumentPartNeeded(name,mode=instrumentAudioMode){{return mode==='drums'&&!instrumentPristine()&&(name==='residual'||instrumentSelectors[name]?.value==='original')}}
function instrumentPlaybackItems(mode=instrumentAudioMode){{return [...instrumentStemAudios.filter(item=>instrumentStemNeeded(item.name,mode)),...Object.entries(instrumentParts).filter(([name])=>instrumentPartNeeded(name,mode)).map(([name,audio])=>({{name,audio}}))]}}
function instrumentAlign(force=false){{if(audio.seeking)return;for(const item of instrumentPlaybackItems()){{const drift=item.audio.currentTime-audio.currentTime;if(force||Math.abs(drift)>.18){{try{{item.audio.currentTime=audio.currentTime}}catch(error){{}}item.audio.playbackRate=audio.playbackRate}}else item.audio.playbackRate=audio.playbackRate*Math.max(.98,Math.min(1.02,1-drift*.12))}}}}
setInterval(()=>{{if(!audio.paused&&!audio.seeking&&!instrumentFallbackOriginal&&instrumentAudioMode!=='original')instrumentAlign()}},100);
function instrumentPauseMedia(){{instrumentStemAudios.forEach(item=>item.audio.pause());Object.values(instrumentParts).forEach(part=>part.pause());instrumentStopSamples();bassStopSchedule()}}
function instrumentPauseAll(){{instrumentTransition++;instrumentPreparing=false;clearTimeout(instrumentResumeTimer);clearTimeout(instrumentSeekTimer);instrumentPauseMedia();if(instrumentAudioMode!=='original'){{instrumentFallbackOriginal=true;instrumentApplyMix()}}}}
function instrumentApplyMix(){{const mixing=instrumentAudioMode==='mix',drumming=instrumentAudioMode==='drums',bassing=instrumentAudioMode==='bass',pristine=instrumentPristine(),bassSound=document.querySelector('#bass-sound').value;for(const item of instrumentStemAudios){{let level=0;if(mixing&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(drumming&&item.name!=='drums'&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(drumming&&item.name==='drums'&&pristine&&instrumentAudible('drums'))level=Number(document.querySelector('#drum-original-volume').value)/100;if(bassing&&item.name!=='bass'&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(bassing&&item.name==='bass'&&bassSound==='original'&&instrumentAudible('bass'))level=instrumentStemState[item.name].gain;item.audio.volume=level}}for(const row of document.querySelectorAll('.instrument-stem')){{const state=instrumentStemState[row.dataset.stem];row.querySelector('.mute').classList.toggle('active',state.mute);row.querySelector('.solo').classList.toggle('active',state.solo)}}audio.muted=instrumentAudioMode!=='original';document.querySelector('#active-audio-mix').textContent=instrumentAudioMode==='mix'?'Audio: Stem mix':instrumentAudioMode==='drums'?'Audio: Drum trainer mix':instrumentAudioMode==='bass'?'Audio: Bass trainer mix':'Audio: Original accompaniment';document.querySelector('#use-original-audio').hidden=instrumentAudioMode==='original';instrumentApplyDrums()}}
async function instrumentActivateAudio(mode){{const previous=instrumentAudioMode,token=++instrumentTransition;if(mode==='original'){{instrumentAudioMode=mode;instrumentPauseAll();instrumentApplyMix();return}}if(previous==='original'&&!audio.paused){{document.querySelector('#active-audio-mix').textContent='Audio: Preparing stem mix…';const needed=instrumentStemAudios.filter(item=>instrumentStemNeeded(item.name,mode));for(const item of needed)item.audio.volume=0;instrumentAlign(true);const starts=await Promise.allSettled(needed.map(item=>item.audio.play()));if(token!==instrumentTransition||audio.paused)return;const audible=starts.some(result=>result.status==='fulfilled');if(!audible){{needed.forEach(item=>item.audio.pause());document.querySelector('#active-audio-mix').textContent='Audio: Original accompaniment · stem load failed';return}}instrumentAudioMode=mode;instrumentAlign(true);instrumentApplyMix();instrumentStartSamples();bassStartSchedule();return}}instrumentAudioMode=mode;if(!audio.paused)instrumentPlayAll();instrumentApplyMix()}}
function instrumentApplyStemChange(){{if(instrumentAudioMode==='original')instrumentActivateAudio('mix');else{{instrumentApplyMix();if(!audio.paused)instrumentEnsureStemPlayback()}}}}
function instrumentRenderMixer(track){{const mixer=document.querySelector('#instrument-mixer');mixer.replaceChildren();for(const stem of track.stems){{const row=document.createElement('div');row.className='instrument-stem';row.dataset.stem=stem.name;row.innerHTML=`<strong>${{stem.label}}</strong><button type="button" class="mute">Mute</button><button type="button" class="solo">Solo</button><input aria-label="${{stem.label}} volume" type="range" min="0" max="100" value="${{stem.name==='vocals'?0:100}}"><output>${{stem.name==='vocals'?0:100}}%</output>`;row.querySelector('.mute').onclick=()=>{{instrumentStemState[stem.name].mute=!instrumentStemState[stem.name].mute;instrumentApplyStemChange()}};row.querySelector('.solo').onclick=()=>{{instrumentStemState[stem.name].solo=!instrumentStemState[stem.name].solo;instrumentApplyStemChange()}};row.querySelector('input').oninput=event=>{{instrumentStemState[stem.name].gain=Number(event.target.value)/100;row.querySelector('output').textContent=event.target.value+'%';instrumentApplyStemChange()}};mixer.append(row)}}}}
function instrumentMedia(file){{const source=new URL(file,location.href);if(/^https?:$/.test(location.protocol)&&['127.0.0.1','localhost'].includes(location.hostname)&&instrumentMediaIndex++%2)source.hostname=location.hostname==='localhost'?'127.0.0.1':'localhost';const media=Object.assign(new Audio(),{{preload:'none',src:source.href}}),recover=()=>{{if(media.readyState>=3&&!media.error)return;if(!instrumentFallbackOriginal&&!audio.paused&&instrumentAudioMode!=='original'&&instrumentPlaybackItems().some(item=>item.audio===media)){{instrumentBeginFallback('Audio: Original accompaniment · buffering selected mix');instrumentScheduleResume(250)}}}};media.addEventListener('waiting',recover);media.addEventListener('stalled',recover);media.addEventListener('error',recover);return media}}
function instrumentReleaseMedia(media){{media.pause();media.removeAttribute('src');media.load()}}
function instrumentLoadTrack(){{const stale=[...instrumentStemAudios.map(item=>item.audio),...Object.values(instrumentParts)];instrumentPauseAll();stale.forEach(instrumentReleaseMedia);cancelAnimationFrame(instrumentFrame);instrumentAudioMode='original';instrumentFallbackOriginal=false;instrumentSeekGeneration++;clearTimeout(instrumentSeekTimer);clearTimeout(instrumentResumeTimer);const track=instrumentTrack();if(!track)return;instrumentStemAudios=track.stems.map(stem=>({{name:stem.name,audio:instrumentMedia(stem.file)}}));instrumentStemState=Object.fromEntries(track.stems.map(stem=>[stem.name,{{gain:stem.name==='vocals'?0:1,mute:stem.name==='vocals',solo:false}}]));instrumentDrums=instrumentData.drums[String(track.number)]||null;instrumentBass=instrumentData.bass[String(track.number)]||null;instrumentRenderMixer(track);instrumentRenderDrumControls();bassRenderControls();instrumentApplyMix();instrumentUpdateMusicalPosition()}}
function instrumentRenderDrumControls(){{const routes=document.querySelector('#drum-routes'),menu=document.querySelector('#drum-kit-menu');routes.replaceChildren();menu.innerHTML='<option value="">Choose…</option>';instrumentSelectors={{}};instrumentParts={{}};if(!instrumentDrums){{routes.innerHTML='<div class="instrument-empty">Drum analysis is not available for this track.</div>';document.querySelector('#drum-status').textContent='Select a drum-enabled track';return}}const options='<option value="original">Original</option>'+Object.entries(instrumentDrums.kits).map(([id,kit])=>`<option value="kit:${{id}}">${{kit.name}}</option>`).join('')+'<option value="off">Off</option>';for(const group of Object.keys(instrumentGroups)){{const label=document.createElement('label');label.textContent=group[0].toUpperCase()+group.slice(1);label.innerHTML+=`<select data-instrument-drum-group="${{group}}">${{options}}</select>`;routes.append(label);instrumentSelectors[group]=label.querySelector('select');instrumentSelectors[group].onchange=()=>instrumentActivateAudio('drums')}}for(const [id,kit] of Object.entries(instrumentDrums.kits))menu.insertAdjacentHTML('beforeend',`<option value="${{id}}">${{kit.name}}</option>`);instrumentParts=Object.fromEntries(Object.entries(instrumentDrums.original_parts).map(([name,file])=>[name,instrumentMedia(file)]));document.querySelector('#drum-status').textContent='Original separated percussion'}}
function instrumentApplyDrums(){{if(!instrumentDrums)return;const level=Number(document.querySelector('#drum-original-volume').value)/100,active=instrumentAudioMode==='drums'&&!instrumentFallbackOriginal,pristine=instrumentPristine();for(const [group,part] of Object.entries(instrumentParts))part.volume=active&&!pristine&&(group==='residual'||instrumentSelectors[group]?.value==='original')?level:0;document.querySelector('#drum-status').textContent=pristine?'Original separated percussion':'Transparent residual mix · selected layers replaced';if(!audio.paused&&active)instrumentStartSamples()}}
function instrumentDecode(url){{return Uint8Array.from(atob(url.split(',')[1]),character=>character.charCodeAt(0)).buffer}}
async function instrumentLoadSamples(){{if(!instrumentDrums)return false;instrumentAudioContext??=new AudioContext();for(const [kitId,kit] of Object.entries(instrumentDrums.kits)){{instrumentBuffers[kitId]??={{}};for(const [name,url] of Object.entries(kit.samples))if(!instrumentBuffers[kitId][name])instrumentBuffers[kitId][name]=await instrumentAudioContext.decodeAudioData(instrumentDecode(url))}}return true}}
function instrumentLowerBound(time){{const hits=instrumentDrums.sequence.hits;let low=0,high=hits.length;while(low<high){{const middle=(low+high)>>1;if(hits[middle].time<time)low=middle+1;else high=middle}}return low}}
function instrumentStopSamples(){{if(instrumentTimer)clearInterval(instrumentTimer);instrumentTimer=null}}
async function instrumentStartSamples(){{instrumentStopSamples();if(instrumentAudioMode!=='drums'||!instrumentDrums||!Object.values(instrumentSelectors).some(select=>select.value.startsWith('kit:'))||!await instrumentLoadSamples())return;await instrumentAudioContext.resume();instrumentNextHit=instrumentLowerBound(audio.currentTime-.02);instrumentTimer=setInterval(()=>{{if(audio.paused||instrumentAudioMode!=='drums')return;const hits=instrumentDrums.sequence.hits,horizon=audio.currentTime+.12;while(instrumentNextHit<hits.length&&hits[instrumentNextHit].time<=horizon){{const hit=hits[instrumentNextHit++],group=instrumentHitGroup[hit.instrument],selected=instrumentSelectors[group]?.value,kitId=selected?.slice(4),buffer=instrumentBuffers[kitId]?.[hit.instrument];if(!buffer||!selected?.startsWith('kit:')||hit.time<audio.currentTime-.035)continue;const source=instrumentAudioContext.createBufferSource(),gain=instrumentAudioContext.createGain();source.buffer=buffer;gain.gain.value=Number(document.querySelector('#drum-sample-volume').value)/100;source.connect(gain).connect(instrumentAudioContext.destination);source.start(instrumentAudioContext.currentTime+Math.max(.01,hit.time-audio.currentTime))}}}},25)}}
function instrumentEnsureStemPlayback(){{for(const item of instrumentStemAudios){{if(instrumentStemNeeded(item.name)){{if(item.audio.paused)item.audio.play().catch(()=>{{}})}}else item.audio.pause()}}}}
async function instrumentPrepareStem(item){{if(!item)return false;if(item.audio.readyState<1)await new Promise(resolve=>{{const done=()=>{{item.audio.removeEventListener('loadedmetadata',done);item.audio.removeEventListener('error',done);resolve()}};item.audio.addEventListener('loadedmetadata',done);item.audio.addEventListener('error',done);item.audio.load();setTimeout(done,5000)}});try{{item.audio.currentTime=audio.currentTime;item.audio.playbackRate=audio.playbackRate}}catch(error){{return false}}if(!item.audio.paused&&item.audio.readyState>=2){{item.audio.currentTime=audio.currentTime;return true}}for(let attempt=0;attempt<20;attempt++){{item.audio.play().catch(()=>{{}});await new Promise(resolve=>setTimeout(resolve,50));if(!item.audio.paused&&item.audio.readyState>=2){{item.audio.currentTime=audio.currentTime;return true}}}}return false}}
function instrumentPlayAll(){{instrumentAlign(true);instrumentEnsureStemPlayback();Promise.allSettled(Object.values(instrumentParts).map(part=>part.play()));instrumentApplyMix();instrumentStartSamples();bassStartSchedule()}}
function instrumentSetWorkspace(name){{instrumentWorkspace=name;document.querySelectorAll('.workspace-stage').forEach(stage=>stage.classList.toggle('active',stage.id===name+'-stage'));document.querySelectorAll('#workspace-nav [data-workspace]').forEach(button=>button.classList.toggle('active',button.dataset.workspace===name));instrumentApplyMix();if(name==='drums')instrumentDrawDrums();if(name==='bass')bassDraw()}}
function bassRenderControls(){{const select=document.querySelector('#bass-sound');select.value='original';document.querySelector('#bass-status').textContent=instrumentBass?`${{instrumentBass.summary.note_count}} provisional notes · ${{instrumentBass.backend}}`:'Bass analysis is not available for this track';document.querySelector('#use-bass-mix').disabled=!instrumentBass;select.disabled=!instrumentBass}}
function bassFretPosition(midi){{const strings=[{{name:'E',midi:28}},{{name:'A',midi:33}},{{name:'D',midi:38}},{{name:'G',midi:43}}];let choice=strings[0];for(const string of strings)if(string.midi<=midi&&midi-string.midi<=24)choice=string;return {{string:choice.name,fret:midi-choice.midi}}}}
async function bassWaitForHost(timeoutMs=60000){{if(location.protocol==='file:'){{const parts=location.pathname.split('/').slice(-2).map(part=>encodeURIComponent(decodeURIComponent(part)));document.querySelector('#bass-status').textContent='Reopening through the local server for SSLI…';location.replace('http://127.0.0.1:8003/'+parts.join('/'));return null}}const started=performance.now(),deadline=started+timeoutMs;while(performance.now()<deadline){{const SL=ssliHost();if(SL?.presets?.getSubtractivePresets&&SL?.audio?.playNoteOnInstrument)return SL;document.querySelector('#bass-status').textContent='Loading SSLI bass engine…';if(!bassEngineReloaded&&performance.now()-started>5000){{bassEngineReloaded=true;const frame=document.querySelector('#ssli-engine'),base=frame.src.split('#')[0].replace(/([?&])bassReload=\\d+/,'$1').replace(/[?&]$/,'');frame.src=base+`${{base.includes('?')?'&':'?'}}bassReload=${{Date.now()}}`}}await new Promise(resolve=>setTimeout(resolve,100))}}return null}}
function bassApplyVolume(){{const SL=ssliHost(),level=Number(document.querySelector('#bass-volume').value),sound=document.querySelector('#bass-sound').value,presetTrim=({{acid:2.1,analog:3,fingered:2.25,sub:.95}})[sound]||1,linearGain=level<=0?0:4*presetTrim*level/100,engineLevel=100*Math.sqrt(linearGain);SL?.audio?.setInstrumentVolume?.(bassInstrument,engineLevel)}}
function bassPitchOffset(){{return ({{acid:12,analog:12,fingered:12,sub:24}})[document.querySelector('#bass-sound').value]||0}}
async function bassInitSynth(expectedSound=document.querySelector('#bass-sound').value,selection=bassSelectionGeneration){{const sound=expectedSound;if(sound==='original'||sound==='off')return false;const current=()=>selection===bassSelectionGeneration&&document.querySelector('#bass-sound').value===sound;if(!current())return false;const SL=await bassWaitForHost();if(!current())return false;if(!SL){{document.querySelector('#bass-status').textContent='SSLI bass engine failed to load';return false}}const names={{acid:'Acid Bass',analog:'Analog Bass',fingered:'Fingered Bass',sub:'Sub Bass'}},preset=SL.presets.getSubtractivePresets().find(item=>item.name===names[sound]);if(!preset){{document.querySelector('#bass-status').textContent=`SSLI preset missing: ${{names[sound]}}`;return false}}const context=SL.audio.getCtx?.();if(context?.resume)await context.resume();if(!current())return false;let instruments=SL.audio.getInstruments?.()||[];if(instruments.length&&!instruments[0]?.masterOutput){{SL.audio.initEffectChain?.();instruments=SL.audio.getInstruments?.()||instruments}}if(!current())return false;bassInstrument=instruments.find(item=>item.id!==SL.audio.getCurrentInstrument?.())?.id??instruments[0]?.id??0;SL.presets.applySubtractivePreset(preset,bassInstrument);if(!current())return false;bassApplyVolume();document.querySelector('#bass-status').textContent=`SSLI ${{preset.name}} ready · ${{instrumentBass.notes.length}} notes`;return true}}
function bassLowerBound(time){{let low=0,high=instrumentBass.notes.length;while(low<high){{const middle=(low+high)>>1;if(instrumentBass.notes[middle].start<time)low=middle+1;else high=middle}}return low}}
function bassScheduleIndex(time){{const next=bassLowerBound(time);return next>0&&instrumentBass.notes[next-1].end>time?next-1:next}}
function bassStopSchedule(){{bassScheduleGeneration++;if(bassTimer)clearInterval(bassTimer);bassTimer=null;const SL=ssliHost();SL?.audio?.stopAllSustained?.()}}
async function bassStartSchedule(prepared=false){{const generation=++bassScheduleGeneration,selection=bassSelectionGeneration;if(bassTimer)clearInterval(bassTimer);bassTimer=null;const sound=document.querySelector('#bass-sound').value;if(instrumentFallbackOriginal||instrumentAudioMode!=='bass'||!instrumentBass||sound==='original'||sound==='off'||(!prepared&&!await bassInitSynth(sound,selection))||generation!==bassScheduleGeneration||selection!==bassSelectionGeneration||document.querySelector('#bass-sound').value!==sound)return;bassNextNote=bassScheduleIndex(audio.currentTime);bassTimer=setInterval(()=>{{if(audio.paused||instrumentFallbackOriginal||instrumentAudioMode!=='bass')return;const now=audio.currentTime,horizon=now+.035;while(bassNextNote<instrumentBass.notes.length&&instrumentBass.notes[bassNextNote].start<=horizon){{const note=instrumentBass.notes[bassNextNote++];if(note.end<=now)continue;const duration=Math.max(.06,(note.end-Math.max(note.start,now))/audio.playbackRate),velocity=Math.round(Math.min(127,55+note.confidence*68));ssliHost()?.audio?.playNoteOnInstrument(note.midi+bassPitchOffset(),duration,bassInstrument,velocity)}}}},15)}}
async function bassChangeSound(){{const selection=++bassSelectionGeneration,selected=document.querySelector('#bass-sound').value,current=()=>selection===bassSelectionGeneration&&document.querySelector('#bass-sound').value===selected;if(instrumentAudioMode!=='bass'){{await instrumentActivateAudio('bass');return}}instrumentBeginFallback();if(selected!=='original'&&selected!=='off'){{document.querySelector('#bass-status').textContent='Preparing replacement bass…';if(!await bassInitSynth(selected,selection)||!current())return}}if(current()&&!audio.paused&&!audio.seeking)instrumentScheduleResume()}}
function instrumentMixLabel(){{return instrumentAudioMode==='mix'?'Audio: Stem mix':instrumentAudioMode==='drums'?'Audio: Drum trainer mix':instrumentAudioMode==='bass'?'Audio: Bass trainer mix':'Audio: Original accompaniment'}}
function instrumentApplyMix(){{const mixing=instrumentAudioMode==='mix',drumming=instrumentAudioMode==='drums',bassing=instrumentAudioMode==='bass',pristine=instrumentPristine(),bassSound=document.querySelector('#bass-sound').value;for(const item of instrumentStemAudios){{let level=0;if(!instrumentFallbackOriginal){{if(mixing&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(drumming&&item.name!=='drums'&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(drumming&&item.name==='drums'&&pristine&&instrumentAudible('drums'))level=Number(document.querySelector('#drum-original-volume').value)/100;if(bassing&&item.name!=='bass'&&instrumentAudible(item.name))level=instrumentStemState[item.name].gain;if(bassing&&item.name==='bass'&&bassSound==='original'&&instrumentAudible('bass'))level=instrumentStemState[item.name].gain}}item.audio.volume=level}}for(const row of document.querySelectorAll('.instrument-stem')){{const state=instrumentStemState[row.dataset.stem];row.querySelector('.mute').classList.toggle('active',state.mute);row.querySelector('.solo').classList.toggle('active',state.solo)}}audio.muted=instrumentAudioMode!=='original'&&!instrumentFallbackOriginal;document.querySelector('#active-audio-mix').textContent=instrumentFallbackOriginal&&instrumentAudioMode!=='original'?'Audio: Original accompaniment · preparing '+instrumentMixLabel().slice(7).toLowerCase():instrumentMixLabel();document.querySelector('#use-original-audio').hidden=instrumentAudioMode==='original';instrumentApplyDrums()}}
function instrumentBeginFallback(label='Audio: Original accompaniment · preparing selected mix'){{instrumentTransition++;instrumentPreparing=false;instrumentResumeAttempts=0;instrumentFallbackOriginal=true;instrumentPauseMedia();instrumentApplyMix();document.querySelector('#active-audio-mix').textContent=label}}
function instrumentScheduleResume(delay=120){{clearTimeout(instrumentResumeTimer);instrumentResumeTimer=setTimeout(()=>{{if(!instrumentPreparing&&!audio.paused&&!audio.seeking&&instrumentAudioMode!=='original')instrumentResumeMix()}},delay)}}
async function instrumentActivateAudio(mode){{instrumentTransition++;instrumentPreparing=false;clearTimeout(instrumentResumeTimer);if(mode==='original'){{instrumentAudioMode=mode;instrumentFallbackOriginal=false;instrumentPauseMedia();instrumentApplyMix();return}}instrumentAudioMode=mode;instrumentBeginFallback();if(!audio.paused&&!audio.seeking)instrumentScheduleResume(0)}}
function instrumentApplyStemChange(){{if(instrumentAudioMode==='original')instrumentActivateAudio('mix');else{{instrumentBeginFallback();if(!audio.paused&&!audio.seeking)instrumentScheduleResume()}}}}
function instrumentEnsureStemPlayback(){{if(instrumentAudioMode!=='original'&&!audio.paused&&!audio.seeking)instrumentScheduleResume()}}
async function instrumentPreparePlaybackItem(item,token,hold=false){{const media=item.audio;if(media.readyState<1){{await new Promise(resolve=>{{let settled=false;const done=()=>{{if(settled)return;settled=true;media.removeEventListener('loadedmetadata',done);media.removeEventListener('error',done);resolve()}};media.addEventListener('loadedmetadata',done);media.addEventListener('error',done);media.load();setTimeout(done,5000)}})}}if(token!==instrumentTransition||audio.paused||audio.seeking)return false;try{{media.currentTime=audio.currentTime;media.playbackRate=audio.playbackRate;media.play().catch(()=>{{}})}}catch(error){{return false}}for(let attempt=0;attempt<100;attempt++){{if(token!==instrumentTransition||audio.paused||audio.seeking)return false;if(!media.paused&&media.readyState>=3){{if(hold)media.pause();return true}}await new Promise(resolve=>setTimeout(resolve,50))}}return false}}
async function instrumentResumeMix(){{if(instrumentPreparing||audio.paused||audio.seeking||instrumentAudioMode==='original')return;const token=++instrumentTransition;instrumentPreparing=true;instrumentFallbackOriginal=true;instrumentPauseMedia();instrumentApplyMix();const needed=instrumentPlaybackItems();let prepared=needed.length>0;for(let start=0;prepared&&start<needed.length;start+=5){{const batch=await Promise.all(needed.slice(start,start+5).map(item=>instrumentPreparePlaybackItem(item,token,true)));prepared=batch.every(Boolean)}}if(token!==instrumentTransition||audio.paused||audio.seeking)return;if(prepared){{for(const item of needed){{try{{item.audio.currentTime=audio.currentTime;item.audio.playbackRate=audio.playbackRate;item.audio.play().catch(()=>{{}})}}catch(error){{prepared=false}}}}for(let attempt=0;prepared&&attempt<100;attempt++){{if(token!==instrumentTransition||audio.paused||audio.seeking)return;const stable=needed.every(item=>!item.audio.paused&&item.audio.readyState>=3&&Math.abs(item.audio.currentTime-audio.currentTime)<.18);if(stable)break;if(attempt%10===9)for(const item of needed)if(item.audio.readyState>=3&&Math.abs(item.audio.currentTime-audio.currentTime)>=.18)try{{item.audio.currentTime=audio.currentTime}}catch(error){{}}if(attempt===99)prepared=false;await new Promise(resolve=>setTimeout(resolve,50))}}}}if(!prepared){{instrumentPreparing=false;instrumentPauseMedia();instrumentFallbackOriginal=true;instrumentApplyMix();instrumentResumeAttempts++;if(instrumentResumeAttempts<4){{document.querySelector('#active-audio-mix').textContent='Audio: Original accompaniment · retrying selected mix';instrumentScheduleResume(250)}}else document.querySelector('#active-audio-mix').textContent='Audio: Original accompaniment · selected mix unavailable';return}}instrumentPreparing=false;instrumentResumeAttempts=0;instrumentFallbackOriginal=false;instrumentApplyMix();instrumentStartSamples();bassStartSchedule()}}
function instrumentPlayAll(){{instrumentScheduleResume(0)}}
function bassDraw(){{cancelAnimationFrame(instrumentFrame);if(instrumentWorkspace!=='bass'||!instrumentBass)return;const d=devicePixelRatio||1,width=bassCanvas.clientWidth,height=bassCanvas.clientHeight;bassCanvas.width=width*d;bassCanvas.height=height*d;bassCtx.setTransform(d,0,0,d,0,0);const left=72,rowHeight=height/4,now=audio.currentTime,start=now-2,end=now+6,x=time=>left+(time-start)/(end-start)*(width-left),strings=[['G',43],['D',38],['A',33],['E',28]];bassCtx.clearRect(0,0,width,height);bassCtx.font='bold 14px system-ui';strings.forEach(([name],index)=>{{const y=index*rowHeight;bassCtx.fillStyle=index%2?'#111a31':'#0d1529';bassCtx.fillRect(0,y,width,rowHeight);bassCtx.fillStyle='#cbd5e1';bassCtx.fillText(`${{name}} string`,8,y+rowHeight*.55);bassCtx.strokeStyle='#64748b';bassCtx.beginPath();bassCtx.moveTo(left,y+rowHeight/2);bassCtx.lineTo(width,y+rowHeight/2);bassCtx.stroke()}});for(const beat of instrumentMusicalPosition(now).beats){{if(beat.time<start||beat.time>end)continue;const xx=x(beat.time),downbeat=beat.beat===1;bassCtx.strokeStyle=downbeat?'#e2e8f0':'#334155';bassCtx.lineWidth=downbeat?2:1;bassCtx.beginPath();bassCtx.moveTo(xx,0);bassCtx.lineTo(xx,height);bassCtx.stroke();if(downbeat){{bassCtx.fillStyle='#e2e8f0';bassCtx.font='bold 11px system-ui';bassCtx.fillText(`M${{instrumentMusicalPosition(beat.time+.001).measure}}`,xx+4,14)}}}}let active=null;for(const note of instrumentBass.notes){{if(note.end<start||note.start>end)continue;const position=bassFretPosition(note.midi),row={{G:0,D:1,A:2,E:3}}[position.string],y=row*rowHeight+rowHeight*.22,noteX=x(note.start),w=Math.max(5,x(note.end)-noteX);bassCtx.fillStyle=note.confidence>=.8?'#22d3ee':'#f59e0b';bassCtx.globalAlpha=note.confidence>=.7?1:.55;bassCtx.fillRect(noteX+1,y,Math.max(3,w-2),rowHeight*.56);if(w>64){{bassCtx.save();bassCtx.beginPath();bassCtx.rect(noteX+2,y,Math.max(1,w-4),rowHeight*.56);bassCtx.clip();bassCtx.fillStyle='#06121f';bassCtx.font='bold 12px system-ui';bassCtx.fillText(`${{note.note}} · ${{position.fret<0?'below E':'fret '+position.fret}}`,noteX+6,y+rowHeight*.36);bassCtx.restore()}}bassCtx.globalAlpha=1;if(now>=note.start&&now<note.end)active={{note,position}}}}bassCtx.strokeStyle='#f43f5e';bassCtx.lineWidth=3;bassCtx.beginPath();bassCtx.moveTo(x(now),0);bassCtx.lineTo(x(now),height);bassCtx.stroke();document.querySelector('#bass-note').textContent=active?.note.note||'—';document.querySelector('#bass-fret').textContent=active?(active.position.fret<0?'Below low E':`${{active.position.string}} string · fret ${{active.position.fret}}`):'—';document.querySelector('#bass-position').textContent=`${{Math.floor(now/60)}}:${{String(Math.floor(now%60)).padStart(2,'0')}} · eight-second window`;if(!audio.paused)instrumentFrame=requestAnimationFrame(bassDraw)}}
function instrumentDrawDrums(){{cancelAnimationFrame(instrumentFrame);if(instrumentWorkspace!=='drums'||!instrumentDrums)return;const sequence=instrumentDrums.sequence,d=devicePixelRatio||1,width=instrumentCanvas.clientWidth,height=instrumentCanvas.clientHeight;instrumentCanvas.width=width*d;instrumentCanvas.height=height*d;instrumentCtx.setTransform(d,0,0,d,0,0);const left=110,rowHeight=height/instrumentLanes.length,now=audio.currentTime,span=sequence.grid.subdivision_seconds*32,start=now-span*.25,end=start+span,x=time=>left+(time-start)/(end-start)*(width-left);instrumentCtx.clearRect(0,0,width,height);instrumentCtx.font='13px system-ui';instrumentLanes.forEach((name,index)=>{{const y=index*rowHeight;instrumentCtx.fillStyle=index%2?'#111a31':'#0d1529';instrumentCtx.fillRect(0,y,width,rowHeight);instrumentCtx.fillStyle='#cbd5e1';instrumentCtx.fillText(name.replaceAll('_',' '),7,y+rowHeight*.62)}});const first=Math.floor((start-sequence.grid.phase_seconds)/sequence.grid.subdivision_seconds);for(let n=first;n<first+40;n++){{const xx=x(sequence.grid.phase_seconds+n*sequence.grid.subdivision_seconds);instrumentCtx.strokeStyle=n%16===0?'#f8fafc':n%4===0?'#64748b':'#26324b';instrumentCtx.lineWidth=n%16===0?2:1;instrumentCtx.beginPath();instrumentCtx.moveTo(xx,0);instrumentCtx.lineTo(xx,height);instrumentCtx.stroke()}}for(const hit of sequence.hits){{if(hit.time<start||hit.time>end)continue;const lane=instrumentLanes.indexOf(hit.instrument);if(lane<0)continue;instrumentCtx.beginPath();instrumentCtx.arc(x(hit.time),lane*rowHeight+rowHeight/2,Math.max(4,rowHeight*.18),0,Math.PI*2);instrumentCtx.fillStyle=instrumentColors[hit.instrument]||'#fff';Math.abs(hit.quantization_error_ms)>45?instrumentCtx.stroke():instrumentCtx.fill()}}instrumentCtx.strokeStyle='#ef4444';instrumentCtx.lineWidth=3;instrumentCtx.beginPath();instrumentCtx.moveTo(x(now),0);instrumentCtx.lineTo(x(now),height);instrumentCtx.stroke();const index=Math.round((now-sequence.grid.phase_seconds)/sequence.grid.subdivision_seconds),section=sequence.sections?.find(item=>now>=item.start_time&&now<item.end_time),pattern=sequence.patterns?.find(item=>now>=item.start_time&&now<item.end_time);document.querySelector('#drum-position').textContent=`Measure ${{Math.max(1,Math.floor(index/16)+1)}} · beat ${{Math.max(1,Math.floor((index%16)/4)+1)}}`;document.querySelector('#drum-section').textContent=section?.label||'Unlabeled';document.querySelector('#drum-pattern').textContent=pattern?.label||'No pattern';if(!audio.paused)instrumentFrame=requestAnimationFrame(instrumentDrawDrums)}}
document.querySelectorAll('#workspace-nav [data-workspace]').forEach(button=>button.onclick=()=>instrumentSetWorkspace(button.dataset.workspace));document.querySelector('#use-original-audio').onclick=()=>instrumentActivateAudio('original');document.querySelector('#use-stem-mix').onclick=()=>instrumentActivateAudio('mix');document.querySelector('#use-drum-mix').onclick=()=>instrumentActivateAudio('drums');document.querySelector('#drum-original-volume').oninput=event=>{{event.target.nextElementSibling.textContent=event.target.value+'%';instrumentActivateAudio('drums')}};document.querySelector('#drum-sample-volume').oninput=event=>{{event.target.nextElementSibling.textContent=event.target.value+'%';instrumentActivateAudio('drums')}};document.querySelector('#drum-kit-menu').onchange=event=>{{if(event.target.value)Object.values(instrumentSelectors).forEach(select=>select.value='kit:'+event.target.value);instrumentActivateAudio('drums')}};document.querySelector('#drum-all-original').onclick=()=>{{Object.values(instrumentSelectors).forEach(select=>select.value='original');instrumentActivateAudio('drums')}};document.querySelector('#drum-all-off').onclick=()=>{{Object.values(instrumentSelectors).forEach(select=>select.value='off');instrumentActivateAudio('drums')}};
document.querySelector('#use-bass-mix').onclick=()=>instrumentActivateAudio('bass');document.querySelector('#bass-sound').onchange=bassChangeSound;document.querySelector('#bass-volume').oninput=event=>{{event.target.nextElementSibling.textContent=event.target.value+'%';bassApplyVolume()}};
audio.addEventListener('loadedmetadata',instrumentLoadTrack);audio.addEventListener('play',()=>{{if(instrumentAudioMode!=='original'&&!audio.seeking)instrumentScheduleResume(0);instrumentDrawDrums();bassDraw()}});audio.addEventListener('pause',instrumentPauseAll);audio.addEventListener('seeking',()=>{{instrumentSeekGeneration++;clearTimeout(instrumentSeekTimer);clearTimeout(instrumentResumeTimer);instrumentStopSamples();bassStopSchedule();if(instrumentAudioMode!=='original'&&!instrumentFallbackOriginal)instrumentBeginFallback('Audio: Original accompaniment · seeking')}});audio.addEventListener('seeked',()=>{{const generation=instrumentSeekGeneration;clearTimeout(instrumentSeekTimer);instrumentSeekTimer=setTimeout(()=>{{if(generation===instrumentSeekGeneration&&!audio.paused&&instrumentAudioMode!=='original')instrumentResumeMix()}},150);instrumentDrawDrums();bassDraw();instrumentUpdateMusicalPosition()}});audio.addEventListener('waiting',()=>{{if(instrumentAudioMode!=='original'&&!audio.seeking&&!instrumentFallbackOriginal){{instrumentBeginFallback('Audio: Original accompaniment · buffering selected mix');instrumentScheduleResume(250)}}}});audio.addEventListener('playing',()=>{{if(instrumentAudioMode!=='original'&&!audio.seeking&&instrumentFallbackOriginal)instrumentScheduleResume(100)}});audio.addEventListener('timeupdate',()=>{{if(!audio.seeking&&!instrumentFallbackOriginal)instrumentAlign();instrumentUpdateMusicalPosition()}});audio.addEventListener('ratechange',()=>{{if(!audio.seeking&&!instrumentFallbackOriginal)instrumentAlign()}});addEventListener('resize',()=>{{instrumentDrawDrums();bassDraw()}});instrumentLoadTrack();instrumentSetWorkspace('karaoke');
</script>"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", required=True, type=Path)
    parser.add_argument("--stem-manifest", required=True, type=Path)
    parser.add_argument("--drum-track", required=True, type=int)
    parser.add_argument("--drum-sequence", required=True, type=Path)
    parser.add_argument("--drum-parts", required=True, type=Path)
    parser.add_argument("--sample-kit", required=True, action="append", type=Path)
    parser.add_argument("--bass-track", type=int)
    parser.add_argument("--bass-transcription", action="append", type=Path)
    args = parser.parse_args()
    integrate_instrument_workspaces(
        args.player,
        args.stem_manifest,
        args.drum_track,
        args.drum_sequence,
        args.drum_parts,
        args.sample_kit,
        args.bass_track,
        args.bass_transcription,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
