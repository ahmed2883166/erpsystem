#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$AppRoot
)

$ErrorActionPreference = "Stop"
$AppRoot = [IO.Path]::GetFullPath($AppRoot)
$Backend = Join-Path $AppRoot "backend"
$Frontend = Join-Path $AppRoot "frontend"
$EnvFile = Join-Path $Backend ".env"
$Psql = $null
$AdminPassword = $null

function Read-AppConfig {
    if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) { throw "backend\.env was not found." }
    $values = @{}
    foreach ($line in [IO.File]::ReadAllLines($EnvFile)) {
        if ($line -match "^\s*([A-Z0-9_]+)\s*=\s*(.*)$") {
            $value = $Matches[2].Trim().Trim([char]34).Trim([char]39)
            $values[$Matches[1]] = $value
        }
    }
    foreach ($key in @("DJANGO_SECRET_KEY","MFA_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEY","FIELD_HASH_KEY","POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) {
        if (-not $values[$key] -or $values[$key] -match "^replace-") { throw "Required setting $key is missing or incomplete. Existing keys were not regenerated." }
    }
    if (-not $values.POSTGRES_HOST) { $values.POSTGRES_HOST = "127.0.0.1" }
    if (-not $values.POSTGRES_PORT) { $values.POSTGRES_PORT = "5432" }
    if ($values.POSTGRES_DB -notmatch "^[A-Za-z][A-Za-z0-9_]+$" -or $values.POSTGRES_DB.Length -gt 63 -or $values.POSTGRES_DB.Length -lt 3) { throw "Configured database name is invalid." }
    if ($values.POSTGRES_USER -notmatch "^[A-Za-z][A-Za-z0-9_]+$" -or $values.POSTGRES_USER.Length -gt 63 -or $values.POSTGRES_USER.Length -lt 3) { throw "Configured application role name is invalid." }
    return $values
}
function Convert-SecureStringToPlainText([Security.SecureString]$Secure) {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
}
function Find-Psql {
    $command = Get-Command "psql.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command -and $command.Source) {
        $versionText = & $command.Source --version 2>&1
        if ($LASTEXITCODE -eq 0 -and $versionText -match '\b16\.') { return $command.Source }
    }
    $roots = @()
    if ($env:ProgramFiles) { $roots += (Join-Path $env:ProgramFiles "PostgreSQL") }
    if ($env:ProgramW6432 -and $env:ProgramW6432 -ne $env:ProgramFiles) { $roots += (Join-Path $env:ProgramW6432 "PostgreSQL") }
    foreach ($root in $roots) {
        foreach ($version in @("16")) {
            $candidate = Join-Path $root ($version + "\bin\psql.exe")
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
        }
    }
    throw "PostgreSQL psql.exe was not found in PATH or Program Files."
}
function Invoke-PsqlQuery([string]$Sql,[string]$Database,[string]$Username,[string]$Password) {
    $config = Read-AppConfig
    $env:PGPASSWORD = $Password
    try {
        $output = & $Psql -X -q -v ON_ERROR_STOP=1 -h $config.POSTGRES_HOST -p $config.POSTGRES_PORT -U $Username -d $Database -Atc $Sql 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw (($output | Out-String).Trim()) }
        return (($output | Out-String).Trim())
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
}
function Invoke-AdminSqlFile([string]$Sql) {
    $config = Read-AppConfig
    $file = Join-Path $env:TEMP ("admrail-setup-" + [guid]::NewGuid().ToString("N") + ".sql")
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        [IO.File]::WriteAllText($file,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        & (Join-Path $env:SystemRoot "System32\icacls.exe") $file /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary PostgreSQL command file." }
        $env:PGPASSWORD = $script:AdminPassword
        $output = & $Psql -X -q -v ON_ERROR_STOP=1 -h $config.POSTGRES_HOST -p $config.POSTGRES_PORT -U postgres -d postgres -f $file 2>&1
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw ("PostgreSQL administrator command failed: " + (($output | Out-String).Trim())) }
    } finally {
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
    }
}
function Save-ConfigValue([string]$Key,[string]$Value) {
    $acl = Get-Acl -LiteralPath $EnvFile
    $lines = [System.Collections.Generic.List[string]]::new()
    $found = $false
    foreach ($line in [IO.File]::ReadAllLines($EnvFile)) {
        if ($line -match ("^\s*" + [regex]::Escape($Key) + "\s*=")) {
            $lines.Add("$Key=$Value")
            $found = $true
        } else { $lines.Add($line) }
    }
    if (-not $found) { $lines.Add("$Key=$Value") }
    $temp = "$EnvFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllLines($temp,$lines,(New-Object System.Text.UTF8Encoding($false)))
        Set-Acl -LiteralPath $temp -AclObject $acl
        Move-Item -LiteralPath $temp -Destination $EnvFile -Force -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
    }
}
function New-AppPassword {
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+","A").Replace("/","B")
}
function Test-AppLogin {
    $config = Read-AppConfig
    try {
        $null = Invoke-PsqlQuery "SELECT 1;" $config.POSTGRES_DB $config.POSTGRES_USER $config.POSTGRES_PASSWORD
        return $true
    } catch { return $false }
}
function Save-EnvSnapshot {
    $snapshot = "$EnvFile.before-guided-setup-$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
    Copy-Item -LiteralPath $EnvFile -Destination $snapshot -ErrorAction Stop
    Set-Acl -LiteralPath $snapshot -AclObject (Get-Acl -LiteralPath $EnvFile)
    Write-Host "Protected backend\.env snapshot created: $([IO.Path]::GetFileName($snapshot))" -ForegroundColor Green
}

