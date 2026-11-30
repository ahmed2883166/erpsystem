#requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ToolkitRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogRoot = Join-Path $ToolkitRoot "logs"
New-Item -ItemType Directory -Force -Path $LogRoot | Out-Null
$LogFile = Join-Path $LogRoot ("owner-toolkit-" + (Get-Date -Format "yyyyMMdd") + ".log")

function Write-Log([string]$Message) {
    Add-Content -LiteralPath $LogFile -Value ("[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message) -Encoding UTF8
}
function Find-AppRoot {
    $current = Get-Item -LiteralPath $ToolkitRoot
    while ($current) {
        $backend = Join-Path $current.FullName "backend"
        $manage = Join-Path $backend "manage.py"
        $python = Join-Path $current.FullName "runtime\python.exe"
        $venvPython = Join-Path $backend ".venv\Scripts\python.exe"
        if (Test-Path -LiteralPath $manage -PathType Leaf) {
            return $current.FullName
        }
        $current = $current.Parent
    }
    throw "Admrail application folder was not found. Place the toolkit inside the application folder or one of its subfolders."
}
function Get-AppPython {
    $candidate = Join-Path $script:AppRoot "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $candidate = Join-Path $script:AppRoot "runtime\python.exe"
    }
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "Python runtime was not found. Run option 7 to prepare the Python environment."
    }
    return $candidate
}
function Get-SetupPython {
    $launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($launcher) {
        & $launcher.Source -3.12 --version *> $null
        if ($LASTEXITCODE -eq 0) { return @{ Path = $launcher.Source; Prefix = @("-3.12") } }
    }
    $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $version = & $pythonCommand.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        if ($LASTEXITCODE -eq 0 -and $version.Trim() -eq "3.12") { return @{ Path = $pythonCommand.Source; Prefix = @() } }
    }
    throw "Python 3.12 was not found. Install Python 3.12 for Windows, then run option 7 again."
}
function Initialize-PythonEnvironment {
    $backend = Join-Path $script:AppRoot "backend"
    $requirements = Join-Path $backend "requirements.txt"
    if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) { throw "backend\\requirements.txt was not found." }
    $venvPython = Join-Path $backend ".venv\\Scripts\\python.exe"
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        $setup = Get-SetupPython
        Write-Host "Creating the application virtual environment..." -ForegroundColor Cyan
        $arguments = @()
        $arguments += $setup.Prefix
        $arguments += @("-m","venv",(Join-Path $backend ".venv"))
        & $setup.Path @arguments
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython)) { throw "Could not create backend\\.venv." }
    }
    Write-Host "Installing or repairing pinned backend dependencies..." -ForegroundColor Cyan
    & $venvPython -m pip install --disable-pip-version-check -r $requirements
    if ($LASTEXITCODE -ne 0) { throw "Backend dependency installation failed. The existing database and backend\\.env were not changed." }
    & $venvPython -c "import django, psycopg; print('Python environment is ready.')"
    if ($LASTEXITCODE -ne 0) { throw "Python dependency verification failed." }
    Write-Host "Python 3.12 virtual environment is ready." -ForegroundColor Green
    Write-Log "Python virtual environment verified."
}
function Convert-SecureStringToPlainText([Security.SecureString]$Secure) {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function Configure-EnvironmentFile {
    $backend = Join-Path $script:AppRoot "backend"
    $envFile = Join-Path $backend ".env"
    if (Test-Path -LiteralPath $envFile -PathType Leaf) {
        $values = @{}
        foreach ($line in Get-Content -LiteralPath $envFile) {
            if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*) Join-Path $ToolkitRoot ".owner-auth.json" }
function Get-PinHash([string]$Pin, [byte[]]$Salt) {
    $derive = New-Object -TypeName Security.Cryptography.Rfc2898DeriveBytes -ArgumentList $Pin, $Salt, 220000
    try { return [Convert]::ToBase64String($derive.GetBytes(32)) } finally { $derive.Dispose() }
}
function Test-OwnerAuthentication {
    $authPath = Get-OwnerPinPath
    if (-not (Test-Path -LiteralPath $authPath -PathType Leaf)) {
        Write-Host "First run: create a private owner PIN (at least 12 characters)." -ForegroundColor Yellow
        $secure = Read-Host "New owner PIN" -AsSecureString
        $ptr = [IntPtr]::Zero
        try {
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
            if ($pin.Length -lt 12) { throw "The owner PIN must contain at least 12 characters." }
            $salt = New-Object byte[] 16
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($salt) } finally { $rng.Dispose() }
            $record = [ordered]@{ version = 1; iterations = 220000; salt = [Convert]::ToBase64String($salt); hash = (Get-PinHash $pin $salt) }
            $record | ConvertTo-Json | Set-Content -LiteralPath $authPath -Encoding ASCII
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $authPath /inheritance:r /grant:r "$($identity):(R,W)" "SYSTEM:(R,W)" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict the owner PIN file permissions to the current owner and SYSTEM." }
            Write-Log "Owner PIN initialized."
        } finally {
            if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
            $pin = $null
        }
    }
    $record = Get-Content -LiteralPath $authPath -Raw | ConvertFrom-Json
    if ($record.version -ne 1 -or -not $record.salt -or -not $record.hash) { throw "Owner authentication file is invalid." }
    $secure = Read-Host "Enter owner PIN" -AsSecureString
    $ptr = [IntPtr]::Zero
    try {
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        $actual = Get-PinHash $pin ([Convert]::FromBase64String($record.salt))
        $expectedBytes = [Convert]::FromBase64String($record.hash)
        $actualBytes = [Convert]::FromBase64String($actual)
        if ($actualBytes.Length -ne $expectedBytes.Length) { throw "Incorrect owner PIN." }
        $diff = 0
        for ($i = 0; $i -lt $actualBytes.Length; $i++) { $diff = $diff -bor ($actualBytes[$i] -bxor $expectedBytes[$i]) }
        if ($diff -ne 0) { throw "Incorrect owner PIN." }
        Write-Log "Owner authenticated."
    } finally {
        if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $pin = $null
    }
}
function Get-WindowsPowerShellPath {
    $candidate = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { throw "Windows PowerShell executable was not found in System32." }
    return $candidate
}
function Get-PostgresTools {
    $root = Join-Path $env:ProgramFiles "PostgreSQL"
    $found = @{}
    foreach ($version in @("16","17","18","15","14")) {
        $bin = Join-Path $root ($version + "\bin")
        foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
            $path = Join-Path $bin $name
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and -not $found.ContainsKey($name)) { $found[$name] = $path }
        }
    }
    return $found
}
function Read-AppConfig {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw "backend\.env is not configured yet." }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
            $value = $Matches[2].Trim()
            if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$Matches[1]] = $value
        }
    }
    foreach ($key in @("POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) {
        if (-not $values[$key] -or $values[$key] -match '^replace-') { throw "Required setting $key is missing or incomplete in backend\.env." }
    }
    return $values
}
function Show-Diagnostics {
    $python = $null
    try { $python = Get-AppPython } catch { }
    $pg = Get-PostgresTools
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $lines = @(
        "Admrail Owner Toolkit diagnostics",
        "Date: $(Get-Date -Format o)",
        "Computer: $env:COMPUTERNAME",
        "Windows: $([Environment]::OSVersion.VersionString)",
        "Toolkit: $ToolkitRoot",
        "Application root: $script:AppRoot",
        "Backend present: $(Test-Path (Join-Path $script:AppRoot 'backend\manage.py'))",
        "Python runtime: $([bool]$python)",
        "Environment file present: $(Test-Path -LiteralPath $envFile)",
        "PostgreSQL service: $(if ($service) { $service.Status } else { 'not detected by standard service name' })",
        "psql available: $($pg.ContainsKey('psql.exe'))",
        "pg_dump available: $($pg.ContainsKey('pg_dump.exe'))",
        "pg_restore available: $($pg.ContainsKey('pg_restore.exe'))",
        "Database actions: $(if (Test-Path -LiteralPath $envFile) { 'configuration file present; credentials not tested' } else { 'disabled until backend\.env is configured' })",
        "Recent toolkit log:",
        (Get-Content -LiteralPath $LogFile -Tail 15 -ErrorAction SilentlyContinue)
    )
    $report = Join-Path $LogRoot ("diagnostics-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
    $lines | Set-Content -LiteralPath $report -Encoding UTF8
    Write-Host ($lines -join [Environment]::NewLine)
    Write-Host "Diagnostics report saved: $report" -ForegroundColor Green
    Write-Log "Diagnostics report created: $report"
}
function Invoke-Backup {
    $null = Read-AppConfig
    $scriptPath = Join-Path $script:AppRoot "scripts\backup-postgres.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Backup script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath
    if ($LASTEXITCODE -ne 0) { throw "Backup failed. Review the application log." }
    Write-Log "Backup script completed."
}
function Invoke-Restore {
    $null = Read-AppConfig
    $file = Read-Host "Full path to the encrypted backup or PostgreSQL dump"
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Backup file was not found." }
    $target = Read-Host "New restore database name (the active database will not be replaced)"
    if ($target -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Restore database name is invalid." }
    $scriptPath = Join-Path $script:AppRoot "scripts\restore-postgres-to-new-db.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Restore script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath -BackupFile $file -TargetDatabase $target
    if ($LASTEXITCODE -ne 0) { throw "Restore to the separate database failed." }
    Write-Log "Restore completed to separate database $target."
}
function Invoke-Migrations {
    $null = Read-AppConfig
    $python = Get-AppPython
    Write-Host "A verified encrypted backup will be created first. No data will be deleted." -ForegroundColor Yellow
    Invoke-Backup
    Push-Location (Join-Path $script:AppRoot "backend")
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
        & $python manage.py migrate --plan
        if ($LASTEXITCODE -ne 0) { throw "Could not read the migration plan." }
        $approval = Read-Host "Type APPLY to continue with database migrations"
        if ($approval -cne "APPLY") { Write-Host "Cancelled. The database was not changed."; return }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Migration failed. Do not delete the database; review the error." }
    } finally { Pop-Location }
    Write-Log "Django migrations applied after verified backup script."
}
function Show-Logs {
    Get-ChildItem -LiteralPath $LogRoot -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 20 Name,Length,LastWriteTime |
        Format-Table -AutoSize
    $appLogs = Join-Path $script:AppRoot "logs"
    if (Test-Path -LiteralPath $appLogs -PathType Container) {
        Write-Host "Application log files:"
        Get-ChildItem -LiteralPath $appLogs -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 20 Name,Length,LastWriteTime |
            Format-Table -AutoSize
    }
}
function Invoke-DatabaseManager {
    $manager = Join-Path $script:AppRoot "scripts\Admrail-Database-Manager.ps1"
    if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
        throw "Database manager was not found in the scripts folder."
    }
    Write-Log "Owner opened PostgreSQL database and role manager."
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $manager
    if ($LASTEXITCODE -ne 0) {
        throw "Database manager stopped with an error. Review the message above."
    }
    Write-Log "Owner database manager closed."
}
try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Vendor maintenance only" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (does not require backend\.env)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "0) Exit"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-Diagnostics }
                "2" { Invoke-Backup }
                "3" { Invoke-Restore }
                "4" { Invoke-Migrations }
                "5" { Show-Logs }
                "6" { Invoke-DatabaseManager }
                "7" { Initialize-PythonEnvironment }
                "8" { Configure-EnvironmentFile }
                "0" { $script:ExitRequested = $true }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("ERROR: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { Read-Host "Press Enter to continue" | Out-Null }
    }
} catch {
    Write-Host ("TOOLKIT STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Log ("FATAL: " + $_.Exception.Message)
    exit 1
}
) {
                $value = $Matches[2].Trim().Trim('"').Trim("'")
                $values[$Matches[1]] = $value
            }
        }
        $required = @("DJANGO_SECRET_KEY","MFA_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEY","FIELD_HASH_KEY","POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")
        $missing = @($required | Where-Object { -not $values[$_] -or $values[$_] -match '^replace-' })
        if ($missing.Count -gt 0) {
            throw "backend\\.env already exists but is incomplete ($($missing -join ', ')). It was not overwritten because existing encryption keys may protect stored data. Restore the original keys or repair the file manually."
        }
        $hostValue = if ($values.POSTGRES_HOST) { $values.POSTGRES_HOST } else { "127.0.0.1" }
        $portValue = if ($values.POSTGRES_PORT) { $values.POSTGRES_PORT } else { "5432" }
        Write-Host "An existing backend\\.env was found and has the required settings." -ForegroundColor Green
        Write-Host "Database: $($values.POSTGRES_DB)"
        Write-Host "Application role: $($values.POSTGRES_USER)"
        Write-Host "Host: $hostValue  Port: $portValue"
        Write-Host "Password and encryption keys are hidden. The existing file was not changed."
        Write-Log "Existing backend .env validated without modification."
        return
    }
    $example = Join-Path $backend ".env.example"
    if (-not (Test-Path -LiteralPath $example -PathType Leaf)) { throw "backend\\.env.example was not found." }
    $python = Get-AppPython
    $dbName = (Read-Host "PostgreSQL database name (for example admrail_db)").Trim()
    if ($dbName -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62} Join-Path $ToolkitRoot ".owner-auth.json" }
