$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Runner = Join-Path $PSScriptRoot "run-due-accruals.ps1"
if (-not (Test-Path -LiteralPath $Runner -PathType Leaf)) { throw "Accrual runner not found: $Runner" }
if (-not (Test-Path -LiteralPath (Join-Path $Backend ".env") -PathType Leaf)) { throw "Configure backend\.env before installing the automatic accrual task." }
$Python = Join-Path $Root "runtime\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { $Python = Join-Path $Backend ".venv\Scripts\python.exe" }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "AdmRail Python runtime was not found." }
$TaskName = "AdmRail Due Accrual Posting"
$PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
$ActionArgument = '-NoProfile -ExecutionPolicy Bypass -File "' + $Runner + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShell -Argument $ActionArgument
$Trigger = New-ScheduledTaskTrigger -Daily -At "10:15PM"
$Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Posts approved AdmRail accrual installments after their recognition period ends; logs results under backend\logs." -Force | Out-Null
Write-Host "Scheduled '$TaskName' daily at 10:15 PM." -ForegroundColor Green
Write-Host "Only approved, due and unposted installments are processed."
Write-Host "Run logs: backend\logs\due-accrual-posting.log"
