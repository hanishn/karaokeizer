"""Opt-in browser checks for the running unified interface.

Set ``KARAOKEIZER_BROWSER_TESTS=1`` after installing Playwright Chromium. The
test uses generated local audio and does not depend on the Heroes album.
"""

import base64
import os
import wave
from pathlib import Path

import pytest
from karaokeizer.unified_player import build_unified_player

pytestmark = pytest.mark.skipif(
    os.environ.get("KARAOKEIZER_BROWSER_TESTS") != "1",
    reason="set KARAOKEIZER_BROWSER_TESTS=1 to run browser integration checks",
)


def _tone(path: Path, seconds: float = 2.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\0\0" * int(8000 * seconds))


def test_views_share_transport_and_drum_routing(tmp_path: Path):
    sync_api = pytest.importorskip("playwright.sync_api")
    media = tmp_path / "media"
    for name in ("vocals", "drums", "bass", "guitar", "piano", "other"):
        _tone(media / f"{name}.wav")
    sample = media / "kick.wav"
    _tone(sample, 0.1)
    sample_url = "data:audio/wav;base64," + base64.b64encode(sample.read_bytes()).decode("ascii")
    tracks = [
        {
            "number": 1,
            "title": "Browser Fixture",
            "stems": [
                {"name": name, "label": name.title(), "file": f"media/{name}.wav"}
                for name in ("vocals", "drums", "bass", "guitar", "piano", "other")
            ],
        }
    ]
    sequence = {
        "tempo_bpm": 120.0,
        "meter": {"numerator": 4, "denominator": 4},
        "grid": {"phase_seconds": 0.0, "subdivision_seconds": 0.125},
        "hits": [{"time": 0.5, "instrument": "kick", "quantization_error_ms": 0}],
        "sections": [{"label": "Intro", "start_time": 0.0, "end_time": 2.0}],
        "patterns": [{"label": "Pattern A", "start_time": 0.0, "end_time": 2.0}],
    }
    feature = {
        "sequence": sequence,
        "kits": {"fixture": {"name": "Fixture Kit", "samples": {"kick": sample_url}}},
        "original_parts": {
            name: "media/drums.wav" for name in (*("kick", "snare", "hats", "toms", "cymbals"), "residual")
        },
    }
    player = build_unified_player(tmp_path, "Fixture", tracks, {1: feature})

    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1200, "height": 760})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(player.as_uri(), wait_until="domcontentloaded")
        page.wait_for_function("transport.readyState >= 3")
        page.select_option("#instrument-picker", "drums")
        page.select_option('select[data-drum-group="kick"]', "kit:fixture")
        page.locator("#play").click()
        page.wait_for_timeout(350)
        before = page.locator("#transport").evaluate("audio => audio.currentTime")
        page.locator('button[data-view="mix"]').click()
        page.wait_for_timeout(250)
        after = page.locator("#transport").evaluate("audio => audio.currentTime")
        assert after > before
        assert page.locator(".stem").count() == 6
        assert not errors
        browser.close()
