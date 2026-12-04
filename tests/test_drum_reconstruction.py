import numpy as np
import soundfile as sf
from karaokeizer.drum_reconstruction import PARTS, build_residual


def test_residual_reconstructs_original(tmp_path):
    sample_rate = 8_000
    rng = np.random.default_rng(4)
    parts = [rng.normal(0, 0.01, (4_000, 2)).astype(np.float32) for _ in PARTS]
    original = np.sum(parts, axis=0) + rng.normal(0, 0.005, (4_000, 2))
    original_path = tmp_path / "drums.wav"
    sf.write(original_path, original, sample_rate, subtype="FLOAT")
    for name, audio in zip(PARTS, parts, strict=True):
        sf.write(tmp_path / f"{name}.wav", audio, sample_rate, subtype="FLOAT")
    report = build_residual(original_path, tmp_path)
    assert report["verification"]["pass"]
    assert report["verification"]["relative_rms_error"] < 1e-7
