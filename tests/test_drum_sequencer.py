from karaokeizer.drum_sequencer import build_html, normalize_events


def test_events_expand_and_retain_timing_error():
    raw = [{"time_sec": 0.5, "instruments": ["kick", "hi_hat_closed"], "debug_features": {"lfer": 0.8}}]
    result = normalize_events(raw, tempo=120)
    assert [hit["instrument"] for hit in result["hits"]] == ["kick", "hi_hat_closed"]
    assert all("quantization_error_ms" in hit for hit in result["hits"])
    assert result["hits"][0]["classification_evidence"]["lfer"] == 0.8


def test_empty_sequence_is_valid():
    assert normalize_events([], tempo=120)["hits"] == []
    assert normalize_events([], tempo=120)["sections"][0]["label"] == "Intro"


def test_embedded_kit_has_independent_layer_controls_and_no_fetch(tmp_path):
    sequence = normalize_events([], tempo=120)
    kit = {
        "kits": {
            "808": {"name": "808-style", "samples": {"kick": "data:audio/wav;base64,AAAA"}},
            "909": {"name": "909-style", "samples": {"kick": "data:audio/wav;base64,BBBB"}},
        },
        "original_parts": {
            name: f"media/{name}.wav" for name in ("kick", "snare", "hats", "toms", "cymbals", "residual")
        },
    }
    html = build_html(tmp_path, "Song", "media/drums.wav", sequence, kit).read_text(encoding="utf-8")
    assert html.count("data-drum-group=") == 5
    assert "decodeDataUrl" in html
    assert "fetch(" not in html
    assert "selected?.startsWith('kit:')" in html
    assert 'value="kit:808"' in html
    assert 'value="kit:909"' in html
    assert 'data-all-kit="909"' in html
    assert "pristine=Object.values(selectors).every" in html
    assert "Pristine original stem" in html
    assert "group==='residual'" in html
    assert "Transparent residual mix" in html
    assert "sectionReadout" in html
    assert "sequence.sections.entries()" in html
    assert "patternReadout" in html
    assert "sequence.patterns" in html
