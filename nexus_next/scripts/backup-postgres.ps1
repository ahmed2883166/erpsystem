$ErrorActionPreference = "Stop"

function Get-PgTool([string]$Name) {
    $allowed = @('pg_dump', 'pg_restore', 'psql', 'createdb')
    if ($allowed -notcontains $Name) { throw "Unsupported PostgreSQL tool: $Name" }
    $roots = @()
    if ($env:ProgramFiles) { $roots += (Join-Path $env:ProgramFiles 'PostgreSQL') }
    if ($env:ProgramW6432 -and $env:ProgramW6432 -ne $env:ProgramFiles) { $roots += (Join-Path $env:ProgramW6432 'PostgreSQL') }
    $versions = @('16')
    foreach ($root in $roots) {
        foreach ($version in $versions) {
            $candidate = Join-Path $root ($version + '\bin\' + $Name + '.exe')
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return (Resolve-Path -LiteralPath $candidate).Path }
        }
    }
    $command = Get-Command ($Name + ".exe") -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command -and $command.Source) {
        $versionText = & $command.Source --version 2>&1
        if ($LASTEXITCODE -eq 0 -and $versionText -match '\b16\.') { return $command.Source }
    }
    throw "Trusted PostgreSQL $Name.exe was not found under Program Files\PostgreSQL. Install the official PostgreSQL client tools."
}

# Share the same host-wide lock used by the Django backup API. This prevents
# Task Scheduler and a manual/API backup from running against the same files.
$BackupLockPath = Join-Path ([System.IO.Path]::GetTempPath()) "admrail-backup-operation.lock"
$BackupLockStream = [System.IO.File]::Open(
    $BackupLockPath,
    [System.IO.FileMode]::OpenOrCreate,
    [System.IO.FileAccess]::ReadWrite,
    [System.IO.FileShare]::ReadWrite
)
try {
    if ($BackupLockStream.Length -eq 0) {
        $BackupLockStream.WriteByte(0)
        $BackupLockStream.Flush()
    }
    $BackupLockStream.Lock(0, 1)
} catch {
    $BackupLockStream.Dispose()
    throw "Another backup operation is already running. The scheduled backup will not start concurrently."
}

try {
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Backend ".env"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $Python = Join-Path $Root "runtime\python.exe"
}
$Tag = Get-Date -Format "yyyyMMdd_HHmmss"

if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) { throw "backend/.env is missing." }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Backend virtual-environment Python is missing." }

# Read the destination from the protected Django configuration, not from script arguments.
Push-Location $Backend
try {
    $ConfigOutput = @(& $Python manage.py get_backup_configuration 2>&1)
    $ConfigExitCode = $LASTEXITCODE
    if ($ConfigExitCode -ne 0) {
        $ConfigError = (($ConfigOutput | Out-String).Trim())
        if (-not $ConfigError) { $ConfigError = "No configuration output was returned." }
        throw ("Backup destination is not configured or backups are disabled. " + $ConfigError)
    }
    $BackupRoot = [string]($ConfigOutput | Select-Object -Last 1)
    if ([string]::IsNullOrWhiteSpace($BackupRoot)) { throw "Backup destination is empty. Configure it from the Owner Toolkit backup-location option." }
    $BackupRoot = [System.IO.Path]::GetFullPath($BackupRoot.Trim())
} finally { Pop-Location }

# The key may have been initialized directly through Django rather than the
# PowerShell initializer. Enforce private ACLs here as well, preserving the
# existing file owner and granting only that owner plus SYSTEM.
$BackupKeyFile = Join-Path $Backend ".secrets\backup-key.dpapi"
$BackupKeyDirectory = Split-Path -Parent $BackupKeyFile
if (-not (Test-Path -LiteralPath $BackupKeyFile -PathType Leaf)) {
    throw "The local backup encryption key is missing. Initialize it with the Owner Toolkit."
}
$KeyDirectoryOwner = (Get-Acl -LiteralPath $BackupKeyDirectory).Owner
$KeyFileOwner = (Get-Acl -LiteralPath $BackupKeyFile).Owner
if ([string]::IsNullOrWhiteSpace($KeyDirectoryOwner) -or [string]::IsNullOrWhiteSpace($KeyFileOwner)) {
    throw "Could not identify the backup key owner to secure its Windows permissions."
}
& icacls.exe $BackupKeyDirectory /inheritance:r /grant:r "$($KeyDirectoryOwner):(OI)(CI)(F)" "SYSTEM:(OI)(CI)(F)" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the backup key directory." }
& icacls.exe $BackupKeyFile /inheritance:r /grant:r "$($KeyFileOwner):(F)" "SYSTEM:(F)" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the local backup encryption key." }

