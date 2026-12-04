"""Infer provisional song sections from recurring drum-pattern phrases."""

from __future__ import annotations

from collections import defaultdict

import numpy as np

INSTRUMENTS = (
    "kick",
    "snare",
    "hi_hat_closed",
    "hi_hat_open",
    "tom_low",
    "tom_mid",
    "tom_high",
    "ride",
    "crash",
)


def _phrase_features(sequence: dict, phrase_measures: int) -> tuple[np.ndarray, int]:
    """Return normalized rhythmic fingerprints for fixed-length measure phrases."""
    hits = sequence["hits"]
    last_measure = max((int(hit["measure"]) for hit in hits), default=1)
    phrase_count = max(1, (last_measure + phrase_measures - 1) // phrase_measures)
    instrument_index = {name: index for index, name in enumerate(INSTRUMENTS)}
    # Instrument × beat-position occupancy plus per-instrument density.
    features = np.zeros((phrase_count, len(INSTRUMENTS) * 16 + len(INSTRUMENTS)), dtype=np.float64)
    for hit in hits:
        instrument = instrument_index.get(hit["instrument"])
        if instrument is None:
            continue
        measure = max(1, int(hit["measure"]))
        phrase = min((measure - 1) // phrase_measures, phrase_count - 1)
        subdivision = (int(hit["beat"]) - 1) * 4 + int(hit["subdivision"]) - 1
        # Fold all measures in a phrase onto a common 16th-note pattern.
        features[phrase, instrument * 16 + subdivision] += 1 / phrase_measures
        features[phrase, len(INSTRUMENTS) * 16 + instrument] += 1
    norms = np.linalg.norm(features, axis=1, keepdims=True)
    return features / np.maximum(norms, 1e-12), last_measure


def _cluster(features: np.ndarray, threshold: float = 0.72) -> list[int]:
    """Online deterministic cosine clustering, retaining section recurrence."""
    centroids: list[np.ndarray] = []
    members: list[int] = []
    labels: list[int] = []
    for feature in features:
        similarities = [float(feature @ centroid) for centroid in centroids]
        if similarities and max(similarities) >= threshold:
            label = int(np.argmax(similarities))
            members[label] += 1
            centroids[label] += (feature - centroids[label]) / members[label]
            centroids[label] /= max(np.linalg.norm(centroids[label]), 1e-12)
        else:
            label = len(centroids)
            centroids.append(feature.copy())
            members.append(1)
        labels.append(label)
    return labels


def infer_sections(sequence: dict, *, phrase_measures: int = 4) -> list[dict]:
    """Infer editable, explicitly provisional structural labels.

    Labels describe recurrence and energy in the drum arrangement. They are not
    asserted as ground-truth songwriting annotations.
    """
    features, last_measure = _phrase_features(sequence, phrase_measures)
    labels = _cluster(features)
    runs: list[dict] = []
    for phrase, cluster in enumerate(labels):
        start_measure = phrase * phrase_measures + 1
        end_measure = min(last_measure, start_measure + phrase_measures - 1)
        if runs and runs[-1]["cluster"] == cluster:
            runs[-1]["end_measure"] = end_measure
        else:
            runs.append({"cluster": cluster, "start_measure": start_measure, "end_measure": end_measure})

    cluster_runs: dict[int, list[int]] = defaultdict(list)
    cluster_energy: dict[int, list[float]] = defaultdict(list)
    for index, run in enumerate(runs):
        cluster_runs[run["cluster"]].append(index)
        first_phrase = (run["start_measure"] - 1) // phrase_measures
        final_phrase = (run["end_measure"] - 1) // phrase_measures
        cluster_energy[run["cluster"]].extend(
            float(np.count_nonzero(features[phrase])) for phrase in range(first_phrase, final_phrase + 1)
        )

    recurring = [cluster for cluster, indices in cluster_runs.items() if len(indices) >= 2]
    chorus_cluster = (
        max(recurring, key=lambda cluster: (np.mean(cluster_energy[cluster]), len(cluster_runs[cluster])))
        if recurring
        else None
    )
    verse_candidates = [cluster for cluster in recurring if cluster != chorus_cluster]
    verse_cluster = (
        max(
            verse_candidates,
            key=lambda cluster: sum(
                runs[i]["end_measure"] - runs[i]["start_measure"] + 1 for i in cluster_runs[cluster]
            ),
        )
        if verse_candidates
        else None
    )

    for index, run in enumerate(runs):
        measures = run["end_measure"] - run["start_measure"] + 1
        cluster = run.pop("cluster")
        if index == 0:
            label = "Intro"
        elif index == len(runs) - 1:
            label = "Outro"
        elif cluster == chorus_cluster:
            label = "Chorus"
        elif cluster == verse_cluster:
            label = "Verse"
        elif index + 1 < len(runs) and runs[index + 1].get("cluster") == chorus_cluster and measures <= 8:
            label = "Pre-chorus"
        elif measures <= 4:
            label = "Transition"
        elif np.mean(cluster_energy[cluster]) < np.median([np.mean(values) for values in cluster_energy.values()]):
            label = "Breakdown"
        else:
            label = "Bridge"
        run.update(
            {
                "label": label,
                "confidence": "provisional",
                "start_time": round(
                    sequence["grid"]["phase_seconds"]
                    + (run["start_measure"] - 1)
                    * sequence["meter"]["numerator"]
                    * 4
                    * sequence["grid"]["subdivision_seconds"],
                    6,
                ),
                "end_time": round(
                    sequence["grid"]["phase_seconds"]
                    + run["end_measure"] * sequence["meter"]["numerator"] * 4 * sequence["grid"]["subdivision_seconds"],
                    6,
                ),
            }
        )
    return runs


def validate_sections(sections: list[dict]) -> list[dict]:
    """Validate an edited section sidecar before it reaches the player."""
    if not sections:
        raise ValueError("section map must contain at least one section")
    required = {"label", "start_measure", "end_measure", "start_time", "end_time"}
    for index, section in enumerate(sections):
        missing = required - section.keys()
        if missing:
            raise ValueError(f"section {index + 1} missing fields: {sorted(missing)}")
        if section["start_measure"] > section["end_measure"] or section["start_time"] >= section["end_time"]:
            raise ValueError(f"section {index + 1} has an invalid range")
        if index and (
            sections[index - 1]["end_measure"] + 1 != section["start_measure"]
            or abs(sections[index - 1]["end_time"] - section["start_time"]) > 0.02
        ):
            raise ValueError(f"section {index + 1} is not contiguous with its predecessor")
    return sections
