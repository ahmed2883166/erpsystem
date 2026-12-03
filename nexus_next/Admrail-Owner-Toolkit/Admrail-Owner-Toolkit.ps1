#requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ToolkitRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
# Program Files is intentionally read-only for standard users. Keep all per-user
# Toolkit state (logs, diagnostics, and owner PIN) under LocalAppData instead.
$UserDataRoot = if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    $env:LOCALAPPDATA
} elseif (-not [string]::IsNullOrWhiteSpace($env:APPDATA)) {
    $env:APPDATA
} else {
    throw "Windows user application-data folder is unavailable."
}
$script:StateRoot = Join-Path $UserDataRoot "AdmRail ERP v2\\OwnerToolkit"
$LogRoot = Join-Path $script:StateRoot "logs"
New-Item -ItemType Directory -Force -Path $LogRoot -ErrorAction Stop | Out-Null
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
    $candidate = Join-Path $script:AppRoot "runtime\python.exe"
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $candidate = Join-Path $script:AppRoot "backend\.venv\Scripts\python.exe"
    }
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "Application Python runtime was not found. Use the complete portable package with embedded Python runtime."
    }
    return $candidate
}
function Get-OwnerPinPath { Join-Path $script:StateRoot ".owner-auth.json" }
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
    foreach ($version in @("16")) {
        $bin = Join-Path $root ($version + "\bin")
        foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
            $path = Join-Path $bin $name
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and -not $found.ContainsKey($name)) { $found[$name] = $path }
        }
    }
    foreach ($name in @("psql.exe","pg_dump.exe","pg_restore.exe")) {
        if (-not $found.ContainsKey($name)) {
            $command = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($command -and $command.Source) {
                $versionText = & $command.Source --version 2>&1
                if ($LASTEXITCODE -eq 0 -and $versionText -match '\b16\.') { $found[$name] = $command.Source }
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
        if ($result.ServerVersion -notmatch '^16\.') {
            $result.Status = "FAILED"
            $result.Error = "PostgreSQL 16 is required; the connected server reports version $($result.ServerVersion)."
            return [pscustomobject]$result
        }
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
    $migrationStatus = "NOT CHECKED"
    $migrationDetail = ""
    if ($dbStatus.Status -eq "CONNECTED" -and $python) {
        Push-Location (Join-Path $script:AppRoot "backend")
        try {
            $migrationOutput = @(& $python manage.py migrate --check --noinput 2>&1)
            if ($LASTEXITCODE -eq 0) { $migrationStatus = "UP TO DATE" }
            else {
                $migrationStatus = "PENDING OR ERROR"
                $migrationDetail = (($migrationOutput | Out-String).Trim())
            }
        } finally { Pop-Location }
    }
    $envFile = Join-Path $script:AppRoot "backend\.env"
    $backupKeyPresent = Test-Path -LiteralPath (Join-Path $script:AppRoot "backend\.secrets\backup-key.dpapi") -PathType Leaf
    $backupDestination = "NOT CONFIGURED"
    if ($dbStatus.Status -eq "CONNECTED" -and $python) {
        Push-Location (Join-Path $script:AppRoot "backend")
        try {
            $backupOutput = @(& $python manage.py get_backup_configuration 2>&1)
            if ($LASTEXITCODE -eq 0) { $backupDestination = [string]($backupOutput | Select-Object -Last 1) }
        } finally { Pop-Location }
    }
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
        "First-time setup checkpoint present: $(Test-Path -LiteralPath (Join-Path $script:AppRoot 'backend\.first-setup-state.json'))",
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
        "Django migration status: $migrationStatus",
        "Django migration detail: $migrationDetail",
        "Backup encryption key present: $backupKeyPresent",
        "Backup destination: $backupDestination",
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
function Test-PostgreSQL16 {
    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    if (-not $service) { throw "PostgreSQL 16 service was not found. Install PostgreSQL 16 yourself, then retry." }
    if ($service.Status -ne "Running") { throw "PostgreSQL 16 is installed but not running. Start its Windows service, then retry." }
    $bin = Join-Path $env:ProgramFiles "PostgreSQL\16\bin"
    if (-not (Test-Path -LiteralPath (Join-Path $bin "psql.exe") -PathType Leaf)) {
        $command = Get-Command "psql.exe" -ErrorAction SilentlyContinue
        if (-not $command) { throw "PostgreSQL 16 Command Line Tools (psql.exe) were not found. Add PostgreSQL 16\bin to PATH or repair its installation." }
        $versionText = & $command.Source --version 2>&1
        if ($LASTEXITCODE -ne 0 -or $versionText -notmatch '\b16\.') { throw "The detected psql.exe is not PostgreSQL 16. The toolkit requires PostgreSQL 16 client tools." }
        $bin = Split-Path -Parent $command.Source
    }
    foreach ($tool in @("psql.exe","pg_dump.exe","pg_restore.exe","createdb.exe")) {
        if (-not (Test-Path -LiteralPath (Join-Path $bin $tool) -PathType Leaf)) {
            throw "PostgreSQL 16 tool is missing: $tool. Repair PostgreSQL 16 Command Line Tools."
        }
    }
    Write-Host "PostgreSQL 16 service and command-line tools are ready." -ForegroundColor Green
}
function Test-EmbeddedPythonRuntime {
    $runtime = Join-Path $script:AppRoot "runtime\python.exe"
    if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) {
        throw "The embedded Python runtime is missing. Use the complete AdmRail portable package; do not install Python on the client PC as a workaround."
    }
    & $runtime -c "import sys, django, psycopg, psycopg_pool, cryptography, cffi, django_filters, rest_framework, corsheaders, environ, openpyxl, pyotp, qrcode, psutil, waitress, whitenoise, sqlparse, pygments, et_xmlfile, packaging, pluggy, iniconfig, pytest, pytest_django, typing_extensions, importlib.metadata as m; assert sys.version_info[:2] == (3, 12), 'Python 3.12 is required'; print('Python ' + sys.version.split()[0] + ' | Django ' + django.get_version() + ' | psycopg ' + psycopg.__version__ + ' | Waitress ' + m.version('waitress') + ' | bundled dependencies OK')"
    if ($LASTEXITCODE -ne 0) { throw "Embedded Python or one or more bundled backend libraries failed to import." }
    if (-not (Test-Path -LiteralPath (Join-Path $script:AppRoot "frontend\dist\index.html") -PathType Leaf)) {
        throw "The prebuilt React frontend is missing. Rebuild and distribute the complete AdmRail package."
    }
    Write-Host "Embedded Python, backend libraries, and prebuilt frontend passed the local checks." -ForegroundColor Green
    Write-Log "Embedded Python runtime and frontend distribution verified."
}
function Invoke-NewClientSetup {
    $envFile = Join-Path $script:AppRoot "backend\.env"
    if (Test-Path -LiteralPath $envFile -PathType Leaf) {
        throw "This installation already has backend\.env. New Client setup is blocked to protect existing configuration. Choose Existing Client."
    }
    Test-EmbeddedPythonRuntime
    Test-PostgreSQL16
    $setup = Join-Path $script:AppRoot "setup-admrail.ps1"
    if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) { throw "First-time setup script is missing from this package." }
    Write-Host "The next step asks you to enter the PostgreSQL administrator password directly. The toolkit does not install PostgreSQL or change that password." -ForegroundColor Yellow
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $setup -OwnerToolkitLaunch
    if ($LASTEXITCODE -ne 0) { throw "New Client setup did not complete. Keep the database and all generated files; review the error before retrying." }
    Write-Host "New Client setup script completed. Run final diagnostics before handing the system over." -ForegroundColor Green
}
function Connect-ExistingAdmrailDatabase {
    $connector = Join-Path $script:AppRoot "scripts\Connect-Existing-Admrail-Database.ps1"
    if (-not (Test-Path -LiteralPath $connector -PathType Leaf)) {
        throw "Existing AdmRail database connection wizard is missing from this package."
    }
    Test-EmbeddedPythonRuntime
    # The existing database may be hosted on another LAN server; only the PostgreSQL 16 client tools are required locally.
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $connector -AppRoot $script:AppRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Existing database was not connected. Keep all database files and review the compatibility message."
    }
    Write-Log "Existing AdmRail database connection wizard completed."
}
function Initialize-BackupEncryption {
    $keyFile = Join-Path $script:AppRoot "backend\.secrets\backup-key.dpapi"
    if (Test-Path -LiteralPath $keyFile -PathType Leaf) {
        Write-Host "A local backup encryption key already exists. It was not changed." -ForegroundColor Green
        return
    }
    $initializer = Join-Path $script:AppRoot "scripts\initialize-backup-encryption.ps1"
    if (-not (Test-Path -LiteralPath $initializer -PathType Leaf)) { throw "Backup encryption initializer is missing." }
    $recoveryFile = (Read-Host "Full recovery-file path on an offline USB drive").Trim().Trim('"')
    if (-not $recoveryFile) { Write-Host "Cancelled. No key was created."; return }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $initializer -RecoveryFile $recoveryFile
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $keyFile -PathType Leaf)) {
        throw "Backup encryption key initialization failed. Existing keys and recovery files were not replaced."
    }
    Write-Log "Backup encryption key initialized. Recovery file path was not logged."
}
function Start-AdmrailControlCenter {
    $launcher = Join-Path $script:AppRoot "Admrail-Control-Center.cmd"
    if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
        throw "AdmRail Control Center launcher is missing. Check the portable package contents."
    }
    Start-Process -FilePath $launcher -WorkingDirectory $script:AppRoot
    Write-Host "AdmRail Control Center opened. Use it to start or stop the secured LAN application." -ForegroundColor Green
    Write-Log "AdmRail Control Center launched."
}
function Install-AccrualAutoPostingTask {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Run AdmRail Owner Toolkit as Administrator to register the Windows scheduled task."
    }
    $installer = Join-Path $script:AppRoot "scripts\install-accrual-task.ps1"
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
        throw "Accrual task installer is missing: $installer"
    }
    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $installer
    if ($LASTEXITCODE -ne 0) {
        throw "Automatic accrual task installation failed. Existing schedules and journals were not changed."
    }
}

