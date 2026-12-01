param(
    [ValidateSet("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")]
    [string]$WeeklyDay = "Sunday",
    [string]$WeeklyAt = "02:30",
    [ValidateRange(1, 28)]
    [int]$MonthlyDay = 1,
    [string]$MonthlyAt = "03:00"
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-restore-common.ps1")
[void][DateTime]::ParseExact($WeeklyAt, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
[void][DateTime]::ParseExact($MonthlyAt, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)

$BackendDirectory = Join-Path $PSScriptRoot "..\backend"
$EnvFile = Join-Path $BackendDirectory ".env"
$Values = Read-DotEnvFile -Path $EnvFile
if (-not $Values["POSTGRES_RESTORE_TEST_DB"]) {
    throw "Run initialize-backup-restore-validation.ps1 once before installing the monthly task."
}
$CredentialFile = Join-Path $env:LOCALAPPDATA "AdmRail\Secrets\postgres-admin.cred"
if (-not (Test-Path -LiteralPath $CredentialFile)) {
    throw "Encrypted PostgreSQL admin credential is missing. Run initialize-backup-restore-validation.ps1 once."
}

$Gh = Get-Command gh.exe -ErrorAction Stop
& $Gh.Source auth status --hostname github.com
if ($LASTEXITCODE -ne 0) { throw "Run 'gh auth login' before installing scheduled checks." }

$PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$DispatchScript = Join-Path $PSScriptRoot "run-automated-checks.ps1"
$RestoreScript = Join-Path $PSScriptRoot "run-monthly-backup-restore-validation.ps1"
$Identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$Principal = New-ScheduledTaskPrincipal -UserId $Identity -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)

$WeeklyArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $DispatchScript + '" -Mode weekly-benchmark'
$MonthlyArguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $RestoreScript + '"'
$WeeklyAction = New-ScheduledTaskAction -Execute $PowerShell -Argument $WeeklyArguments
$WeeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek ([System.DayOfWeek]$WeeklyDay) -At $WeeklyAt
Register-ScheduledTask -TaskName "AdmRail ERP v2 - Weekly Load Benchmark" -Action $WeeklyAction -Trigger $WeeklyTrigger -Principal $Principal -Settings $Settings -Force | Out-Null

$MonthlyAction = New-ScheduledTaskAction -Execute $PowerShell -Argument $MonthlyArguments
$MonthlyTrigger = New-ScheduledTaskTrigger -Monthly -DaysOfMonth $MonthlyDay -At $MonthlyAt
Register-ScheduledTask -TaskName "AdmRail ERP v2 - Monthly Backup Restore" -Action $MonthlyAction -Trigger $MonthlyTrigger -Principal $Principal -Settings $Settings -Force | Out-Null

Write-Host "Installed weekly load benchmark ($WeeklyDay $WeeklyAt) and monthly backup/restore validation (day $MonthlyDay at $MonthlyAt)."
Write-Host "Tasks run only while this Windows user is logged on; missed runs start when available."
Write-Host "Daily rollup verification remains managed by install-rollup-verification-task.ps1."
