param(
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$WorkDirectory,
    [Parameter(Mandatory = $true)][int]$Cycle
)

$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = Join-Path $ProjectRoot 'src'
$workRoot = (Resolve-Path -LiteralPath $WorkDirectory).Path
$statePath = Join-Path $workRoot 'cleanroom-state.json'
$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
if ($state.schema -ne 'karaokeizer-cleanroom-run/v1' -or
    $state.status -notin @('blocked_no_quality_gated_proposals', 'blocked_no_progress')) {
    throw "Run is not blocked at a recoverable proposal or convergence stage."
}
$cycleRoot = Join-Path $workRoot ("cycle-{0:d2}" -f $Cycle)
$inputTranscripts = if ($Cycle -eq 1) {
    Join-Path $workRoot 'draft-sanitized'
} else {
    Join-Path $workRoot ("cycle-{0:d2}\candidate-next" -f ($Cycle - 1))
}
$required = @(
    $inputTranscripts,
    (Join-Path $cycleRoot 'reconciled.json'),
    (Join-Path $cycleRoot 'targeted-results'),
    (Join-Path $cycleRoot 'escalation-results'),
    (Join-Path $cycleRoot 'proposal-review-results')
)
foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path)) { throw "Required frozen evidence is missing: $path" }
}

$proposals = Join-Path $cycleRoot 'proposals-final.json'
& $Python -m karaokeizer.build_audio_truth_remediation `
    --adjudication (Join-Path $cycleRoot 'reconciled.json') `
    --results-dir (Join-Path $cycleRoot 'targeted-results') `
    --results-dir (Join-Path $cycleRoot 'escalation-results') `
    --results-dir (Join-Path $cycleRoot 'proposal-review-results') `
    --transcripts $inputTranscripts `
    --output $proposals
if ($LASTEXITCODE -ne 0) { throw "Proposal rebuild failed with exit $LASTEXITCODE." }
$proposalDocument = Get-Content -LiteralPath $proposals -Raw | ConvertFrom-Json
if ([int]$proposalDocument.ready_for_candidate_merge -eq 0) {
    throw 'Corrected proposal logic still produced no quality-gated candidates.'
}

$candidate = Join-Path $cycleRoot 'candidate-next'
if (Test-Path -LiteralPath $candidate) {
    throw "Candidate output already exists; refusing to overwrite: $candidate"
}
& $Python -m karaokeizer.apply_audio_truth_remediation `
    --proposals $proposals `
    --transcripts $inputTranscripts `
    --output-dir $candidate
if ($LASTEXITCODE -ne 0) { throw "Proposal application failed with exit $LASTEXITCODE." }

$audit = Join-Path $cycleRoot 'transcript-audit.json'
& $Python -m karaokeizer.audit_karaoke_transcripts $candidate --output $audit --strict
if ($LASTEXITCODE -ne 0) { throw "Recovered candidate audit failed with exit $LASTEXITCODE." }

$coverage = Get-Content -LiteralPath (Join-Path $cycleRoot 'coverage.json') -Raw | ConvertFrom-Json
$regionCount = @($coverage.tracks | ForEach-Object { $_.remediation_regions }).Count
$cycles = @($state.cycles | Where-Object { [int]$_.cycle -ne $Cycle })
$cycles += [pscustomobject]@{
    cycle = $Cycle
    input_transcripts = $inputTranscripts
    unresolved_regions = $regionCount
    ready_proposals = [int]$proposalDocument.ready_for_candidate_merge
    review_required = [int]$proposalDocument.requires_bounded_review
    output_transcripts = $candidate
}
$state.cycles = $cycles
$state.status = 'running'
$state.stage = "cycle-$Cycle-recovered"
if ($state.PSObject.Properties['blocker']) { $state.blocker = $null }
$json = $state | ConvertTo-Json -Depth 20
[IO.File]::WriteAllText($statePath, $json + [Environment]::NewLine, (New-Object Text.UTF8Encoding($false)))
Write-Output "Recovered cycle $Cycle with $($proposalDocument.ready_for_candidate_merge) proposals; $($proposalDocument.requires_bounded_review) remain unresolved."
