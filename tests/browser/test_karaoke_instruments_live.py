"""Live Playwright contract for the integrated primary karaoke interface."""

import os
import time

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KARAOKEIZER_KARAOKE_URL"),
    reason="set KARAOKEIZER_KARAOKE_URL to the served integrated karaoke player",
)


def _wait_for(page, expression: str, *, timeout: int = 30_000, polling: int = 50):
    """Poll through Playwright evaluate so strict player CSP never requires unsafe-eval."""
    deadline = time.monotonic() + timeout / 1_000
    last_value = None
    while time.monotonic() < deadline:
        last_value = page.evaluate(expression)
        if last_value:
            return last_value
        page.wait_for_timeout(polling)
    raise AssertionError(f"condition did not become true in {timeout} ms: {expression}; last={last_value!r}")


def test_karaoke_drums_and_mix_share_the_primary_clock():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        response = page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        assert response and response.ok
        assert page.locator("#karaoke-stage").evaluate("stage => stage.classList.contains('active')")
        assert page.locator("#staff").is_visible()

        # The contract must work for any receipt-backed album, not one fixture.
        page.locator("#list button").first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 3", timeout=60_000)
        page.locator("#audio").evaluate(
            "audio => { audio.currentTime = Math.min(120, Math.max(1, audio.duration * .4)); "
            "audio.dispatchEvent(new Event('timeupdate')); }"
        )
        assert "Measure" in page.locator("#musical-position").inner_text()
        assert "Beat" in page.locator("#musical-position").inner_text()
        assert "4/4" in page.locator("#musical-position").inner_text()
        page.locator('#workspace-nav button[data-workspace="drums"]').click()
        assert "Original accompaniment" in page.locator("#active-audio-mix").inner_text()
        page.locator('#workspace-nav button[data-workspace="mix"]').click()
        assert "Original accompaniment" in page.locator("#active-audio-mix").inner_text()
        page.locator('#workspace-nav button[data-workspace="drums"]').click()
        options = page.locator('select[data-instrument-drum-group="kick"] option').all_text_contents()
        assert "909-style synthesized" in options
        page.select_option('select[data-instrument-drum-group="kick"]', "kit:909")
        page.locator("#audio").evaluate("audio => audio.play()")
        page.wait_for_timeout(1_000)
        before = page.locator("#audio").evaluate("audio => audio.currentTime")

        page.locator('#workspace-nav button[data-workspace="mix"]').click()
        page.wait_for_timeout(400)
        after = page.locator("#audio").evaluate("audio => audio.currentTime")
        assert after > before
        assert page.locator(".instrument-stem").count() == 6
        # The master deliberately remains audible while the requested sources buffer.
        if page.evaluate("instrumentFallbackOriginal"):
            assert not page.locator("#audio").evaluate("audio => audio.muted")
        _wait_for(page, "() => !instrumentFallbackOriginal && document.querySelector('#active-audio-mix').textContent === 'Audio: Drum trainer mix'", timeout=60_000)
        assert "Drum trainer mix" in page.locator("#active-audio-mix").inner_text()

        page.locator("#use-stem-mix").evaluate("button => button.click()")
        _wait_for(page, "() => !instrumentFallbackOriginal && instrumentAudioMode === 'mix'", timeout=60_000)
        assert "Stem mix" in page.locator("#active-audio-mix").inner_text()

        vocal_row = page.locator('.instrument-stem[data-stem="vocals"]')
        vocal_row.locator(".mute").click()
        vocal_row.locator('input[type="range"]').evaluate(
            "input => { input.value = 100; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        _wait_for(page, "() => !instrumentFallbackOriginal", timeout=60_000)
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.locator('#workspace-nav button[data-workspace="drums"]').click()
        page.select_option('select[data-instrument-drum-group="snare"]', "kit:909")
        _wait_for(page, "() => !instrumentFallbackOriginal", timeout=60_000)
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.locator('.instrument-stem[data-stem="guitar"] input').evaluate(
            "input => { input.value = 55; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        _wait_for(page, "() => !instrumentFallbackOriginal", timeout=60_000)
        assert page.evaluate("instrumentAudioMode") == "drums"
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'guitar').audio.volume") == 0.55
        assert "Drum trainer mix" in page.locator("#active-audio-mix").inner_text()

        page.locator('#workspace-nav button[data-workspace="karaoke"]').click()
        assert page.locator("#audio").evaluate("audio => audio.muted")
        assert "Drum trainer mix" in page.locator("#active-audio-mix").inner_text()
        assert page.locator("#staff").is_visible()

        # The Bass workspace is visual-only until its mix is explicitly selected.
        page.locator('#workspace-nav button[data-workspace="bass"]').click()
        assert "Drum trainer mix" in page.locator("#active-audio-mix").inner_text()
        assert page.locator("#bass-grid canvas").is_visible()
        assert page.evaluate("instrumentBass.notes.length") > 0
        assert page.evaluate(
            "instrumentBass.notes.every(note => Number.isFinite(note.start) && "
            "Number.isFinite(note.end) && note.end > note.start)"
        )
        page.evaluate(
            "() => { audio.currentTime = instrumentBass.notes[0].start; "
            "audio.dispatchEvent(new Event('timeupdate')); }"
        )
        page.select_option("#bass-sound", "acid")
        _wait_for(page, "() => document.querySelector('#bass-status').textContent.includes('Acid Bass ready')")
        _wait_for(page, "() => !instrumentFallbackOriginal && instrumentAudioMode === 'bass'", timeout=60_000)
        assert "Bass trainer mix" in page.locator("#active-audio-mix").inner_text()
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.evaluate(
            "() => { audio.pause(); const note=instrumentBass.notes.find(item => item.end-item.start >= .1) "
            "|| instrumentBass.notes[0]; audio.currentTime=Math.max(0,note.start-.02); }"
        )
        _wait_for(page, "() => audio.readyState >= 2")
        page.locator("#audio").evaluate("audio => audio.play()")
        _wait_for(page, "() => Boolean(bassTimer)")
        page.evaluate("window.__bassAnalyser = ssliHost().audio.getInstrumentAnalyser(bassInstrument)")
        _wait_for(
            page,
            """() => {
                const samples = new Float32Array(window.__bassAnalyser.fftSize);
                window.__bassAnalyser.getFloatTimeDomainData(samples);
                return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length) > .002;
            }""",
            timeout=10_000,
            polling=50,
        )
        page.wait_for_timeout(100)
        scheduler = page.evaluate("({timer:bassTimer,generation:bassScheduleGeneration})")
        page.locator("#bass-volume").evaluate(
            "input => { for (const value of [40, 130, 75]) { input.value = value; "
            "input.dispatchEvent(new Event('input', {bubbles:true})); } }"
        )
        assert page.evaluate("bassTimer") == scheduler["timer"]
        assert page.evaluate("bassScheduleGeneration") == scheduler["generation"]
        page.evaluate(
            """() => {
                window.__bassWaveform = [];
                window.__bassWaveformTimer = setInterval(() => {
                    const samples = new Float32Array(window.__bassAnalyser.fftSize);
                    window.__bassAnalyser.getFloatTimeDomainData(samples);
                    const rms = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
                    window.__bassWaveform.push({time: performance.now(), rms});
                }, 10);
                window.__bassSwapTime = performance.now();
            }"""
        )
        page.select_option("#bass-sound", "analog")
        _wait_for(page, "() => document.querySelector('#bass-status').textContent.includes('Analog Bass ready')")
        _wait_for(page, "() => Boolean(bassTimer)")
        _wait_for(
            page,
            """() => {
                const samples = new Float32Array(window.__bassAnalyser.fftSize);
                window.__bassAnalyser.getFloatTimeDomainData(samples);
                return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length) > .002;
            }""",
            timeout=10_000,
            polling=50,
        )
        page.wait_for_timeout(500)
        waveform = page.evaluate(
            """() => {
                clearInterval(window.__bassWaveformTimer);
                return window.__bassWaveform.filter(sample => sample.time >= window.__bassSwapTime);
            }"""
        )
        first_audible = next(sample for sample in waveform if sample["rms"] > 0.002)
        # Allow one bounded control-to-audio interval independent of the album's
        # note spacing while still rejecting a perceptibly stalled preset swap.
        assert first_audible["time"] - page.evaluate("window.__bassSwapTime") < 500

        # Rapid last-wins preset changes must not leave the scheduler or engine silent.
        page.locator("#bass-sound").evaluate(
            "select => { for (const value of ['fingered', 'acid', 'sub']) { "
            "select.value = value; select.dispatchEvent(new Event('change', {bubbles:true})); } }"
        )
        _wait_for(page, "() => document.querySelector('#bass-status').textContent.includes('Sub Bass ready')")
        _wait_for(page, "() => Boolean(bassTimer)")
        _wait_for(
            page,
            """() => {
                const samples = new Float32Array(window.__bassAnalyser.fftSize);
                window.__bassAnalyser.getFloatTimeDomainData(samples);
                return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length) > .002;
            }""",
            timeout=10_000,
            polling=50,
        )
        page.locator('.instrument-stem[data-stem="piano"] input').evaluate(
            "input => { input.value = 40; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        _wait_for(page, "() => !instrumentFallbackOriginal", timeout=60_000)
        assert page.evaluate("instrumentAudioMode") == "bass"
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'piano').audio.volume") == 0.4
        assert "Bass trainer mix" in page.locator("#active-audio-mix").inner_text()
        page.select_option("#bass-sound", "original")
        page.wait_for_timeout(1_000)
        original_state = page.evaluate(
            """() => {
                const bass = instrumentStemAudios.find(item => item.name === 'bass').audio;
                return {paused:bass.paused, volume:bass.volume, bassTime:bass.currentTime,
                    masterTime:audio.currentTime, status:document.querySelector('#bass-status').textContent};
            }"""
        )
        assert not original_state["paused"], original_state
        assert original_state["volume"] == 1, original_state
        assert abs(original_state["bassTime"] - original_state["masterTime"]) < 0.15, original_state

        # Workspace changes must not silently replace the selected audio mix.
        page.locator('#workspace-nav button[data-workspace="karaoke"]').click()
        assert "Bass trainer mix" in page.locator("#active-audio-mix").inner_text()
        assert page.locator("#audio").evaluate("audio => audio.muted")
        page.locator("#use-original-audio").click()
        assert not page.locator("#audio").evaluate("audio => audio.muted")
        assert not errors
        browser.close()


def test_every_album_track_has_a_scheduled_ssli_bass():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        buttons = page.locator("#list button")
        assert buttons.count() > 0

        # Selecting a generated bass before the hidden SSLI frame is ready must retry.
        buttons.first.evaluate("button => button.click()")
        page.locator('[data-workspace="bass"]').click()
        page.select_option("#bass-sound", "analog")
        page.locator("#audio").evaluate("audio => audio.play()")
        _wait_for(page, "() => document.querySelector('#bass-status').textContent.includes('Analog Bass ready')")
        page.locator("#audio").evaluate("audio => audio.pause()")

        assert page.evaluate("instrumentBass?.notes.length || 0") > 0
        for index in range(1, buttons.count()):
            buttons.nth(index).evaluate("button => button.click()")
            try:
                _wait_for(page, "() => audio.readyState >= 2", timeout=60_000)
            except AssertionError as error:
                media = page.evaluate(
                    "() => ({src:audio.currentSrc || audio.src, ready:audio.readyState, "
                    "network:audio.networkState, error:audio.error?.message || null})"
                )
                pytest.fail(f"track {index + 1} did not load: {media}; {error}")
            assert not page.locator("#bass-sound").is_disabled(), f"bass disabled on track {index + 1}"
            assert page.evaluate("instrumentBass?.notes.length || 0") > 0

        # Prove that the live scheduler reaches SSLI rather than merely changing labels.
        buttons.first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 2", timeout=60_000)
        page.locator('[data-workspace="bass"]').click()
        page.evaluate(
            """() => {
                window.__bassCalls = 0;
                const synth = ssliHost();
                const original = synth.audio.playNoteOnInstrument.bind(synth.audio);
                synth.audio.playNoteOnInstrument = (...args) => {
                    window.__bassCalls += 1;
                    return original(...args);
                };
                audio.currentTime = instrumentBass.notes[0].start;
            }"""
        )
        page.select_option("#bass-sound", "acid")
        page.locator("#audio").evaluate("audio => audio.play()")
        _wait_for(page, "() => document.querySelector('#bass-status').textContent.includes('Acid Bass ready')")

        # Preset initialization is asynchronous. A fixture's first detected note can
        # be shorter than that initialization (Heroes starts with a 244 ms note),
        # so prove scheduling from a durable note after the engine is ready instead
        # of allowing the selected note to expire while the fallback mix is active.
        page.evaluate(
            """() => {
                audio.pause();
                const note = instrumentBass.notes.find(item => item.end - item.start >= .25)
                    || instrumentBass.notes[0];
                audio.currentTime = Math.max(0, note.start - .02);
            }"""
        )
        page.locator("#audio").evaluate("audio => audio.play()")
        _wait_for(page, "() => window.__bassCalls > 0")
        state = page.evaluate(
            "({calls: window.__bassCalls, paused: audio.paused, time: audio.currentTime, "
            "timer: Boolean(bassTimer), next: bassNextNote, mode: instrumentAudioMode})"
        )
        assert state["timer"], state
        assert state["next"] > 0, state
        assert state["calls"] > 0, state
        assert not errors
        browser.close()


def test_rapid_scrub_and_mix_changes_never_mute_unready_media():
    """A selected mix may replace the master only after every required source is audible."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        response = page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        assert response and response.ok
        page.locator("#list button").first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 3", timeout=60_000)
        page.locator("#audio").evaluate("audio => audio.play()")
        page.locator("#use-stem-mix").evaluate("button => button.click()")
        _wait_for(
            page,
            "() => !instrumentFallbackOriginal && audio.muted && "
            "instrumentPlaybackItems().length > 0 && instrumentPlaybackItems().every(item => "
            "!item.audio.paused && item.audio.readyState >= 2 && "
            "Math.abs(item.audio.currentTime-audio.currentTime) < .2)",
            timeout=60_000,
        )
        before = page.evaluate("audio.currentTime")
        page.evaluate(
            """async () => {
                window.__mixSafetyViolations = [];
                window.__mixSafetyTimer = setInterval(() => {
                    const required = instrumentPlaybackItems();
                    if (audio.muted && required.some(item => item.audio.paused || item.audio.readyState < 2)) {
                        window.__mixSafetyViolations.push({
                            time: audio.currentTime,
                            mode: instrumentAudioMode,
                            fallback: instrumentFallbackOriginal,
                            media: required.map(item => ({name:item.name, paused:item.audio.paused,
                                ready:item.audio.readyState, time:item.audio.currentTime}))
                        });
                    }
                }, 10);
                const modes = ['drums', 'bass', 'mix'];
                for (let index=0; index<12; index++) {
                    instrumentActivateAudio(modes[index % modes.length]);
                    const target = Math.min(audio.duration - 1, 8 + index * Math.max(1, audio.duration / 20));
                    audio.currentTime = Math.max(1, target);
                    const gain = document.querySelector('.instrument-stem[data-stem="guitar"] input');
                    if (gain) {
                        gain.value = String(25 + (index % 4) * 20);
                        gain.dispatchEvent(new Event('input', {bubbles:true}));
                    }
                    await new Promise(resolve => setTimeout(resolve, 80));
                }
                instrumentActivateAudio('mix');
            }"""
        )
        _wait_for(
            page,
            "() => !audio.seeking && !instrumentFallbackOriginal && audio.muted && "
            "instrumentAudioMode === 'mix' && instrumentPlaybackItems().every(item => "
            "!item.audio.paused && item.audio.readyState >= 2 && "
            "Math.abs(item.audio.currentTime-audio.currentTime) < .2)",
            timeout=60_000,
        )
        page.wait_for_timeout(500)
        violations = page.evaluate("() => { clearInterval(window.__mixSafetyTimer); return window.__mixSafetyViolations; }")
        after = page.evaluate("audio.currentTime")
        assert not violations, violations
        assert after > before
        assert not errors
        browser.close()


def test_lyric_timing_control_changes_active_phrase_and_note_clock():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        target = page.evaluate(
            """() => {
                for (let trackIndex=0; trackIndex<tracks.length; trackIndex++) {
                    const segments=tracks[trackIndex].segments;
                    for (let index=1; index<segments.length; index++) {
                        if (segments[index].start-segments[index-1].end <= .8) continue;
                        const note=tracks[trackIndex].note_events.find(item =>
                            item.start>=segments[index].start && item.start<segments[index].start+1.5 && item.end>item.start);
                        if (note) {
                            const time=Math.min(note.end-.01,note.start+.03);
                            return {trackIndex,time,biasMs:Math.round((time-segments[index].start+.3)*1000)};
                        }
                    }
                }
                return null;
            }"""
        )
        if target is None:
            pytest.skip("album has no lyric phrase separated by a timing-testable gap")
        page.locator("#list button").nth(target["trackIndex"]).evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 2", timeout=60_000)
        states = page.evaluate(
            """target => {
                audio.pause();
                audio.currentTime=target.time;
                lyricBias=0;
                render();
                const onTime={phrase:document.querySelector('.lyric-phrase.current')?.innerText||'',note:noteLine.textContent};
                lyricBiasInput.value=String(target.biasMs);
                lyricBiasInput.dispatchEvent(new Event('input',{bubbles:true}));
                const delayed={phrase:document.querySelector('.lyric-phrase.current')?.innerText||'',note:noteLine.textContent};
                return {onTime,delayed};
            }""",
            target,
        )
        assert states["onTime"]["phrase"] != states["delayed"]["phrase"], states
        assert "Instrumental passage" in states["delayed"]["phrase"], states
        assert states["onTime"]["note"] != states["delayed"]["note"], states
        browser.close()


def test_first_mix_change_from_original_keeps_audio_running():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        page.locator("#list button").first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 3", timeout=60_000)
        page.locator("#audio").evaluate(
            "audio => { audio.currentTime = Math.min(120, Math.max(1, audio.duration * .4)); audio.play(); }"
        )
        page.wait_for_timeout(400)
        page.locator('.instrument-stem[data-stem="guitar"] input').evaluate(
            "input => { input.value = 55; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        handoff = page.evaluate(
            "({mode: instrumentAudioMode, muted: audio.muted, "
            "running: instrumentStemAudios.filter(item => !item.audio.paused).length})"
        )
        assert not handoff["muted"] or (handoff["mode"] == "mix" and handoff["running"] > 0), handoff
        _wait_for(page, "() => instrumentAudioMode === 'mix'", timeout=30_000)
        page.wait_for_timeout(500)
        state = page.evaluate(
            """() => ({
                mainPaused: audio.paused,
                mode: instrumentAudioMode,
                stems: instrumentStemAudios.map(item => ({
                    name: item.name, paused: item.audio.paused, ready: item.audio.readyState,
                    time: item.audio.currentTime, volume: item.audio.volume,
                    error: item.audio.error?.message || null
                }))
            })"""
        )
        assert state["mode"] == "mix"
        audible_stems = [stem for stem in state["stems"] if stem["name"] != "vocals"]
        assert all(not stem["paused"] for stem in audible_stems), state
        assert all(stem["time"] > 1 for stem in audible_stems), state
        assert not errors, errors
        browser.close()


def test_seek_during_mix_preparation_cannot_wedge_the_fallback():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        page.locator("#list button").first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 3", timeout=60_000)
        page.evaluate(
            """() => {
                audio.currentTime=Math.min(30,Math.max(1,audio.duration*.2));
                audio.play();
                instrumentActivateAudio('mix');
                audio.currentTime=Math.min(audio.duration-1,audio.currentTime+12);
            }"""
        )
        recovered = _wait_for(
            page,
            "() => !audio.seeking && !instrumentPreparing && "
            "((instrumentAudioMode === 'mix' && !instrumentFallbackOriginal) || "
            "document.querySelector('#active-audio-mix').textContent.includes('unavailable'))",
            timeout=60_000,
        )
        assert recovered
        assert not page.evaluate("instrumentPreparing")
        browser.close()


def test_staged_track_selection_cannot_replace_a_paused_performance():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        page.add_init_script("localStorage.clear()")
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        if page.locator("#list button").count() < 2:
            pytest.skip("album has fewer than two tracks")
        page.locator("#list button").first.evaluate("button => button.click()")
        _wait_for(page, "() => audio.readyState >= 3", timeout=60_000)
        page.evaluate("() => { audio.currentTime=Math.min(20,Math.max(1,audio.duration*.1)); audio.play(); }")
        _wait_for(page, "() => !audio.paused && audio.currentTime > .5", timeout=30_000)
        page.locator("#list button").nth(1).evaluate("button => button.click()")
        page.evaluate("audio.pause()")
        before = page.evaluate("() => ({current,pendingTrack,time:audio.currentTime,src:audio.currentSrc})")
        page.evaluate("partyTogglePlayback()")
        _wait_for(page, "() => !audio.paused", timeout=30_000)
        after = page.evaluate("() => ({current,pendingTrack,time:audio.currentTime,src:audio.currentSrc})")
        assert before["current"] == after["current"] == 0, (before, after)
        assert before["pendingTrack"] == after["pendingTrack"] == 1, (before, after)
        assert before["src"] == after["src"], (before, after)
        assert after["time"] >= before["time"], (before, after)
        browser.close()


def test_party_and_album_views_can_be_swapped_with_track_picker_open():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.add_init_script("localStorage.clear()")
        separator = "&" if "?" in os.environ["KARAOKEIZER_KARAOKE_URL"] else "?"
        page.goto(
            os.environ["KARAOKEIZER_KARAOKE_URL"] + separator + "mode=party",
            wait_until="domcontentloaded",
            timeout=60_000,
        )
        swap = page.locator("#party-operator")
        assert swap.is_visible()
        assert swap.inner_text() == "Album / Mixer"
        swap.click()
        assert not page.locator("body").evaluate("body => body.classList.contains('party-mode')")
        assert page.locator("#track-picker").evaluate("picker => picker.open")
        assert page.locator("#list button").count() > 0
        page.locator("#party-mode-button").click()
        assert page.locator("body").evaluate("body => body.classList.contains('party-mode')")
        assert swap.is_visible()
        browser.close()


@pytest.mark.parametrize("viewport", [(1280, 720), (1920, 1080), (3840, 2160)])
def test_party_mode_is_a_no_scroll_ten_foot_lyric_surface(viewport):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
        page.add_init_script("localStorage.clear()")
        separator = "&" if "?" in os.environ["KARAOKEIZER_KARAOKE_URL"] else "?"
        page.goto(
            os.environ["KARAOKEIZER_KARAOKE_URL"] + separator + "mode=party",
            wait_until="domcontentloaded",
            timeout=60_000,
        )
        target = page.evaluate(
            """() => {
                const trackIndex=tracks.findIndex(track=>track.segments.length>1);
                if(trackIndex<0)return null;
                return {trackIndex,time:tracks[trackIndex].segments[0].start+.1};
            }"""
        )
        if target is None:
            pytest.skip("album has no lyric-bearing track")
        page.evaluate(
            """target => {
                load(target.trackIndex,false);
                audio.currentTime=target.time;
                render();
            }""",
            target,
        )
        metrics = page.evaluate(
            """() => {
                const current=document.querySelector('#party-current');
                const next=document.querySelector('#party-next');
                const currentBox=current.getBoundingClientRect();
                const nextBox=next.getBoundingClientRect();
                return {
                    party:document.body.classList.contains('party-mode'),
                    scrollWidth:document.documentElement.scrollWidth,
                    scrollHeight:document.documentElement.scrollHeight,
                    innerWidth,innerHeight,
                    font:parseFloat(getComputedStyle(current).fontSize),
                    currentText:current.innerText.trim(),
                    nextText:next.innerText.trim(),
                    currentBox:{left:currentBox.left,right:currentBox.right,top:currentBox.top,bottom:currentBox.bottom},
                    nextBox:{left:nextBox.left,right:nextBox.right,top:nextBox.top,bottom:nextBox.bottom},
                    operatorVisible:document.querySelector('#operator-shell').getBoundingClientRect().width>0
                };
            }"""
        )
        assert metrics["party"] and not metrics["operatorVisible"], metrics
        assert metrics["scrollWidth"] <= metrics["innerWidth"], metrics
        assert metrics["scrollHeight"] <= metrics["innerHeight"], metrics
        assert metrics["font"] >= (48 if viewport[1] <= 720 else 56), metrics
        assert metrics["currentText"] and metrics["nextText"], metrics
        for box_name in ("currentBox", "nextBox"):
            box = metrics[box_name]
            assert box["left"] >= 0 and box["right"] <= metrics["innerWidth"], metrics
            assert box["top"] >= 0 and box["bottom"] <= metrics["innerHeight"], metrics
        browser.close()
