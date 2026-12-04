param(
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$ProposalReviewQueue,
    [Parameter(Mandatory = $true)][string]$ProposalReviewResults,
    [Parameter(Mandatory = $true)][string]$Adjudication,
    [Parameter(Mandatory = $true)][string]$ResultDirectories,
    [Parameter(Mandatory = $true)][string]$Transcripts,
    [Parameter(Mandatory = $true)][string]$Output
)

$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = Join-Path $ProjectRoot 'src'
Set-Location -LiteralPath $ProjectRoot
$queue = Get-Content -LiteralPath $ProposalReviewQueue -Raw | ConvertFrom-Json
$expected = @($queue.jobs).Count
$jobsDirectory = Join-Path $ProposalReviewResults 'jobs'

while ($true) {
    $completed = if (Test-Path -LiteralPath $jobsDirectory) {
        @(Get-ChildItem -LiteralPath $jobsDirectory -Filter '*.json' -File).Count
    } else { 0 }
    if ($completed -ge $expected) { break }
    $runner = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -like "*$ProposalReviewQueue*" -and
        $_.CommandLine -like '*run_audio_truth_queue*'
    })
    if ($runner.Count -eq 0) {
        throw "Proposal-review runner stopped at $completed/$expected checkpoints."
    }
    Start-Sleep -Seconds 15
}

$arguments = @(
    '-m', 'karaokeizer.build_audio_truth_remediation',
    '--adjudication', $Adjudication,
    '--transcripts', $Transcripts,
    '--output', $Output
)
foreach ($directory in ($ResultDirectories -split ';')) {
    $arguments += @('--results-dir', $directory)
}
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw "Proposal generation failed with exit $LASTEXITCODE." }
