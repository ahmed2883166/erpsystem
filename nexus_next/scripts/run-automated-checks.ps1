param(
    [ValidateSet("weekly-benchmark")]
    [string]$Mode = "weekly-benchmark"
)

$ErrorActionPreference = "Stop"
$Repository = "ahmed2883166/erpsystem"
$Branch = "admrail-v2"
$Workflow = "admrail-concurrent-users.yml"
$BackendDirectory = Join-Path $PSScriptRoot "..\backend"
$LogDirectory = Join-Path $BackendDirectory "logs\scheduled-checks"
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
$LogFile = Join-Path $LogDirectory ("weekly-benchmark-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")

try {
    $Gh = Get-Command gh.exe -ErrorAction Stop
    $AuthOutput = & $Gh.Source auth status --hostname github.com 2>&1
    $AuthExitCode = $LASTEXITCODE
    $AuthOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
    if ($AuthExitCode -ne 0) { throw "GitHub CLI is not authenticated. Run 'gh auth login' as this Windows user." }

    $DispatchOutput = & $Gh.Source workflow run $Workflow --repo $Repository --ref $Branch 2>&1
    $DispatchExitCode = $LASTEXITCODE
    $DispatchOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
    if ($DispatchExitCode -ne 0) { throw "GitHub Actions workflow dispatch failed." }

    Add-Content -LiteralPath $LogFile -Value "WEEKLY_BENCHMARK_DISPATCH_SUCCESS ref=$Branch workflow=$Workflow"
    Write-Host "Weekly concurrent-user benchmark dispatched. Log: $LogFile"
}
catch {
    Add-Content -LiteralPath $LogFile -Value ("WEEKLY_BENCHMARK_DISPATCH_FAILED " + $_.Exception.GetType().Name + ": " + $_.Exception.Message)
    throw
}
