param(
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$Queue,
    [Parameter(Mandatory = $true)][string]$Results,
    [Parameter(Mandatory = $true)][string]$AudioTruthLedger,
    [Parameter(Mandatory = $true)][string]$Adjudication,
    [Parameter(Mandatory = $true)][string]$EscalationQueue,
    [Parameter(Mandatory = $true)][string]$EscalationResults,
    [string]$EscalationModel = 'large-v3'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = Join-Path $ProjectRoot 'src'
Set-Location -LiteralPath $ProjectRoot
$queueDocument = Get-Content -LiteralPath $Queue -Raw | ConvertFrom-Json
$expected = @($queueDocument.jobs).Count
$jobsDirectory = Join-Path $Results 'jobs'

while ($true) {
    $completed = if (Test-Path -LiteralPath $jobsDirectory) {
        @(Get-ChildItem -LiteralPath $jobsDirectory -Filter '*.json' -File).Count
    } else { 0 }
    if ($completed -ge $expected) { break }
    $runner = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -like "*$Queue*" -and
        $_.CommandLine -like '*run_audio_truth_queue*'
    })
    if ($runner.Count -eq 0) {
        throw "Targeted queue stopped at $completed/$expected checkpoints."
    }
    Start-Sleep -Seconds 15
}

& $Python -m karaokeizer.adjudicate_audio_truth_queue `
    --queue $Queue `
    --results-dir $Results `
    --audio-truth-ledger $AudioTruthLedger `
    --output $Adjudication
# A complete adjudication intentionally exits nonzero while regions remain.
if ($LASTEXITCODE -notin @(0, 1)) {
    throw "Targeted adjudication failed with exit $LASTEXITCODE."
}

& $Python -m karaokeizer.build_audio_truth_escalation `
    --queue $Queue `
    --adjudication $Adjudication `
    --model $EscalationModel `
    --output $EscalationQueue
if ($LASTEXITCODE -ne 0) {
    throw "Escalation queue construction failed with exit $LASTEXITCODE."
}

& $Python -m karaokeizer.run_audio_truth_queue `
    --queue $EscalationQueue `
    --output-dir $EscalationResults `
    --resume
if ($LASTEXITCODE -ne 0) {
    throw "Escalation runner failed with exit $LASTEXITCODE."
}
