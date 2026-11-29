param(
    [string]$At = "02:30"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Python = Join-Path $Root "runtime\python.exe"
}
$VerifyScript = Join-Path $PSScriptRoot "verify-rollups.ps1"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "AdmRail Python runtime was not found." }
if (-not (Test-Path -LiteralPath $VerifyScript -PathType Leaf)) { throw "Rollup verification script was not found." }
if (-not (Test-Path -LiteralPath (Join-Path $Backend ".env") -PathType Leaf)) { throw "backend/.env is missing." }
try { [void][DateTime]::ParseExact($At, "HH:mm", [Globalization.CultureInfo]::InvariantCulture) }
catch { throw "Specify the daily run time in 24-hour HH:mm format, for example 02:30." }

Push-Location $Backend
try {
    & $Python manage.py check
    if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed; task was not registered." }
} finally { Pop-Location }

$PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$TaskName = "AdmRail Daily Rollup Verification"
$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $VerifyScript + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShell -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -Daily -At $At
# S4U runs as the installing Windows account without storing its password.
# All required files and PostgreSQL are local; no network share credentials are needed.
$Principal = New-ScheduledTaskPrincipal -UserId $Identity -LogonType S4U -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Reconcile every AdmRail monthly account rollup with the posted journal ledger. Runs outside business hours." -Force | Out-Null

Write-Host "Installed '$TaskName' for $Identity at $At every day." -ForegroundColor Green
Write-Host "Logs: $Backend\logs\rollup-verification"
Write-Host "A non-zero task result means a mismatch or execution error. Rollups remain disabled after a mismatch until rebuilt and verified."
