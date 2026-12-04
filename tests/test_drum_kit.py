import json

import soundfile as sf
from karaokeizer.drum_kit import generate_kit


def test_generated_kits_are_complete_distinct_and_audible(tmp_path):
    hashes = set()
    for preset in ("808", "909", "707", "neutral"):
        root = tmp_path / preset
        manifest = json.loads(generate_kit(root, preset).read_text(encoding="utf-8"))
        assert manifest["id"] == preset
        assert "no sampled" in manifest["provenance"].lower()
        assert {"kick", "snare", "hi_hat_closed", "hi_hat_open", "tom_low", "tom_mid", "tom_high"} <= set(
            manifest["samples"]
        )
        hashes.add(manifest["samples"]["kick"]["sha256"])
        for row in manifest["samples"].values():
            audio, sample_rate = sf.read(root / row["file"])
            assert sample_rate == 44_100
            assert abs(audio).max() > 0.1
    assert len(hashes) == 4
