"""Build-gating browser regressions for the integrated trainer.

This fixture is synthetic and redistributable. It exercises the same generated
HTML controller as the Heroes player without requiring copyrighted album audio.
"""

import functools
import http.server
import json
import os
import threading
import wave
from pathlib import Path

import pytest
from karaokeizer.karaoke_instruments import integrate_instrument_workspaces

pytestmark = pytest.mark.skipif(
    os.environ.get("KARAOKEIZER_BROWSER_TESTS") != "1",
    reason="set KARAOKEIZER_BROWSER_TESTS=1 to run browser integration checks",
)


def _silence(path: Path, seconds: float = 4.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8_000)
        stream.writeframes(b"\0\0" * int(8_000 * seconds))


def _fixture(tmp_path: Path) -> Path:
    _silence(tmp_path / "media" / "original.wav")
    multitrack = tmp_path / "multitrack"
    stems = ("vocals", "drums", "bass", "guitar", "piano", "other")
    for name in stems:
        _silence(multitrack / "media" / "01" / f"{name}.wav")
    parts = multitrack / "media" / "01" / "drum-parts"
    for name in ("kick", "snare", "hihat", "toms", "cymbals", "residual"):
        _silence(parts / f"{name}.wav", 0.15)

    manifest = multitrack / "multistem-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "karaokeizer-multistem/v1",
                "tracks": [
                    {
                        "number": 1,
                        "title": "Regression Fixture",
                        "stems": [
                            {"name": name, "label": name.title(), "file": f"media/01/{name}.wav"}
                            for name in stems
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    sequence = multitrack / "sequence.json"
    sequence.write_text(
        json.dumps(
            {
                "schema": "karaokeizer-drum-sequence/v1",
                "tempo_bpm": 120,
                "meter": {"numerator": 4, "denominator": 4},
                "grid": {"phase_seconds": 0, "subdivision_seconds": 0.125},
                "hits": [{"time": 0.5, "instrument": "kick", "quantization_error_ms": 0}],
            }
        ),
        encoding="utf-8",
    )
    kit = multitrack / "kit"
    _silence(kit / "kick.wav", 0.1)
    import hashlib

    digest = hashlib.sha256((kit / "kick.wav").read_bytes()).hexdigest()
    (kit / "kit.json").write_text(
        json.dumps(
            {"id": "fixture", "name": "Fixture Kit", "samples": {"kick": {"file": "kick.wav", "sha256": digest}}}
        ),
        encoding="utf-8",
    )
    bass = multitrack / "bass.json"
    bass.write_text(
        json.dumps(
            {
                "schema": "karaokeizer-bass-transcription/v1",
                "track_number": 1,
                "backend": "fixture",
                "summary": {"note_count": 2},
                "notes": [
                    {"start": 0.1, "end": 1.0, "midi": 36, "note": "C2", "confidence": 1},
                    {"start": 1.0, "end": 2.0, "midi": 38, "note": "D2", "confidence": 1},
                ],
            }
        ),
        encoding="utf-8",
    )

    ssli = tmp_path / "karaoke" / "ssli"
    ssli.mkdir(parents=True)
    ssli.joinpath("index.html").write_text(
        """<!doctype html><script>
        setTimeout(()=>{
          const slots=[{id:0,masterOutput:null,settings:{volume:80}},{id:1,masterOutput:null,settings:{volume:80}}];
          window.bassEvents=[];
          window.SynthLab={audio:{getCtx:()=>({resume:async()=>{}}),getCurrentInstrument:()=>0,
            getInstruments:()=>slots,
            initEffectChain:()=>slots.forEach(slot=>slot.masterOutput={gain:{value:1}}),
            setInstrumentVolume:(id,value)=>{slots[id].settings.volume=value;slots[id].masterOutput.gain.value=(value/100)**2},
            playNoteOnInstrument:(...args)=>bassEvents.push(args),stopAllSustained:()=>{}},
            presets:{getSubtractivePresets:()=>['Acid Bass','Analog Bass','Fingered Bass','Sub Bass'].map(name=>({name})),
              applySubtractivePreset:(preset,id)=>window.lastBassPreset={name:preset.name,id}}};
        },350);
        </script>""",
        encoding="utf-8",
    )
    player = tmp_path / "Fixture - Karaoke.html"
    player.write_text(
        """<!doctype html><html><head><style>body{background:#080b18;color:white}</style></head><body><main>
        <audio id="audio" controls preload="metadata"></audio><div class="performance-status"></div>
        <canvas id="staff"></canvas><details id="track-picker" open><summary>Tracks</summary><ol id="list"></ol></details>
        <iframe id="ssli-engine" src="karaoke/ssli/index.html?exhibitHost=1" hidden></iframe>
        <script>const tracks=[{track:1,title:'Fixture',audio:'media/original.wav',rhythm:{tempo_bpm:120,
        meter:{numerator:4,denominator:4},beats:[{time:0,beat:1},{time:.5,beat:2},{time:1,beat:3},
        {time:1.5,beat:4},{time:2,beat:1},{time:2.5,beat:2},{time:3,beat:3},{time:3.5,beat:4}]}}];
        const audio=document.querySelector('#audio'),list=document.querySelector('#list');let current=0;
        function ssliHost(){try{const w=document.querySelector('#ssli-engine').contentWindow;
        return w?.SynthLab?.audio&&w?.SynthLab?.presets?w.SynthLab:null}catch(e){return null}}
        function load(i){current=i;audio.src=tracks[i].audio;audio.load()}
        const button=document.createElement('button');button.textContent='Fixture';button.onclick=()=>load(0);
        const li=document.createElement('li');li.append(button);list.append(li);load(0);</script></main></body></html>""",
        encoding="utf-8",
    )
    return integrate_instrument_workspaces(
        player, manifest, 1, sequence, parts, [kit / "kit.json"], bass_transcription=[bass]
    )


def test_every_previous_instrument_failure_is_build_gated(tmp_path: Path):
    sync_api = pytest.importorskip("playwright.sync_api")
    player = _fixture(tmp_path)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_api.sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/{player.name}", wait_until="domcontentloaded")
            page.wait_for_function("audio.readyState >= 2")

            # Workspace changes are visual only and the global musical clock is always visible.
            for workspace in ("karaoke", "drums", "bass", "mix"):
                page.locator(f'[data-workspace="{workspace}"]').click()
                assert "Original accompaniment" in page.locator("#active-audio-mix").inner_text()
                assert "Measure 1" in page.locator("#musical-position").inner_text()
                assert "4/4" in page.locator("#musical-position").inner_text()

            # A cold stem change keeps Original audible until every replacement
            # stream is running, then performs one atomic handoff.
            page.evaluate(
                """() => {
                    for (const item of instrumentStemAudios) {
                        const originalPlay = item.audio.play.bind(item.audio);
                        item.audio.play = () => new Promise(resolve =>
                            setTimeout(() => originalPlay().then(resolve), 350));
                    }
                    audio.play();
                }"""
            )
            page.wait_for_timeout(100)
            guitar = page.locator('.instrument-stem[data-stem="guitar"]')
            guitar.locator("input").evaluate(
                "input=>{input.value=55;input.dispatchEvent(new Event('input',{bubbles:true}))}"
            )
            assert page.evaluate("instrumentAudioMode") == "original"
            assert not page.locator("#audio").evaluate("audio=>audio.muted")
            page.wait_for_function("instrumentAudioMode === 'mix'")
            assert page.evaluate("instrumentAudioMode") == "mix"
            assert page.evaluate("instrumentStemAudios.find(x=>x.name==='guitar').audio.volume") == 0.55

            # Drum routing, then stem edits, must preserve the drum mix and vocal state.
            page.locator('[data-workspace="drums"]').click()
            page.select_option('select[data-instrument-drum-group="kick"]', "kit:fixture")
            vocals = page.locator('.instrument-stem[data-stem="vocals"]')
            vocals.locator(".mute").evaluate("button=>button.click()")
            vocals.locator("input").evaluate(
                "input=>{input.value=100;input.dispatchEvent(new Event('input',{bubbles:true}))}"
            )
            assert page.evaluate("instrumentAudioMode") == "drums"
            assert page.evaluate("instrumentStemAudios.find(x=>x.name==='vocals').audio.volume") == 1

            # Selecting Bass before delayed SSLI initialization retries, schedules notes,
            # and remains selected while unrelated stem controls change.
            page.locator('[data-workspace="bass"]').click()
            page.select_option("#bass-sound", "acid")
            page.locator("#audio").evaluate("audio=>{audio.currentTime=.05;audio.play()}")
            page.wait_for_function("document.querySelector('#bass-status').textContent.includes('Acid Bass ready')")
            page.wait_for_function("document.querySelector('#ssli-engine').contentWindow.bassEvents.length > 0")
            expected_pitch = page.evaluate("instrumentBass.notes[0].midi + 12")
            assert page.evaluate(
                "expected => document.querySelector('#ssli-engine').contentWindow.bassEvents.some(event => event[0] === expected)",
                expected_pitch,
            )
            scheduler = page.evaluate("({timer:bassTimer,generation:bassScheduleGeneration})")
            page.locator("#bass-volume").evaluate(
                "input=>{for(const value of [40,120,70]){input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}))}}"
            )
            assert page.evaluate("bassTimer") == scheduler["timer"]
            assert page.evaluate("bassScheduleGeneration") == scheduler["generation"]
            assert page.evaluate(
                "document.querySelector('#ssli-engine').contentWindow.SynthLab.audio.getInstruments()[1].masterOutput.gain.value"
            ) == pytest.approx(5.88)
            page.select_option("#bass-sound", "analog")
            page.wait_for_function(
                "document.querySelector('#ssli-engine').contentWindow.lastBassPreset?.name === 'Analog Bass'"
            )
            page.wait_for_function("Boolean(bassTimer)")
            page.locator('.instrument-stem[data-stem="piano"] input').evaluate(
                "input=>{input.value=40;input.dispatchEvent(new Event('input',{bubbles:true}))}"
            )
            assert page.evaluate("instrumentAudioMode") == "bass"
            assert page.evaluate("instrumentStemAudios.find(x=>x.name==='piano').audio.volume") == 0.4
            page.locator('[data-workspace="karaoke"]').click()
            assert "Bass trainer mix" in page.locator("#active-audio-mix").inner_text()
            assert page.locator("#audio").evaluate("audio=>audio.muted")
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
