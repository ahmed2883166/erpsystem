param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Backend ".env"
$Python = Join-Path $Root "runtime\python.exe"

if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    throw "Required file backend\.env is missing. Complete initial setup before starting AdmRail."
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Bundled Python runtime is missing: $Python. Restore the complete AdmRail portable package."
}

$Postgres = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object Status -eq "Running")
if ($Postgres.Count -eq 0) {
    throw "PostgreSQL 16 service is not running. Start the PostgreSQL service and retry."
}
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    throw "Port 8000 is already in use. No other process will be stopped."
}

$Settings = @{}
foreach ($Line in Get-Content -LiteralPath $EnvFile) {
    if ($Line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
        $Settings[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
    }
}
foreach ($Key in @("DJANGO_SECRET_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")) {
    if (-not $Settings[$Key] -or $Settings[$Key] -match '^replace-') {
        throw "Setting $Key is missing or still has a placeholder value in backend\.env."
    }
}
foreach ($Key in @("MFA_ENCRYPTION_KEY", "FIELD_ENCRYPTION_KEY", "FIELD_HASH_KEY")) {
    if (-not $Settings[$Key]) { throw "Encryption key $Key is missing. No encryption keys were changed." }
}

$env:DJANGO_SETTINGS_MODULE = "config.settings"
# This runner is localhost-only HTTP (127.0.0.1). HTTPS is provided separately
# by the LAN runner/reverse proxy, so do not enable Django's HTTPS redirect here.
$env:DJANGO_ENV = "development"
$env:DJANGO_DEBUG = "False"
# This process serves HTTP on loopback only; do not inherit production HTTPS/HSTS/cookie flags from .env.
$env:SECURE_SSL_REDIRECT = "False"
$env:SECURE_HSTS_SECONDS = "0"
$env:SESSION_COOKIE_SECURE = "False"
$env:CSRF_COOKIE_SECURE = "False"
Remove-Item Env:\DJANGO_HTTPS_TERMINATED_BY_PROXY -ErrorAction SilentlyContinue

# Django/WhiteNoise expects the collected static-files directory to exist.
# The portable builder intentionally excludes generated staticfiles, so create it at startup.
$StaticFiles = Join-Path $Backend "staticfiles"
New-Item -ItemType Directory -Force -Path $StaticFiles | Out-Null

Push-Location $Backend
try {
    & $Python manage.py check
    if ($LASTEXITCODE -ne 0) { throw "Django configuration check failed. Review the startup log." }

    & $Python manage.py migrate --check --noinput
    if ($LASTEXITCODE -ne 0) { throw "Database connectivity check failed or migrations are pending. The database was not modified." }

    & $Python -m waitress --listen=127.0.0.1:8000 --threads=16 config.wsgi:application
    if ($LASTEXITCODE -ne 0) { throw "Waitress server exited with an error." }
} finally {
    Pop-Location
}
