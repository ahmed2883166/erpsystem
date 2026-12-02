[CmdletBinding()]
param([string]$AppRoot = (Split-Path -Parent $PSScriptRoot))

$ErrorActionPreference = "Stop"
$Backend = Join-Path $AppRoot "backend"
$EnvExample = Join-Path $Backend ".env.example"
$EnvFile = Join-Path $Backend ".env"
$Python = Join-Path $AppRoot "runtime\python.exe"
$ProtectScript = Join-Path $AppRoot "scripts\Protect-Admrail-SecretFile.ps1"
$CreatedEnv = $false

function Read-SecretText([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function New-RandomToken([int]$Bytes = 32) {
    $buffer = New-Object byte[] $Bytes
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+','-').Replace('/','_')
}
function Get-Psql16 {
    $candidate = Join-Path $env:ProgramFiles "PostgreSQL\16\bin\psql.exe"
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    $cmd = Get-Command psql.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source) {
        $version = & $cmd.Source --version 2>&1
        if ($LASTEXITCODE -eq 0 -and $version -match '\b16\.') { return $cmd.Source }
    }
    throw "PostgreSQL 16 psql.exe was not found. Install PostgreSQL 16 Command Line Tools."
}
function Invoke-ReadOnlySql([string]$Psql, [string]$HostName, [string]$Port, [string]$Role, [string]$Database, [string]$Password, [string]$Sql) {
    $env:PGPASSWORD = $Password
    try {
        $output = & $Psql -X -q -v ON_ERROR_STOP=1 -h $HostName -p $Port -U $Role -d $Database -Atc $Sql 2>&1
        if ($LASTEXITCODE -ne 0) { throw (($output | Out-String).Trim()) }
        return (($output | Out-String).Trim())
    } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
}
try {
    Write-Host "ADMRAIL - CONNECT TO AN EXISTING DATABASE" -ForegroundColor Cyan
    Write-Host "This operation is read-only against PostgreSQL. It does not create, drop, migrate, or modify database objects." -ForegroundColor Yellow
    if (Test-Path -LiteralPath $EnvFile -PathType Leaf) {
        throw "backend\.env already exists. Use Existing Client > Diagnostics or Repair; this connection wizard will not overwrite it."
    }
    foreach ($path in @($Python,$EnvExample,$ProtectScript)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required application file is missing: $path" }
    }
    $Psql = Get-Psql16
    $HostName = (Read-Host "PostgreSQL host [127.0.0.1]").Trim()
    if (-not $HostName) { $HostName = "127.0.0.1" }
    $Port = (Read-Host "PostgreSQL port [5432]").Trim()
    if (-not $Port) { $Port = "5432" }
    if ($Port -notmatch '^\d{1,5}$' -or [int]$Port -lt 1 -or [int]$Port -gt 65535) { throw "Invalid PostgreSQL port." }
    $Database = (Read-Host "Exact existing AdmRail database name").Trim()
    $Role = (Read-Host "Database login / role").Trim()
    if ($Database -notmatch '^[A-Za-z0-9_.$-]{1,63}$' -or $Role -notmatch '^[A-Za-z0-9_.$-]{1,63}$') { throw "Database and role names must be valid PostgreSQL identifiers." }
    $Password = Read-SecretText "Password for the existing database role"
    if ([string]::IsNullOrEmpty($Password)) { throw "Database password cannot be empty." }

    $identity = Invoke-ReadOnlySql $Psql $HostName $Port $Role $Database $Password "SELECT json_build_object('database',current_database(),'role',current_user,'version',current_setting('server_version'),'migrations',to_regclass('public.django_migrations') IS NOT NULL,'migration_count',CASE WHEN to_regclass('public.django_migrations') IS NULL THEN 0 ELSE (SELECT count(*) FROM public.django_migrations) END,'public_tables',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'))::text;"
    $info = $identity | ConvertFrom-Json
    if ($info.database -cne $Database) { throw "Connected database name does not match the requested name." }
    if ($info.version -notmatch '^16\.') { throw "PostgreSQL 16 is required. Server reports $($info.version). No configuration was saved." }
    if (-not $info.migrations -or [int]$info.migration_count -le 0) {
        throw "This database has no recognized Django migration history. It may be empty or belong to another application. It was not changed and cannot be attached automatically."
    }
    if ([int]$info.public_tables -lt 5) {
        throw "The database does not contain enough application tables to identify it safely as an existing AdmRail database. No changes were made."
    }

    $Generated = @(& $Python -c "import secrets; print(secrets.token_urlsafe(48)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(48))")
    if ($LASTEXITCODE -ne 0 -or $Generated.Count -ne 4) { throw "Could not generate independent application encryption keys." }
    $values = @{
        "DJANGO_SECRET_KEY" = [string]$Generated[0]
        "MFA_ENCRYPTION_KEY" = [string]$Generated[1]
        "FIELD_ENCRYPTION_KEY" = [string]$Generated[2]
        "FIELD_HASH_KEY" = [string]$Generated[3]
        "DJANGO_DEBUG" = "False"
        "DJANGO_ALLOWED_HOSTS" = "127.0.0.1,localhost"
        "POSTGRES_DB" = $Database
        "POSTGRES_USER" = $Role
        "POSTGRES_PASSWORD" = $Password
        "POSTGRES_HOST" = $HostName
        "POSTGRES_PORT" = $Port
    }
    $envText = Get-Content -LiteralPath $EnvExample -Raw
    foreach ($key in $values.Keys) {
        $pattern = "(?m)^" + [regex]::Escape($key) + "=.*$"
        if ($envText -notmatch $pattern) { throw "Environment template is missing required setting $key." }
        $envText = [regex]::Replace($envText, $pattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) "$key=$($values[$key])" })
    }
    $temp = Join-Path $Backend (".env.connect-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllText($temp, "", (New-Object System.Text.UTF8Encoding($false)))
        & $ProtectScript -Path $temp
        if (-not $?) { throw "Could not secure temporary environment file." }
        [IO.File]::WriteAllText($temp, $envText, (New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $temp -Destination $EnvFile -ErrorAction Stop
        $CreatedEnv = $true
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings"
    Push-Location $Backend
    try {
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed. The database schema was not changed; keep backend\.env for support." }
        $plan = @(& $Python manage.py migrate --check --plan 2>&1)
        if ($LASTEXITCODE -ne 0) { throw "Could not verify migration compatibility. The database was not changed; keep backend\.env for support." }
        if (($plan | Out-String) -match '(?im)^\s*(?:Apply|  [A-Za-z0-9_]+\.)') {
            throw "The existing database needs schema migrations. No migrations were applied. Keep backend\.env and use Existing Client > Repair only after a verified backup and compatibility review."
        }
    } finally { Pop-Location }

    Write-Host ""
    Write-Host "Existing AdmRail database connection was configured and verified." -ForegroundColor Green
    Write-Host "Database: $Database | PostgreSQL: $($info.version) | Existing migrations: $($info.migration_count)"
    Write-Host "No database objects, records, or accounting balances were changed." -ForegroundColor Green
    Write-Host "Before any future upgrade, create and verify an encrypted backup." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
}
catch {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    if ($CreatedEnv -and (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
        Remove-Item -LiteralPath $EnvFile -Force -ErrorAction SilentlyContinue
    }
    Write-Host "CONNECTION STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "No existing database was dropped, recreated, or migrated." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
    exit 1
}