function Get-PinHash([string]$Pin, [byte[]]$Salt) {
    $derive = New-Object -TypeName Security.Cryptography.Rfc2898DeriveBytes -ArgumentList $Pin, $Salt, 220000
    try { return [Convert]::ToBase64String($derive.GetBytes(32)) } finally { $derive.Dispose() }
}
function Test-OwnerAuthentication {
    $authPath = Get-OwnerPinPath
    if (-not (Test-Path -LiteralPath $authPath -PathType Leaf)) {
        Write-Host "First run: create a private owner PIN (at least 12 characters)." -ForegroundColor Yellow
        $secure = Read-Host "New owner PIN" -AsSecureString
        $ptr = [IntPtr]::Zero
        try {
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
            if ($pin.Length -lt 12) { throw "The owner PIN must contain at least 12 characters." }
            $salt = New-Object byte[] 16
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($salt) } finally { $rng.Dispose() }
            $record = [ordered]@{ version = 1; iterations = 220000; salt = [Convert]::ToBase64String($salt); hash = (Get-PinHash $pin $salt) }
            $record | ConvertTo-Json | Set-Content -LiteralPath $authPath -Encoding ASCII
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $authPath /inheritance:r /grant:r "$($identity):(R,W)" "SYSTEM:(R,W)" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict the owner PIN file permissions to the current owner and SYSTEM." }
            Write-Log "Owner PIN initialized."
        } finally {
            if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
            $pin = $null
        }
    }
    $record = Get-Content -LiteralPath $authPath -Raw | ConvertFrom-Json
    if ($record.version -ne 1 -or -not $record.salt -or -not $record.hash) { throw "Owner authentication file is invalid." }
    $secure = Read-Host "Enter owner PIN" -AsSecureString
    $ptr = [IntPtr]::Zero
    try {
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        $actual = Get-PinHash $pin ([Convert]::FromBase64String($record.salt))
        $expectedBytes = [Convert]::FromBase64String($record.hash)
        $actualBytes = [Convert]::FromBase64String($actual)
        if ($actualBytes.Length -ne $expectedBytes.Length) { throw "Incorrect owner PIN." }
        $diff = 0
        for ($i = 0; $i -lt $actualBytes.Length; $i++) { $diff = $diff -bor ($actualBytes[$i] -bxor $expectedBytes[$i]) }
        if ($diff -ne 0) { throw "Incorrect owner PIN." }
        Write-Log "Owner authenticated."
    } finally {
        if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $pin = $null
    }
}
function Get-WindowsPowerShellPath {
    $candidate = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { throw "Windows PowerShell executable was not found in System32." }
    return $candidate
}
function Get-PostgresTools {
    $root = Join-Path $env:ProgramFiles "PostgreSQL"
    $found = @{}
    foreach ($version in @("16","17","18","15","14")) {
        $bin = Join-Path $root ($version + "\bin")
        foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
            $path = Join-Path $bin $name
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and -not $found.ContainsKey($name)) { $found[$name] = $path }
        }
    }
    return $found
}
function Read-AppConfig {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw "backend\.env is not configured yet." }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
            $value = $Matches[2].Trim()
            if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$Matches[1]] = $value
        }
    }
    foreach ($key in @("POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) {
        if (-not $values[$key] -or $values[$key] -match '^replace-') { throw "Required setting $key is missing or incomplete in backend\.env." }
    }
    return $values
}
function Show-Diagnostics {
    $python = $null
    try { $python = Get-AppPython } catch { }
    $pg = Get-PostgresTools
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $lines = @(
        "Admrail Owner Toolkit diagnostics",
        "Date: $(Get-Date -Format o)",
        "Computer: $env:COMPUTERNAME",
        "Windows: $([Environment]::OSVersion.VersionString)",
        "Toolkit: $ToolkitRoot",
        "Application root: $script:AppRoot",
        "Backend present: $(Test-Path (Join-Path $script:AppRoot 'backend\manage.py'))",
        "Python runtime: $([bool]$python)",
        "Environment file present: $(Test-Path -LiteralPath $envFile)",
        "PostgreSQL service: $(if ($service) { $service.Status } else { 'not detected by standard service name' })",
        "psql available: $($pg.ContainsKey('psql.exe'))",
        "pg_dump available: $($pg.ContainsKey('pg_dump.exe'))",
        "pg_restore available: $($pg.ContainsKey('pg_restore.exe'))",
        "Database actions: $(if (Test-Path -LiteralPath $envFile) { 'configuration file present; credentials not tested' } else { 'disabled until backend\.env is configured' })",
        "Recent toolkit log:",
        (Get-Content -LiteralPath $LogFile -Tail 15 -ErrorAction SilentlyContinue)
    )
    $report = Join-Path $LogRoot ("diagnostics-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
    $lines | Set-Content -LiteralPath $report -Encoding UTF8
    Write-Host ($lines -join [Environment]::NewLine)
    Write-Host "Diagnostics report saved: $report" -ForegroundColor Green
    Write-Log "Diagnostics report created: $report"
}
function Invoke-Backup {
    $null = Read-AppConfig
    $scriptPath = Join-Path $script:AppRoot "scripts\backup-postgres.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Backup script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath
    if ($LASTEXITCODE -ne 0) { throw "Backup failed. Review the application log." }
    Write-Log "Backup script completed."
}
function Invoke-Restore {
    $null = Read-AppConfig
    $file = Read-Host "Full path to the encrypted backup or PostgreSQL dump"
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Backup file was not found." }
    $target = Read-Host "New restore database name (the active database will not be replaced)"
    if ($target -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Restore database name is invalid." }
    $scriptPath = Join-Path $script:AppRoot "scripts\restore-postgres-to-new-db.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Restore script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath -BackupFile $file -TargetDatabase $target
    if ($LASTEXITCODE -ne 0) { throw "Restore to the separate database failed." }
    Write-Log "Restore completed to separate database $target."
}
function Invoke-Migrations {
    $null = Read-AppConfig
    $python = Get-AppPython
    Write-Host "A verified encrypted backup will be created first. No data will be deleted." -ForegroundColor Yellow
    Invoke-Backup
    Push-Location (Join-Path $script:AppRoot "backend")
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
        & $python manage.py migrate --plan
        if ($LASTEXITCODE -ne 0) { throw "Could not read the migration plan." }
        $approval = Read-Host "Type APPLY to continue with database migrations"
        if ($approval -cne "APPLY") { Write-Host "Cancelled. The database was not changed."; return }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Migration failed. Do not delete the database; review the error." }
    } finally { Pop-Location }
    Write-Log "Django migrations applied after verified backup script."
}
function Show-Logs {
    Get-ChildItem -LiteralPath $LogRoot -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 20 Name,Length,LastWriteTime |
        Format-Table -AutoSize
    $appLogs = Join-Path $script:AppRoot "logs"
    if (Test-Path -LiteralPath $appLogs -PathType Container) {
        Write-Host "Application log files:"
        Get-ChildItem -LiteralPath $appLogs -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 20 Name,Length,LastWriteTime |
            Format-Table -AutoSize
    }
}
function Invoke-DatabaseManager {
    $manager = Join-Path $script:AppRoot "scripts\Admrail-Database-Manager.ps1"
    if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
        throw "Database manager was not found in the scripts folder."
    }
    Write-Log "Owner opened PostgreSQL database and role manager."
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $manager
    if ($LASTEXITCODE -ne 0) {
        throw "Database manager stopped with an error. Review the message above."
    }
    Write-Log "Owner database manager closed."
}
try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Vendor maintenance only" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (does not require backend\.env)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "0) Exit"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-Diagnostics }
                "2" { Invoke-Backup }
                "3" { Invoke-Restore }
                "4" { Invoke-Migrations }
                "5" { Show-Logs }
                "6" { Invoke-DatabaseManager }
                "0" { $script:ExitRequested = $true }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("ERROR: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { Read-Host "Press Enter to continue" | Out-Null }
    }
} catch {
    Write-Host ("TOOLKIT STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Log ("FATAL: " + $_.Exception.Message)
    exit 1
}
) { throw "Database name must use 3-63 English letters, digits or underscores." }
    $dbUser = (Read-Host "PostgreSQL application role (for example admrail_app)").Trim()
    if ($dbUser -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62} Join-Path $ToolkitRoot ".owner-auth.json" }
