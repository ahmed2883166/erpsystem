$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Python = Join-Path $Root "runtime\python.exe"
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "AdmRail Python runtime was not found."
}
if (-not (Test-Path -LiteralPath (Join-Path $Backend ".env") -PathType Leaf)) {
    throw "backend/.env is missing; configure the database before scheduling rollup verification."
}

$LogDirectory = Join-Path $Backend "logs\rollup-verification"
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
Get-ChildItem -LiteralPath $LogDirectory -File -Filter "rollup-verification-*.log" |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
    Remove-Item -Force -ErrorAction SilentlyContinue

$LogFile = Join-Path $LogDirectory ("rollup-verification-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
Push-Location $Backend
try {
    "Starting full company rollup reconciliation at $(Get-Date -Format o)" | Tee-Object -FilePath $LogFile
    & $Python manage.py verify_account_period_balances --limit 50 2>&1 |
        Tee-Object -FilePath $LogFile -Append
    $ExitCode = $LASTEXITCODE
    if ($ExitCode -ne 0) {
        "FAILED: verify_account_period_balances exited with code $ExitCode" |
            Tee-Object -FilePath $LogFile -Append
        exit $ExitCode
    }
    "SUCCESS: all monthly rollup buckets matched the direct ledger aggregation." |
        Tee-Object -FilePath $LogFile -Append
} finally {
    Pop-Location
}
