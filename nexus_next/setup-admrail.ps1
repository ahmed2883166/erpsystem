param([switch]$OwnerToolkitLaunch)

$ErrorActionPreference = "Stop"
if (-not $OwnerToolkitLaunch) {
    Write-Host "Run first-time setup from AdmRail Owner Toolkit > New Client. Direct setup entry is disabled to prevent choosing an incomplete or legacy setup path." -ForegroundColor Yellow
    exit 2
}
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Python = Join-Path $Root "runtime\python.exe"
$EnvExample = Join-Path $Backend ".env.example"
$EnvFile = Join-Path $Backend ".env"
$StateFile = Join-Path $Backend ".first-setup-state.json"

function Read-PlainSecret([string]$Prompt) {
    $Secure = Read-Host $Prompt -AsSecureString
    $Ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Ptr) }
}

function Invoke-AdminSqlFile([string]$Sql) {
    $file = Join-Path $env:TEMP ("admrail-first-setup-" + [guid]::NewGuid().ToString("N") + ".sql")
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        [IO.File]::WriteAllText($file, "", (New-Object System.Text.UTF8Encoding($false)))
        & (Join-Path $env:SystemRoot "System32\icacls.exe") $file /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary PostgreSQL setup command file." }
        [IO.File]::WriteAllText($file, $Sql, (New-Object System.Text.UTF8Encoding($false)))
        $Output = & $script:Psql -X -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 5432 -U postgres -d postgres -f $file 2>&1
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected a setup command: $($Output -join ' ')" }
    } finally {
        if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
    }
}
function Invoke-Psql([string]$Database, [string]$Sql) {
    $Output = & $script:Psql -X -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 5432 -U postgres -d $Database -Atc $Sql 2>&1
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected a setup command: $($Output -join ' ')" }
    return ($Output -join [Environment]::NewLine).Trim()
}
function Read-DatabaseName([string]$Prompt) {
    $value = (Read-Host $Prompt).Trim()
    if ([string]::IsNullOrWhiteSpace($value)) { $value = "admrail_db" }
    if ($value -notmatch '^[a-z][a-z0-9_]{2,62}$') {
        throw "Database name must start with a lowercase English letter and contain only lowercase letters, numbers, and underscores (3-63 characters)."
    }
    if ($value -in @("postgres","template0","template1")) { throw "This PostgreSQL system database name cannot be used for AdmRail." }
    return $value
}

