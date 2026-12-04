"""Live Playwright contract for the integrated primary karaoke interface."""

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KARAOKEIZER_KARAOKE_URL"),
    reason="set KARAOKEIZER_KARAOKE_URL to the served integrated karaoke player",
)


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

        # Heroes is track five in this reviewed album fixture.
        page.locator("#list button").nth(4).evaluate("button => button.click()")
        page.wait_for_function("audio.readyState >= 3", timeout=60_000)
        page.locator("#audio").evaluate(
            "audio => { audio.currentTime = 120; audio.dispatchEvent(new Event('timeupdate')); }"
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
        assert "SSLI Percussion Lab" in options
        page.select_option('select[data-instrument-drum-group="kick"]', "kit:ssli-lab")
        page.locator("#audio").evaluate("audio => audio.play()")
        page.wait_for_timeout(1_000)
        before = page.locator("#audio").evaluate("audio => audio.currentTime")

        page.locator('#workspace-nav button[data-workspace="mix"]').click()
        page.wait_for_timeout(400)
        after = page.locator("#audio").evaluate("audio => audio.currentTime")
        assert after > before
        assert page.locator(".instrument-stem").count() == 6
        assert "Drum trainer mix" in page.locator("#active-audio-mix").inner_text()

        page.locator("#use-stem-mix").click()
        assert "Stem mix" in page.locator("#active-audio-mix").inner_text()

        vocal_row = page.locator('.instrument-stem[data-stem="vocals"]')
        vocal_row.locator(".mute").click()
        vocal_row.locator('input[type="range"]').evaluate(
            "input => { input.value = 100; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.locator('#workspace-nav button[data-workspace="drums"]').click()
        page.select_option('select[data-instrument-drum-group="snare"]', "kit:909")
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.locator('.instrument-stem[data-stem="guitar"] input').evaluate(
            "input => { input.value = 55; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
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
        assert page.evaluate("instrumentBass.notes.length") > 400
        rhythmic_notes = page.evaluate(
            "instrumentBass.notes.filter(note => note.start >= 119 && note.start <= 122.8)"
        )
        assert len(rhythmic_notes) >= 14
        assert max(note["end"] - note["start"] for note in rhythmic_notes) < 0.5
        page.select_option("#bass-sound", "acid")
        page.wait_for_function("document.querySelector('#bass-status').textContent.includes('Acid Bass ready')")
        assert "Bass trainer mix" in page.locator("#active-audio-mix").inner_text()
        assert page.evaluate("instrumentStemAudios.find(item => item.name === 'vocals').audio.volume") == 1
        page.evaluate("window.__bassAnalyser = ssliHost().audio.getInstrumentAnalyser(bassInstrument)")
        page.wait_for_function(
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
        page.wait_for_function("document.querySelector('#bass-status').textContent.includes('Analog Bass ready')")
        page.wait_for_function("Boolean(bassTimer)")
        page.wait_for_function(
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
        assert first_audible["time"] - page.evaluate("window.__bassSwapTime") < 300

        # Rapid last-wins preset changes must not leave the scheduler or engine silent.
        page.locator("#bass-sound").evaluate(
            "select => { for (const value of ['fingered', 'acid', 'sub']) { "
            "select.value = value; select.dispatchEvent(new Event('change', {bubbles:true})); } }"
        )
        page.wait_for_function("document.querySelector('#bass-status').textContent.includes('Sub Bass ready')")
        page.wait_for_function("Boolean(bassTimer)")
        page.wait_for_function(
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
        page.evaluate(
            """() => {
                const bass = instrumentStemAudios.find(item => item.name === 'bass').audio;
                const context = new AudioContext();
                const source = context.createMediaStreamSource(bass.captureStream());
                window.__originalBassAnalyser = context.createAnalyser();
                source.connect(window.__originalBassAnalyser);
            }"""
        )
        page.wait_for_function(
            """() => {
                const samples = new Float32Array(window.__originalBassAnalyser.fftSize);
                window.__originalBassAnalyser.getFloatTimeDomainData(samples);
                return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length) > .002;
            }""",
            timeout=10_000,
            polling=50,
        )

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
        assert buttons.count() == 13

        # Selecting a generated bass before the hidden SSLI frame is ready must retry.
        buttons.first.evaluate("button => button.click()")
        page.locator('[data-workspace="bass"]').click()
        page.select_option("#bass-sound", "analog")
        page.locator("#audio").evaluate("audio => audio.play()")
        page.wait_for_function("document.querySelector('#bass-status').textContent.includes('Analog Bass ready')")
        page.locator("#audio").evaluate("audio => audio.pause()")

        for index in range(buttons.count()):
            buttons.nth(index).evaluate("button => button.click()")
            page.wait_for_function("audio.readyState >= 2", timeout=60_000)
            assert not page.locator("#bass-sound").is_disabled(), f"bass disabled on track {index + 1}"
            assert page.evaluate("instrumentBass?.notes.length || 0") > 0

        # Prove that the live scheduler reaches SSLI rather than merely changing labels.
        buttons.nth(4).evaluate("button => button.click()")
        page.wait_for_function("audio.readyState >= 2", timeout=60_000)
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
        page.wait_for_timeout(500)
        assert "Acid Bass ready" in page.locator("#bass-status").inner_text()
        page.wait_for_timeout(1_500)
        state = page.evaluate(
            "({calls: window.__bassCalls, paused: audio.paused, time: audio.currentTime, "
            "timer: Boolean(bassTimer), next: bassNextNote, mode: instrumentAudioMode})"
        )
        assert state["timer"], state
        assert state["next"] > 0, state
        assert state["calls"] > 0, state
        assert not errors
        browser.close()


def test_first_mix_change_from_original_keeps_audio_running():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(os.environ["KARAOKEIZER_KARAOKE_URL"], wait_until="domcontentloaded", timeout=60_000)
        page.locator("#list button").nth(4).evaluate("button => button.click()")
        page.wait_for_function("audio.readyState >= 3", timeout=60_000)
        page.locator("#audio").evaluate("audio => { audio.currentTime = 120; audio.play(); }")
        page.wait_for_timeout(400)
        page.locator('.instrument-stem[data-stem="guitar"] input').evaluate(
            "input => { input.value = 55; input.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        handoff = page.evaluate(
            "({mode: instrumentAudioMode, muted: audio.muted, "
            "running: instrumentStemAudios.filter(item => !item.audio.paused).length})"
        )
        assert not handoff["muted"] or (handoff["mode"] == "mix" and handoff["running"] > 0), handoff
        page.wait_for_function("instrumentAudioMode === 'mix'", timeout=30_000)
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
        assert all(stem["time"] > 120.5 for stem in audible_stems), state
        assert not errors, errors
        browser.close()