function Get-PinHash([string]$Pin, [byte[]]$Salt) {
    $derive = New-Object -TypeName Security.Cryptography.Rfc2898DeriveBytes -ArgumentList $Pin, $Salt, 220000
    try { return [Convert]::ToBase64String($derive.GetBytes(32)) } finally { $derive.Dispose() }
}
function Test-OwnerAuthentication {
    $authPath = Get-OwnerPinPath
    if (-not (Test-Path -LiteralPath $authPath -PathType Leaf)) {
        Write-Host "First run: create a private owner PIN (at least 12 characters)." -ForegroundColor Yellow
        $secure = Read-Host "New owner PIN" -AsSecureString
        $ptr = [IntPtr]::Zero
        try {
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
            if ($pin.Length -lt 12) { throw "The owner PIN must contain at least 12 characters." }
            $salt = New-Object byte[] 16
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($salt) } finally { $rng.Dispose() }
            $record = [ordered]@{ version = 1; iterations = 220000; salt = [Convert]::ToBase64String($salt); hash = (Get-PinHash $pin $salt) }
            $record | ConvertTo-Json | Set-Content -LiteralPath $authPath -Encoding ASCII
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $authPath /inheritance:r /grant:r "$($identity):(R,W)" "SYSTEM:(R,W)" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict the owner PIN file permissions to the current owner and SYSTEM." }
            Write-Log "Owner PIN initialized."
        } finally {
            if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
            $pin = $null
        }
    }
    $record = Get-Content -LiteralPath $authPath -Raw | ConvertFrom-Json
    if ($record.version -ne 1 -or -not $record.salt -or -not $record.hash) { throw "Owner authentication file is invalid." }
    $secure = Read-Host "Enter owner PIN" -AsSecureString
    $ptr = [IntPtr]::Zero
    try {
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        $actual = Get-PinHash $pin ([Convert]::FromBase64String($record.salt))
        $expectedBytes = [Convert]::FromBase64String($record.hash)
        $actualBytes = [Convert]::FromBase64String($actual)
        if ($actualBytes.Length -ne $expectedBytes.Length) { throw "Incorrect owner PIN." }
        $diff = 0
        for ($i = 0; $i -lt $actualBytes.Length; $i++) { $diff = $diff -bor ($actualBytes[$i] -bxor $expectedBytes[$i]) }
        if ($diff -ne 0) { throw "Incorrect owner PIN." }
        Write-Log "Owner authenticated."
    } finally {
        if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $pin = $null
    }
}
function Get-WindowsPowerShellPath {
    $candidate = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { throw "Windows PowerShell executable was not found in System32." }
    return $candidate
}
function Get-PostgresTools {
    $root = Join-Path $env:ProgramFiles "PostgreSQL"
    $found = @{}
    foreach ($version in @("16","17","18","15","14")) {
        $bin = Join-Path $root ($version + "\bin")
        foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
            $path = Join-Path $bin $name
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and -not $found.ContainsKey($name)) { $found[$name] = $path }
        }
    }
    return $found
}
function Read-AppConfig {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw "backend\.env is not configured yet." }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
            $value = $Matches[2].Trim()
            if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$Matches[1]] = $value
        }
    }
    foreach ($key in @("POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) {
        if (-not $values[$key] -or $values[$key] -match '^replace-') { throw "Required setting $key is missing or incomplete in backend\.env." }
    }
    return $values
}
function Show-Diagnostics {
    $python = $null
    try { $python = Get-AppPython } catch { }
    $pg = Get-PostgresTools
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $lines = @(
        "Admrail Owner Toolkit diagnostics",
        "Date: $(Get-Date -Format o)",
        "Computer: $env:COMPUTERNAME",
        "Windows: $([Environment]::OSVersion.VersionString)",
        "Toolkit: $ToolkitRoot",
        "Application root: $script:AppRoot",
        "Backend present: $(Test-Path (Join-Path $script:AppRoot 'backend\manage.py'))",
        "Python runtime: $([bool]$python)",
        "Environment file present: $(Test-Path -LiteralPath $envFile)",
        "PostgreSQL service: $(if ($service) { $service.Status } else { 'not detected by standard service name' })",
        "psql available: $($pg.ContainsKey('psql.exe'))",
        "pg_dump available: $($pg.ContainsKey('pg_dump.exe'))",
        "pg_restore available: $($pg.ContainsKey('pg_restore.exe'))",
        "Database actions: $(if (Test-Path -LiteralPath $envFile) { 'configuration file present; credentials not tested' } else { 'disabled until backend\.env is configured' })",
        "Recent toolkit log:",
        (Get-Content -LiteralPath $LogFile -Tail 15 -ErrorAction SilentlyContinue)
    )
    $report = Join-Path $LogRoot ("diagnostics-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
    $lines | Set-Content -LiteralPath $report -Encoding UTF8
    Write-Host ($lines -join [Environment]::NewLine)
    Write-Host "Diagnostics report saved: $report" -ForegroundColor Green
    Write-Log "Diagnostics report created: $report"
}
function Invoke-Backup {
    $null = Read-AppConfig
    $scriptPath = Join-Path $script:AppRoot "scripts\backup-postgres.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Backup script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath
    if ($LASTEXITCODE -ne 0) { throw "Backup failed. Review the application log." }
    Write-Log "Backup script completed."
}
function Invoke-Restore {
    $null = Read-AppConfig
    $file = Read-Host "Full path to the encrypted backup or PostgreSQL dump"
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Backup file was not found." }
    $target = Read-Host "New restore database name (the active database will not be replaced)"
    if ($target -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Restore database name is invalid." }
    $scriptPath = Join-Path $script:AppRoot "scripts\restore-postgres-to-new-db.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Restore script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath -BackupFile $file -TargetDatabase $target
    if ($LASTEXITCODE -ne 0) { throw "Restore to the separate database failed." }
    Write-Log "Restore completed to separate database $target."
}
function Invoke-Migrations {
    $null = Read-AppConfig
    $python = Get-AppPython
    Write-Host "A verified encrypted backup will be created first. No data will be deleted." -ForegroundColor Yellow
    Invoke-Backup
    Push-Location (Join-Path $script:AppRoot "backend")
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
        & $python manage.py migrate --plan
        if ($LASTEXITCODE -ne 0) { throw "Could not read the migration plan." }
        $approval = Read-Host "Type APPLY to continue with database migrations"
        if ($approval -cne "APPLY") { Write-Host "Cancelled. The database was not changed."; return }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Migration failed. Do not delete the database; review the error." }
    } finally { Pop-Location }
    Write-Log "Django migrations applied after verified backup script."
}
function Show-Logs {
    Get-ChildItem -LiteralPath $LogRoot -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 20 Name,Length,LastWriteTime |
        Format-Table -AutoSize
    $appLogs = Join-Path $script:AppRoot "logs"
    if (Test-Path -LiteralPath $appLogs -PathType Container) {
        Write-Host "Application log files:"
        Get-ChildItem -LiteralPath $appLogs -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 20 Name,Length,LastWriteTime |
            Format-Table -AutoSize
    }
}
function Invoke-DatabaseManager {
    $manager = Join-Path $script:AppRoot "scripts\Admrail-Database-Manager.ps1"
    if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
        throw "Database manager was not found in the scripts folder."
    }
    Write-Log "Owner opened PostgreSQL database and role manager."
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $manager
    if ($LASTEXITCODE -ne 0) {
        throw "Database manager stopped with an error. Review the message above."
    }
    Write-Log "Owner database manager closed."
}
try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Vendor maintenance only" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (does not require backend\.env)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "0) Exit"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-Diagnostics }
                "2" { Invoke-Backup }
                "3" { Invoke-Restore }
                "4" { Invoke-Migrations }
                "5" { Show-Logs }
                "6" { Invoke-DatabaseManager }
                "0" { $script:ExitRequested = $true }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("ERROR: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { Read-Host "Press Enter to continue" | Out-Null }
    }
} catch {
    Write-Host ("TOOLKIT STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Log ("FATAL: " + $_.Exception.Message)
    exit 1
}
) { throw "Application role name is invalid." }
    $dbHost = (Read-Host "PostgreSQL host [127.0.0.1]").Trim()
    if (-not $dbHost) { $dbHost = "127.0.0.1" }
    $dbPort = (Read-Host "PostgreSQL port [5432]").Trim()
    if (-not $dbPort) { $dbPort = "5432" }
    $parsedPort = 0
    if (-not [int]::TryParse($dbPort,[ref]$parsedPort) -or $parsedPort -lt 1 -or $parsedPort -gt 65535) { throw "PostgreSQL port must be between 1 and 65535." }
    $securePassword = Read-Host "PostgreSQL application role password" -AsSecureString
    $dbPassword = Convert-SecureStringToPlainText $securePassword
    if ([string]::IsNullOrWhiteSpace($dbPassword) -or $dbPassword -match '[\r\n]') { $dbPassword = $null; throw "A valid PostgreSQL application password is required." }
    $keys = @(& $python -c "import secrets; print(secrets.token_urlsafe(64)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(48))")
    if ($LASTEXITCODE -ne 0 -or $keys.Count -ne 4) { $dbPassword = $null; throw "Could not generate independent Django and field-encryption keys." }
    $values = @{
        "DJANGO_SECRET_KEY" = $keys[0]
        "MFA_ENCRYPTION_KEY" = $keys[1]
        "FIELD_ENCRYPTION_KEY" = $keys[2]
        "FIELD_HASH_KEY" = $keys[3]
        "POSTGRES_DB" = $dbName
        "POSTGRES_USER" = $dbUser
        "POSTGRES_PASSWORD" = $dbPassword
        "POSTGRES_HOST" = $dbHost
        "POSTGRES_PORT" = $dbPort
    }
    $content = Get-Content -LiteralPath $example -Raw
    foreach ($key in $values.Keys) {
        $pattern = "(?m)^" + [regex]::Escape($key) + "=.*$"
        $replacement = [System.Text.RegularExpressions.MatchEvaluator]{ param($match) "$key=$($values[$key])" }
        $content = [regex]::Replace($content,$pattern,$replacement)
    }
    $temp = "$envFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($temp,$content,(New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $temp -Destination $envFile -ErrorAction Stop
        $protector = Join-Path $script:AppRoot "scripts\\Protect-Admrail-SecretFile.ps1"
        if (-not (Test-Path -LiteralPath $protector -PathType Leaf)) { throw "Secret file protection utility is missing. Keep backend\\.env private and apply Windows ACLs before use." }
        & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $protector -Path $envFile
        if ($LASTEXITCODE -ne 0) { throw "Could not secure backend\\.env permissions." }
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
        $dbPassword = $null
        $securePassword = $null
    }
    Write-Host "backend\\.env was created and Windows file permissions were restricted." -ForegroundColor Green
    Write-Host "No database was created, deleted, migrated, or modified by this option." -ForegroundColor Yellow
    Write-Log "New backend .env created and protected. Database operations were not performed."
}
function Get-OwnerPinPath { Join-Path $ToolkitRoot ".owner-auth.json" }
function Get-PinHash([string]$Pin, [byte[]]$Salt) {
    $derive = New-Object -TypeName Security.Cryptography.Rfc2898DeriveBytes -ArgumentList $Pin, $Salt, 220000
    try { return [Convert]::ToBase64String($derive.GetBytes(32)) } finally { $derive.Dispose() }
}
function Test-OwnerAuthentication {
    $authPath = Get-OwnerPinPath
    if (-not (Test-Path -LiteralPath $authPath -PathType Leaf)) {
        Write-Host "First run: create a private owner PIN (at least 12 characters)." -ForegroundColor Yellow
        $secure = Read-Host "New owner PIN" -AsSecureString
        $ptr = [IntPtr]::Zero
        try {
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
            if ($pin.Length -lt 12) { throw "The owner PIN must contain at least 12 characters." }
            $salt = New-Object byte[] 16
            $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
            try { $rng.GetBytes($salt) } finally { $rng.Dispose() }
            $record = [ordered]@{ version = 1; iterations = 220000; salt = [Convert]::ToBase64String($salt); hash = (Get-PinHash $pin $salt) }
            $record | ConvertTo-Json | Set-Content -LiteralPath $authPath -Encoding ASCII
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $authPath /inheritance:r /grant:r "$($identity):(R,W)" "SYSTEM:(R,W)" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict the owner PIN file permissions to the current owner and SYSTEM." }
            Write-Log "Owner PIN initialized."
        } finally {
            if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
            $pin = $null
        }
    }
    $record = Get-Content -LiteralPath $authPath -Raw | ConvertFrom-Json
    if ($record.version -ne 1 -or -not $record.salt -or -not $record.hash) { throw "Owner authentication file is invalid." }
    $secure = Read-Host "Enter owner PIN" -AsSecureString
    $ptr = [IntPtr]::Zero
    try {
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $pin = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        $actual = Get-PinHash $pin ([Convert]::FromBase64String($record.salt))
        $expectedBytes = [Convert]::FromBase64String($record.hash)
        $actualBytes = [Convert]::FromBase64String($actual)
        if ($actualBytes.Length -ne $expectedBytes.Length) { throw "Incorrect owner PIN." }
        $diff = 0
        for ($i = 0; $i -lt $actualBytes.Length; $i++) { $diff = $diff -bor ($actualBytes[$i] -bxor $expectedBytes[$i]) }
        if ($diff -ne 0) { throw "Incorrect owner PIN." }
        Write-Log "Owner authenticated."
    } finally {
        if ($ptr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $pin = $null
    }
}
function Get-WindowsPowerShellPath {
    $candidate = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { throw "Windows PowerShell executable was not found in System32." }
    return $candidate
}
function Get-PostgresTools {
    $root = Join-Path $env:ProgramFiles "PostgreSQL"
    $found = @{}
    foreach ($version in @("16","17","18","15","14")) {
        $bin = Join-Path $root ($version + "\bin")
        foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
            $path = Join-Path $bin $name
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and -not $found.ContainsKey($name)) { $found[$name] = $path }
        }
    }
    return $found
}
function Read-AppConfig {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw "backend\.env is not configured yet." }
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
            $value = $Matches[2].Trim()
            if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            $values[$Matches[1]] = $value
        }
    }
    foreach ($key in @("POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) {
        if (-not $values[$key] -or $values[$key] -match '^replace-') { throw "Required setting $key is missing or incomplete in backend\.env." }
    }
    return $values
}
function Show-Diagnostics {
    $python = $null
    try { $python = Get-AppPython } catch { }
    $pg = Get-PostgresTools
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $lines = @(
        "Admrail Owner Toolkit diagnostics",
        "Date: $(Get-Date -Format o)",
        "Computer: $env:COMPUTERNAME",
        "Windows: $([Environment]::OSVersion.VersionString)",
        "Toolkit: $ToolkitRoot",
        "Application root: $script:AppRoot",
        "Backend present: $(Test-Path (Join-Path $script:AppRoot 'backend\manage.py'))",
        "Python runtime: $([bool]$python)",
        "Environment file present: $(Test-Path -LiteralPath $envFile)",
        "PostgreSQL service: $(if ($service) { $service.Status } else { 'not detected by standard service name' })",
        "psql available: $($pg.ContainsKey('psql.exe'))",
        "pg_dump available: $($pg.ContainsKey('pg_dump.exe'))",
        "pg_restore available: $($pg.ContainsKey('pg_restore.exe'))",
        "Database actions: $(if (Test-Path -LiteralPath $envFile) { 'configuration file present; credentials not tested' } else { 'disabled until backend\.env is configured' })",
        "Recent toolkit log:",
        (Get-Content -LiteralPath $LogFile -Tail 15 -ErrorAction SilentlyContinue)
    )
    $report = Join-Path $LogRoot ("diagnostics-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
    $lines | Set-Content -LiteralPath $report -Encoding UTF8
    Write-Host ($lines -join [Environment]::NewLine)
    Write-Host "Diagnostics report saved: $report" -ForegroundColor Green
    Write-Log "Diagnostics report created: $report"
}
function Invoke-Backup {
    $null = Read-AppConfig
    $scriptPath = Join-Path $script:AppRoot "scripts\backup-postgres.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Backup script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath
    if ($LASTEXITCODE -ne 0) { throw "Backup failed. Review the application log." }
    Write-Log "Backup script completed."
}
function Invoke-Restore {
    $null = Read-AppConfig
    $file = Read-Host "Full path to the encrypted backup or PostgreSQL dump"
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Backup file was not found." }
    $target = Read-Host "New restore database name (the active database will not be replaced)"
    if ($target -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Restore database name is invalid." }
    $scriptPath = Join-Path $script:AppRoot "scripts\restore-postgres-to-new-db.ps1"
    if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) { throw "Restore script was not found." }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $scriptPath -BackupFile $file -TargetDatabase $target
    if ($LASTEXITCODE -ne 0) { throw "Restore to the separate database failed." }
    Write-Log "Restore completed to separate database $target."
}
function Invoke-Migrations {
    $null = Read-AppConfig
    $python = Get-AppPython
    Write-Host "A verified encrypted backup will be created first. No data will be deleted." -ForegroundColor Yellow
    Invoke-Backup
    Push-Location (Join-Path $script:AppRoot "backend")
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
        & $python manage.py migrate --plan
        if ($LASTEXITCODE -ne 0) { throw "Could not read the migration plan." }
        $approval = Read-Host "Type APPLY to continue with database migrations"
        if ($approval -cne "APPLY") { Write-Host "Cancelled. The database was not changed."; return }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Migration failed. Do not delete the database; review the error." }
    } finally { Pop-Location }
    Write-Log "Django migrations applied after verified backup script."
}
function Show-Logs {
    Get-ChildItem -LiteralPath $LogRoot -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 20 Name,Length,LastWriteTime |
        Format-Table -AutoSize
    $appLogs = Join-Path $script:AppRoot "logs"
    if (Test-Path -LiteralPath $appLogs -PathType Container) {
        Write-Host "Application log files:"
        Get-ChildItem -LiteralPath $appLogs -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 20 Name,Length,LastWriteTime |
            Format-Table -AutoSize
    }
}
function Invoke-DatabaseManager {
    $manager = Join-Path $script:AppRoot "scripts\Admrail-Database-Manager.ps1"
    if (-not (Test-Path -LiteralPath $manager -PathType Leaf)) {
        throw "Database manager was not found in the scripts folder."
    }
    Write-Log "Owner opened PostgreSQL database and role manager."
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $manager
    if ($LASTEXITCODE -ne 0) {
        throw "Database manager stopped with an error. Review the message above."
    }
    Write-Log "Owner database manager closed."
}
try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Vendor maintenance only" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (does not require backend\.env)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "0) Exit"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-Diagnostics }
                "2" { Invoke-Backup }
                "3" { Invoke-Restore }
                "4" { Invoke-Migrations }
                "5" { Show-Logs }
                "6" { Invoke-DatabaseManager }
                "0" { $script:ExitRequested = $true }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("ERROR: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { Read-Host "Press Enter to continue" | Out-Null }
    }
} catch {
    Write-Host ("TOOLKIT STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Log ("FATAL: " + $_.Exception.Message)
    exit 1
}