try {
    Write-Host "Admrail ERP - guided first-time setup" -ForegroundColor Cyan
    Write-Host "This wizard does NOT install PostgreSQL. Install PostgreSQL 16 for Windows yourself first." -ForegroundColor Yellow
    if (-not (Test-Path -LiteralPath $Python)) { throw "Embedded Python is missing. Extract the complete package before running setup." }
    if (-not (Test-Path -LiteralPath $EnvExample)) { throw "backend\.env.example is missing." }

    $Service = Get-Service -Name "postgresql-x64-16" -ErrorAction SilentlyContinue
    if (-not $Service) { throw "PostgreSQL 16 service was not found. Install PostgreSQL 16, then run this setup again." }
    if ($Service.Status -ne "Running") { throw "PostgreSQL 16 is installed but not running. Start its Windows service, then retry." }

    $PsqlPath = Join-Path $env:ProgramFiles "PostgreSQL\16\bin\psql.exe"
    if (Test-Path -LiteralPath $PsqlPath -PathType Leaf) {
        $script:Psql = $PsqlPath
    } else {
        $PsqlCommand = Get-Command "psql.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $PsqlCommand -or -not $PsqlCommand.Source) {
            throw "PostgreSQL 16 psql.exe was not found. Include PostgreSQL 16 Command Line Tools in your installation."
        }
        $PsqlVersion = & $PsqlCommand.Source --version 2>&1
        if ($LASTEXITCODE -ne 0 -or $PsqlVersion -notmatch '\b16\.') {
            throw "PostgreSQL 16 psql.exe is required. Add its bin folder to PATH or repair its installation."
        }
        $script:Psql = $PsqlCommand.Source
    }

    if (Test-Path -LiteralPath $EnvFile) {
        throw "backend\.env already exists. First-time setup is complete or has reached the repair stage. Choose Existing Client > Repair; do not start New Client again."
    }

    $AdminPassword = Read-PlainSecret "Enter the PostgreSQL administrator (postgres) password"
    if ([string]::IsNullOrWhiteSpace($AdminPassword)) { throw "The PostgreSQL password cannot be empty." }
    $env:PGPASSWORD = $AdminPassword
    $null = Invoke-Psql "postgres" "SELECT 1;"
    $AdminPassword = $null

    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
        try { $SetupState = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json }
        catch { throw "The protected first-time setup checkpoint is unreadable. Keep it and contact support; no database objects were changed." }
        foreach ($RequiredStateValue in @("version","DbPassword","DjangoSecret","MfaKey","FieldKey","FieldHashKey")) {
            if ($null -eq $SetupState.$RequiredStateValue -or [string]::IsNullOrWhiteSpace([string]$SetupState.$RequiredStateValue)) {
                throw "The first-time setup checkpoint is incomplete ($RequiredStateValue). Keep it and contact support; do not delete it."
            }
        }
        if ([int]$SetupState.version -ne 1) { throw "Unsupported first-time setup checkpoint version. Keep the file and contact support." }
        if ([string]::IsNullOrWhiteSpace([string]$SetupState.DatabaseName)) {
            $SetupState | Add-Member -NotePropertyName DatabaseName -NotePropertyValue (Read-DatabaseName "Enter the NEW AdmRail database name [admrail_db]") -Force
            [IO.File]::WriteAllText($StateFile, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
        }
        $DatabaseName = [string]$SetupState.DatabaseName
        if ([string]::IsNullOrWhiteSpace([string]$SetupState.DbRole)) {
            # Never fall back to the shared legacy admrail_app role: changing its password
            # could break another existing database on the same PostgreSQL server.
            $newRole = "ar_" + $DatabaseName.Substring(0, [Math]::Min(40, $DatabaseName.Length)) + "_" + [guid]::NewGuid().ToString("N").Substring(0,8)
            $SetupState | Add-Member -NotePropertyName DbRole -NotePropertyValue $newRole -Force
            [IO.File]::WriteAllText($StateFile, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
        }
        $DbRole = [string]$SetupState.DbRole
        if ($DbRole -notmatch '^[a-z][a-z0-9_]{2,62} '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The database name in the setup checkpoint is invalid. Keep the checkpoint and contact support." }
    } else {
        $DatabaseName = Read-DatabaseName "Enter the NEW AdmRail database name [admrail_db]"
        $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
        $DbRole = "ar_" + $DatabaseName.Substring(0, [Math]::Min(40, $DatabaseName.Length)) + "_" + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($DatabaseName))).Replace("-", "").Substring(0,8).ToLowerInvariant())
        $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
        if ($ExistingRole -or $ExistingDb) {
            throw "The application role ($DbRole) or requested database ($DatabaseName) already exists. Nothing was changed. Choose another database name or use Existing Client; do not delete existing data."
        }

        $Bytes = New-Object byte[] 36
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($Bytes) } finally { $Rng.Dispose() }
        $DbPassword = [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('+','A').Replace('/','B')
        $SecretBytes = New-Object byte[] 64
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($SecretBytes) } finally { $Rng.Dispose() }
        $DjangoSecret = [Convert]::ToBase64String($SecretBytes).TrimEnd('=').Replace('+','-').Replace('/','_')
        $GeneratedKeys = @(& $Python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(secrets.token_urlsafe(48))")
        if ($LASTEXITCODE -ne 0 -or $GeneratedKeys.Count -ne 3) { throw "Could not generate independent encryption and HMAC keys." }
        $SetupState = [ordered]@{
            version = 1
            DatabaseName = $DatabaseName
            DbRole = $DbRole
            DbPassword = $DbPassword
            DjangoSecret = $DjangoSecret
            MfaKey = [string]$GeneratedKeys[0]
            FieldKey = [string]$GeneratedKeys[1]
            FieldHashKey = [string]$GeneratedKeys[2]
        }
        $StateTemp = "$StateFile.$([guid]::NewGuid().ToString('N')).tmp"
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        try {
            [IO.File]::WriteAllText($StateTemp, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $StateTemp /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the first-time setup checkpoint." }
            Move-Item -LiteralPath $StateTemp -Destination $StateFile -ErrorAction Stop
        } finally {
            if (Test-Path -LiteralPath $StateTemp) { Remove-Item -LiteralPath $StateTemp -Force -ErrorAction SilentlyContinue }
        }
    }

    $DbPassword = [string]$SetupState.DbPassword
    $DjangoSecret = [string]$SetupState.DjangoSecret
    $GeneratedKeys = @([string]$SetupState.MfaKey,[string]$SetupState.FieldKey,[string]$SetupState.FieldHashKey)
    $DatabaseName = [string]$SetupState.DatabaseName
    $DbRole = [string]$SetupState.DbRole
    if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The requested AdmRail database name is invalid." }
    if ($DbRole -notmatch '^[a-z][a-z0-9_]{2,62}$') { throw "The application database role is invalid." }
    # Inspect any pre-existing database before changing roles or credentials.
    # Existing databases are never adopted, re-owned, or modified by first-time setup.
    $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
    if ($ExistingDb) {
        $DatabaseOwner = Invoke-Psql "postgres" "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$DatabaseName';"
        if ($DatabaseOwner -ne $DbRole) {
            throw "$DatabaseName already exists and is not owned by this setup's dedicated role. It was not modified. Choose a different database name or use Existing Client."
        }
        $DatabaseObjects = Invoke-Psql $DatabaseName "SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%') + (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg_toast%' AND nspname <> 'public');"
        if ([int]$DatabaseObjects -gt 0) {
            throw "$DatabaseName contains database objects while backend\.env is missing. Setup will not run migrations against an unknown database. Keep it and contact support."
        }
        Write-Host "The empty database owned by this setup checkpoint is safe to resume." -ForegroundColor Yellow
    }

    $SqlPassword = $DbPassword.Replace("'", "''")
    $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
    if ($ExistingRole) {
        # The random role name is stored in the protected checkpoint before role creation.
        # Reusing it is required when setup was interrupted after CREATE ROLE but before CREATE DATABASE.
        $null = Invoke-AdminSqlFile "ALTER ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    } else {
        $null = Invoke-AdminSqlFile "CREATE ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    }

    if (-not $ExistingDb) {
        $null = Invoke-AdminSqlFile "CREATE DATABASE `"$DatabaseName`" OWNER `"$DbRole`" ENCODING 'UTF8';"
    }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue

    $EnvText = Get-Content -LiteralPath $EnvExample -Raw
    $Replacements = @{
        "DJANGO_SECRET_KEY" = $DjangoSecret
        "MFA_ENCRYPTION_KEY" = $GeneratedKeys[0]
        "FIELD_ENCRYPTION_KEY" = $GeneratedKeys[1]
        "FIELD_HASH_KEY" = $GeneratedKeys[2]
        "DJANGO_DEBUG" = "False"
        "DJANGO_ALLOWED_HOSTS" = "127.0.0.1,localhost"
        "POSTGRES_DB" = $DatabaseName
"POSTGRES_USER" = $DbRole
        "POSTGRES_PASSWORD" = $DbPassword
        "POSTGRES_HOST" = "127.0.0.1"
        "POSTGRES_PORT" = "5432"
    }
    foreach ($Key in $Replacements.Keys) {
        $Pattern = "(?m)^" + [regex]::Escape($Key) + "=.*$"
        $EnvText = [regex]::Replace($EnvText, $Pattern, "$Key=$($Replacements[$Key])")
    }
    $ProtectSecretFile = Join-Path $Root "scripts\Protect-Admrail-SecretFile.ps1"
    if (-not (Test-Path -LiteralPath $ProtectSecretFile)) { throw "Secret-file protection script is missing." }
    $EnvTemp = Join-Path $Backend (".env.setup-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllText($EnvTemp, "", (New-Object System.Text.UTF8Encoding($false)))
        & $ProtectSecretFile -Path $EnvTemp
        $protectSucceeded = $?
        if (-not $protectSucceeded) { throw "Could not protect the temporary environment file. Keep the setup checkpoint and do not delete the database." }
        [IO.File]::WriteAllText($EnvTemp, $EnvText, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $EnvTemp -Destination $EnvFile -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $EnvTemp -PathType Leaf) { Remove-Item -LiteralPath $EnvTemp -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
        Remove-Item -LiteralPath $StateFile -Force -ErrorAction Stop
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings"
    Push-Location $Backend
    try {
        Write-Host "Checking application configuration..." -ForegroundColor Cyan
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed." }

        Write-Host "Creating database tables..." -ForegroundColor Cyan
        & $Python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Database migration failed. The new database was not deleted." }

        Write-Host "Preparing default currencies and reference data..." -ForegroundColor Cyan
        & $Python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Could not prepare default currencies and reference data." }

        $Username = Read-Host "Choose the platform owner username (separate from every company manager)"
        if ([string]::IsNullOrWhiteSpace($Username) -or $Username -notmatch "^[A-Za-z0-9_.@+-]{3,150}$") {
            throw "Username must be 3-150 characters and use only letters, numbers, . _ @ + -"
        }
        $Email = Read-Host "Platform owner email address"
        if ([string]::IsNullOrWhiteSpace($Email)) { throw "Administrator email is required." }
        try { $ParsedEmail = [System.Net.Mail.MailAddress]::new($Email.Trim()) }
        catch { throw "Enter a valid administrator email address." }
        if ($ParsedEmail.Address -cne $Email.Trim()) { throw "Enter only the email address, without a display name." }
        $Email = $ParsedEmail.Address
        $AdminAppPassword = Read-PlainSecret "Choose platform owner password (minimum 12 characters)"
        if ($AdminAppPassword.Length -lt 12) { throw "Administrator password must be at least 12 characters." }

        $env:DJANGO_SUPERUSER_USERNAME = $Username
        $env:DJANGO_SUPERUSER_EMAIL = $Email
        $env:DJANGO_SUPERUSER_PASSWORD = $AdminAppPassword
        $ValidationCode = @'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
candidate = get_user_model()(username=os.environ["DJANGO_SUPERUSER_USERNAME"], email=os.environ["DJANGO_SUPERUSER_EMAIL"])
validate_password(os.environ["DJANGO_SUPERUSER_PASSWORD"], candidate)
'@
        & $Python manage.py shell -c $ValidationCode
        if ($LASTEXITCODE -ne 0) { throw "Administrator password did not pass the configured Django password validators." }
        & $Python manage.py createsuperuser --noinput
        if ($LASTEXITCODE -ne 0) { throw "Could not create the platform owner account." }
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null

        & $Python manage.py bootstrap_platform_owner --username $Username
        if ($LASTEXITCODE -ne 0) { throw "Could not register the separate platform owner identity." }
    }
    finally {
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null
        Pop-Location
    }

    Write-Host ""
    Write-Host "Admrail first-time setup completed. The platform owner account is separate from all company manager accounts." -ForegroundColor Green
    Write-Host "Local-only test: double-click run-admrail.cmd, then open http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "For private LAN use: run Configure-Admrail-LAN.cmd, then open Admrail-Control-Center.cmd." -ForegroundColor Green
    Write-Host "The database password and Django secret are stored in backend\.env. Keep that file private." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "SETUP STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing database was dropped or overwritten. Do not delete the selected database or backend\.env to retry." -ForegroundColor Yellow
    if (Test-Path -LiteralPath $EnvFile) {
        Write-Host "Recovery: backend\\.env exists. Keep it and choose Existing Client > Repair in Owner Toolkit; do not run New Client again." -ForegroundColor Yellow
    } elseif (Test-Path -LiteralPath $StateFile) {
        Write-Host "A protected first-time setup checkpoint was retained. Start Owner Toolkit > New Client and run Initialize/Resume again; it reuses the same generated credentials and checks the existing database before continuing." -ForegroundColor Yellow
    } else {
Write-Host "No resumable checkpoint exists. Do not rerun blindly or delete the selected database or its application role; use diagnostics and contact support." -ForegroundColor Yellow
    }
    Read-Host "Press Enter to close"
    exit 1
}
) { throw "The application database role in the checkpoint is invalid." }
        if ($DbRole -eq "admrail_app") {
            throw "This legacy checkpoint uses the shared admrail_app role. Setup will not rotate that shared password or risk breaking another database. Keep all databases unchanged and contact support for a controlled migration."
        }
        if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The database name in the setup checkpoint is invalid. Keep the checkpoint and contact support." }
    } else {
        $DatabaseName = Read-DatabaseName "Enter the NEW AdmRail database name [admrail_db]"
        $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
        $DbRole = "ar_" + $DatabaseName.Substring(0, [Math]::Min(40, $DatabaseName.Length)) + "_" + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($DatabaseName))).Replace("-", "").Substring(0,8).ToLowerInvariant())
        $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
        if ($ExistingRole -or $ExistingDb) {
            throw "The application role ($DbRole) or requested database ($DatabaseName) already exists. Nothing was changed. Choose another database name or use Existing Client; do not delete existing data."
        }

        $Bytes = New-Object byte[] 36
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($Bytes) } finally { $Rng.Dispose() }
        $DbPassword = [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('+','A').Replace('/','B')
        $SecretBytes = New-Object byte[] 64
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($SecretBytes) } finally { $Rng.Dispose() }
        $DjangoSecret = [Convert]::ToBase64String($SecretBytes).TrimEnd('=').Replace('+','-').Replace('/','_')
        $GeneratedKeys = @(& $Python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(secrets.token_urlsafe(48))")
        if ($LASTEXITCODE -ne 0 -or $GeneratedKeys.Count -ne 3) { throw "Could not generate independent encryption and HMAC keys." }
        $SetupState = [ordered]@{
            version = 1
            DatabaseName = $DatabaseName
            DbRole = $DbRole
            DbPassword = $DbPassword
            DjangoSecret = $DjangoSecret
            MfaKey = [string]$GeneratedKeys[0]
            FieldKey = [string]$GeneratedKeys[1]
            FieldHashKey = [string]$GeneratedKeys[2]
        }
        $StateTemp = "$StateFile.$([guid]::NewGuid().ToString('N')).tmp"
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        try {
            [IO.File]::WriteAllText($StateTemp, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $StateTemp /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the first-time setup checkpoint." }
            Move-Item -LiteralPath $StateTemp -Destination $StateFile -ErrorAction Stop
        } finally {
            if (Test-Path -LiteralPath $StateTemp) { Remove-Item -LiteralPath $StateTemp -Force -ErrorAction SilentlyContinue }
        }
    }

    $DbPassword = [string]$SetupState.DbPassword
    $DjangoSecret = [string]$SetupState.DjangoSecret
    $GeneratedKeys = @([string]$SetupState.MfaKey,[string]$SetupState.FieldKey,[string]$SetupState.FieldHashKey)
    $DatabaseName = [string]$SetupState.DatabaseName
    $DbRole = [string]$SetupState.DbRole
    if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The requested AdmRail database name is invalid." }
    if ($DbRole -notmatch '^[a-z][a-z0-9_]{2,62}$') { throw "The application database role is invalid." }
    # Inspect any pre-existing database before changing roles or credentials.
    # Existing databases are never adopted, re-owned, or modified by first-time setup.
    $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
    if ($ExistingDb) {
        $DatabaseOwner = Invoke-Psql "postgres" "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$DatabaseName';"
        if ($DatabaseOwner -ne $DbRole) {
            throw "$DatabaseName already exists and is not owned by this setup's dedicated role. It was not modified. Choose a different database name or use Existing Client."
        }
        $DatabaseObjects = Invoke-Psql $DatabaseName "SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%') + (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg_toast%' AND nspname <> 'public');"
        if ([int]$DatabaseObjects -gt 0) {
            throw "$DatabaseName contains database objects while backend\.env is missing. Setup will not run migrations against an unknown database. Keep it and contact support."
        }
        Write-Host "The empty database owned by this setup checkpoint is safe to resume." -ForegroundColor Yellow
    }

    $SqlPassword = $DbPassword.Replace("'", "''")
    $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
    if ($ExistingRole) {
        if (-not $ExistingDb) {
            throw "The dedicated application role already exists but its database does not. Setup will not change an unverified existing role; contact support."
        }
        $null = Invoke-AdminSqlFile "ALTER ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    } else {
        $null = Invoke-AdminSqlFile "CREATE ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    }

    if (-not $ExistingDb) {
        $null = Invoke-AdminSqlFile "CREATE DATABASE `"$DatabaseName`" OWNER `"$DbRole`" ENCODING 'UTF8';"
    }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue

    $EnvText = Get-Content -LiteralPath $EnvExample -Raw
    $Replacements = @{
        "DJANGO_SECRET_KEY" = $DjangoSecret
        "MFA_ENCRYPTION_KEY" = $GeneratedKeys[0]
        "FIELD_ENCRYPTION_KEY" = $GeneratedKeys[1]
        "FIELD_HASH_KEY" = $GeneratedKeys[2]
        "DJANGO_DEBUG" = "False"
        "DJANGO_ALLOWED_HOSTS" = "127.0.0.1,localhost"
        "POSTGRES_DB" = $DatabaseName
"POSTGRES_USER" = $DbRole
        "POSTGRES_PASSWORD" = $DbPassword
        "POSTGRES_HOST" = "127.0.0.1"
        "POSTGRES_PORT" = "5432"
    }
    foreach ($Key in $Replacements.Keys) {
        $Pattern = "(?m)^" + [regex]::Escape($Key) + "=.*$"
        $EnvText = [regex]::Replace($EnvText, $Pattern, "$Key=$($Replacements[$Key])")
    }
    $ProtectSecretFile = Join-Path $Root "scripts\Protect-Admrail-SecretFile.ps1"
    if (-not (Test-Path -LiteralPath $ProtectSecretFile)) { throw "Secret-file protection script is missing." }
    $EnvTemp = Join-Path $Backend (".env.setup-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllText($EnvTemp, "", (New-Object System.Text.UTF8Encoding($false)))
        & $ProtectSecretFile -Path $EnvTemp
        $protectSucceeded = $?
        if (-not $protectSucceeded) { throw "Could not protect the temporary environment file. Keep the setup checkpoint and do not delete the database." }
        [IO.File]::WriteAllText($EnvTemp, $EnvText, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $EnvTemp -Destination $EnvFile -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $EnvTemp -PathType Leaf) { Remove-Item -LiteralPath $EnvTemp -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
        Remove-Item -LiteralPath $StateFile -Force -ErrorAction Stop
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings"
    Push-Location $Backend
    try {
        Write-Host "Checking application configuration..." -ForegroundColor Cyan
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed." }

        Write-Host "Creating database tables..." -ForegroundColor Cyan
        & $Python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Database migration failed. The new database was not deleted." }

        Write-Host "Preparing default currencies and reference data..." -ForegroundColor Cyan
        & $Python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Could not prepare default currencies and reference data." }

        $Username = Read-Host "Choose the platform owner username (separate from every company manager)"
        if ([string]::IsNullOrWhiteSpace($Username) -or $Username -notmatch "^[A-Za-z0-9_.@+-]{3,150}$") {
            throw "Username must be 3-150 characters and use only letters, numbers, . _ @ + -"
        }
        $Email = Read-Host "Platform owner email address"
        if ([string]::IsNullOrWhiteSpace($Email)) { throw "Administrator email is required." }
        try { $ParsedEmail = [System.Net.Mail.MailAddress]::new($Email.Trim()) }
        catch { throw "Enter a valid administrator email address." }
        if ($ParsedEmail.Address -cne $Email.Trim()) { throw "Enter only the email address, without a display name." }
        $Email = $ParsedEmail.Address
        $AdminAppPassword = Read-PlainSecret "Choose platform owner password (minimum 12 characters)"
        if ($AdminAppPassword.Length -lt 12) { throw "Administrator password must be at least 12 characters." }

        $env:DJANGO_SUPERUSER_USERNAME = $Username
        $env:DJANGO_SUPERUSER_EMAIL = $Email
        $env:DJANGO_SUPERUSER_PASSWORD = $AdminAppPassword
        $ValidationCode = @'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
candidate = get_user_model()(username=os.environ["DJANGO_SUPERUSER_USERNAME"], email=os.environ["DJANGO_SUPERUSER_EMAIL"])
validate_password(os.environ["DJANGO_SUPERUSER_PASSWORD"], candidate)
'@
        & $Python manage.py shell -c $ValidationCode
        if ($LASTEXITCODE -ne 0) { throw "Administrator password did not pass the configured Django password validators." }
        & $Python manage.py createsuperuser --noinput
        if ($LASTEXITCODE -ne 0) { throw "Could not create the platform owner account." }
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null

        & $Python manage.py bootstrap_platform_owner --username $Username
        if ($LASTEXITCODE -ne 0) { throw "Could not register the separate platform owner identity." }
    }
    finally {
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null
        Pop-Location
    }

    Write-Host ""
    Write-Host "Admrail first-time setup completed. The platform owner account is separate from all company manager accounts." -ForegroundColor Green
    Write-Host "Local-only test: double-click run-admrail.cmd, then open http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "For private LAN use: run Configure-Admrail-LAN.cmd, then open Admrail-Control-Center.cmd." -ForegroundColor Green
    Write-Host "The database password and Django secret are stored in backend\.env. Keep that file private." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "SETUP STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing database was dropped or overwritten. Do not delete the selected database or backend\.env to retry." -ForegroundColor Yellow
    if (Test-Path -LiteralPath $EnvFile) {
        Write-Host "Recovery: backend\\.env exists. Keep it and choose Existing Client > Repair in Owner Toolkit; do not run New Client again." -ForegroundColor Yellow
    } elseif (Test-Path -LiteralPath $StateFile) {
        Write-Host "A protected first-time setup checkpoint was retained. Start Owner Toolkit > New Client and run Initialize/Resume again; it reuses the same generated credentials and checks the existing database before continuing." -ForegroundColor Yellow
    } else {
Write-Host "No resumable checkpoint exists. Do not rerun blindly or delete the selected database or its application role; use diagnostics and contact support." -ForegroundColor Yellow
    }
    Read-Host "Press Enter to close"
    exit 1
}
) { throw "The application database role in the checkpoint is invalid." }
        if ($DbRole -eq "admrail_app") {
            throw "This legacy checkpoint uses the shared admrail_app role. Setup will not rotate that shared password or risk breaking another database. Keep all databases unchanged and contact support for a controlled migration."
        }
        if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The database name in the setup checkpoint is invalid. Keep the checkpoint and contact support." }
    } else {
        $DatabaseName = Read-DatabaseName "Enter the NEW AdmRail database name [admrail_db]"
        $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
        $DbRole = "ar_" + $DatabaseName.Substring(0, [Math]::Min(40, $DatabaseName.Length)) + "_" + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($DatabaseName))).Replace("-", "").Substring(0,8).ToLowerInvariant())
        $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
        if ($ExistingRole -or $ExistingDb) {
            throw "The application role ($DbRole) or requested database ($DatabaseName) already exists. Nothing was changed. Choose another database name or use Existing Client; do not delete existing data."
        }

        $Bytes = New-Object byte[] 36
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($Bytes) } finally { $Rng.Dispose() }
        $DbPassword = [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('+','A').Replace('/','B')
        $SecretBytes = New-Object byte[] 64
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($SecretBytes) } finally { $Rng.Dispose() }
        $DjangoSecret = [Convert]::ToBase64String($SecretBytes).TrimEnd('=').Replace('+','-').Replace('/','_')
        $GeneratedKeys = @(& $Python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(secrets.token_urlsafe(48))")
        if ($LASTEXITCODE -ne 0 -or $GeneratedKeys.Count -ne 3) { throw "Could not generate independent encryption and HMAC keys." }
        $SetupState = [ordered]@{
            version = 1
            DatabaseName = $DatabaseName
            DbRole = $DbRole
            DbPassword = $DbPassword
            DjangoSecret = $DjangoSecret
            MfaKey = [string]$GeneratedKeys[0]
            FieldKey = [string]$GeneratedKeys[1]
            FieldHashKey = [string]$GeneratedKeys[2]
        }
        $StateTemp = "$StateFile.$([guid]::NewGuid().ToString('N')).tmp"
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        try {
            [IO.File]::WriteAllText($StateTemp, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $StateTemp /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the first-time setup checkpoint." }
            Move-Item -LiteralPath $StateTemp -Destination $StateFile -ErrorAction Stop
        } finally {
            if (Test-Path -LiteralPath $StateTemp) { Remove-Item -LiteralPath $StateTemp -Force -ErrorAction SilentlyContinue }
        }
    }

    $DbPassword = [string]$SetupState.DbPassword
    $DjangoSecret = [string]$SetupState.DjangoSecret
    $GeneratedKeys = @([string]$SetupState.MfaKey,[string]$SetupState.FieldKey,[string]$SetupState.FieldHashKey)
    $DatabaseName = [string]$SetupState.DatabaseName
    $DbRole = [string]$SetupState.DbRole
    if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The requested AdmRail database name is invalid." }
    if ($DbRole -notmatch '^[a-z][a-z0-9_]{2,62}$') { throw "The application database role is invalid." }
    # Inspect any pre-existing database before changing roles or credentials.
    # Existing databases are never adopted, re-owned, or modified by first-time setup.
    $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
    if ($ExistingDb) {
        $DatabaseOwner = Invoke-Psql "postgres" "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$DatabaseName';"
        if ($DatabaseOwner -ne $DbRole) {
            throw "$DatabaseName already exists and is not owned by this setup's dedicated role. It was not modified. Choose a different database name or use Existing Client."
        }
        $DatabaseObjects = Invoke-Psql $DatabaseName "SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%') + (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg_toast%' AND nspname <> 'public');"
        if ([int]$DatabaseObjects -gt 0) {
            throw "$DatabaseName contains database objects while backend\.env is missing. Setup will not run migrations against an unknown database. Keep it and contact support."
        }
        Write-Host "The empty database owned by this setup checkpoint is safe to resume." -ForegroundColor Yellow
    }

    $SqlPassword = $DbPassword.Replace("'", "''")
    $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
    if ($ExistingRole) {
        # The random role name is stored in the protected checkpoint before role creation.
        # Reusing it is required when setup was interrupted after CREATE ROLE but before CREATE DATABASE.
        $null = Invoke-AdminSqlFile "ALTER ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    } else {
        $null = Invoke-AdminSqlFile "CREATE ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    }

    if (-not $ExistingDb) {
        $null = Invoke-AdminSqlFile "CREATE DATABASE `"$DatabaseName`" OWNER `"$DbRole`" ENCODING 'UTF8';"
    }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue

    $EnvText = Get-Content -LiteralPath $EnvExample -Raw
    $Replacements = @{
        "DJANGO_SECRET_KEY" = $DjangoSecret
        "MFA_ENCRYPTION_KEY" = $GeneratedKeys[0]
        "FIELD_ENCRYPTION_KEY" = $GeneratedKeys[1]
        "FIELD_HASH_KEY" = $GeneratedKeys[2]
        "DJANGO_DEBUG" = "False"
        "DJANGO_ALLOWED_HOSTS" = "127.0.0.1,localhost"
        "POSTGRES_DB" = $DatabaseName
"POSTGRES_USER" = $DbRole
        "POSTGRES_PASSWORD" = $DbPassword
        "POSTGRES_HOST" = "127.0.0.1"
        "POSTGRES_PORT" = "5432"
    }
    foreach ($Key in $Replacements.Keys) {
        $Pattern = "(?m)^" + [regex]::Escape($Key) + "=.*$"
        $EnvText = [regex]::Replace($EnvText, $Pattern, "$Key=$($Replacements[$Key])")
    }
    $ProtectSecretFile = Join-Path $Root "scripts\Protect-Admrail-SecretFile.ps1"
    if (-not (Test-Path -LiteralPath $ProtectSecretFile)) { throw "Secret-file protection script is missing." }
    $EnvTemp = Join-Path $Backend (".env.setup-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllText($EnvTemp, "", (New-Object System.Text.UTF8Encoding($false)))
        & $ProtectSecretFile -Path $EnvTemp
        $protectSucceeded = $?
        if (-not $protectSucceeded) { throw "Could not protect the temporary environment file. Keep the setup checkpoint and do not delete the database." }
        [IO.File]::WriteAllText($EnvTemp, $EnvText, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $EnvTemp -Destination $EnvFile -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $EnvTemp -PathType Leaf) { Remove-Item -LiteralPath $EnvTemp -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
        Remove-Item -LiteralPath $StateFile -Force -ErrorAction Stop
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings"
    Push-Location $Backend
    try {
        Write-Host "Checking application configuration..." -ForegroundColor Cyan
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed." }

        Write-Host "Creating database tables..." -ForegroundColor Cyan
        & $Python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Database migration failed. The new database was not deleted." }

        Write-Host "Preparing default currencies and reference data..." -ForegroundColor Cyan
        & $Python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Could not prepare default currencies and reference data." }

        $Username = Read-Host "Choose the platform owner username (separate from every company manager)"
        if ([string]::IsNullOrWhiteSpace($Username) -or $Username -notmatch "^[A-Za-z0-9_.@+-]{3,150}$") {
            throw "Username must be 3-150 characters and use only letters, numbers, . _ @ + -"
        }
        $Email = Read-Host "Platform owner email address"
        if ([string]::IsNullOrWhiteSpace($Email)) { throw "Administrator email is required." }
        try { $ParsedEmail = [System.Net.Mail.MailAddress]::new($Email.Trim()) }
        catch { throw "Enter a valid administrator email address." }
        if ($ParsedEmail.Address -cne $Email.Trim()) { throw "Enter only the email address, without a display name." }
        $Email = $ParsedEmail.Address
        $AdminAppPassword = Read-PlainSecret "Choose platform owner password (minimum 12 characters)"
        if ($AdminAppPassword.Length -lt 12) { throw "Administrator password must be at least 12 characters." }

        $env:DJANGO_SUPERUSER_USERNAME = $Username
        $env:DJANGO_SUPERUSER_EMAIL = $Email
        $env:DJANGO_SUPERUSER_PASSWORD = $AdminAppPassword
        $ValidationCode = @'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
candidate = get_user_model()(username=os.environ["DJANGO_SUPERUSER_USERNAME"], email=os.environ["DJANGO_SUPERUSER_EMAIL"])
validate_password(os.environ["DJANGO_SUPERUSER_PASSWORD"], candidate)
'@
        & $Python manage.py shell -c $ValidationCode
        if ($LASTEXITCODE -ne 0) { throw "Administrator password did not pass the configured Django password validators." }
        & $Python manage.py createsuperuser --noinput
        if ($LASTEXITCODE -ne 0) { throw "Could not create the platform owner account." }
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null

        & $Python manage.py bootstrap_platform_owner --username $Username
        if ($LASTEXITCODE -ne 0) { throw "Could not register the separate platform owner identity." }
    }
    finally {
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null
        Pop-Location
    }

    Write-Host ""
    Write-Host "Admrail first-time setup completed. The platform owner account is separate from all company manager accounts." -ForegroundColor Green
    Write-Host "Local-only test: double-click run-admrail.cmd, then open http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "For private LAN use: run Configure-Admrail-LAN.cmd, then open Admrail-Control-Center.cmd." -ForegroundColor Green
    Write-Host "The database password and Django secret are stored in backend\.env. Keep that file private." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "SETUP STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing database was dropped or overwritten. Do not delete the selected database or backend\.env to retry." -ForegroundColor Yellow
    if (Test-Path -LiteralPath $EnvFile) {
        Write-Host "Recovery: backend\\.env exists. Keep it and choose Existing Client > Repair in Owner Toolkit; do not run New Client again." -ForegroundColor Yellow
    } elseif (Test-Path -LiteralPath $StateFile) {
        Write-Host "A protected first-time setup checkpoint was retained. Start Owner Toolkit > New Client and run Initialize/Resume again; it reuses the same generated credentials and checks the existing database before continuing." -ForegroundColor Yellow
    } else {
Write-Host "No resumable checkpoint exists. Do not rerun blindly or delete the selected database or its application role; use diagnostics and contact support." -ForegroundColor Yellow
    }
    Read-Host "Press Enter to close"
    exit 1
}
) { throw "The application database role in the checkpoint is invalid." }
        if ($DbRole -eq "admrail_app") {
            throw "This legacy checkpoint uses the shared admrail_app role. Setup will not rotate that shared password or risk breaking another database. Keep all databases unchanged and contact support for a controlled migration."
        }
        if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The database name in the setup checkpoint is invalid. Keep the checkpoint and contact support." }
    } else {
        $DatabaseName = Read-DatabaseName "Enter the NEW AdmRail database name [admrail_db]"
        $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
        $DbRole = "ar_" + $DatabaseName.Substring(0, [Math]::Min(40, $DatabaseName.Length)) + "_" + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($DatabaseName))).Replace("-", "").Substring(0,8).ToLowerInvariant())
        $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
        if ($ExistingRole -or $ExistingDb) {
            throw "The application role ($DbRole) or requested database ($DatabaseName) already exists. Nothing was changed. Choose another database name or use Existing Client; do not delete existing data."
        }

        $Bytes = New-Object byte[] 36
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($Bytes) } finally { $Rng.Dispose() }
        $DbPassword = [Convert]::ToBase64String($Bytes).TrimEnd('=').Replace('+','A').Replace('/','B')
        $SecretBytes = New-Object byte[] 64
        $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $Rng.GetBytes($SecretBytes) } finally { $Rng.Dispose() }
        $DjangoSecret = [Convert]::ToBase64String($SecretBytes).TrimEnd('=').Replace('+','-').Replace('/','_')
        $GeneratedKeys = @(& $Python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print(secrets.token_urlsafe(48))")
        if ($LASTEXITCODE -ne 0 -or $GeneratedKeys.Count -ne 3) { throw "Could not generate independent encryption and HMAC keys." }
        $SetupState = [ordered]@{
            version = 1
            DatabaseName = $DatabaseName
            DbRole = $DbRole
            DbPassword = $DbPassword
            DjangoSecret = $DjangoSecret
            MfaKey = [string]$GeneratedKeys[0]
            FieldKey = [string]$GeneratedKeys[1]
            FieldHashKey = [string]$GeneratedKeys[2]
        }
        $StateTemp = "$StateFile.$([guid]::NewGuid().ToString('N')).tmp"
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        try {
            [IO.File]::WriteAllText($StateTemp, ($SetupState | ConvertTo-Json -Depth 3), (New-Object System.Text.UTF8Encoding($false)))
            & (Join-Path $env:SystemRoot "System32\icacls.exe") $StateTemp /inheritance:r /grant:r "$($identity):F" "SYSTEM:F" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the first-time setup checkpoint." }
            Move-Item -LiteralPath $StateTemp -Destination $StateFile -ErrorAction Stop
        } finally {
            if (Test-Path -LiteralPath $StateTemp) { Remove-Item -LiteralPath $StateTemp -Force -ErrorAction SilentlyContinue }
        }
    }

    $DbPassword = [string]$SetupState.DbPassword
    $DjangoSecret = [string]$SetupState.DjangoSecret
    $GeneratedKeys = @([string]$SetupState.MfaKey,[string]$SetupState.FieldKey,[string]$SetupState.FieldHashKey)
    $DatabaseName = [string]$SetupState.DatabaseName
    $DbRole = [string]$SetupState.DbRole
    if ($DatabaseName -notmatch '^[a-z][a-z0-9_]{2,62}$' -or $DatabaseName -in @("postgres","template0","template1")) { throw "The requested AdmRail database name is invalid." }
    if ($DbRole -notmatch '^[a-z][a-z0-9_]{2,62}$') { throw "The application database role is invalid." }
    # Inspect any pre-existing database before changing roles or credentials.
    # Existing databases are never adopted, re-owned, or modified by first-time setup.
    $ExistingDb = Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DatabaseName';"
    if ($ExistingDb) {
        $DatabaseOwner = Invoke-Psql "postgres" "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$DatabaseName';"
        if ($DatabaseOwner -ne $DbRole) {
            throw "$DatabaseName already exists and is not owned by this setup's dedicated role. It was not modified. Choose a different database name or use Existing Client."
        }
        $DatabaseObjects = Invoke-Psql $DatabaseName "SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%') + (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg_toast%' AND nspname <> 'public');"
        if ([int]$DatabaseObjects -gt 0) {
            throw "$DatabaseName contains database objects while backend\.env is missing. Setup will not run migrations against an unknown database. Keep it and contact support."
        }
        Write-Host "The empty database owned by this setup checkpoint is safe to resume." -ForegroundColor Yellow
    }

    $SqlPassword = $DbPassword.Replace("'", "''")
    $ExistingRole = Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbRole';"
    if ($ExistingRole) {
        if (-not $ExistingDb) {
            throw "The dedicated application role already exists but its database does not. Setup will not change an unverified existing role; contact support."
        }
        $null = Invoke-AdminSqlFile "ALTER ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    } else {
        $null = Invoke-AdminSqlFile "CREATE ROLE `"$DbRole`" LOGIN PASSWORD '$SqlPassword';"
    }

    if (-not $ExistingDb) {
        $null = Invoke-AdminSqlFile "CREATE DATABASE `"$DatabaseName`" OWNER `"$DbRole`" ENCODING 'UTF8';"
    }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue

    $EnvText = Get-Content -LiteralPath $EnvExample -Raw
    $Replacements = @{
        "DJANGO_SECRET_KEY" = $DjangoSecret
        "MFA_ENCRYPTION_KEY" = $GeneratedKeys[0]
        "FIELD_ENCRYPTION_KEY" = $GeneratedKeys[1]
        "FIELD_HASH_KEY" = $GeneratedKeys[2]
        "DJANGO_DEBUG" = "False"
        "DJANGO_ALLOWED_HOSTS" = "127.0.0.1,localhost"
        "POSTGRES_DB" = $DatabaseName
"POSTGRES_USER" = $DbRole
        "POSTGRES_PASSWORD" = $DbPassword
        "POSTGRES_HOST" = "127.0.0.1"
        "POSTGRES_PORT" = "5432"
    }
    foreach ($Key in $Replacements.Keys) {
        $Pattern = "(?m)^" + [regex]::Escape($Key) + "=.*$"
        $EnvText = [regex]::Replace($EnvText, $Pattern, "$Key=$($Replacements[$Key])")
    }
    $ProtectSecretFile = Join-Path $Root "scripts\Protect-Admrail-SecretFile.ps1"
    if (-not (Test-Path -LiteralPath $ProtectSecretFile)) { throw "Secret-file protection script is missing." }
    $EnvTemp = Join-Path $Backend (".env.setup-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllText($EnvTemp, "", (New-Object System.Text.UTF8Encoding($false)))
        & $ProtectSecretFile -Path $EnvTemp
        $protectSucceeded = $?
        if (-not $protectSucceeded) { throw "Could not protect the temporary environment file. Keep the setup checkpoint and do not delete the database." }
        [IO.File]::WriteAllText($EnvTemp, $EnvText, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $EnvTemp -Destination $EnvFile -ErrorAction Stop
    } finally {
        if (Test-Path -LiteralPath $EnvTemp -PathType Leaf) { Remove-Item -LiteralPath $EnvTemp -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
        Remove-Item -LiteralPath $StateFile -Force -ErrorAction Stop
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings"
    Push-Location $Backend
    try {
        Write-Host "Checking application configuration..." -ForegroundColor Cyan
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed." }

        Write-Host "Creating database tables..." -ForegroundColor Cyan
        & $Python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Database migration failed. The new database was not deleted." }

        Write-Host "Preparing default currencies and reference data..." -ForegroundColor Cyan
        & $Python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "Could not prepare default currencies and reference data." }

        $Username = Read-Host "Choose the platform owner username (separate from every company manager)"
        if ([string]::IsNullOrWhiteSpace($Username) -or $Username -notmatch "^[A-Za-z0-9_.@+-]{3,150}$") {
            throw "Username must be 3-150 characters and use only letters, numbers, . _ @ + -"
        }
        $Email = Read-Host "Platform owner email address"
        if ([string]::IsNullOrWhiteSpace($Email)) { throw "Administrator email is required." }
        try { $ParsedEmail = [System.Net.Mail.MailAddress]::new($Email.Trim()) }
        catch { throw "Enter a valid administrator email address." }
        if ($ParsedEmail.Address -cne $Email.Trim()) { throw "Enter only the email address, without a display name." }
        $Email = $ParsedEmail.Address
        $AdminAppPassword = Read-PlainSecret "Choose platform owner password (minimum 12 characters)"
        if ($AdminAppPassword.Length -lt 12) { throw "Administrator password must be at least 12 characters." }

        $env:DJANGO_SUPERUSER_USERNAME = $Username
        $env:DJANGO_SUPERUSER_EMAIL = $Email
        $env:DJANGO_SUPERUSER_PASSWORD = $AdminAppPassword
        $ValidationCode = @'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
candidate = get_user_model()(username=os.environ["DJANGO_SUPERUSER_USERNAME"], email=os.environ["DJANGO_SUPERUSER_EMAIL"])
validate_password(os.environ["DJANGO_SUPERUSER_PASSWORD"], candidate)
'@
        & $Python manage.py shell -c $ValidationCode
        if ($LASTEXITCODE -ne 0) { throw "Administrator password did not pass the configured Django password validators." }
        & $Python manage.py createsuperuser --noinput
        if ($LASTEXITCODE -ne 0) { throw "Could not create the platform owner account." }
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null

        & $Python manage.py bootstrap_platform_owner --username $Username
        if ($LASTEXITCODE -ne 0) { throw "Could not register the separate platform owner identity." }
    }
    finally {
        Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_USERNAME -ErrorAction SilentlyContinue
        Remove-Item Env:DJANGO_SUPERUSER_EMAIL -ErrorAction SilentlyContinue
        $AdminAppPassword = $null
        Pop-Location
    }

    Write-Host ""
    Write-Host "Admrail first-time setup completed. The platform owner account is separate from all company manager accounts." -ForegroundColor Green
    Write-Host "Local-only test: double-click run-admrail.cmd, then open http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "For private LAN use: run Configure-Admrail-LAN.cmd, then open Admrail-Control-Center.cmd." -ForegroundColor Green
    Write-Host "The database password and Django secret are stored in backend\.env. Keep that file private." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:DJANGO_SUPERUSER_PASSWORD -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "SETUP STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing database was dropped or overwritten. Do not delete the selected database or backend\.env to retry." -ForegroundColor Yellow
    if (Test-Path -LiteralPath $EnvFile) {
        Write-Host "Recovery: backend\\.env exists. Keep it and choose Existing Client > Repair in Owner Toolkit; do not run New Client again." -ForegroundColor Yellow
    } elseif (Test-Path -LiteralPath $StateFile) {
        Write-Host "A protected first-time setup checkpoint was retained. Start Owner Toolkit > New Client and run Initialize/Resume again; it reuses the same generated credentials and checks the existing database before continuing." -ForegroundColor Yellow
    } else {
Write-Host "No resumable checkpoint exists. Do not rerun blindly or delete the selected database or its application role; use diagnostics and contact support." -ForegroundColor Yellow
    }
    Read-Host "Press Enter to close"
    exit 1
}
