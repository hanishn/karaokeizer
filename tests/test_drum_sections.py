import pytest
from karaokeizer.drum_sections import infer_sections, validate_sections


def _sequence(patterns):
    hits = []
    for measure, pattern in enumerate(patterns, 1):
        for instrument, subdivisions in pattern.items():
            for subdivision in subdivisions:
                hits.append(
                    {
                        "measure": measure,
                        "beat": subdivision // 4 + 1,
                        "subdivision": subdivision % 4 + 1,
                        "instrument": instrument,
                    }
                )
    return {
        "hits": hits,
        "grid": {"phase_seconds": 0.0, "subdivision_seconds": 0.125},
        "meter": {"numerator": 4, "denominator": 4},
    }


def test_sections_have_contiguous_measure_and_time_boundaries():
    verse = {"kick": [0, 8], "snare": [4, 12], "hi_hat_closed": list(range(0, 16, 2))}
    chorus = {"kick": [0, 6, 8, 14], "snare": [4, 12], "hi_hat_open": list(range(16))}
    patterns = [verse] * 8 + [chorus] * 8 + [verse] * 8 + [chorus] * 8
    sections = infer_sections(_sequence(patterns))
    assert sections[0]["label"] == "Intro"
    assert sections[-1]["label"] == "Outro"
    assert any(section["label"] == "Chorus" for section in sections)
    assert all(
        left["end_measure"] + 1 == right["start_measure"] for left, right in zip(sections, sections[1:], strict=False)
    )
    assert all(section["start_time"] < section["end_time"] for section in sections)


def test_reviewed_sections_must_be_contiguous():
    sections = [
        {"label": "Intro", "start_measure": 1, "end_measure": 4, "start_time": 0.0, "end_time": 8.0},
        {"label": "Verse", "start_measure": 6, "end_measure": 8, "start_time": 8.0, "end_time": 16.0},
    ]
    with pytest.raises(ValueError, match="not contiguous"):
        validate_sections(sections)