Push-Location $Backend
try {
    & $Python manage.py check_backup_encryption_key
    if ($LASTEXITCODE -ne 0) { throw "Initialize the offline backup encryption key before running backups." }
} finally { Pop-Location }

$Drive = [System.IO.Path]::GetPathRoot($BackupRoot)
if (-not $Drive) { throw "Configured backup destination must be an absolute local or network path." }
# Create the configured folder when it does not exist. This supports clients
# whose machines have different drive letters and folder layouts.
New-Item -ItemType Directory -Force -Path $BackupRoot -ErrorAction Stop | Out-Null
if (-not (Test-Path -LiteralPath $BackupRoot -PathType Container)) { throw "Configured backup folder is unavailable: $BackupRoot" }
$WriteProbe = Join-Path $BackupRoot (".admrail-backup-write-test-" + [guid]::NewGuid().ToString("N") + ".tmp")
try {
    [System.IO.File]::WriteAllText($WriteProbe, "AdmRail backup destination test")
} catch {
    throw ("Configured backup folder is not writable: " + $_.Exception.Message)
} finally {
    if (Test-Path -LiteralPath $WriteProbe -PathType Leaf) { Remove-Item -LiteralPath $WriteProbe -Force -ErrorAction SilentlyContinue }
}

# Remove only abandoned verification workspaces older than one day; a running
# backup's temporary directory is never touched.
Get-ChildItem -LiteralPath $BackupRoot -Directory -Filter ".nexus-verify-*" -Recurse -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-1) } |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -LiteralPath $BackupRoot -File -Recurse -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like ".nexus-decrypt-*" -or $_.Name -like ".nexus-encrypt-*" } |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-1) } |
    Remove-Item -Force -ErrorAction SilentlyContinue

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
foreach ($Key in @("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")) {
    if (-not $Values.ContainsKey($Key) -or -not $Values[$Key]) { throw "Required PostgreSQL setting $Key is missing from backend/.env." }
}
# Resolve each credential to a scalar before invoking native PostgreSQL executables.
# Passing a hashtable index expression inline (for example --username=$Values["POSTGRES_USER"])
# is parsed incorrectly by Windows PowerShell 5.1 and can pass the hashtable type as the username.
$PgDatabase = [string]$Values["POSTGRES_DB"]
$PgUser = [string]$Values["POSTGRES_USER"]
$PgPassword = [string]$Values["POSTGRES_PASSWORD"]
if ([string]::IsNullOrWhiteSpace($PgDatabase) -or [string]::IsNullOrWhiteSpace($PgUser) -or [string]::IsNullOrWhiteSpace($PgPassword)) {
    throw "PostgreSQL database credentials in backend/.env are incomplete."
}
$PgHost = if ($Values["POSTGRES_HOST"]) { [string]$Values["POSTGRES_HOST"] } else { "127.0.0.1" }
$PgPort = if ($Values["POSTGRES_PORT"]) { [string]$Values["POSTGRES_PORT"] } else { "5432" }

$PgDumpPath = Get-PgTool "pg_dump"
$PgRestorePath = Get-PgTool "pg_restore"

$DailyRoot = Join-Path $BackupRoot "daily"
$MonthlyRoot = Join-Path $BackupRoot "monthly"
New-Item -ItemType Directory -Force -Path $DailyRoot, $MonthlyRoot | Out-Null

