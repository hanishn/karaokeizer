import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cleanroom_policy_declares_independent_models_and_bounded_cycles():
    policy = json.loads((ROOT / "config" / "cleanroom-policy.json").read_text(encoding="utf-8"))
    assert policy["schema"] == "karaokeizer-cleanroom-policy/v1"
    assert len(set(policy["candidate_models"])) >= 2
    assert policy["escalation_model"] not in set(policy["candidate_models"])
    assert 1 <= policy["maximum_cycles"] <= 10
    assert policy["minimum_independent_support"] >= 2
    assert policy["draft_backend"] == "faster-whisper"
    assert policy["draft_model"].endswith("large-v3")
    assert len(policy["draft_model_revision"]) == 40
    assert policy["draft_condition_on_previous_text"] is False
    assert policy["draft_vad_filter"] is False
    assert policy["terminal_ctc_model"] == "wav2vec2-asr-base-960h"


def test_cleanroom_driver_is_album_generic_and_contains_fail_closed_stages():
    script = (ROOT / "scripts" / "cleanroom-album.ps1").read_text(encoding="utf-8")
    assert "Heroes" not in script
    assert "Days of Thunder" not in script
    required_modules = {
        "karaokeizer.instrumental_album_pipeline",
        "karaokeizer.transcribe_karaoke_vocals",
        "karaokeizer.sanitize_audio_truth_transcripts",
        "karaokeizer.build_karaoke_coverage_ledger",
        "karaokeizer.audio_truth",
        "karaokeizer.run_audio_truth_queue",
        "karaokeizer.adjudicate_audio_truth_queue",
        "karaokeizer.build_audio_truth_escalation",
        "karaokeizer.reconcile_audio_truth_models",
        "karaokeizer.build_audio_truth_remediation",
        "karaokeizer.apply_audio_truth_remediation",
        "karaokeizer.audit_karaoke_transcripts",
        "karaokeizer.run_ctc_audio_truth_queue",
        "karaokeizer.build_terminal_audio_truth_ledger",
    }
    assert required_modules <= set(script.split("'"))
    assert "blocked_no_progress" in script
    assert "blocked_maximum_cycles" in script
    assert "Clean-room resume identity does not match" in script
    assert "--resume" in script
    assert "$saved.PSObject.Properties.Remove('blocker')" not in script
    assert "--no-condition-on-previous-text" in script
    assert "--vad-filter" in script
    assert "$haveResumeDraft" in script
    assert script.index("if (-not $haveResumeDraft)") < script.index("Invoke-Python $draftArguments")
    assert "blocked_terminal_audio_truth" in script


def test_blocked_cycle_recovery_reuses_frozen_evidence_only():
    script = (ROOT / "scripts" / "resume_blocked_cleanroom_cycle.ps1").read_text(encoding="utf-8")
    assert "karaokeizer.build_audio_truth_remediation" in script
    assert "karaokeizer.apply_audio_truth_remediation" in script
    assert "karaokeizer.audit_karaoke_transcripts" in script
    assert "run_audio_truth_queue" not in script
    assert "transcribe" not in script.casefold()
    assert "blocked_no_progress" in script
