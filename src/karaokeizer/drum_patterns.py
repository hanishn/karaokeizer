"""Label repeating two-measure drum patterns and their near variants."""

from __future__ import annotations

import string

import numpy as np

from .drum_sections import INSTRUMENTS

BASE_SIMILARITY = 0.65
VARIANT_SIMILARITY = 0.90
PATTERN_MEASURES = 2


def _letter(index: int) -> str:
    """Return spreadsheet-style pattern names: A..Z, AA..AZ, BA..."""
    result = ""
    while True:
        index, remainder = divmod(index, 26)
        result = string.ascii_uppercase[remainder] + result
        if index == 0:
            return result
        index -= 1


def _prime(index: int) -> str:
    return "" if index == 0 else "\u2032" * index


def _pattern_vector(sequence: dict, start_measure: int, end_measure: int) -> np.ndarray:
    """Build a noise-tolerant two-bar fingerprint at beat resolution."""
    instrument_index = {name: index for index, name in enumerate(INSTRUMENTS)}
    width = PATTERN_MEASURES * 4
    vector = np.zeros(len(INSTRUMENTS) * width, dtype=np.float64)
    for hit in sequence["hits"]:
        measure = int(hit["measure"])
        instrument = instrument_index.get(hit["instrument"])
        if not start_measure <= measure <= end_measure or instrument is None:
            continue
        local_beat = (measure - start_measure) * 4 + int(hit["beat"]) - 1
        vector[instrument * width + local_beat] += 1
    # Duplicate transient detections should not invent a new musical pattern.
    vector = np.minimum(vector, 2)
    return vector / max(np.linalg.norm(vector), 1e-12)


def label_patterns(sequence: dict) -> list[dict]:
    """Assign section-local base letters and stable prime-marked variants."""
    unit = sequence["grid"]["subdivision_seconds"]
    measure_seconds = sequence["meter"]["numerator"] * 4 * unit
    phase = sequence["grid"]["phase_seconds"]
    results: list[dict] = []

    for section in sequence["sections"]:
        bases: list[dict] = []
        for start_measure in range(section["start_measure"], section["end_measure"] + 1, PATTERN_MEASURES):
            end_measure = min(start_measure + PATTERN_MEASURES - 1, section["end_measure"])
            vector = _pattern_vector(sequence, start_measure, end_measure)
            if not np.any(vector):
                name, base_name, variant, similarity = "Rest", "Rest", 0, 1.0
            else:
                base_scores = [float(vector @ base["prototype"]) for base in bases]
                if not base_scores or max(base_scores) < BASE_SIMILARITY:
                    base_name = _letter(len(bases))
                    bases.append({"prototype": vector.copy(), "variants": [vector.copy()]})
                    variant, similarity = 0, 1.0
                else:
                    base_index = int(np.argmax(base_scores))
                    base_name = _letter(base_index)
                    base = bases[base_index]
                    variant_scores = [float(vector @ candidate) for candidate in base["variants"]]
                    similarity = base_scores[base_index]
                    if max(variant_scores) >= VARIANT_SIMILARITY:
                        variant = int(np.argmax(variant_scores))
                    else:
                        variant = len(base["variants"])
                        base["variants"].append(vector.copy())
                name = f"Pattern {base_name}{_prime(variant)}"
            start = phase + (start_measure - 1) * measure_seconds
            results.append(
                {
                    "section": section["label"],
                    "start_measure": start_measure,
                    "end_measure": end_measure,
                    "label": name,
                    "base_pattern": base_name,
                    "variant": variant,
                    "similarity_to_base": round(similarity, 4),
                    "start_time": round(start, 6),
                    "end_time": round(
                        min(start + (end_measure - start_measure + 1) * measure_seconds, section["end_time"]), 6
                    ),
                }
            )
    return results
