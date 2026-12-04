param(
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$BaseAdjudication,
    [Parameter(Mandatory = $true)][string]$AudioTruthLedger,
    [Parameter(Mandatory = $true)][string]$EscalationQueue,
    [Parameter(Mandatory = $true)][string]$EscalationResults,
    [Parameter(Mandatory = $true)][string]$ReconciledOutput,
    [Parameter(Mandatory = $true)][string]$ProposalReviewQueue,
    [Parameter(Mandatory = $true)][string]$ProposalReviewResults
)

$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = Join-Path $ProjectRoot 'src'
Set-Location -LiteralPath $ProjectRoot

$queue = Get-Content -LiteralPath $EscalationQueue -Raw | ConvertFrom-Json
$expected = @($queue.jobs).Count
$jobsDirectory = Join-Path $EscalationResults 'jobs'

while ($true) {
    $completed = if (Test-Path -LiteralPath $jobsDirectory) {
        @(Get-ChildItem -LiteralPath $jobsDirectory -Filter '*.json' -File).Count
    } else {
        0
    }
    if ($completed -ge $expected) { break }

    $runner = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -like "*$EscalationQueue*" -and
        $_.CommandLine -like '*run_audio_truth_queue*'
    })
    if ($runner.Count -eq 0) {
        throw "Escalation runner stopped at $completed/$expected checkpoints."
    }
    Start-Sleep -Seconds 15
}

& $Python -m karaokeizer.reconcile_audio_truth_models `
    --adjudication $BaseAdjudication `
    --queue $EscalationQueue `
    --results-dir $EscalationResults `
    --audio-truth-ledger $AudioTruthLedger `
    --output $ReconciledOutput
if ($LASTEXITCODE -ne 0) { throw "Three-model reconciliation failed with exit $LASTEXITCODE." }

& $Python -m karaokeizer.run_audio_truth_queue `
    --queue $ProposalReviewQueue `
    --output-dir $ProposalReviewResults `
    --resume
if ($LASTEXITCODE -ne 0) { throw "Proposal-review queue failed with exit $LASTEXITCODE." }
