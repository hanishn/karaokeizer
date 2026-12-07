param(
    [Parameter(Mandatory = $true)][string]$SourceAlbum,
    [Parameter(Mandatory = $true)][string]$WorkDirectory,
    [Parameter(Mandatory = $true)][string]$OutputDirectory,
    [Parameter(Mandatory = $true)][string]$Artist,
    [Parameter(Mandatory = $true)][string]$Album,
    [Parameter(Mandatory = $true)][string]$Python,
    [string]$Policy = '',
    [string]$FullInterfacePolicy = '',
    [string]$OfficialLyricsManifest = '',
    [ValidateSet('auto', 'lrclib')][string]$LyricsProvider = 'auto',
    [Parameter(Mandatory = $true)][string]$SsliRoot,
    [Parameter(Mandatory = $true)][string]$DrumPython,
    [Parameter(Mandatory = $true)][string]$Drumscript,
    [ValidateSet('auto', 'cpu', 'cuda')][string]$FullInterfaceDevice = 'auto',
    [switch]$Resume
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Policy = if ($Policy) { $Policy } else { Join-Path $projectRoot 'config\cleanroom-policy.json' }
$FullInterfacePolicy = if ($FullInterfacePolicy) { $FullInterfacePolicy } else { Join-Path $projectRoot 'config\full-interface-policy.json' }
$env:PYTHONPATH = Join-Path $projectRoot 'src'
$sourceRoot = (Resolve-Path -LiteralPath $SourceAlbum).Path
$policyPath = (Resolve-Path -LiteralPath $Policy).Path
$fullInterfacePolicyPath = (Resolve-Path -LiteralPath $FullInterfacePolicy).Path
$rules = Get-Content -LiteralPath $policyPath -Raw | ConvertFrom-Json

if ($rules.schema -ne 'karaokeizer-cleanroom-policy/v1') {
    throw "Unsupported clean-room policy schema: $($rules.schema)"
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python executable not found: $Python"
}
if (-not (Test-Path -LiteralPath $DrumPython -PathType Leaf)) {
    throw "Drum Python executable not found: $DrumPython"
}
if (-not (Test-Path -LiteralPath $Drumscript -PathType Leaf)) {
    throw "DrumScript executable not found: $Drumscript"
}
if (-not (Test-Path -LiteralPath $SsliRoot -PathType Container)) {
    throw "Super Synth Lab root not found: $SsliRoot"
}
foreach ($target in @($WorkDirectory, $OutputDirectory)) {
    if (Test-Path -LiteralPath $target) {
        $items = @(Get-ChildItem -LiteralPath $target -Force)
        if ($items.Count -gt 0 -and -not $Resume) {
            throw "Clean-room target is not empty: $target. Use a fresh directory or explicit -Resume."
        }
    } else {
        New-Item -ItemType Directory -Path $target | Out-Null
    }
}
$workRoot = (Resolve-Path -LiteralPath $WorkDirectory).Path
$outputRoot = (Resolve-Path -LiteralPath $OutputDirectory).Path
$statePath = Join-Path $workRoot 'cleanroom-state.json'
$coverCandidates = @(
    Get-ChildItem -LiteralPath $sourceRoot -File |
        Where-Object {
            $_.BaseName -ieq 'cover' -and
            $_.Extension.ToLowerInvariant() -in @('.jpg', '.jpeg', '.png', '.webp')
        }
)
if ($coverCandidates.Count -ne 1) {
    throw "Expected exactly one cover image named cover.jpg/jpeg/png/webp; found $($coverCandidates.Count)."
}
$coverFile = $coverCandidates[0].Name

function Write-JsonAtomic([string]$Path, [object]$Value) {
    $temporary = "$Path.tmp"
    $json = $Value | ConvertTo-Json -Depth 20
    [IO.File]::WriteAllText($temporary, $json + [Environment]::NewLine, (New-Object Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}

function Invoke-Python([string[]]$Arguments, [int[]]$AllowedExitCodes = @(0)) {
    Write-Host ('+ ' + $Python + ' ' + ($Arguments -join ' '))
    & $Python @Arguments
    if ($LASTEXITCODE -notin $AllowedExitCodes) {
        throw "Python stage failed with exit ${LASTEXITCODE}: $($Arguments -join ' ')"
    }
}

function Invoke-PythonArtifact(
    [string]$Path,
    [string[]]$Arguments,
    [int[]]$AllowedExitCodes = @(0)
) {
    # Evidence artifacts become immutable resume inputs as soon as they are
    # materialized. Rebuilding timestamped ledgers or queues changes their
    # hashes and invalidates otherwise valid downstream job checkpoints.
    if ($Resume -and (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Write-Host ("= verified materialized artifact exists: $Path")
        return
    }
    Invoke-Python $Arguments $AllowedExitCodes
}

$albumConfigPath = Join-Path $workRoot 'album-config.json'
$albumConfig = [ordered]@{
    artist = $Artist
    album = $Album
    source_dir = $sourceRoot
    output_dir = $outputRoot
    work_dir = (Join-Path $workRoot 'stems')
    source_glob = [string]$rules.source_glob
    track_regex = [string]$rules.track_regex
    cover = $coverFile
    demucs_model = [string]$rules.demucs_model
    album_suffix = ' (Instrumental)'
    year = ''
    genre = ''
}
Write-JsonAtomic $albumConfigPath $albumConfig

$resumeFullInterfaceOnly = $false
$state = if ($Resume -and (Test-Path -LiteralPath $statePath)) {
    $saved = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if ($saved.schema -ne 'karaokeizer-cleanroom-run/v1' -or
        $saved.source_album -ne $sourceRoot -or
        $saved.output_directory -ne $outputRoot -or
        $saved.policy_sha256 -ne (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash.ToLowerInvariant()) {
        throw 'Clean-room resume identity does not match source, output, or policy.'
    }
    if ($saved.status -eq 'blocked_lyric_preparation') {
        $saved.status = 'audio_truth_passed'
        $saved.stage = 'lyric_preparation'
        $saved.blocker = $null
        $resumeFullInterfaceOnly = $true
    } elseif ($saved.status -in @('audio_truth_passed', 'full_interface_building', 'blocked_full_interface', 'full_interface_ready_for_validation')) {
        $resumeFullInterfaceOnly = $true
    } else {
        $saved.status = 'running'
        $saved.stage = 'album_pipeline'
        if ($saved.PSObject.Properties['blocker']) { $saved.blocker = $null }
    }
    $saved
} else {
    [ordered]@{
        schema = 'karaokeizer-cleanroom-run/v1'
        source_album = $sourceRoot
        work_directory = $workRoot
        output_directory = $outputRoot
        artist = $Artist
        album = $Album
        policy = $policyPath
        policy_sha256 = (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash.ToLowerInvariant()
        status = 'running'
        stage = 'album_pipeline'
        blocker = $null
        cycles = @()
    }
}
Write-JsonAtomic $statePath $state

if (-not $resumeFullInterfaceOnly) {
$timingMonitorScript = Join-Path $projectRoot 'tools\monitor_cleanroom_timings.py'
$monitorRunning = $false
if ($state.PSObject.Properties['timing_monitor_pid'] -and $state.timing_monitor_pid) {
    $monitorRunning = $null -ne (Get-Process -Id ([int]$state.timing_monitor_pid) -ErrorAction SilentlyContinue)
}
if (-not $monitorRunning) {
    $timingMonitor = Start-Process -FilePath $Python -ArgumentList @(
        ('"' + $timingMonitorScript + '"'),
        '--work', ('"' + $workRoot + '"'),
        '--output', ('"' + $outputRoot + '"'),
        '--interval', '2'
    ) -WindowStyle Hidden -PassThru
    $state | Add-Member -NotePropertyName timing_monitor_pid -NotePropertyValue $timingMonitor.Id -Force
    Write-JsonAtomic $statePath $state
}
Invoke-Python @(
    '-m', 'karaokeizer.instrumental_album_pipeline', 'all',
    '--config', $albumConfigPath,
    '--python', $Python
)

$manifest = Join-Path $outputRoot 'pipeline-manifest.json'
$stemRoot = Join-Path $workRoot 'stems'
$draftRaw = Join-Path $workRoot 'draft-raw'
$draftSanitized = Join-Path $workRoot 'draft-sanitized'
$state.stage = 'draft_transcription'
Write-JsonAtomic $statePath $state
$draftArguments = @(
    '-m', 'karaokeizer.transcribe_karaoke_vocals',
    '--album-manifest', $manifest,
    '--stem-root', $stemRoot,
    '--output-dir', $draftRaw,
    '--model', [string]$rules.draft_model,
    '--backend', [string]$rules.draft_backend,
    '--device', 'cpu',
    '--compute-type', [string]$rules.draft_compute_type,
    '--beam-size', [string]$rules.beam_size
)
if ($rules.draft_model_revision) { $draftArguments += @('--model-revision', [string]$rules.draft_model_revision) }
if ([bool]$rules.draft_condition_on_previous_text) {
    $draftArguments += '--condition-on-previous-text'
} else {
    $draftArguments += '--no-condition-on-previous-text'
}
if ([bool]$rules.draft_vad_filter) { $draftArguments += '--vad-filter' } else { $draftArguments += '--no-vad-filter' }
$haveResumeDraft = $Resume -and (Test-Path -LiteralPath $draftSanitized) -and
    @(Get-ChildItem -LiteralPath $draftSanitized -Filter '*.whisper.json' -File).Count -gt 0
if (-not $haveResumeDraft) {
    Invoke-Python $draftArguments
}
if ($haveResumeDraft) {
    Invoke-Python @(
        '-m', 'karaokeizer.audit_karaoke_transcripts',
        $draftSanitized,
        '--output', (Join-Path $draftSanitized 'resume-audit.json'),
        '--strict'
    )
} else {
    Invoke-Python @(
        '-m', 'karaokeizer.sanitize_audio_truth_transcripts',
        '--transcripts', $draftRaw,
        '--output-dir', $draftSanitized
    )
}

$currentTranscripts = $draftSanitized
$previousRegionCount = -1
for ($cycle = 1; $cycle -le [int]$rules.maximum_cycles; $cycle++) {
    $cycleRoot = Join-Path $workRoot ("cycle-{0:d2}" -f $cycle)
    New-Item -ItemType Directory -Path $cycleRoot -Force | Out-Null
    $coverage = Join-Path $cycleRoot 'coverage.json'
    $completedCandidate = Join-Path $cycleRoot 'candidate-next'
    $completedAudit = Join-Path $cycleRoot 'transcript-audit.json'
    $completedTerminalCoverage = Join-Path $cycleRoot 'terminal-coverage.json'
    if ($Resume -and (Test-Path -LiteralPath $completedTerminalCoverage)) {
        $terminalDocument = Get-Content -LiteralPath $completedTerminalCoverage -Raw | ConvertFrom-Json
        $state | Add-Member -NotePropertyName terminal_coverage -NotePropertyValue $completedTerminalCoverage -Force
        if ($terminalDocument.pass) {
            $state.status = 'audio_truth_passed'
            $state.stage = "cycle-$cycle-terminal-complete"
            $state.blocker = $null
        } else {
            $state.status = 'blocked_terminal_audio_truth'
            $state.stage = "cycle-$cycle-terminal"
            $state.blocker = 'Cross-architecture terminal audio-truth ledger remains unresolved.'
        }
        Write-JsonAtomic $statePath $state
        break
    }
    if ($Resume -and (Test-Path -LiteralPath $completedCandidate) -and
        (Test-Path -LiteralPath $completedAudit)) {
        $auditDocument = Get-Content -LiteralPath $completedAudit -Raw | ConvertFrom-Json
        if (-not $auditDocument.pass) {
            throw "Completed cycle $cycle has a failing transcript audit."
        }
        $coverageDocument = Get-Content -LiteralPath $coverage -Raw | ConvertFrom-Json
        $previousRegionCount = @($coverageDocument.tracks | ForEach-Object { $_.remediation_regions }).Count
        $currentTranscripts = $completedCandidate
        continue
    }
    $state.stage = "cycle-$cycle-coverage"
    Write-JsonAtomic $statePath $state
    # Coverage ledgers are immutable checkpoint inputs. Regenerating one on
    # resume changes its created_utc value and therefore its content hash,
    # needlessly invalidating every downstream ASR checkpoint.
    if (-not ($Resume -and (Test-Path -LiteralPath $coverage))) {
        Invoke-Python @(
            '-m', 'karaokeizer.build_karaoke_coverage_ledger',
            '--album-manifest', $manifest,
            '--stem-root', $stemRoot,
            '--transcripts', $currentTranscripts,
            '--padding', [string]$rules.coverage_padding_seconds,
            '--output', $coverage
        )
    }
    $coverageDocument = Get-Content -LiteralPath $coverage -Raw | ConvertFrom-Json
    $regionCount = @($coverageDocument.tracks | ForEach-Object { $_.remediation_regions }).Count
    if ($coverageDocument.pass) {
        $state.status = 'audio_truth_passed'
        $state.stage = "cycle-$cycle-complete"
        Write-JsonAtomic $statePath $state
        break
    }
    if ($regionCount -eq $previousRegionCount) {
        $state.status = 'blocked_no_progress'
        $state.stage = "cycle-$cycle-coverage"
        $state.blocker = "Unresolved acoustic region count did not decrease: $regionCount"
        Write-JsonAtomic $statePath $state
        throw $state.blocker
    }
    $previousRegionCount = $regionCount

    $candidateDirectories = @()
    foreach ($model in @($rules.candidate_models)) {
        $safeModel = ([string]$model).Replace('.', '-')
        $candidate = Join-Path $cycleRoot "candidate-$safeModel"
        $candidateSummary = Join-Path $candidate 'remediation-summary.json'
        $candidateComplete = $false
        if ($Resume -and (Test-Path -LiteralPath $candidateSummary)) {
            $summaryDocument = Get-Content -LiteralPath $candidateSummary -Raw | ConvertFrom-Json
            $coverageHash = (Get-FileHash -LiteralPath $coverage -Algorithm SHA256).Hash.ToLowerInvariant()
            $manifestCount = @((Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json).tracks).Count
            $candidateComplete = (
                $summaryDocument.model -eq [string]$model -and
                $summaryDocument.source_ledger_sha256 -eq $coverageHash -and
                @(Get-ChildItem -LiteralPath $candidate -Filter '*.whisper.json' -File).Count -eq $manifestCount
            )
        }
        if (-not $candidateComplete) {
            $candidateArguments = @(
                '-m', 'karaokeizer.remediate_karaoke_regions',
                '--album-manifest', $manifest,
                '--stem-root', $stemRoot,
                '--transcripts', $currentTranscripts,
                '--qa-ledger', $coverage,
                '--output-dir', $candidate,
                '--model', [string]$model,
                '--beam-size', [string]$rules.beam_size
            )
            if ($Resume) { $candidateArguments += '--resume' }
            Invoke-Python $candidateArguments
        }
        $candidateDirectories += $candidate
    }

    $truth = Join-Path $cycleRoot 'audio-truth.json'
    $truthArguments = @(
        '-m', 'karaokeizer.audio_truth',
        '--coverage-ledger', $coverage,
        '--transcripts', $currentTranscripts,
        '--minimum-support', [string]$rules.minimum_independent_support,
        '--max-disagreement', [string]$rules.maximum_lexical_disagreement,
        '--output', $truth
    )
    foreach ($candidate in $candidateDirectories) {
        $truthArguments += @('--candidate-dir', $candidate)
    }
    Invoke-PythonArtifact -Path $truth -Arguments $truthArguments -AllowedExitCodes @(0, 1)

    $queue = Join-Path $cycleRoot 'targeted-queue.json'
    $results = Join-Path $cycleRoot 'targeted-results'
    $models = (@($rules.candidate_models) -join ',')
    Invoke-PythonArtifact -Path $queue -Arguments @(
        '-m', 'karaokeizer.build_audio_truth_queue',
        '--audio-truth-ledger', $truth,
        '--album-manifest', $manifest,
        '--stem-root', $stemRoot,
        '--models', $models,
        '--output', $queue
    )
    Invoke-Python @(
        '-m', 'karaokeizer.run_audio_truth_queue',
        '--queue', $queue,
        '--output-dir', $results,
        '--resume',
        '--rebind-matching-checkpoints'
    )

    $adjudication = Join-Path $cycleRoot 'adjudication.json'
    Invoke-PythonArtifact -Path $adjudication -Arguments @(
        '-m', 'karaokeizer.adjudicate_audio_truth_queue',
        '--queue', $queue,
        '--results-dir', $results,
        '--audio-truth-ledger', $truth,
        '--output', $adjudication
    ) -AllowedExitCodes @(0, 1)

    $escalationQueue = Join-Path $cycleRoot 'escalation-queue.json'
    $escalationResults = Join-Path $cycleRoot 'escalation-results'
    Invoke-PythonArtifact -Path $escalationQueue -Arguments @(
        '-m', 'karaokeizer.build_audio_truth_escalation',
        '--queue', $queue,
        '--adjudication', $adjudication,
        '--model', [string]$rules.escalation_model,
        '--output', $escalationQueue
    )
    Invoke-Python @(
        '-m', 'karaokeizer.run_audio_truth_queue',
        '--queue', $escalationQueue,
        '--output-dir', $escalationResults,
        '--resume',
        '--rebind-matching-checkpoints'
    )

    $reconciled = Join-Path $cycleRoot 'reconciled.json'
    Invoke-PythonArtifact -Path $reconciled -Arguments @(
        '-m', 'karaokeizer.reconcile_audio_truth_models',
        '--adjudication', $adjudication,
        '--queue', $escalationQueue,
        '--results-dir', $escalationResults,
        '--audio-truth-ledger', $truth,
        '--output', $reconciled
    )

    $proposalsFirst = Join-Path $cycleRoot 'proposals-first.json'
    Invoke-PythonArtifact -Path $proposalsFirst -Arguments @(
        '-m', 'karaokeizer.build_audio_truth_remediation',
        '--adjudication', $reconciled,
        '--results-dir', $results,
        '--results-dir', $escalationResults,
        '--transcripts', $currentTranscripts,
        '--output', $proposalsFirst
    )
    $reviewQueue = Join-Path $cycleRoot 'proposal-review-queue.json'
    $reviewResults = Join-Path $cycleRoot 'proposal-review-results'
    Invoke-PythonArtifact -Path $reviewQueue -Arguments @(
        '-m', 'karaokeizer.build_proposal_review_escalation',
        '--queue', $queue,
        '--proposals', $proposalsFirst,
        '--model', [string]$rules.escalation_model,
        '--output', $reviewQueue
    )
    $reviewDocument = Get-Content -LiteralPath $reviewQueue -Raw | ConvertFrom-Json
    if (@($reviewDocument.jobs).Count -gt 0) {
        Invoke-Python @(
            '-m', 'karaokeizer.run_audio_truth_queue',
            '--queue', $reviewQueue,
            '--output-dir', $reviewResults,
            '--resume',
            '--rebind-matching-checkpoints'
        )
    } else {
        New-Item -ItemType Directory -Path (Join-Path $reviewResults 'jobs') -Force | Out-Null
    }

    $proposals = Join-Path $cycleRoot 'proposals-final.json'
    Invoke-PythonArtifact -Path $proposals -Arguments @(
        '-m', 'karaokeizer.build_audio_truth_remediation',
        '--adjudication', $reconciled,
        '--results-dir', $results,
        '--results-dir', $escalationResults,
        '--results-dir', $reviewResults,
        '--transcripts', $currentTranscripts,
        '--output', $proposals
    )
    $proposalDocument = Get-Content -LiteralPath $proposals -Raw | ConvertFrom-Json
    if ([int]$proposalDocument.ready_for_candidate_merge -eq 0) {
        # Exhaust the architecturally independent CTC lane before closing
        # persistent acoustic activity without inventing lyric text.
        $ctcQueue = Join-Path $cycleRoot 'ctc-escalation-queue.json'
        $ctcResults = Join-Path $cycleRoot 'ctc-escalation-results'
        Invoke-PythonArtifact -Path $ctcQueue -Arguments @(
            '-m', 'karaokeizer.build_audio_truth_escalation',
            '--queue', $queue,
            '--adjudication', $adjudication,
            '--model', [string]$rules.terminal_ctc_model,
            '--all-regions',
            '--output', $ctcQueue
        )
        Invoke-Python @(
            '-m', 'karaokeizer.run_ctc_audio_truth_queue',
            '--queue', $ctcQueue,
            '--output-dir', $ctcResults,
            '--resume'
        )
        $ctcReviewQueue = Join-Path $cycleRoot 'proposal-review-ctc-queue.json'
        $ctcReviewResults = Join-Path $cycleRoot 'proposal-review-ctc-results'
        Invoke-PythonArtifact -Path $ctcReviewQueue -Arguments @(
            '-m', 'karaokeizer.build_proposal_review_escalation',
            '--queue', $queue,
            '--proposals', $proposals,
            '--model', [string]$rules.terminal_ctc_model,
            '--output', $ctcReviewQueue
        )
        $ctcReviewDocument = Get-Content -LiteralPath $ctcReviewQueue -Raw | ConvertFrom-Json
        if (@($ctcReviewDocument.jobs).Count -gt 0) {
            Invoke-Python @(
                '-m', 'karaokeizer.run_ctc_audio_truth_queue',
                '--queue', $ctcReviewQueue,
                '--output-dir', $ctcReviewResults,
                '--resume'
            )
        } else {
            New-Item -ItemType Directory -Path (Join-Path $ctcReviewResults 'jobs') -Force | Out-Null
        }
        $terminalCoverage = Join-Path $cycleRoot 'terminal-coverage.json'
        $terminalArguments = @(
            '-m', 'karaokeizer.build_terminal_audio_truth_ledger',
            '--coverage-ledger', $coverage,
            '--reconciliation', $reconciled,
            '--proposals', $proposals,
            '--ctc-results-dir', $ctcResults,
            '--output', $terminalCoverage
        )
        if (@($ctcReviewDocument.jobs).Count -gt 0) {
            $terminalArguments += @('--ctc-results-dir', $ctcReviewResults)
        }
        # A failing terminal ledger is a valid, materialized clean-room outcome.
        # Allow its fail-closed exit code so the state machine can record the
        # blocker below instead of leaving the run incorrectly marked running.
        Invoke-Python $terminalArguments @(0, 1)
        $terminalDocument = Get-Content -LiteralPath $terminalCoverage -Raw | ConvertFrom-Json
        if (-not $terminalDocument.pass) {
            $state.status = 'blocked_terminal_audio_truth'
            $state.stage = "cycle-$cycle-terminal"
            $state.blocker = "Cross-architecture terminal audio-truth ledger remains unresolved."
            Write-JsonAtomic $statePath $state
            throw $state.blocker
        }
        $state.status = 'audio_truth_passed'
        $state.stage = "cycle-$cycle-terminal-complete"
        $state | Add-Member -NotePropertyName terminal_coverage -NotePropertyValue $terminalCoverage -Force
        Write-JsonAtomic $statePath $state
        break
    }

    $nextTranscripts = Join-Path $cycleRoot 'candidate-next'
    Invoke-Python @(
        '-m', 'karaokeizer.apply_audio_truth_remediation',
        '--proposals', $proposals,
        '--transcripts', $currentTranscripts,
        '--output-dir', $nextTranscripts
    )
    $audit = Join-Path $cycleRoot 'transcript-audit.json'
    Invoke-Python @(
        '-m', 'karaokeizer.audit_karaoke_transcripts',
        $nextTranscripts,
        '--output', $audit,
        '--strict'
    )
    $state.cycles += [ordered]@{
        cycle = $cycle
        input_transcripts = $currentTranscripts
        unresolved_regions = $regionCount
        ready_proposals = [int]$proposalDocument.ready_for_candidate_merge
        review_required = [int]$proposalDocument.requires_bounded_review
        output_transcripts = $nextTranscripts
    }
    $currentTranscripts = $nextTranscripts
    Write-JsonAtomic $statePath $state
}

if ($state.status -eq 'running') {
    $state.status = 'blocked_maximum_cycles'
    $state.stage = 'maximum-cycles-reached'
    $state.blocker = "Maximum clean-room cycles reached: $($rules.maximum_cycles)"
    Write-JsonAtomic $statePath $state
    throw $state.blocker
}

$state | Add-Member -NotePropertyName final_transcripts -NotePropertyValue $currentTranscripts -Force
Write-JsonAtomic $statePath $state
}

$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
if ($state.status -eq 'audio_truth_passed' -and -not $state.lyric_preparation) {
    $lyricArguments = @(
        '-m', 'karaokeizer.prepare_cleanroom_lyrics',
        '--state', $statePath,
        '--revision', 'v1',
        '--lyrics-provider', $LyricsProvider,
        '--activate'
    )
    if ($OfficialLyricsManifest) {
        $lyricArguments += @('--official-manifest', (Resolve-Path -LiteralPath $OfficialLyricsManifest).Path)
    }
    if ($Resume) {
        $lyricArguments += '--resume'
    }
    Invoke-Python $lyricArguments
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
}

if ($state.status -in @('audio_truth_passed', 'full_interface_building', 'blocked_full_interface', 'full_interface_ready_for_validation')) {
    Invoke-Python @(
        '-m', 'karaokeizer.finish_cleanroom_interface',
        '--state', $statePath,
        '--album-config', $albumConfigPath,
        '--policy', $fullInterfacePolicyPath,
        '--ssli-root', $SsliRoot,
        '--drum-python', $DrumPython,
        '--drumscript', $Drumscript,
        '--device', $FullInterfaceDevice
    )
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if ($state.status -ne 'full_interface_ready_for_validation') {
        throw "Full-interface stage did not reach ready-for-validation: $($state.status)"
    }
}
