from karaokeizer.drum_patterns import label_patterns


def _hit(measure, subdivision, instrument="kick"):
    return {
        "measure": measure,
        "beat": subdivision // 4 + 1,
        "subdivision": subdivision % 4 + 1,
        "instrument": instrument,
    }


def test_repeats_and_near_variants_receive_stable_labels():
    base = (0, 4, 8, 12)
    sequence = {
        "hits": [
            *[_hit(measure, step) for measure in (1, 2, 3, 4) for step in base],
            *[_hit(measure, step) for measure in (5, 6) for step in base],
            _hit(5, 2, "snare"),
            _hit(6, 10, "snare"),
            *[_hit(measure, step, "snare") for measure in (7, 8) for step in base],
        ],
        "sections": [{"label": "Verse 1", "start_measure": 1, "end_measure": 8, "start_time": 0.0, "end_time": 16.0}],
        "meter": {"numerator": 4, "denominator": 4},
        "grid": {"phase_seconds": 0.0, "subdivision_seconds": 0.125},
    }
    patterns = label_patterns(sequence)
    assert [row["label"] for row in patterns] == ["Pattern A", "Pattern A", "Pattern A\u2032", "Pattern B"]
    assert patterns[2]["similarity_to_base"] >= 0.65