try {
    Write-Host "ADMRAIL GUIDED SETUP / REPAIR" -ForegroundColor Cyan
    Write-Host "Existing databases are never deleted. Existing encryption keys are preserved." -ForegroundColor Yellow

    $service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    if (-not $service) { throw "PostgreSQL 16 service was not found." }
    if ($service.Status -ne "Running") { throw "PostgreSQL 16 service is not running." }
    $Psql = Find-Psql

    $python = Join-Path $Backend ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { $python = Join-Path $AppRoot "runtime\python.exe" }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python 3.12 is missing. Use the complete portable package with embedded Python runtime." }
    $pythonVersion = (& $python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')").Trim()
    if ($LASTEXITCODE -ne 0 -or $pythonVersion -ne "3.12") { throw "Python 3.12 is required. Run Owner Toolkit option 6, then choose Python setup." }

    $config = Read-AppConfig
    Save-EnvSnapshot

    if (-not (Test-AppLogin)) {
        Write-Host "Application database login failed. Verify the PostgreSQL administrator login to repair only the application role password." -ForegroundColor Yellow
        $secure = Read-Host "PostgreSQL administrator (postgres) password" -AsSecureString
        $script:AdminPassword = Convert-SecureStringToPlainText $secure
        if ([string]::IsNullOrWhiteSpace($script:AdminPassword)) { throw "PostgreSQL administrator password is required." }
        try {
            $null = Invoke-PsqlQuery "SELECT 1;" "postgres" "postgres" $script:AdminPassword
            $dbName = $config.POSTGRES_DB.Replace("'","''")
            $roleName = $config.POSTGRES_USER.Replace("'","''")
            $stateSql = "SELECT json_build_object('role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='$roleName'),'database_exists',EXISTS(SELECT 1 FROM pg_database WHERE datname='$dbName'),'database_owner',(SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='$dbName'))::text;"
            $state = (Invoke-PsqlQuery $stateSql "postgres" "postgres" $script:AdminPassword) | ConvertFrom-Json
            if (-not $state.role_exists -and $state.database_exists) { throw "Application role is missing while its database exists. No changes were made." }
            if ($state.database_exists -and $state.database_owner -and $state.database_owner -ne $config.POSTGRES_USER) {
                throw "Database owner is [$($state.database_owner)], not [$($config.POSTGRES_USER)]. No changes were made."
            }
            $oldPassword = $config.POSTGRES_PASSWORD
            $newPassword = New-AppPassword
            $quotedRole = '"' + $config.POSTGRES_USER.Replace('"','""') + '"'
            $escapedPassword = $newPassword.Replace("'","''")
            if ($state.role_exists) {
                Invoke-AdminSqlFile ("ALTER ROLE " + $quotedRole + " LOGIN PASSWORD '" + $escapedPassword + "';")
            } else {
                Invoke-AdminSqlFile ("CREATE ROLE " + $quotedRole + " LOGIN PASSWORD '" + $escapedPassword + "';")
            }
            try { Save-ConfigValue "POSTGRES_PASSWORD" $newPassword }
            catch {
                if ($state.role_exists) {
                    $oldEscaped = $oldPassword.Replace("'","''")
                    try { Invoke-AdminSqlFile ("ALTER ROLE " + $quotedRole + " LOGIN PASSWORD '" + $oldEscaped + "';") }
                    catch { throw "CRITICAL: configuration update and PostgreSQL password rollback failed. Keep all data and recover the credentials." }
                } else {
                    try { Invoke-AdminSqlFile ("DROP ROLE " + $quotedRole + ";") } catch { }
                }
                throw "Could not update backend\.env. Password rollback was attempted."
            }
            if (-not $state.database_exists) {
                $quotedDb = '"' + $config.POSTGRES_DB.Replace('"','""') + '"'
                Invoke-AdminSqlFile ("CREATE DATABASE " + $quotedDb + " OWNER " + $quotedRole + " ENCODING 'UTF8' TEMPLATE template0;")
                Write-Host "Missing application database created. No existing database was deleted." -ForegroundColor Green
            }
        } finally {
            Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            $script:AdminPassword = $null
            $secure = $null
            $newPassword = $null
        }
    }

    if (-not (Test-AppLogin)) { throw "Application database login still fails. Database and .env were retained." }
    Write-Host "Application database connection verified." -ForegroundColor Green

    $config = Read-AppConfig
    $schemaSql = "SELECT json_build_object('table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'),'has_migrations',to_regclass('public.django_migrations') IS NOT NULL)::text;"
    $schema = (Invoke-PsqlQuery $schemaSql $config.POSTGRES_DB $config.POSTGRES_USER $config.POSTGRES_PASSWORD) | ConvertFrom-Json
    if ([int]$schema.table_count -gt 0 -and -not [bool]$schema.has_migrations) {
        throw "Database contains tables but no Django migration history. Automatic migration is refused to protect existing data."
    }
    if ([int]$schema.table_count -gt 0) {
        Write-Host "Existing database detected. Verifying encrypted-backup readiness before migration checks." -ForegroundColor Yellow
        $backupScript = Join-Path $AppRoot "scripts\backup-postgres.ps1"
        if (-not (Test-Path -LiteralPath $backupScript -PathType Leaf)) { throw "Encrypted backup script is missing. No migrations were applied." }
        $backupKey = Join-Path $Backend ".secrets\backup-key.dpapi"
        if (-not (Test-Path -LiteralPath $backupKey -PathType Leaf)) {
            throw "Backup encryption is not initialized. No migrations were applied. Open Owner Toolkit > Existing Client > option 9 to initialize the key and save its recovery file on an offline USB drive, then option 8 to configure the backup destination, and retry."
        }
        Push-Location $Backend
        try {
            $backupConfig = @(& $python manage.py get_backup_configuration 2>&1)
            $backupConfigExit = $LASTEXITCODE
            $backupDestination = [string]($backupConfig | Select-Object -Last 1)
            if ($backupConfigExit -ne 0 -or [string]::IsNullOrWhiteSpace($backupDestination)) {
                throw "Backup destination is not configured. No migrations were applied. Open Owner Toolkit > Existing Client > option 8, choose the backup drive (for example K:\AdmRailBackups), verify it, then retry."
            }
        } finally { Pop-Location }
        Write-Host ("Verified backup destination: " + $backupDestination.Trim()) -ForegroundColor Cyan
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File $backupScript
        if ($LASTEXITCODE -ne 0) { throw "Encrypted backup failed. No migrations were applied; keep the database and .env." }
    } else {
        Write-Host "Database is empty. No pre-migration backup is required." -ForegroundColor Cyan
    }

    Push-Location $Backend
    try {
        & $python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django system check failed." }
        $plan = @(& $python manage.py migrate --plan 2>&1)
        $planExit = $LASTEXITCODE
        $plan | ForEach-Object { Write-Host $_ }
        if ($planExit -ne 0) { throw "Could not read Django migration plan." }
        if ((Read-Host "Type APPLY to apply the migration plan") -cne "APPLY") {
            Write-Host "Cancelled. No migrations were applied." -ForegroundColor Yellow
            return
        }
        & $python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration failed. Keep the database and encrypted backup." }
        & $python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Reference data initialization failed." }

        $superusers = & $python manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).count())"
        if ($LASTEXITCODE -ne 0) { throw "Could not inspect administrator accounts." }
        if ([int]($superusers | Select-Object -Last 1) -eq 0) {
            Write-Host "Create the first Django administrator."
            & $python manage.py createsuperuser
            if ($LASTEXITCODE -ne 0) { throw "Administrator creation failed." }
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

    $frontendBuild = Join-Path $Frontend "dist\index.html"
    if (-not (Test-Path -LiteralPath $frontendBuild -PathType Leaf)) {
        throw "The prebuilt React frontend is missing. Use a complete AdmRail portable package; Node.js and npm are not required on the client PC."
    }
    Write-Host "Prebuilt frontend verified. No Node.js or npm installation was attempted." -ForegroundColor Green
    $setupCheckpoint = Join-Path $Backend ".first-setup-state.json"
    if (Test-Path -LiteralPath $setupCheckpoint -PathType Leaf) {
        Remove-Item -LiteralPath $setupCheckpoint -Force -ErrorAction Stop
        Write-Host "Completed first-time setup checkpoint was removed after the existing configuration passed repair checks." -ForegroundColor Green
    }
    Write-Host "GUIDED SETUP COMPLETED." -ForegroundColor Green
    Write-Host "Database connection, Django migrations, reference data, and administrator checks completed."
    Write-Host "Use Admrail-Control-Center.cmd to start the secured LAN application."
    Write-Host "Python and Node.js do not need to be installed separately on the client PC."
    Write-Host "Existing databases were never deleted. Existing encryption keys were preserved." -ForegroundColor Green

}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Write-Host ("GUIDED SETUP STOPPED: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host "Do not delete the database, backend\.env, encryption keys, or encrypted backups." -ForegroundColor Yellow
    [void](Read-Host "Press Enter to close")
    exit 1
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    $script:AdminPassword = $null
}