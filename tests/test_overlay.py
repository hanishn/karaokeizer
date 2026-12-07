from karaokeizer.build_karaoke_overlay import (
    build_html,
    filter_lyric_segments,
    note_for_midi,
    salvage_timed_segment,
    segment_timing_errors,
)


def word(text: str, start: float, end: float) -> dict:
    return {"text": text, "start": start, "end": end, "probability": 0.95}


def test_note_names_include_pitch_class_and_octave():
    assert note_for_midi(60) == "C4"
    assert note_for_midi(69) == "A4"
    assert note_for_midi(None) is None


def test_segment_gate_accepts_monotonic_positive_timing():
    segment = {"start": 1.0, "end": 2.0, "words": [word("hello", 1.1, 1.5), word("world", 1.5, 1.9)]}
    assert segment_timing_errors(segment) == []


def test_segment_gate_rejects_collapsed_duplicate_words():
    segment = {"start": 1.0, "end": 2.0, "words": [word("hello", 1.1, 1.1), word("world", 1.1, 1.8)]}
    failures = segment_timing_errors(segment)
    assert "collapsed_word" in failures
    assert "duplicate_word_start" in failures


def test_filter_never_renders_malformed_segments():
    valid = {"start": 1.0, "end": 2.0, "text": "hello", "words": [word("hello", 1.1, 1.8)]}
    invalid = {"start": 3.0, "end": 4.0, "text": "bad", "words": [word("bad", 3.2, 3.2)]}
    accepted, status = filter_lyric_segments([valid, invalid], {"lyric_classification": {}})
    assert accepted == [valid]
    assert status == "needs_manual_review"


def test_one_bad_word_does_not_hide_valid_neighbours():
    segment = {
        "start": 1.0,
        "end": 3.0,
        "text": "good broken lyric",
        "words": [word("good", 1.1, 1.5), word("broken", 1.6, 1.6), word("lyric", 1.9, 2.5)],
    }

    salvaged = salvage_timed_segment(segment)

    assert [item["text"] for item in salvaged["words"]] == ["good", "lyric"]
    assert salvaged["timing_salvaged"] is True


def test_explicit_instrumental_classification_suppresses_all_lyrics():
    segment = {"start": 1.0, "end": 2.0, "text": "hallucination", "words": [word("hallucination", 1.1, 1.8)]}
    accepted, status = filter_lyric_segments(
        [segment], {"lyric_classification": {"status": "instrumental_or_no_reliable_vocal"}}
    )
    assert accepted == []
    assert "instrumental" in status.lower() or "reliable" in status.lower()


def test_hum_uses_ssli_formant_scheduling_not_local_oscillators(tmp_path):
    album = {"config": {"album": "Album", "artist": "Artist"}}
    track = {
        "title": "Song", "audio": "media/song.flac", "segments": [], "words": [], "note_events": [],
        "detected_key": {"status": "confident", "label": "C major", "display": "C major", "confidence": 1.0,
                         "runner_up": {}, "tonic": "C", "mode": "major"},
        "rhythm": {"meter": {"numerator": 4, "denominator": 4}, "measures": [], "beats": []},
        "pitch_range": {"min_midi": 36, "max_midi": 84}, "status": "instrumental",
    }

    player = build_html(tmp_path, album, [track]).read_text(encoding="utf-8")
    assert "SL.formant.scheduleNotes" in player
    assert "SL?.formant?.cancelSchedule" in player
    assert "timestamped formant scheduling API missing" in player
    assert "createOscillator" not in player
    assert "function scheduleHumNode" not in player
    assert "render();scheduleGuide();if(!audio.paused" not in player
    assert "guideTimers" not in player
    assert "setTimeout(()=>" not in player
    assert "audio.src=t.audio;audio.load();" in player


def test_lyric_timing_bias_controls_phrase_word_and_note_activation(tmp_path):
    album = {"config": {"album": "Album", "artist": "Artist"}}
    track = {
        "title": "Song", "audio": "media/song.flac",
        "segments": [{"start": 1.0, "end": 2.0, "text": "hello", "words": [word("hello", 1.0, 2.0)]}],
        "words": [word("hello", 1.0, 2.0)],
        "note_events": [{"start": 1.0, "end": 2.0, "note": "C4", "midi": 60, "word_index": 0}],
        "detected_key": {"status": "confident", "label": "C major", "display": "C major", "confidence": 1.0,
                         "runner_up": {}, "tonic": "C", "mode": "major"},
        "rhythm": {"meter": {"numerator": 4, "denominator": 4}, "measures": [], "beats": []},
        "pitch_range": {"min_midi": 36, "max_midi": 84}, "status": "accepted",
    }

    player = build_html(tmp_path, album, [track]).read_text(encoding="utf-8")
    assert 'id="lyric-bias" type="range" min="-2000" max="2000"' in player
    assert "lyricTime=time-lyricBias" in player
    assert "activeNoteAt(t,lyricTime)" in player
    assert "lyricTimeline(t,lyricTime)" in player
    assert "lyricTime>=w.start&&lyricTime<effectiveEnd(w)" in player
    assert "next.start-lyricTime" in player
    assert "notationWindow(t,lyricTime)" in player
    assert "drawStaff(t,lyricTime" in player


def test_party_mode_extends_the_canonical_player_without_unsafe_auto_advance(tmp_path):
    album = {"config": {"album": "Album", "artist": "Artist"}}
    track = {
        "title": "Song", "audio": "media/song.flac",
        "segments": [{"start": 1.0, "end": 2.0, "text": "hello", "words": [word("hello", 1.0, 2.0)]}],
        "words": [word("hello", 1.0, 2.0)],
        "note_events": [{"start": 1.0, "end": 2.0, "note": "C4", "midi": 60, "word_index": 0}],
        "detected_key": {"status": "confident", "label": "C major", "display": "C major", "confidence": 1.0,
                         "runner_up": {}, "tonic": "C", "mode": "major"},
        "rhythm": {"meter": {"numerator": 4, "denominator": 4}, "measures": [], "beats": []},
        "pitch_range": {"min_midi": 36, "max_midi": 84}, "status": "accepted",
    }

    player = build_html(tmp_path, album, [track]).read_text(encoding="utf-8")

    assert 'id="party-display"' in player
    assert 'id="operator-shell"' in player
    assert 'id="party-current"' in player and 'id="party-next"' in player
    assert "font-size:clamp(3.5rem,6.8vw,8rem)" in player
    assert "function stageTrack" in player
    assert "function partyStart" in player
    assert "partySessionKey" in player and "localStorage.setItem" in player
    assert "b.onclick=()=>stageTrack(i)" in player
    assert '>Album / Mixer</button>' in player
    assert '>Karaoke View</button>' in player
    assert "function showOperator()" in player
    assert "picker.open=true" in player
    assert "document.querySelector('#party-operator').onclick=showOperator" in player
    assert "if(current+1<tracks.length)load(current+1)" not in player
    assert "new URLSearchParams(location.search).get('mode')==='party'" in player
