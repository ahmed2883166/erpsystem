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
            if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
                $value = $Matches[2].Trim().Trim('"').Trim("'")
                $values[$Matches[1]] = $value
            }
        }
        $required = @("DJANGO_SECRET_KEY","MFA_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEY","FIELD_HASH_KEY","POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")
        $missing = @($required | Where-Object { -not $values[$_] -or $values[$_] -match '^replace-' })
        if ($missing.Count -gt 0) {
            throw "backend\.env exists but is incomplete ($($missing -join ', ')). It was not overwritten because existing encryption keys may protect stored data."
        }
        Write-Host "Existing backend\.env is valid. The file was not changed." -ForegroundColor Green
        Write-Host "Database: $($values.POSTGRES_DB)"
        Write-Host "Application role: $($values.POSTGRES_USER)"
        Write-Host "Password and encryption keys are hidden."
        Write-Log "Existing backend .env validated without modification."
        return
    }
    $example = Join-Path $backend ".env.example"
    if (-not (Test-Path -LiteralPath $example -PathType Leaf)) { throw "backend\.env.example was not found." }
    $python = Get-AppPython
    $dbName = (Read-Host "PostgreSQL database name (for example admrail_db)").Trim()
    if ($dbName -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Database name is invalid." }
    $dbUser = (Read-Host "PostgreSQL application role name (for example admrail_app)").Trim()
    if ($dbUser -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Application role name is invalid." }
    $dbHost = (Read-Host "PostgreSQL host [127.0.0.1]").Trim()
    if (-not $dbHost) { $dbHost = "127.0.0.1" }
    $dbPort = (Read-Host "PostgreSQL port [5432]").Trim()
    if (-not $dbPort) { $dbPort = "5432" }
    $parsedPort = 0
    if (-not [int]::TryParse($dbPort,[ref]$parsedPort) -or $parsedPort -lt 1 -or $parsedPort -gt 65535) { throw "PostgreSQL port must be between 1 and 65535." }
    $securePassword = Read-Host "PostgreSQL application role password" -AsSecureString
    $dbPassword = Convert-SecureStringToPlainText $securePassword
    if ([string]::IsNullOrWhiteSpace($dbPassword) -or $dbPassword -match '[\r\n]') { throw "A valid PostgreSQL application password is required." }
    $keys = @(& $python -c "import secrets; print(secrets.token_urlsafe(64)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(48))")
    if ($LASTEXITCODE -ne 0 -or $keys.Count -ne 4) { throw "Could not generate independent application security keys." }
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
        $replacementText = "$key=$($values[$key])"
        $content = [regex]::Replace($content,$pattern,[System.Text.RegularExpressions.MatchEvaluator]{ param($match) $replacementText })
    }
    $temp = "$envFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($temp,$content,(New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $temp -Destination $envFile -ErrorAction Stop
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & (Join-Path $env:SystemRoot "System32\icacls.exe") $envFile /inheritance:r /grant:r "$($identity):(R,W)" "SYSTEM:(R,W)" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not restrict backend\.env permissions." }
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
        $dbPassword = $null
        $securePassword = $null
    }
    Write-Host "backend\.env was created and protected." -ForegroundColor Green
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
    $found = @{}
    foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
        $command = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($command -and $command.Source -and (Test-Path -LiteralPath $command.Source -PathType Leaf)) {
            $found[$name] = $command.Source
        }
    }
    $roots = @()
    if ($env:ProgramFiles) { $roots += (Join-Path $env:ProgramFiles "PostgreSQL") }
    if ($env:ProgramW6432 -and $env:ProgramW6432 -ne $env:ProgramFiles) { $roots += (Join-Path $env:ProgramW6432 "PostgreSQL") }
    foreach ($root in $roots) {
        foreach ($version in @("16","17","18","15","14")) {
            $bin = Join-Path $root ($version + "\bin")
            foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
                $candidate = Join-Path $bin $name
                if (-not $found.ContainsKey($name) -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { $found[$name] = $candidate }
            }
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
function Get-DatabaseConnectionStatus {
    $result = [ordered]@{
        Status = "NOT TESTED"; Database = ""; Role = ""; Host = ""; Port = ""
        ServerVersion = ""; DatabaseSize = ""; DataDirectory = ""; PublicTables = ""
        HasDjangoMigrations = ""; Error = ""
    }
    try {
        $config = Read-AppConfig
        $result.Database = $config.POSTGRES_DB
        $result.Role = $config.POSTGRES_USER
        $result.Host = if ($config.POSTGRES_HOST) { $config.POSTGRES_HOST } else { "127.0.0.1" }
        $result.Port = if ($config.POSTGRES_PORT) { $config.POSTGRES_PORT } else { "5432" }
        $pg = Get-PostgresTools
        if (-not $pg.ContainsKey("psql.exe")) { throw "PostgreSQL psql.exe was not found." }
        $sql = "SELECT json_build_object('database',current_database(),'role',current_user,'server_version',current_setting('server_version'),'database_size',pg_size_pretty(pg_database_size(current_database())),'public_tables',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_django_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
        $env:PGPASSWORD = $config.POSTGRES_PASSWORD
        try {
            $output = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $result.Host -p $result.Port -U $result.Role -d $result.Database -Atc $sql 2>&1
            $exitCode = $LASTEXITCODE
        } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
        if ($exitCode -ne 0) {
            $result.Status = "FAILED"
            $result.Error = (($output | Out-String).Trim())
            return [pscustomobject]$result
        }
        $json = ((($output | Out-String).Trim()) | ConvertFrom-Json)
        $result.Status = "CONNECTED"
        $result.ServerVersion = [string]$json.server_version
        $result.DatabaseSize = [string]$json.database_size
        $result.DataDirectory = "Not exposed to application role (requires PostgreSQL administrator)"
        $result.PublicTables = [string]$json.public_tables
        $result.HasDjangoMigrations = [string]$json.has_django_migrations
    } catch {
        $result.Status = "FAILED"
        $result.Error = $_.Exception.Message
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
    return [pscustomobject]$result
}
function Show-DatabaseConnectionStatus {
    $status = Get-DatabaseConnectionStatus
    Write-Host ""
    Write-Host "ADMRAIL DATABASE CONNECTION AND STORAGE STATUS" -ForegroundColor Cyan
    Write-Host "Connection: $($status.Status)" -ForegroundColor $(if ($status.Status -eq "CONNECTED") { "Green" } else { "Red" })
    Write-Host "Configured database: $($status.Database)"
    Write-Host "Application role: $($status.Role)"
    Write-Host "PostgreSQL endpoint: $($status.Host):$($status.Port)"
    if ($status.Status -eq "CONNECTED") {
        Write-Host "Database exists and accepts the application credentials: YES" -ForegroundColor Green
        Write-Host "PostgreSQL version: $($status.ServerVersion)"
        Write-Host "Database size: $($status.DatabaseSize)"
        Write-Host "PostgreSQL data directory: $($status.DataDirectory)"
        Write-Host "Visible public tables: $($status.PublicTables)"
        Write-Host "Django migration table exists: $($status.HasDjangoMigrations)"
        if ($status.HasDjangoMigrations -eq "False") {
            Write-Host "Schema status: Django migration history is not present yet." -ForegroundColor Yellow
        } else {
            Write-Host "Schema status: Django migration history is present; pending migrations were not checked." -ForegroundColor Green
        }
    } else {
        Write-Host "Database connection: FAILED" -ForegroundColor Red
        Write-Host "Reason: $($status.Error)" -ForegroundColor Red
        Write-Host "No database, schema, or application data was changed." -ForegroundColor Yellow
    }
    Write-Log ("Database status check: {0}; database={1}; role={2}" -f $status.Status,$status.Database,$status.Role)
    return $status
}
function Show-Diagnostics {
    $python = $null
    try { $python = Get-AppPython } catch { }
    $pg = Get-PostgresTools
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    $dbStatus = Get-DatabaseConnectionStatus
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
        "Database connection: $($dbStatus.Status)",
        "Configured database: $($dbStatus.Database)",
        "Application role: $($dbStatus.Role)",
        "Database size: $($dbStatus.DatabaseSize)",
        "PostgreSQL data directory: $($dbStatus.DataDirectory)",
        "Visible public tables: $($dbStatus.PublicTables)",
        "Django migration table exists: $($dbStatus.HasDjangoMigrations)",
        "Database connection detail: $($dbStatus.Error)",
        "Recent toolkit log:",
        ((Get-Content -LiteralPath $LogFile -Tail 15 -ErrorAction SilentlyContinue) -join " | ")
    )
    $report = Join-Path $LogRoot ("diagnostics-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
    $lines | Set-Content -LiteralPath $report -Encoding UTF8
    Write-Host ($lines -join [Environment]::NewLine)
    Write-Host "Diagnostics report saved: $report" -ForegroundColor Green
    Write-Log "Diagnostics report created: $report"
}
function Set-BackupLocation {
    $python = Get-AppPython
    $backend = Join-Path $script:AppRoot "backend"
    $drives = @([System.IO.DriveInfo]::GetDrives() | Where-Object {
        $_.IsReady -and ($_.DriveType -eq [System.IO.DriveType]::Fixed -or $_.DriveType -eq [System.IO.DriveType]::Removable)
    } | Sort-Object @{ Expression = { if ($_.Name.TrimEnd("\").ToUpperInvariant() -eq "C:") { 1 } else { 0 } } }, @{ Expression = { $_.AvailableFreeSpace }; Descending = $true })
    if ($drives.Count -eq 0) { throw "No ready local or removable drive was detected." }

    Write-Host ""
    Write-Host "AVAILABLE BACKUP DRIVES" -ForegroundColor Cyan
    for ($i = 0; $i -lt $drives.Count; $i++) {
        $freeGB = [math]::Round($drives[$i].AvailableFreeSpace / 1GB, 1)
        $systemTag = if ($drives[$i].Name.TrimEnd("\").ToUpperInvariant() -eq "C:") { " (SYSTEM DRIVE)" } else { "" }
        Write-Host ("{0}) {1} - {2} GB free{3}" -f ($i + 1), $drives[$i].Name, $freeGB, $systemTag)
    }
    $preferred = $drives | Where-Object { $_.Name.TrimEnd("\").ToUpperInvariant() -ne "C:" } | Select-Object -First 1
    if (-not $preferred) { $preferred = $drives[0] }
    $defaultPath = Join-Path $preferred.Name "AdmRailBackups"
    $enteredPath = Read-Host "Backup folder path [$defaultPath]"
    $backupPath = if ([string]::IsNullOrWhiteSpace($enteredPath)) { $defaultPath } else { $enteredPath.Trim().Trim('"') }
    if (-not [System.IO.Path]::IsPathRooted($backupPath)) { throw "Enter an absolute folder path, for example K:\AdmRailBackups." }
    $backupPath = [System.IO.Path]::GetFullPath($backupPath)

    $root = [System.IO.Path]::GetPathRoot($backupPath)
    if ($root.TrimEnd("\").ToUpperInvariant() -eq "C:") {
        Write-Host "WARNING: This location is on the Windows system drive. A disk failure may affect both the ERP and its backups." -ForegroundColor Yellow
        $approval = Read-Host "Type USE-C-DRIVE to confirm this location"
        if ($approval -cne "USE-C-DRIVE") { Write-Host "Cancelled. Backup settings were not changed."; return }
    }

    New-Item -ItemType Directory -Force -Path $backupPath -ErrorAction Stop | Out-Null
    $probe = Join-Path $backupPath (".admrail-write-test-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [System.IO.File]::WriteAllText($probe, "AdmRail backup destination test")
    } finally {
        if (Test-Path -LiteralPath $probe -PathType Leaf) { Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue }
    }

    $env:ADMRAIL_BACKUP_PATH = $backupPath
    Push-Location $backend
    try {
        $output = & $python manage.py shell -c "import os; from core.models import BackupConfiguration; c, _ = BackupConfiguration.objects.get_or_create(pk=1); c.backup_path = os.environ['ADMRAIL_BACKUP_PATH']; c.enabled = True; c.save(); print(c.backup_path)" 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw ("Could not save backup settings: " + (($output | Out-String).Trim())) }
    } finally {
        Pop-Location
        Remove-Item Env:ADMRAIL_BACKUP_PATH -ErrorAction SilentlyContinue
    }

    Push-Location $backend
    try {
        $verified = @(& $python manage.py get_backup_configuration 2>&1)
        $verifyExitCode = $LASTEXITCODE
        $verifiedPath = [string]($verified | Select-Object -Last 1)
        if ($verifyExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($verifiedPath) -or $verifiedPath.Trim() -ne $backupPath) {
            throw "Backup destination was saved but could not be verified. Review the toolkit log before creating a backup."
        }
    } finally { Pop-Location }

    Write-Host "Backup destination configured and verified:" -ForegroundColor Green
    Write-Host $backupPath -ForegroundColor Green
    Write-Host "Only the backup configuration was updated. ERP transactions and accounting data were not changed." -ForegroundColor Yellow
    Write-Log ("Backup destination configured: " + $backupPath)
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
function Write-AppConfigValue([string]$Key,[string]$Value) {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) { throw "backend\.env was not found." }
    $acl = Get-Acl -LiteralPath $envFile
    $lines = [System.Collections.Generic.List[string]]::new()
    $found = $false
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match ('^\s*(?:export\s+)?' + [regex]::Escape($Key) + '\s*=')) {
            $lines.Add("$Key=$Value")
            $found = $true
        } else {
            $lines.Add($line)
        }
    }
    if (-not $found) { $lines.Add("$Key=$Value") }
    $temporary = "$envFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllLines($temporary,$lines,(New-Object System.Text.UTF8Encoding($false)))
        Set-Acl -LiteralPath $temporary -AclObject $acl
        Move-Item -LiteralPath $temporary -Destination $envFile -Force -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue }
    }
}
function New-GuidedApplicationPassword {
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','A').Replace('/','B')
}
function Invoke-AdminPsql([string]$Sql,[string]$Database = "postgres") {
    $pg = Get-PostgresTools
    if (-not $pg.ContainsKey("psql.exe")) { throw "PostgreSQL psql.exe was not found." }
    $config = Read-AppConfig
    $hostName = if ($config.POSTGRES_HOST) { $config.POSTGRES_HOST } else { "127.0.0.1" }
    $port = if ($config.POSTGRES_PORT) { $config.POSTGRES_PORT } else { "5432" }
    $env:PGPASSWORD = $script:AdminPassword
    try {
        $output = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $hostName -p $port -U postgres -d $Database -Atc $Sql 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw ("PostgreSQL administrator command failed: " + (($output | Out-String).Trim())) }
        return (($output | Out-String).Trim())
    } finally {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Invoke-AdminSqlFile([string]$Sql) {
    $pg = Get-PostgresTools
    if (-not $pg.ContainsKey("psql.exe")) { throw "PostgreSQL psql.exe was not found." }
    $config = Read-AppConfig
    $hostName = if ($config.POSTGRES_HOST) { $config.POSTGRES_HOST } else { "127.0.0.1" }
    $port = if ($config.POSTGRES_PORT) { $config.POSTGRES_PORT } else { "5432" }
    $sqlFile = Join-Path $env:TEMP ("admrail-guided-" + [guid]::NewGuid().ToString("N") + ".sql")
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        [IO.File]::WriteAllText($sqlFile,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        & (Join-Path $env:SystemRoot "System32\icacls.exe") $sqlFile /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary PostgreSQL command file." }
        $env:PGPASSWORD = $script:AdminPassword
        $output = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $hostName -p $port -U postgres -d postgres -f $sqlFile 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw ("PostgreSQL administrator operation failed: " + (($output | Out-String).Trim())) }
    } finally {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $sqlFile) { Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue }
    }
}
function Save-EnvironmentSnapshot {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $snapshot = "$envFile.before-guided-setup-$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
    Copy-Item -LiteralPath $envFile -Destination $snapshot -ErrorAction Stop
    try {
        $acl = Get-Acl -LiteralPath $envFile
        Set-Acl -LiteralPath $snapshot -AclObject $acl
    } catch {
        Remove-Item -LiteralPath $snapshot -Force -ErrorAction SilentlyContinue
        throw "Could not preserve the existing backend\.env securely. No setup changes were made."
    }
    Write-Host "A protected configuration snapshot was saved: $([IO.Path]::GetFileName($snapshot))" -ForegroundColor Green
    Write-Log "Protected environment snapshot created before guided setup."
}
function Invoke-GuidedSetupRepair {
    Write-Host ""
    Write-Host "GUIDED ADMRAIL SETUP / REPAIR" -ForegroundColor Cyan
    Write-Host "This workflow preserves existing encryption keys and never deletes an existing database." -ForegroundColor Yellow
    $backend = Join-Path $script:AppRoot "backend"
    $frontend = Join-Path $script:AppRoot "frontend"
    $envFile = Join-Path $backend ".env"
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    if (-not $service) { throw "PostgreSQL 16 Windows service was not found." }
    if ($service.Status -ne "Running") { throw "PostgreSQL 16 service is stopped. Start it, then retry." }
    $pg = Get-PostgresTools
    if (-not $pg.ContainsKey("psql.exe")) { throw "PostgreSQL psql.exe was not found in PATH or the standard installation folders." }
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
        throw "backend\.env is missing. Run option 8 first to create the configuration; this workflow will not invent replacement encryption keys."
    }
    $python = Get-AppPython
    $pythonVersion = (& $python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')").Trim()
    if ($LASTEXITCODE -ne 0 -or $pythonVersion -ne "3.12") { throw "The application Python environment must be Python 3.12. Run option 7 to repair it." }
    $config = Read-AppConfig
    $required = @("DJANGO_SECRET_KEY","MFA_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEY","FIELD_HASH_KEY","POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")
    $missing = @($required | Where-Object { -not $config[$_] -or $config[$_] -match '^replace-' })
    if ($missing.Count -gt 0) { throw "backend\.env is incomplete ($($missing -join ', ')). Existing keys were not changed." }
    if ($config.POSTGRES_DB -notmatch '^[A-Za-z][A-Za-z0-9_]+
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
        Write-Host "11) Guided setup / repair (database login, safe migrations, admin, frontend, launch)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
                "11" { Invoke-GuidedSetupRepair }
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
 -or $config.POSTGRES_USER -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
        throw "Configured PostgreSQL database or role name is invalid."
    }
    Save-EnvironmentSnapshot

    $connection = Get-DatabaseConnectionStatus
    if ($connection.Status -ne "CONNECTED") {
        Write-Host "The application login failed. The toolkit will verify the PostgreSQL administrator login, then repair only the application role password." -ForegroundColor Yellow
        $secureAdmin = Read-Host "Enter PostgreSQL administrator (postgres) password" -AsSecureString
        $script:AdminPassword = Convert-SecureStringToPlainText $secureAdmin
        if ([string]::IsNullOrWhiteSpace($script:AdminPassword)) { throw "PostgreSQL administrator password is required." }
        try {
            $null = Invoke-AdminPsql "SELECT 1;" "postgres"
            $roleSqlName = '"' + $config.POSTGRES_USER.Replace('"','""') + '"'
            $dbLiteral = $config.POSTGRES_DB.Replace("'","''")
            $roleLiteral = $config.POSTGRES_USER.Replace("'","''")
            $stateJson = Invoke-AdminPsql "SELECT json_build_object('role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='$roleLiteral'),'database_exists',EXISTS(SELECT 1 FROM pg_database WHERE datname='$dbLiteral'),'database_owner',(SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='$dbLiteral'))::text;" "postgres"
            $state = $stateJson | ConvertFrom-Json
            if (-not $state.role_exists -and $state.database_exists) {
                throw "The configured application role is missing while its database still exists. No role or database was changed; use the database manager to inspect ownership first."
            }
            if ($state.database_exists -and $state.database_owner -and $state.database_owner -ne $config.POSTGRES_USER) {
                throw "The existing database is owned by [$($state.database_owner)], not [$($config.POSTGRES_USER)]. No credentials or database ownership were changed; inspect it with the database manager first."
            }
            $oldPassword = $config.POSTGRES_PASSWORD
            $newPassword = New-GuidedApplicationPassword
            $escapedPassword = $newPassword.Replace("'","''")
            if ($state.role_exists) {
                Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            } else {
                Invoke-AdminSqlFile ("CREATE ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            }
            try {
                Write-AppConfigValue "POSTGRES_PASSWORD" $newPassword
            } catch {
                if ($state.role_exists) {
                    $rollbackPassword = $oldPassword.Replace("'","''")
                    try { Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $rollbackPassword + "';") }
                    catch { throw "CRITICAL: backend\.env update failed and PostgreSQL password rollback failed. Keep the database and recover credentials before restarting." }
                } else {
                    try { Invoke-AdminSqlFile ("DROP ROLE " + $roleSqlName + ";") } catch { }
                }
                throw "Could not update backend\.env. The PostgreSQL password change was rolled back where possible."
            }
            if (-not $state.database_exists) {
                $quotedDb = '"' + $config.POSTGRES_DB.Replace('"','""') + '"'
                Invoke-AdminSqlFile ("CREATE DATABASE " + $quotedDb + " OWNER " + $roleSqlName + " ENCODING 'UTF8' TEMPLATE template0;")
                Write-Host "The missing application database was created. No existing database was deleted." -ForegroundColor Green
            } elseif ($state.database_owner -ne $config.POSTGRES_USER) {
                Write-Host "Database owner is [$($state.database_owner)], not [$($config.POSTGRES_USER)]. Existing ownership was not changed." -ForegroundColor Yellow
            }
        } finally {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            $script:AdminPassword = $null
            $secureAdmin = $null
            $newPassword = $null
            $escapedPassword = $null
        }
        $connection = Get-DatabaseConnectionStatus
        if ($connection.Status -ne "CONNECTED") { throw "Application database login still fails after credential repair: $($connection.Error)" }
        Write-Host "Application database credentials now match PostgreSQL." -ForegroundColor Green
    } else {
        Write-Host "Application database login is already valid. No PostgreSQL password or encryption key was changed." -ForegroundColor Green
    }

    $schemaSql = "SELECT json_build_object('table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
    $pg = Get-PostgresTools
    $config = Read-AppConfig
    $env:PGPASSWORD = $config.POSTGRES_PASSWORD
    try {
        $schemaOutput = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $config.POSTGRES_HOST -p $config.POSTGRES_PORT -U $config.POSTGRES_USER -d $config.POSTGRES_DB -Atc $schemaSql 2>&1
        $schemaExit = $LASTEXITCODE
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    if ($schemaExit -ne 0) { throw ("Could not inspect the application database schema: " + (($schemaOutput | Out-String).Trim())) }
    $schema = (($schemaOutput | Out-String).Trim()) | ConvertFrom-Json
    if ([int]$schema.table_count -gt 0 -and -not [bool]$schema.has_migrations) {
        throw "The database contains tables but no Django migration history. Automatic initialization is refused to protect existing data."
    }
    if ([int]$schema.table_count -gt 0) {
        Write-Host "Existing database detected ($($schema.table_count) public tables). Creating a fresh encrypted backup before migration checks." -ForegroundColor Yellow
        Invoke-Backup
    } else {
        Write-Host "The database is empty. No pre-migration backup is required." -ForegroundColor Cyan
    }

    Push-Location $backend
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed. No migration was applied." }
        $plan = @(& $python manage.py migrate --plan 2>&1)
        $planExit = $LASTEXITCODE
        $plan | ForEach-Object { Write-Host $_ }
        if ($planExit -ne 0) { throw "Could not read the Django migration plan." }
        if ((Read-Host "Type APPLY to apply the migration plan (any other input cancels)") -cne "APPLY") {
            Write-Host "Migration cancelled. Existing database and application data were preserved." -ForegroundColor Yellow
            return
        }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration failed. Keep the database and encrypted backup; do not delete either." }
        & $python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Reference data initialization failed. Keep the database and .env for diagnosis." }

        $superusers = & $python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect administrator accounts." }
        if ([int]($superusers | Select-Object -Last 1) -eq 0) {
            Write-Host "No Django superuser exists. Create the first administrator now." -ForegroundColor Cyan
            & $python manage.py createsuperuser
            if ($LASTEXITCODE -ne 0) { throw "Administrator creation did not complete." }
        }
        $owners = & $python manage.py shell -c "from companies.models import PlatformOwner; print(PlatformOwner.objects.filter(is_active=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect platform owner registration." }
        if ([int]($owners | Select-Object -Last 1) -eq 0) {
            $ownerUsername = (Read-Host "Username of the first active Django superuser to register as platform owner").Trim()
            if (-not $ownerUsername) { throw "Platform owner username is required." }
            & $python manage.py bootstrap_platform_owner --username $ownerUsername
            if ($LASTEXITCODE -ne 0) { throw "Platform owner registration failed." }
        }
    } finally { Pop-Location }

    if (-not (Test-Path -LiteralPath (Join-Path $frontend "package-lock.json") -PathType Leaf)) {
        throw "frontend\package-lock.json is missing. Backend setup completed, but frontend installation was not attempted."
    }
    $nodeCommand = Get-Command "node.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $nodeCommand) { throw "Node.js 22 or newer was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    $nodeVersion = (& $nodeCommand.Source --version).Trim()
    $nodeMajor = 0
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v?(\d+)\.' -or -not [int]::TryParse($Matches[1],[ref]$nodeMajor) -or $nodeMajor -lt 22) {
        throw "Node.js 22 or newer is required. Detected version: $nodeVersion"
    }
    $npmPath = $null
    $npmCommand = Get-Command "npm.cmd" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($npmCommand) { $npmPath = $npmCommand.Source }
    if (-not $npmPath) {
        $candidateNpm = Join-Path $env:ProgramFiles "nodejs\npm.cmd"
        if (Test-Path -LiteralPath $candidateNpm -PathType Leaf) { $npmPath = $candidateNpm }
    }
    if (-not $npmPath) { throw "npm.cmd was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    Push-Location $frontend
    try {
        Write-Host "Installing the locked frontend dependencies with npm.cmd ci..." -ForegroundColor Cyan
        & $npmPath ci
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed. Backend/database setup remains intact." }
    } finally { Pop-Location }

    $backendListener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $backendListener) {
        Start-Process -FilePath $python -WorkingDirectory $backend -ArgumentList @("manage.py","runserver","127.0.0.1:8000") | Out-Null
    }
    $frontendListener = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if (-not $frontendListener) {
        $cmd = Join-Path $env:SystemRoot "System32\cmd.exe"
        Start-Process -FilePath $cmd -WorkingDirectory $frontend -ArgumentList @("/c","npm.cmd run dev -- --host 127.0.0.1") | Out-Null
    }
    Write-Host ""
    Write-Host "GUIDED SETUP COMPLETED." -ForegroundColor Green
    Write-Host "Backend: http://127.0.0.1:8000"
    Write-Host "Frontend: http://127.0.0.1:5173"
    Write-Host "Existing databases were never deleted. Existing encryption keys were preserved." -ForegroundColor Green
    Write-Log "Guided setup/repair completed."
}

try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
 -or $config.POSTGRES_DB.Length -gt 63 -or $config.POSTGRES_DB.Length -lt 3 -or $config.POSTGRES_USER -notmatch '^[A-Za-z][A-Za-z0-9_]+
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
        Write-Host "11) Guided setup / repair (database login, safe migrations, admin, frontend, launch)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
                "11" { Invoke-GuidedSetupRepair }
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
 -or $config.POSTGRES_USER -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
        throw "Configured PostgreSQL database or role name is invalid."
    }
    Save-EnvironmentSnapshot

    $connection = Get-DatabaseConnectionStatus
    if ($connection.Status -ne "CONNECTED") {
        Write-Host "The application login failed. The toolkit will verify the PostgreSQL administrator login, then repair only the application role password." -ForegroundColor Yellow
        $secureAdmin = Read-Host "Enter PostgreSQL administrator (postgres) password" -AsSecureString
        $script:AdminPassword = Convert-SecureStringToPlainText $secureAdmin
        if ([string]::IsNullOrWhiteSpace($script:AdminPassword)) { throw "PostgreSQL administrator password is required." }
        try {
            $null = Invoke-AdminPsql "SELECT 1;" "postgres"
            $roleSqlName = '"' + $config.POSTGRES_USER.Replace('"','""') + '"'
            $dbLiteral = $config.POSTGRES_DB.Replace("'","''")
            $roleLiteral = $config.POSTGRES_USER.Replace("'","''")
            $stateJson = Invoke-AdminPsql "SELECT json_build_object('role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='$roleLiteral'),'database_exists',EXISTS(SELECT 1 FROM pg_database WHERE datname='$dbLiteral'),'database_owner',(SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='$dbLiteral'))::text;" "postgres"
            $state = $stateJson | ConvertFrom-Json
            if (-not $state.role_exists -and $state.database_exists) {
                throw "The configured application role is missing while its database still exists. No role or database was changed; use the database manager to inspect ownership first."
            }
            if ($state.database_exists -and $state.database_owner -and $state.database_owner -ne $config.POSTGRES_USER) {
                throw "The existing database is owned by [$($state.database_owner)], not [$($config.POSTGRES_USER)]. No credentials or database ownership were changed; inspect it with the database manager first."
            }
            $oldPassword = $config.POSTGRES_PASSWORD
            $newPassword = New-GuidedApplicationPassword
            $escapedPassword = $newPassword.Replace("'","''")
            if ($state.role_exists) {
                Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            } else {
                Invoke-AdminSqlFile ("CREATE ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            }
            try {
                Write-AppConfigValue "POSTGRES_PASSWORD" $newPassword
            } catch {
                if ($state.role_exists) {
                    $rollbackPassword = $oldPassword.Replace("'","''")
                    try { Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $rollbackPassword + "';") }
                    catch { throw "CRITICAL: backend\.env update failed and PostgreSQL password rollback failed. Keep the database and recover credentials before restarting." }
                } else {
                    try { Invoke-AdminSqlFile ("DROP ROLE " + $roleSqlName + ";") } catch { }
                }
                throw "Could not update backend\.env. The PostgreSQL password change was rolled back where possible."
            }
            if (-not $state.database_exists) {
                $quotedDb = '"' + $config.POSTGRES_DB.Replace('"','""') + '"'
                Invoke-AdminSqlFile ("CREATE DATABASE " + $quotedDb + " OWNER " + $roleSqlName + " ENCODING 'UTF8' TEMPLATE template0;")
                Write-Host "The missing application database was created. No existing database was deleted." -ForegroundColor Green
            } elseif ($state.database_owner -ne $config.POSTGRES_USER) {
                Write-Host "Database owner is [$($state.database_owner)], not [$($config.POSTGRES_USER)]. Existing ownership was not changed." -ForegroundColor Yellow
            }
        } finally {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            $script:AdminPassword = $null
            $secureAdmin = $null
            $newPassword = $null
            $escapedPassword = $null
        }
        $connection = Get-DatabaseConnectionStatus
        if ($connection.Status -ne "CONNECTED") { throw "Application database login still fails after credential repair: $($connection.Error)" }
        Write-Host "Application database credentials now match PostgreSQL." -ForegroundColor Green
    } else {
        Write-Host "Application database login is already valid. No PostgreSQL password or encryption key was changed." -ForegroundColor Green
    }

    $schemaSql = "SELECT json_build_object('table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
    $pg = Get-PostgresTools
    $config = Read-AppConfig
    $env:PGPASSWORD = $config.POSTGRES_PASSWORD
    try {
        $schemaOutput = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $config.POSTGRES_HOST -p $config.POSTGRES_PORT -U $config.POSTGRES_USER -d $config.POSTGRES_DB -Atc $schemaSql 2>&1
        $schemaExit = $LASTEXITCODE
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    if ($schemaExit -ne 0) { throw ("Could not inspect the application database schema: " + (($schemaOutput | Out-String).Trim())) }
    $schema = (($schemaOutput | Out-String).Trim()) | ConvertFrom-Json
    if ([int]$schema.table_count -gt 0 -and -not [bool]$schema.has_migrations) {
        throw "The database contains tables but no Django migration history. Automatic initialization is refused to protect existing data."
    }
    if ([int]$schema.table_count -gt 0) {
        Write-Host "Existing database detected ($($schema.table_count) public tables). Creating a fresh encrypted backup before migration checks." -ForegroundColor Yellow
        Invoke-Backup
    } else {
        Write-Host "The database is empty. No pre-migration backup is required." -ForegroundColor Cyan
    }

    Push-Location $backend
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed. No migration was applied." }
        $plan = @(& $python manage.py migrate --plan 2>&1)
        $planExit = $LASTEXITCODE
        $plan | ForEach-Object { Write-Host $_ }
        if ($planExit -ne 0) { throw "Could not read the Django migration plan." }
        if ((Read-Host "Type APPLY to apply the migration plan (any other input cancels)") -cne "APPLY") {
            Write-Host "Migration cancelled. Existing database and application data were preserved." -ForegroundColor Yellow
            return
        }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration failed. Keep the database and encrypted backup; do not delete either." }
        & $python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Reference data initialization failed. Keep the database and .env for diagnosis." }

        $superusers = & $python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect administrator accounts." }
        if ([int]($superusers | Select-Object -Last 1) -eq 0) {
            Write-Host "No Django superuser exists. Create the first administrator now." -ForegroundColor Cyan
            & $python manage.py createsuperuser
            if ($LASTEXITCODE -ne 0) { throw "Administrator creation did not complete." }
        }
        $owners = & $python manage.py shell -c "from companies.models import PlatformOwner; print(PlatformOwner.objects.filter(is_active=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect platform owner registration." }
        if ([int]($owners | Select-Object -Last 1) -eq 0) {
            $ownerUsername = (Read-Host "Username of the first active Django superuser to register as platform owner").Trim()
            if (-not $ownerUsername) { throw "Platform owner username is required." }
            & $python manage.py bootstrap_platform_owner --username $ownerUsername
            if ($LASTEXITCODE -ne 0) { throw "Platform owner registration failed." }
        }
    } finally { Pop-Location }

    if (-not (Test-Path -LiteralPath (Join-Path $frontend "package-lock.json") -PathType Leaf)) {
        throw "frontend\package-lock.json is missing. Backend setup completed, but frontend installation was not attempted."
    }
    $nodeCommand = Get-Command "node.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $nodeCommand) { throw "Node.js 22 or newer was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    $nodeVersion = (& $nodeCommand.Source --version).Trim()
    $nodeMajor = 0
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v?(\d+)\.' -or -not [int]::TryParse($Matches[1],[ref]$nodeMajor) -or $nodeMajor -lt 22) {
        throw "Node.js 22 or newer is required. Detected version: $nodeVersion"
    }
    $npmPath = $null
    $npmCommand = Get-Command "npm.cmd" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($npmCommand) { $npmPath = $npmCommand.Source }
    if (-not $npmPath) {
        $candidateNpm = Join-Path $env:ProgramFiles "nodejs\npm.cmd"
        if (Test-Path -LiteralPath $candidateNpm -PathType Leaf) { $npmPath = $candidateNpm }
    }
    if (-not $npmPath) { throw "npm.cmd was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    Push-Location $frontend
    try {
        Write-Host "Installing the locked frontend dependencies with npm.cmd ci..." -ForegroundColor Cyan
        & $npmPath ci
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed. Backend/database setup remains intact." }
    } finally { Pop-Location }

    $backendListener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $backendListener) {
        Start-Process -FilePath $python -WorkingDirectory $backend -ArgumentList @("manage.py","runserver","127.0.0.1:8000") | Out-Null
    }
    $frontendListener = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if (-not $frontendListener) {
        $cmd = Join-Path $env:SystemRoot "System32\cmd.exe"
        Start-Process -FilePath $cmd -WorkingDirectory $frontend -ArgumentList @("/c","npm.cmd run dev -- --host 127.0.0.1") | Out-Null
    }
    Write-Host ""
    Write-Host "GUIDED SETUP COMPLETED." -ForegroundColor Green
    Write-Host "Backend: http://127.0.0.1:8000"
    Write-Host "Frontend: http://127.0.0.1:5173"
    Write-Host "Existing databases were never deleted. Existing encryption keys were preserved." -ForegroundColor Green
    Write-Log "Guided setup/repair completed."
}

try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
 -or $config.POSTGRES_USER.Length -gt 63 -or $config.POSTGRES_USER.Length -lt 3) {
        throw "Configured PostgreSQL database or role name is invalid."
    }
    Save-EnvironmentSnapshot

    $connection = Get-DatabaseConnectionStatus
    if ($connection.Status -ne "CONNECTED") {
        Write-Host "The application login failed. The toolkit will verify the PostgreSQL administrator login, then repair only the application role password." -ForegroundColor Yellow
        $secureAdmin = Read-Host "Enter PostgreSQL administrator (postgres) password" -AsSecureString
        $script:AdminPassword = Convert-SecureStringToPlainText $secureAdmin
        if ([string]::IsNullOrWhiteSpace($script:AdminPassword)) { throw "PostgreSQL administrator password is required." }
        try {
            $null = Invoke-AdminPsql "SELECT 1;" "postgres"
            $roleSqlName = '"' + $config.POSTGRES_USER.Replace('"','""') + '"'
            $dbLiteral = $config.POSTGRES_DB.Replace("'","''")
            $roleLiteral = $config.POSTGRES_USER.Replace("'","''")
            $stateJson = Invoke-AdminPsql "SELECT json_build_object('role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='$roleLiteral'),'database_exists',EXISTS(SELECT 1 FROM pg_database WHERE datname='$dbLiteral'),'database_owner',(SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='$dbLiteral'))::text;" "postgres"
            $state = $stateJson | ConvertFrom-Json
            if (-not $state.role_exists -and $state.database_exists) {
                throw "The configured application role is missing while its database still exists. No role or database was changed; use the database manager to inspect ownership first."
            }
            if ($state.database_exists -and $state.database_owner -and $state.database_owner -ne $config.POSTGRES_USER) {
                throw "The existing database is owned by [$($state.database_owner)], not [$($config.POSTGRES_USER)]. No credentials or database ownership were changed; inspect it with the database manager first."
            }
            $oldPassword = $config.POSTGRES_PASSWORD
            $newPassword = New-GuidedApplicationPassword
            $escapedPassword = $newPassword.Replace("'","''")
            if ($state.role_exists) {
                Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            } else {
                Invoke-AdminSqlFile ("CREATE ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            }
            try {
                Write-AppConfigValue "POSTGRES_PASSWORD" $newPassword
            } catch {
                if ($state.role_exists) {
                    $rollbackPassword = $oldPassword.Replace("'","''")
                    try { Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $rollbackPassword + "';") }
                    catch { throw "CRITICAL: backend\.env update failed and PostgreSQL password rollback failed. Keep the database and recover credentials before restarting." }
                } else {
                    try { Invoke-AdminSqlFile ("DROP ROLE " + $roleSqlName + ";") } catch { }
                }
                throw "Could not update backend\.env. The PostgreSQL password change was rolled back where possible."
            }
            if (-not $state.database_exists) {
                $quotedDb = '"' + $config.POSTGRES_DB.Replace('"','""') + '"'
                Invoke-AdminSqlFile ("CREATE DATABASE " + $quotedDb + " OWNER " + $roleSqlName + " ENCODING 'UTF8' TEMPLATE template0;")
                Write-Host "The missing application database was created. No existing database was deleted." -ForegroundColor Green
            } elseif ($state.database_owner -ne $config.POSTGRES_USER) {
                Write-Host "Database owner is [$($state.database_owner)], not [$($config.POSTGRES_USER)]. Existing ownership was not changed." -ForegroundColor Yellow
            }
        } finally {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            $script:AdminPassword = $null
            $secureAdmin = $null
            $newPassword = $null
            $escapedPassword = $null
        }
        $connection = Get-DatabaseConnectionStatus
        if ($connection.Status -ne "CONNECTED") { throw "Application database login still fails after credential repair: $($connection.Error)" }
        Write-Host "Application database credentials now match PostgreSQL." -ForegroundColor Green
    } else {
        Write-Host "Application database login is already valid. No PostgreSQL password or encryption key was changed." -ForegroundColor Green
    }

    $schemaSql = "SELECT json_build_object('table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
    $pg = Get-PostgresTools
    $config = Read-AppConfig
    $hostName = if ($config.POSTGRES_HOST) { $config.POSTGRES_HOST } else { "127.0.0.1" }
    $port = if ($config.POSTGRES_PORT) { $config.POSTGRES_PORT } else { "5432" }
    $env:PGPASSWORD = $config.POSTGRES_PASSWORD
    try {
        $schemaOutput = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $hostName -p $port -U $config.POSTGRES_USER -d $config.POSTGRES_DB -Atc $schemaSql 2>&1
        $schemaExit = $LASTEXITCODE
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    if ($schemaExit -ne 0) { throw ("Could not inspect the application database schema: " + (($schemaOutput | Out-String).Trim())) }
    $schema = (($schemaOutput | Out-String).Trim()) | ConvertFrom-Json
    if ([int]$schema.table_count -gt 0 -and -not [bool]$schema.has_migrations) {
        throw "The database contains tables but no Django migration history. Automatic initialization is refused to protect existing data."
    }
    if ([int]$schema.table_count -gt 0) {
        Write-Host "Existing database detected ($($schema.table_count) public tables). Creating a fresh encrypted backup before migration checks." -ForegroundColor Yellow
        Invoke-Backup
    } else {
        Write-Host "The database is empty. No pre-migration backup is required." -ForegroundColor Cyan
    }

    Push-Location $backend
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed. No migration was applied." }
        $plan = @(& $python manage.py migrate --plan 2>&1)
        $planExit = $LASTEXITCODE
        $plan | ForEach-Object { Write-Host $_ }
        if ($planExit -ne 0) { throw "Could not read the Django migration plan." }
        if ((Read-Host "Type APPLY to apply the migration plan (any other input cancels)") -cne "APPLY") {
            Write-Host "Migration cancelled. Existing database and application data were preserved." -ForegroundColor Yellow
            return
        }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration failed. Keep the database and encrypted backup; do not delete either." }
        & $python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Reference data initialization failed. Keep the database and .env for diagnosis." }

        $superusers = & $python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect administrator accounts." }
        if ([int]($superusers | Select-Object -Last 1) -eq 0) {
            Write-Host "No Django superuser exists. Create the first administrator now." -ForegroundColor Cyan
            & $python manage.py createsuperuser
            if ($LASTEXITCODE -ne 0) { throw "Administrator creation did not complete." }
        }
        $owners = & $python manage.py shell -c "from companies.models import PlatformOwner; print(PlatformOwner.objects.filter(is_active=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect platform owner registration." }
        if ([int]($owners | Select-Object -Last 1) -eq 0) {
            $ownerUsername = (Read-Host "Username of the first active Django superuser to register as platform owner").Trim()
            if (-not $ownerUsername) { throw "Platform owner username is required." }
            & $python manage.py bootstrap_platform_owner --username $ownerUsername
            if ($LASTEXITCODE -ne 0) { throw "Platform owner registration failed." }
        }
    } finally { Pop-Location }

    if (-not (Test-Path -LiteralPath (Join-Path $frontend "package-lock.json") -PathType Leaf)) {
        throw "frontend\package-lock.json is missing. Backend setup completed, but frontend installation was not attempted."
    }
    $nodeCommand = Get-Command "node.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $nodeCommand) { throw "Node.js 22 or newer was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    $nodeVersion = (& $nodeCommand.Source --version).Trim()
    $nodeMajor = 0
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v?(\d+)\.' -or -not [int]::TryParse($Matches[1],[ref]$nodeMajor) -or $nodeMajor -lt 22) {
        throw "Node.js 22 or newer is required. Detected version: $nodeVersion"
    }
    $npmPath = $null
    $npmCommand = Get-Command "npm.cmd" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($npmCommand) { $npmPath = $npmCommand.Source }
    if (-not $npmPath) {
        $candidateNpm = Join-Path $env:ProgramFiles "nodejs\npm.cmd"
        if (Test-Path -LiteralPath $candidateNpm -PathType Leaf) { $npmPath = $candidateNpm }
    }
    if (-not $npmPath) { throw "npm.cmd was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    Push-Location $frontend
    try {
        Write-Host "Installing the locked frontend dependencies with npm.cmd ci..." -ForegroundColor Cyan
        & $npmPath ci
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed. Backend/database setup remains intact." }
    } finally { Pop-Location }

    $backendListener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $backendListener) {
        Start-Process -FilePath $python -WorkingDirectory $backend -ArgumentList @("manage.py","runserver","127.0.0.1:8000") | Out-Null
    }
    $frontendListener = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if (-not $frontendListener) {
        $cmd = Join-Path $env:SystemRoot "System32\cmd.exe"
        Start-Process -FilePath $cmd -WorkingDirectory $frontend -ArgumentList @("/c","npm.cmd run dev -- --host 127.0.0.1") | Out-Null
    }
    Write-Host ""
    Write-Host "GUIDED SETUP COMPLETED." -ForegroundColor Green
    Write-Host "Backend: http://127.0.0.1:8000"
    Write-Host "Frontend: http://127.0.0.1:5173"
    Write-Host "Existing databases were never deleted. Existing encryption keys were preserved." -ForegroundColor Green
    Write-Log "Guided setup/repair completed."
}

    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
        Write-Host "11) Guided setup / repair (database login, safe migrations, admin, frontend, launch)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
                "11" { Invoke-GuidedSetupRepair }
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
 -or $config.POSTGRES_USER -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
        throw "Configured PostgreSQL database or role name is invalid."
    }
    Save-EnvironmentSnapshot

    $connection = Get-DatabaseConnectionStatus
    if ($connection.Status -ne "CONNECTED") {
        Write-Host "The application login failed. The toolkit will verify the PostgreSQL administrator login, then repair only the application role password." -ForegroundColor Yellow
        $secureAdmin = Read-Host "Enter PostgreSQL administrator (postgres) password" -AsSecureString
        $script:AdminPassword = Convert-SecureStringToPlainText $secureAdmin
        if ([string]::IsNullOrWhiteSpace($script:AdminPassword)) { throw "PostgreSQL administrator password is required." }
        try {
            $null = Invoke-AdminPsql "SELECT 1;" "postgres"
            $roleSqlName = '"' + $config.POSTGRES_USER.Replace('"','""') + '"'
            $dbLiteral = $config.POSTGRES_DB.Replace("'","''")
            $roleLiteral = $config.POSTGRES_USER.Replace("'","''")
            $stateJson = Invoke-AdminPsql "SELECT json_build_object('role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='$roleLiteral'),'database_exists',EXISTS(SELECT 1 FROM pg_database WHERE datname='$dbLiteral'),'database_owner',(SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='$dbLiteral'))::text;" "postgres"
            $state = $stateJson | ConvertFrom-Json
            if (-not $state.role_exists -and $state.database_exists) {
                throw "The configured application role is missing while its database still exists. No role or database was changed; use the database manager to inspect ownership first."
            }
            if ($state.database_exists -and $state.database_owner -and $state.database_owner -ne $config.POSTGRES_USER) {
                throw "The existing database is owned by [$($state.database_owner)], not [$($config.POSTGRES_USER)]. No credentials or database ownership were changed; inspect it with the database manager first."
            }
            $oldPassword = $config.POSTGRES_PASSWORD
            $newPassword = New-GuidedApplicationPassword
            $escapedPassword = $newPassword.Replace("'","''")
            if ($state.role_exists) {
                Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            } else {
                Invoke-AdminSqlFile ("CREATE ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $escapedPassword + "';")
            }
            try {
                Write-AppConfigValue "POSTGRES_PASSWORD" $newPassword
            } catch {
                if ($state.role_exists) {
                    $rollbackPassword = $oldPassword.Replace("'","''")
                    try { Invoke-AdminSqlFile ("ALTER ROLE " + $roleSqlName + " LOGIN PASSWORD '" + $rollbackPassword + "';") }
                    catch { throw "CRITICAL: backend\.env update failed and PostgreSQL password rollback failed. Keep the database and recover credentials before restarting." }
                } else {
                    try { Invoke-AdminSqlFile ("DROP ROLE " + $roleSqlName + ";") } catch { }
                }
                throw "Could not update backend\.env. The PostgreSQL password change was rolled back where possible."
            }
            if (-not $state.database_exists) {
                $quotedDb = '"' + $config.POSTGRES_DB.Replace('"','""') + '"'
                Invoke-AdminSqlFile ("CREATE DATABASE " + $quotedDb + " OWNER " + $roleSqlName + " ENCODING 'UTF8' TEMPLATE template0;")
                Write-Host "The missing application database was created. No existing database was deleted." -ForegroundColor Green
            } elseif ($state.database_owner -ne $config.POSTGRES_USER) {
                Write-Host "Database owner is [$($state.database_owner)], not [$($config.POSTGRES_USER)]. Existing ownership was not changed." -ForegroundColor Yellow
            }
        } finally {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            $script:AdminPassword = $null
            $secureAdmin = $null
            $newPassword = $null
            $escapedPassword = $null
        }
        $connection = Get-DatabaseConnectionStatus
        if ($connection.Status -ne "CONNECTED") { throw "Application database login still fails after credential repair: $($connection.Error)" }
        Write-Host "Application database credentials now match PostgreSQL." -ForegroundColor Green
    } else {
        Write-Host "Application database login is already valid. No PostgreSQL password or encryption key was changed." -ForegroundColor Green
    }

    $schemaSql = "SELECT json_build_object('table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
    $pg = Get-PostgresTools
    $config = Read-AppConfig
    $env:PGPASSWORD = $config.POSTGRES_PASSWORD
    try {
        $schemaOutput = & $pg["psql.exe"] -X -q -v ON_ERROR_STOP=1 -h $config.POSTGRES_HOST -p $config.POSTGRES_PORT -U $config.POSTGRES_USER -d $config.POSTGRES_DB -Atc $schemaSql 2>&1
        $schemaExit = $LASTEXITCODE
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
    if ($schemaExit -ne 0) { throw ("Could not inspect the application database schema: " + (($schemaOutput | Out-String).Trim())) }
    $schema = (($schemaOutput | Out-String).Trim()) | ConvertFrom-Json
    if ([int]$schema.table_count -gt 0 -and -not [bool]$schema.has_migrations) {
        throw "The database contains tables but no Django migration history. Automatic initialization is refused to protect existing data."
    }
    if ([int]$schema.table_count -gt 0) {
        Write-Host "Existing database detected ($($schema.table_count) public tables). Creating a fresh encrypted backup before migration checks." -ForegroundColor Yellow
        Invoke-Backup
    } else {
        Write-Host "The database is empty. No pre-migration backup is required." -ForegroundColor Cyan
    }

    Push-Location $backend
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed. No migration was applied." }
        $plan = @(& $python manage.py migrate --plan 2>&1)
        $planExit = $LASTEXITCODE
        $plan | ForEach-Object { Write-Host $_ }
        if ($planExit -ne 0) { throw "Could not read the Django migration plan." }
        if ((Read-Host "Type APPLY to apply the migration plan (any other input cancels)") -cne "APPLY") {
            Write-Host "Migration cancelled. Existing database and application data were preserved." -ForegroundColor Yellow
            return
        }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration failed. Keep the database and encrypted backup; do not delete either." }
        & $python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Reference data initialization failed. Keep the database and .env for diagnosis." }

        $superusers = & $python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect administrator accounts." }
        if ([int]($superusers | Select-Object -Last 1) -eq 0) {
            Write-Host "No Django superuser exists. Create the first administrator now." -ForegroundColor Cyan
            & $python manage.py createsuperuser
            if ($LASTEXITCODE -ne 0) { throw "Administrator creation did not complete." }
        }
        $owners = & $python manage.py shell -c "from companies.models import PlatformOwner; print(PlatformOwner.objects.filter(is_active=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect platform owner registration." }
        if ([int]($owners | Select-Object -Last 1) -eq 0) {
            $ownerUsername = (Read-Host "Username of the first active Django superuser to register as platform owner").Trim()
            if (-not $ownerUsername) { throw "Platform owner username is required." }
            & $python manage.py bootstrap_platform_owner --username $ownerUsername
            if ($LASTEXITCODE -ne 0) { throw "Platform owner registration failed." }
        }
    } finally { Pop-Location }

    if (-not (Test-Path -LiteralPath (Join-Path $frontend "package-lock.json") -PathType Leaf)) {
        throw "frontend\package-lock.json is missing. Backend setup completed, but frontend installation was not attempted."
    }
    $nodeCommand = Get-Command "node.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $nodeCommand) { throw "Node.js 22 or newer was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    $nodeVersion = (& $nodeCommand.Source --version).Trim()
    $nodeMajor = 0
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v?(\d+)\.' -or -not [int]::TryParse($Matches[1],[ref]$nodeMajor) -or $nodeMajor -lt 22) {
        throw "Node.js 22 or newer is required. Detected version: $nodeVersion"
    }
    $npmPath = $null
    $npmCommand = Get-Command "npm.cmd" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($npmCommand) { $npmPath = $npmCommand.Source }
    if (-not $npmPath) {
        $candidateNpm = Join-Path $env:ProgramFiles "nodejs\npm.cmd"
        if (Test-Path -LiteralPath $candidateNpm -PathType Leaf) { $npmPath = $candidateNpm }
    }
    if (-not $npmPath) { throw "npm.cmd was not found. Install Node.js 22, then rerun this option; database setup is already complete." }
    Push-Location $frontend
    try {
        Write-Host "Installing the locked frontend dependencies with npm.cmd ci..." -ForegroundColor Cyan
        & $npmPath ci
        if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed. Backend/database setup remains intact." }
    } finally { Pop-Location }

    $backendListener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $backendListener) {
        Start-Process -FilePath $python -WorkingDirectory $backend -ArgumentList @("manage.py","runserver","127.0.0.1:8000") | Out-Null
    }
    $frontendListener = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
    if (-not $frontendListener) {
        $cmd = Join-Path $env:SystemRoot "System32\cmd.exe"
        Start-Process -FilePath $cmd -WorkingDirectory $frontend -ArgumentList @("/c","npm.cmd run dev -- --host 127.0.0.1") | Out-Null
    }
    Write-Host ""
    Write-Host "GUIDED SETUP COMPLETED." -ForegroundColor Green
    Write-Host "Backend: http://127.0.0.1:8000"
    Write-Host "Frontend: http://127.0.0.1:5173"
    Write-Host "Existing databases were never deleted. Existing encryption keys were preserved." -ForegroundColor Green
    Write-Log "Guided setup/repair completed."
}

try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    $script:ExitRequested = $false
    while (-not $script:ExitRequested) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - Owner-only maintenance" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) Diagnostics (system checks + database preflight when configured)"
        Write-Host "2) Create encrypted backup"
        Write-Host "3) Restore backup to a NEW database"
        Write-Host "4) Apply Django migrations (backup + explicit confirmation)"
        Write-Host "5) View toolkit/application logs"
        Write-Host "6) Database and PostgreSQL role management (Owner only)"
        Write-Host "7) Install or repair Python 3.12 environment"
        Write-Host "8) Validate or create backend environment configuration"
        Write-Host "9) Database connection and storage status (read-only)"
        Write-Host "10) Configure backup location (automatic drive discovery)"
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
                "9" { Show-DatabaseConnectionStatus }
                "10" { Set-BackupLocation }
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
