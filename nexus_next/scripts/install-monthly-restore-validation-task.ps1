$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Backend ".env"
$ValidationScript = Join-Path $PSScriptRoot "run-monthly-backup-restore-validation.ps1"
$CredentialFile = Join-Path $env:LOCALAPPDATA "AdmRail\Secrets\postgres-admin.cred"

foreach ($RequiredPath in @($EnvFile, $ValidationScript, $CredentialFile)) {
    if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) {
        throw "Required restore-validation setup file is missing: $RequiredPath"
    }
}

$Values = @{}
foreach ($Line in Get-Content -LiteralPath $EnvFile) {
    if ($Line -match '^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$') {
        $Value = $Matches[2].Trim()
        if ($Value.Length -ge 2 -and (($Value.StartsWith('"') -and $Value.EndsWith('"')) -or ($Value.StartsWith("'") -and $Value.EndsWith("'")))) {
            $Value = $Value.Substring(1, $Value.Length - 2)
        }
        $Values[$Matches[1]] = $Value
    }
}
if (-not $Values["POSTGRES_DB"] -or -not $Values["POSTGRES_USER"] -or -not $Values["POSTGRES_PASSWORD"]) {
    throw "PostgreSQL application settings are incomplete in backend/.env."
}
$TargetDatabase = if ($Values["POSTGRES_RESTORE_TEST_DB"]) { [string]$Values["POSTGRES_RESTORE_TEST_DB"] } else { "admrail_restore_validation" }
if ($TargetDatabase -eq $Values["POSTGRES_DB"]) {
    throw "The restore-validation target must be different from the active application database."
}

$CurrentIdentity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$TaskName = "AdmRail Monthly Backup Restore Validation"
$Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $ValidationScript + '" -TargetDatabaseName "' + $TargetDatabase + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShell -Argument $Arguments
$Trigger = New-ScheduledTaskTrigger -Monthly -DaysOfMonth 1 -At "11:00PM"
# The PostgreSQL administrator credential is protected with user-scoped DPAPI.
# InteractiveToken ensures the task runs only under the same logged-in Windows user.
$Principal = New-ScheduledTaskPrincipal -UserId $CurrentIdentity -LogonType Interactive -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 4) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Monthly encrypted PostgreSQL backup restore validation into a separate database; runs as the initializing Windows user when logged in." -Force | Out-Null

Write-Host "Scheduled '$TaskName' for day 1 of each month at 11:00 PM." -ForegroundColor Green
Write-Host "The task runs as $CurrentIdentity only while that user is logged in."
Write-Host "Review logs under backend\logs\backup-restore-validation after each run."
