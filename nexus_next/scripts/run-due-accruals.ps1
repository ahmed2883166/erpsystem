$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Python = Join-Path $Root "runtime\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Python = Join-Path $Backend ".venv\Scripts\python.exe"
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "AdmRail embedded or virtual-environment Python runtime was not found."
}
if (-not (Test-Path -LiteralPath (Join-Path $Backend ".env") -PathType Leaf)) {
    throw "backend\.env is missing; configure the database before scheduling accrual posting."
}
$LogDirectory = Join-Path $Backend "logs"
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$LogFile = Join-Path $LogDirectory "due-accrual-posting.log"
Push-Location $Backend
try {
    "[$(Get-Date -Format o)] Starting due accrual posting." | Add-Content -LiteralPath $LogFile -Encoding UTF8
    & $Python manage.py post_due_accruals *>> $LogFile
    $ExitCode = $LASTEXITCODE
    "[$(Get-Date -Format o)] Finished with exit code $ExitCode." | Add-Content -LiteralPath $LogFile -Encoding UTF8
    if ($ExitCode -ne 0) { throw "Due accrual posting failed. Review $LogFile." }
} finally {
    Pop-Location
}
