import json
from pathlib import Path

import pytest
from karaokeizer.ssli_drum_kit import SCHEMA, validate_mapping


def test_mapping_requires_every_player_sample():
    document = {"schema": SCHEMA, "samples": {}}
    with pytest.raises(ValueError, match="lacks samples"):
        validate_mapping(document)


def test_example_mapping_is_valid():
    document = json.loads(Path("examples/ssli-percussion-lab-kit.json").read_text(encoding="utf-8"))
    assert validate_mapping(document)["id"] == "ssli-lab"