function Show-NewClientMenu {
    while ($true) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - NEW CLIENT" -ForegroundColor Cyan
        Write-Host "Use this path only for a first-time installation with no existing backend\.env."
        Write-Host ""
        Write-Host "1) Check embedded Python and bundled libraries"
        Write-Host "2) Check PostgreSQL 16 service and tools (read-only)"
        Write-Host "3) Initialize / resume first-time setup (creates a new empty database only)"
        Write-Host "4) Connect to an existing AdmRail database (read-only compatibility check)"
        Write-Host "5) Configure private LAN access (optional)"
        Write-Host "6) Open LAN Control Center"
        Write-Host "7) Configure encrypted backup location"
        Write-Host "8) Initialize backup encryption key (first time only; requires offline recovery USB)"
        Write-Host "9) Run final diagnostics"
        Write-Host "10) Install daily automatic posting for approved due accruals (10:15 PM)"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Test-EmbeddedPythonRuntime }
                "2" { Test-PostgreSQL16 }
                "3" { Invoke-NewClientSetup }
                "4" { Connect-ExistingAdmrailDatabase }
                "5" {
                    $lanSetup = Join-Path $script:AppRoot "Configure-Admrail-LAN.cmd"
                    if (-not (Test-Path -LiteralPath $lanSetup -PathType Leaf)) { throw "LAN configuration launcher is missing." }
                    Start-Process -FilePath $lanSetup -WorkingDirectory $script:AppRoot
                }
                "6" { Start-AdmrailControlCenter }
                "7" { Set-BackupLocation }
                "8" { Initialize-BackupEncryption }
                "9" { Show-Diagnostics }
                "10" { Install-AccrualAutoPostingTask }
                "0" { return }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("New Client error: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
function Show-ExistingClientMenu {
    while ($true) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT - EXISTING CLIENT" -ForegroundColor Cyan
        Write-Host "Existing database and encryption settings are preserved unless an explicitly confirmed operation is selected."
        Write-Host ""
        Write-Host "1) Diagnostics and database status (read-only)"
        Write-Host "2) Start / stop AdmRail LAN Control Center"
        Write-Host "3) Repair existing installation and apply approved updates"
        Write-Host "4) Create encrypted backup"
        Write-Host "5) Restore backup to a NEW database"
        Write-Host "6) Database and PostgreSQL 16 role management"
        Write-Host "7) Verify embedded Python and bundled libraries"
        Write-Host "8) Configure encrypted backup location"
        Write-Host "9) Initialize backup encryption key (only if missing)"
        Write-Host "10) View toolkit/application logs"
        Write-Host "11) Install or update daily automatic accrual posting task (10:15 PM)"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-Diagnostics }
                "2" { Start-AdmrailControlCenter }
                "3" {
                    $existingEnv = Join-Path $script:AppRoot "backend\.env"
                    if (-not (Test-Path -LiteralPath $existingEnv -PathType Leaf)) {
                        $checkpoint = Join-Path $script:AppRoot "backend\.first-setup-state.json"
                        if (Test-Path -LiteralPath $checkpoint -PathType Leaf) {
                            throw "A first-time setup was interrupted. Choose New Client > Initialize/Resume; do not use Existing Client repair."
                        }
                        throw "No configured backend\.env was found. Choose New Client only for a genuinely new installation, or run diagnostics before proceeding."
                    }
                    $guided = Join-Path $ToolkitRoot "Invoke-Guided-Setup.ps1"
                    if (-not (Test-Path -LiteralPath $guided -PathType Leaf)) { throw "Existing Client repair helper is missing." }
                    & (Get-WindowsPowerShellPath) -NoLogo -NoProfile -ExecutionPolicy Bypass -File $guided -AppRoot $script:AppRoot
                    if ($LASTEXITCODE -ne 0) { throw "Repair/update did not complete. Keep all databases, environment files, keys, and backups." }
                }
                "4" { Invoke-Backup }
                "5" { Invoke-Restore }
                "6" { Invoke-DatabaseManager }
                "7" { Test-EmbeddedPythonRuntime }
                "8" { Set-BackupLocation }
                "9" { Initialize-BackupEncryption }
                "10" { Show-Logs }
                "11" { Install-AccrualAutoPostingTask }
                "0" { return }
                default { Write-Host "Invalid choice." -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
            Write-Log ("Existing Client error: " + $_.Exception.Message)
        }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
try {
    $script:AppRoot = Find-AppRoot
    Test-OwnerAuthentication
    Write-Log "Toolkit started. AppRoot=$script:AppRoot"
    while ($true) {
        Clear-Host
        Write-Host "ADMRAIL OWNER TOOLKIT" -ForegroundColor Cyan
        Write-Host "Application: $script:AppRoot"
        Write-Host ""
        Write-Host "1) New Client - first-time installation or safe resume"
        Write-Host "2) Existing Client - maintenance and support"
        Write-Host "0) Exit"
        $choice = Read-Host "Your choice"
        switch ($choice) {
            "1" { Show-NewClientMenu }
            "2" { Show-ExistingClientMenu }
            "0" { break }
            default { Write-Host "Invalid choice." -ForegroundColor Yellow; [void](Read-Host "Press Enter to continue") }
        }
        if ($choice -eq "0") { break }
    }
} catch {
    Write-Host ("TOOLKIT STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Log ("FATAL: " + $_.Exception.Message)
    exit 1
}
