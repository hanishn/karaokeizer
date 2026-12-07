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
    assert policy["lyric_timing_model"] == "wav2vec2-asr-base-960h"
    assert policy["lyric_consensus_minimum_probability"] >= 0.55
    assert policy["official_lyrics_maximum_edit_distance"] <= 0.65
    assert policy["minimum_source_lyrics_token_coverage"] >= 0.5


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
        "karaokeizer.prepare_cleanroom_lyrics",
        "karaokeizer.finish_cleanroom_interface",
    }
    assert required_modules <= set(script.split("'"))
    assert "blocked_no_progress" in script
    assert "blocked_maximum_cycles" in script
    assert "Clean-room resume identity does not match" in script
    assert "--resume" in script
    assert "$saved.PSObject.Properties.Remove('blocker')" not in script
    assert "--no-condition-on-previous-text" in script
    assert "--vad-filter" in script
    assert "$coverCandidates.Count -ne 1" in script
    assert "@('.jpg', '.jpeg', '.png', '.webp')" in script
    assert "cover = $coverFile" in script
    assert "cover = 'cover.jpg'" not in script
    assert "$haveResumeDraft" in script
    assert script.index("if (-not $haveResumeDraft)") < script.index("Invoke-Python $draftArguments")
    assert "if (-not ($Resume -and (Test-Path -LiteralPath $coverage)))" in script
    assert "Coverage ledgers are immutable checkpoint inputs" in script
    assert "function Invoke-PythonArtifact" in script
    assert "Evidence artifacts become immutable resume inputs" in script
    assert script.count("'--rebind-matching-checkpoints'") == 3
    for artifact in (
        "$truth",
        "$queue",
        "$adjudication",
        "$escalationQueue",
        "$reconciled",
        "$proposalsFirst",
        "$reviewQueue",
        "$proposals",
        "$ctcQueue",
        "$ctcReviewQueue",
    ):
        assert f"Invoke-PythonArtifact -Path {artifact}" in script
    assert "'--all-regions'" in script
    assert "blocked_terminal_audio_truth" in script
    assert "[Parameter(Mandatory = $true)][string]$SsliRoot" in script
    assert "[Parameter(Mandatory = $true)][string]$DrumPython" in script
    assert "[Parameter(Mandatory = $true)][string]$Drumscript" in script
    assert "full_interface_ready_for_validation" in script
    assert "$resumeFullInterfaceOnly = $false" in script
    assert "if (-not $resumeFullInterfaceOnly)" in script
    assert "'blocked_full_interface'" in script
    assert "tools\\monitor_cleanroom_timings.py" in script
    assert "timing_monitor_pid" in script
    assert "[ValidateSet('auto', 'lrclib')][string]$LyricsProvider = 'auto'" in script
    assert "'--lyrics-provider', $LyricsProvider" in script
    assert "blocked_lyric_preparation" in script
    assert script.index("final_transcripts") < script.index("karaokeizer.finish_cleanroom_interface")
    assert script.index("karaokeizer.prepare_cleanroom_lyrics") < script.index("karaokeizer.finish_cleanroom_interface")


def test_full_interface_policy_requires_every_track_and_established_workspaces():
    policy = json.loads((ROOT / "config" / "full-interface-policy.json").read_text(encoding="utf-8"))
    assert policy["schema"] == "karaokeizer-full-interface-policy/v1"
    assert policy["multistem_model"] == "htdemucs_6s"
    assert policy["bass_scope"] == policy["drum_scope"] == "all_tracks"
    assert set(policy["required_stems"]) == {"vocals", "drums", "bass", "guitar", "piano", "other"}
    assert set(policy["required_workspaces"]) == {"karaoke", "drums", "bass", "mix"}
    assert set(policy["drum_kit_presets"]) == {"707", "808", "909", "neutral"}


def test_blocked_cycle_recovery_reuses_frozen_evidence_only():
    script = (ROOT / "scripts" / "resume_blocked_cleanroom_cycle.ps1").read_text(encoding="utf-8")
    assert "karaokeizer.build_audio_truth_remediation" in script
    assert "karaokeizer.apply_audio_truth_remediation" in script
    assert "karaokeizer.audit_karaoke_transcripts" in script
    assert "run_audio_truth_queue" not in script
    assert "transcribe" not in script.casefold()
    assert "blocked_no_progress" in script