# Upgrade old plaintext archives only after validating and encrypting each one.
$LegacyArchives = @()
$LegacyArchives += @(Get-ChildItem $DailyRoot -Filter "nexus-*.dump" -File -ErrorAction SilentlyContinue)
$LegacyArchives += @(Get-ChildItem $MonthlyRoot -Filter "nexus-*.dump" -File -ErrorAction SilentlyContinue)
foreach ($LegacyArchive in $LegacyArchives) {
    & $PgRestorePath --list $LegacyArchive.FullName | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Legacy plaintext archive is invalid and was left untouched: $($LegacyArchive.FullName)" }
    $LegacyEncrypted = "$($LegacyArchive.FullName).nexusenc"
    Push-Location $Backend
    try {
        & $Python manage.py encrypt_backup_file --input $LegacyArchive.FullName --output $LegacyEncrypted --update-history --delete-source
        if ($LASTEXITCODE -ne 0) { throw "Could not encrypt a legacy archive; its plaintext source was retained." }
    } finally { Pop-Location }
}
$DailyFile = Join-Path $DailyRoot "nexus-$Tag.dump"
$EncryptedFile = "$DailyFile.nexusenc"
$env:PGPASSWORD = $PgPassword
try {
    $PgDumpArguments = @(
        "--host", $PgHost,
        "--port", $PgPort,
        "--username", $PgUser,
        "--dbname", $PgDatabase,
        "--format=custom",
        "--no-password",
        "--file", $DailyFile
    )
    & $PgDumpPath @PgDumpArguments
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $DailyFile) -or (Get-Item -LiteralPath $DailyFile).Length -lt 1024) {
        throw "pg_dump failed or produced an invalidly small archive."
    }
    & $PgRestorePath --list $DailyFile | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Backup archive verification failed." }

    Push-Location $Backend
    try {
        & $Python manage.py encrypt_backup_file --input $DailyFile --output $EncryptedFile --delete-source
        if ($LASTEXITCODE -ne 0) { throw "Backup encryption or authenticated verification failed." }
    } finally { Pop-Location }
    if (-not (Test-Path -LiteralPath $EncryptedFile) -or (Get-Item -LiteralPath $EncryptedFile).Length -lt 1024) {
        throw "Encrypted backup is missing or unexpectedly small."
    }

    if ((Get-Date).Day -eq 1) { Copy-Item -LiteralPath $EncryptedFile -Destination (Join-Path $MonthlyRoot "nexus-$Tag.dump.nexusenc") }
    $DailyKeep = 30
    $MonthlyKeep = 12
    Push-Location $Backend
    try {
        $SettingsOutput = @(& $Python manage.py shell -c "from core.models import BackupConfiguration; c=BackupConfiguration.objects.first(); print(f'{c.daily_retention_days},{c.monthly_retention_months}' if c else '30,12')")
        $SettingsExitCode = $LASTEXITCODE
        if ($SettingsExitCode -eq 0) {
            # Do not use PowerShell's automatic $Matches variable here: it can
            # retain captures from the earlier .env parsing loop when no match
            # is produced, causing unrelated setting names to be cast to Int32.
            $SettingsText = ($SettingsOutput | ForEach-Object { [string]$_ }) -join [Environment]::NewLine
            $RetentionMatch = [regex]::Match($SettingsText, '(?m)^\s*(\d+),(\d+)\s*
    } finally { Pop-Location }
    Get-ChildItem $DailyRoot -Filter "nexus-*.dump.nexusenc" -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$DailyKeep) } | Remove-Item -Force
    Get-ChildItem $MonthlyRoot -Filter "nexus-*.dump.nexusenc" -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddMonths(-$MonthlyKeep) } | Remove-Item -Force
    Push-Location $Backend
    try {
        & $Python manage.py record_backup_run --file $EncryptedFile
        if ($LASTEXITCODE -ne 0) { Write-Warning "The encrypted backup is valid, but its history record could not be saved." }
    } finally { Pop-Location }
    Write-Output "Encrypted backup verified: $EncryptedFile"
} finally {
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    # Never leave a newly generated plaintext PostgreSQL dump behind, including on failure.
    if (Test-Path -LiteralPath $DailyFile -PathType Leaf) {
        Remove-Item -LiteralPath $DailyFile -Force -ErrorAction Stop
    }
}
 } finally {
    try { $BackupLockStream.Unlock(0, 1) } catch { }
    $BackupLockStream.Dispose()
}
)
            if ($RetentionMatch.Success) {
                $DailyKeep = [int]$RetentionMatch.Groups[1].Value
                $MonthlyKeep = [int]$RetentionMatch.Groups[2].Value
            } else {
                Write-Warning "Backup retention settings could not be parsed; safe defaults (30 daily, 12 monthly) will be used."
            }
        } else {
            Write-Warning "Backup retention settings could not be loaded; safe defaults (30 daily, 12 monthly) will be used."
        }
    } finally { Pop-Location }
    Get-ChildItem $DailyRoot -Filter "nexus-*.dump.nexusenc" -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$DailyKeep) } | Remove-Item -Force
    Get-ChildItem $MonthlyRoot -Filter "nexus-*.dump.nexusenc" -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddMonths(-$MonthlyKeep) } | Remove-Item -Force
    Push-Location $Backend
    try {
        & $Python manage.py record_backup_run --file $EncryptedFile
        if ($LASTEXITCODE -ne 0) { Write-Warning "The encrypted backup is valid, but its history record could not be saved." }
    } finally { Pop-Location }
    Write-Output "Encrypted backup verified: $EncryptedFile"
} finally {
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    # Never leave a newly generated plaintext PostgreSQL dump behind, including on failure.
    if (Test-Path -LiteralPath $DailyFile -PathType Leaf) {
        Remove-Item -LiteralPath $DailyFile -Force -ErrorAction Stop
    }
}
 } finally {
    try { $BackupLockStream.Unlock(0, 1) } catch { }
    $BackupLockStream.Dispose()
}
