param(
  [string]$OutputDirectory = (Join-Path (Split-Path -Parent $PSScriptRoot) "release")
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
$HostPython = (Get-Command python.exe -ErrorAction Stop).Source
$PythonVersion = (& $HostPython -c "import platform; print(platform.python_version())").Trim()
$PythonMajorMinor = (& $HostPython -c "import sys; print(f'{sys.version_info.major}{sys.version_info.minor}')").Trim()
if ($PythonMajorMinor -ne "312") { throw "Portable runtime builder requires Python 3.12; found $PythonVersion." }
if (-not (Test-Path (Join-Path $Frontend "dist\index.html"))) { throw "React production build is missing. Run npm run build first." }
if (-not (Test-Path (Join-Path $Backend "requirements.txt"))) { throw "Backend requirements.txt is missing." }

$Tag = (Get-Date -Format "yyyyMMdd_HHmmss") + "_" + ([guid]::NewGuid().ToString("N").Substring(0,8))
$PackageName = "Admrail-ERP-v2-Portable-Windows-$Tag"
$Stage = Join-Path ([System.IO.Path]::GetTempPath()) $PackageName
$Runtime = Join-Path $Stage "runtime"
$SitePackages = Join-Path $Runtime "Lib\site-packages"
$ZipPath = Join-Path $OutputDirectory "$PackageName.zip"
$EmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
$EmbedZip = Join-Path ([System.IO.Path]::GetTempPath()) "python-$PythonVersion-embed-amd64.zip"
$EnvKeys = @("DJANGO_SECRET_KEY", "DJANGO_DEBUG", "MFA_ENCRYPTION_KEY", "FIELD_ENCRYPTION_KEY", "FIELD_HASH_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT")
$PreviousEnv = @{}
foreach ($Key in $EnvKeys) { $PreviousEnv[$Key] = [Environment]::GetEnvironmentVariable($Key, "Process") }

try {
  New-Item -ItemType Directory -Force -Path $Stage, $OutputDirectory | Out-Null
  Invoke-WebRequest -Uri $EmbedUrl -OutFile $EmbedZip
  Expand-Archive -LiteralPath $EmbedZip -DestinationPath $Runtime -Force
  New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null

  & $HostPython -m pip install --disable-pip-version-check --upgrade --target $SitePackages -r (Join-Path $Backend "requirements.txt")
  if ($LASTEXITCODE -ne 0) { throw "Installing application dependencies into the embedded runtime failed." }

  $PthFile = Join-Path $Runtime "python$PythonMajorMinor._pth"
  if (-not (Test-Path $PthFile)) { throw "Embedded Python path configuration was not found: $PthFile" }
  @("python$PythonMajorMinor.zip", ".", "..\backend", "Lib\site-packages", "import site") | Set-Content -LiteralPath $PthFile -Encoding ASCII

  $BackendTarget = Join-Path $Stage "backend"
  New-Item -ItemType Directory -Force -Path $BackendTarget | Out-Null
  $ExcludedBackendSegments = @(
    ".venv", "__pycache__", ".pytest_cache", ".secrets", ".cache", ".first-setup-state.json",
    "data", "backups", "media", "logs", "staticfiles", "node_modules"
  )
  Get-ChildItem -LiteralPath $Backend -File -Recurse -Force | ForEach-Object {
    $Relative = $_.FullName.Substring($Backend.Length).TrimStart([char[]]@('\', '/'))
    $Segments = $Relative -split '[\\/]'
    if (($Segments | Where-Object { $ExcludedBackendSegments -contains $_ }).Count -gt 0 -or
        $_.Name -eq ".env" -or
        ($_.Name -like ".env.*" -and $_.Name -ne ".env.example") -or
        $_.Extension -in @(".sqlite", ".sqlite3", ".db", ".dump", ".pyc", ".pyo")) {
      return
    }
    $Destination = Join-Path $BackendTarget $Relative
    $Parent = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Force -Path $Parent | Out-Null
    Copy-Item -LiteralPath $_.FullName -Destination $Destination -Force
  }
  $FrontendTarget = Join-Path $Stage "frontend"
  $ScriptsTarget = Join-Path $Stage "scripts"
  New-Item -ItemType Directory -Force -Path $FrontendTarget, $ScriptsTarget | Out-Null
  Copy-Item -LiteralPath (Join-Path $Frontend "dist") -Destination $FrontendTarget -Recurse -Force
  Get-ChildItem -LiteralPath $PSScriptRoot -File -Force | Copy-Item -Destination $ScriptsTarget -Force
  Copy-Item -LiteralPath (Join-Path $Root "backend\.env.example") -Destination (Join-Path $BackendTarget ".env.example") -Force
  Copy-Item -LiteralPath (Join-Path $Root "initialize-admrail.cmd") -Destination (Join-Path $Stage "initialize-admrail.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Setup-Admrail.cmd") -Destination (Join-Path $Stage "Setup-Admrail.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Remove-Old-Admrail-Database.cmd") -Destination (Join-Path $Stage "Remove-Old-Admrail-Database.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Admrail-Database-Manager.cmd") -Destination (Join-Path $Stage "Admrail-Database-Manager.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Admrail-Control-Center.ps1") -Destination (Join-Path $Stage "Admrail-Control-Center.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Admrail-Control-Center.cmd") -Destination (Join-Path $Stage "Admrail-Control-Center.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "run-admrail-local.ps1") -Destination (Join-Path $Stage "run-admrail-local.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Admrail-Owner-Toolkit") -Destination (Join-Path $Stage "Admrail-Owner-Toolkit") -Recurse -Force
  Copy-Item -LiteralPath (Join-Path $Root "docs\database-manager-ar.md") -Destination (Join-Path $Stage "DATABASE-MANAGER-AR.md") -Force
  Copy-Item -LiteralPath (Join-Path $Root "scripts\Remove-Old-Admrail-Database.ps1") -Destination (Join-Path $Stage "Remove-Old-Admrail-Database.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "setup-admrail.ps1") -Destination (Join-Path $Stage "setup-admrail.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "run-admrail-lan.ps1") -Destination (Join-Path $Stage "run-admrail-lan.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "run-admrail-lan.cmd") -Destination (Join-Path $Stage "run-admrail-lan.cmd") -Force
  Copy-Item -LiteralPath (Join-Path $Root "configure-admrail-lan.ps1") -Destination (Join-Path $Stage "configure-admrail-lan.ps1") -Force
  Copy-Item -LiteralPath (Join-Path $Root "Configure-Admrail-LAN.cmd") -Destination (Join-Path $Stage "Configure-Admrail-LAN.cmd") -Force
  $CaddyCommand = Get-Command "caddy.exe" -ErrorAction SilentlyContinue
  if (-not $CaddyCommand) { $CaddyCommand = Get-Command "caddy" -ErrorAction SilentlyContinue }
  if ($CaddyCommand) {
    $ToolsTarget = Join-Path $Stage "tools"
    New-Item -ItemType Directory -Force -Path $ToolsTarget | Out-Null
    Copy-Item -LiteralPath $CaddyCommand.Path -Destination (Join-Path $ToolsTarget "caddy.exe") -Force
  }

  @'
@echo off
setlocal
title AdmRail ERP - Local Server
set "ROOT=%~dp0"
set "SCRIPT=%ROOT%run-admrail-local.ps1"
if not exist "%ROOT%backend\.env" (
  echo ERROR: backend\.env is missing. Complete the first-time setup.
  pause
  exit /b 2
)
if not exist "%SCRIPT%" (
  echo ERROR: run-admrail-local.ps1 is missing from this package.
  pause
  exit /b 2
)
rem Always use Windows PowerShell 5.1 with a process-scoped execution-policy bypass.
rem The runner applies localhost-only HTTP settings and performs database/runtime checks.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo AdmRail stopped with exit code %RC%.
  pause
)
exit /b %RC%
'@ | Set-Content -LiteralPath (Join-Path $Stage "run-admrail.cmd") -Encoding ASCII

  @'
Admrail ERP v2 — Portable Windows Trial Runtime

Included: embedded Python 3.12, Django backend dependencies, and the prebuilt React
frontend. Python and Node.js do not need to be installed on the target Windows computer.

Required external service: PostgreSQL 16 for Windows. You install PostgreSQL yourself;
the wizard does not download, install, or configure the Windows service.

FIRST RUN
1. Install PostgreSQL 16 for Windows yourself and make sure its Windows service is running.
   Include Command Line Tools (psql) during installation.
2. Extract this ZIP to a permanent folder, for example C:\Admrail.
3. Double-click Setup-Admrail.cmd (or the legacy initialize-admrail.cmd alias). Both open the same PIN-protected Owner Toolkit.
4. Choose New Client, then Initialize / resume first-time setup. Do not use Existing Client repair for a first-time installation.
5. Enter the PostgreSQL administrator (postgres) password when prompted.
   The wizard creates a dedicated admrail_app login and a new empty admrail_db database.
6. Choose the first Admrail administrator username, email, and password when prompted.
   The wizard generates the Django secret, writes backend\.env, applies migrations,
   creates the administrator, and registers the platform owner.
7. For a localhost-only check, double-click run-admrail.cmd and open http://127.0.0.1:8000. For the secured LAN service, use Admrail-Control-Center.cmd after configuring LAN mode below.

The wizard never installs PostgreSQL or drops an existing database. If setup stops after
creating the application role or empty database but before backend\.env is written, a
restricted local checkpoint is retained. Start Owner Toolkit > New Client > Initialize
again; it safely reuses the same generated credentials and existing empty database rather
than creating duplicate objects. If backend\.env already exists, use Existing Client >
Repair instead. Never delete the database, role, checkpoint, or backend\.env to retry.

OPTIONAL PRIVATE LAN MODE
1. Double-click Configure-Admrail-LAN.cmd and enter a stable internal DNS name such as erp.company.lan.
   The wizard backs up backend\\.env and configures the required HTTPS, host, CSRF, and secure-cookie settings.
2. Reserve a fixed LAN IP for the server and create an internal DNS A-record mapping the chosen name to that IP.
3. Install Caddy once on the server, or copy caddy.exe to the package's tools\\caddy.exe.
4. Double-click Admrail-Control-Center.cmd and choose تشغيل خدمة الشبكة. The control panel shows
   PostgreSQL/Backend/HTTPS status, the LAN URL, and startup logs. It stops only the service
   process tree it started and recorded. If you prefer direct launch, run run-admrail-lan.cmd.
   Waitress remains bound to 127.0.0.1:8000 and Caddy serves HTTPS on 443.
5. Copy only the public root.crt from %APPDATA%\\Caddy\\pki\\authorities\\local\\root.crt
   to each client and import it into Trusted Root Certification Authorities. Never share root.key.
6. Open https://<host> from client PCs. Do not expose ports 8000 or 5432 to the LAN.
7. In the Control Center, choose أدوات المالك وقواعد البيانات to open the PIN-protected Owner
   Toolkit. Database backup/restore, create/rename/delete database, and PostgreSQL user actions
   remain restricted to the owner toolkit and require the existing safety confirmations.

The LAN launcher checks production security settings, refuses pending migrations, and
uses Caddy's internal TLS CA. DNS/hosts records and client certificate trust are managed
by the company network administrator. It does not enable internet access.

The initializer never creates or deletes a database and never deletes existing records.
Use a new empty trial database. For upgrades, create and verify a PostgreSQL backup first.
Do not use this package against the legacy Flask/SQLite database.

Default local mode binds to 127.0.0.1 only. Optional private LAN mode is available through
run-admrail-lan.cmd after configuring the production HTTPS settings in backend\\.env and
placing Caddy in tools\\caddy.exe (or PATH). It uses Caddy internal TLS and keeps Waitress
bound to localhost. DNS mapping and trusting the public root.crt on each client are required.
Never expose ports 8000 or 5432 to employee devices.
'@ | Set-Content -LiteralPath (Join-Path $Stage "PORTABLE-README.txt") -Encoding UTF8

  # Windows PowerShell 5.1 reads UTF-8 scripts without a BOM using the active ANSI code page.
  # Normalize every distributable PowerShell script to UTF-8 with BOM before packaging.
  $Utf8WithBom = New-Object System.Text.UTF8Encoding($true)
  $PackagedPowerShellFiles = @(Get-ChildItem -LiteralPath $Stage -Filter "*.ps1" -File -Recurse -Force)
  if ($PackagedPowerShellFiles.Count -lt 1) { throw "No PowerShell scripts were staged for the portable package." }
  foreach ($PowerShellFile in $PackagedPowerShellFiles) {
    $Reader = New-Object System.IO.StreamReader($PowerShellFile.FullName, [System.Text.Encoding]::UTF8, $true)
    try { $PowerShellText = $Reader.ReadToEnd() }
    finally { $Reader.Dispose() }
    [System.IO.File]::WriteAllText($PowerShellFile.FullName, $PowerShellText, $Utf8WithBom)
    $Bytes = [System.IO.File]::ReadAllBytes($PowerShellFile.FullName)
    if ($Bytes.Length -lt 3 -or $Bytes[0] -ne 0xEF -or $Bytes[1] -ne 0xBB -or $Bytes[2] -ne 0xBF) {
      throw "PowerShell script was not written as UTF-8 with BOM: $($PowerShellFile.FullName)"
    }

    # Parse every staged script after encoding normalization. This catches malformed
    # output before it is zipped and prevents shipping a launcher that Windows cannot parse.
    $Tokens = $null
    $ParseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseFile(
      $PowerShellFile.FullName,
      [ref]$Tokens,
      [ref]$ParseErrors
    ) | Out-Null
    if ($ParseErrors.Count -gt 0) {
      $Messages = ($ParseErrors | ForEach-Object { $_.Message }) -join "; "
      throw "Packaged PowerShell script failed parsing after UTF-8 BOM normalization: $($PowerShellFile.FullName): $Messages"
    }
  }

  # Parse the exact staged scripts with Windows PowerShell 5.1, not only PowerShell 7.
  $WindowsPowerShell51 = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
  if (-not (Test-Path -LiteralPath $WindowsPowerShell51 -PathType Leaf)) {
    throw "Windows PowerShell 5.1 was not found; cannot validate client compatibility."
  }
  $ParserScriptPath = Join-Path ([System.IO.Path]::GetTempPath()) ("admrail-ps51-parse-" + [guid]::NewGuid().ToString("N") + ".ps1")
  $ParserScript = @'
param([Parameter(Mandatory = $true)][string]$Root)
$ErrorActionPreference = "Stop"
$files = @(Get-ChildItem -LiteralPath $Root -Filter "*.ps1" -File -Recurse -Force)
$failed = $false
foreach ($file in $files) {
  $tokens = $null
  $parseErrors = $null
  [System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$tokens, [ref]$parseErrors) | Out-Null
  if ($parseErrors.Count -gt 0) {
    $failed = $true
    foreach ($parseError in $parseErrors) {
      Write-Error ("{0}:{1}: {2}" -f $file.FullName, $parseError.Extent.StartLineNumber, $parseError.Message) -ErrorAction Continue
    }
  }
}
Write-Host ("Windows PowerShell 5.1 parsed {0} packaged scripts." -f $files.Count)
if ($failed) { exit 1 }
'@
  try {
    [System.IO.File]::WriteAllText($ParserScriptPath, $ParserScript, $Utf8WithBom)
    & $WindowsPowerShell51 -NoLogo -NoProfile -ExecutionPolicy Bypass -File $ParserScriptPath $Stage
    if ($LASTEXITCODE -ne 0) { throw "Windows PowerShell 5.1 rejected one or more packaged scripts." }
  } finally {
    if (Test-Path -LiteralPath $ParserScriptPath) { Remove-Item -LiteralPath $ParserScriptPath -Force }
  }

  $env:DJANGO_SECRET_KEY = "portable-build-check-only-secret"
  $env:DJANGO_DEBUG = "False"
  $env:MFA_ENCRYPTION_KEY = "portable-build-check-only-mfa-key"
  $env:FIELD_ENCRYPTION_KEY = "portable-build-check-only-field-key"
  $env:FIELD_HASH_KEY = "portable-build-check-only-hash-key"
  $env:POSTGRES_DB = "nexus_build_check"
  $env:POSTGRES_USER = "nexus_build_check"
  $env:POSTGRES_PASSWORD = "build-check-only"
  $env:POSTGRES_HOST = "127.0.0.1"
  $env:POSTGRES_PORT = "5432"
  Push-Location $BackendTarget
  try {
    & (Join-Path $Runtime "python.exe") -c "import django, psycopg, psycopg_pool, cryptography, cffi, django_filters, rest_framework, corsheaders, environ, openpyxl, pyotp, qrcode, psutil, waitress, whitenoise, sqlparse, pygments, et_xmlfile, packaging, pluggy, iniconfig, pytest, pytest_django, typing_extensions; print('embedded imports OK', django.get_version())"
    if ($LASTEXITCODE -ne 0) { throw "Embedded runtime import verification failed." }
    & (Join-Path $Runtime "python.exe") manage.py check
    if ($LASTEXITCODE -ne 0) { throw "Django system check failed inside the embedded runtime." }
  } finally { Pop-Location }

  # Django's embedded-runtime check imports application modules and creates bytecode caches.
  # Remove those generated caches from the distributable after validation, then enforce the scan below.
  Get-ChildItem -LiteralPath $Stage -Directory -Recurse -Force |
    Where-Object { $_.Name -in @("__pycache__", ".pytest_cache") } |
    Sort-Object { $_.FullName.Length } -Descending |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
  Get-ChildItem -LiteralPath $Stage -File -Recurse -Force |
    Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
    Remove-Item -Force

  if (-not (Test-Path (Join-Path $Stage "backend/manage.py")) -or
      -not (Test-Path (Join-Path $Stage "frontend/dist/index.html"))) {
    throw "The portable package is missing the Admrail ERP v2 backend or built frontend."
  }
  foreach ($LegacyEntryPoint in @("app.py", "run_local.bat", "setup_windows.bat", "requirements.txt")) {
    if (Test-Path (Join-Path $Stage $LegacyEntryPoint)) {
      throw "Legacy Flask entry point leaked into the Admrail ERP v2 package: $LegacyEntryPoint"
    }
  }
  if (Test-Path (Join-Path $Stage "data")) {
    throw "Legacy application data directory must never be included in the Admrail ERP v2 package."
  }
  foreach ($Name in @("runtime/python.exe", "backend/manage.py", "frontend/dist/index.html", "initialize-admrail.cmd", "Setup-Admrail.cmd", "Remove-Old-Admrail-Database.cmd", "Admrail-Database-Manager.cmd", "Admrail-Control-Center.ps1", "Admrail-Control-Center.cmd", "run-admrail-local.ps1", "Admrail-Owner-Toolkit/Admrail-Owner-Toolkit.ps1", "Admrail-Owner-Toolkit/Start-Owner-Toolkit.cmd", "Admrail-Owner-Toolkit/README.md", "DATABASE-MANAGER-AR.md", "Remove-Old-Admrail-Database.ps1", "scripts/Admrail-Database-Manager.ps1", "setup-admrail.ps1", "run-admrail.cmd", "run-admrail-lan.cmd", "run-admrail-lan.ps1", "configure-admrail-lan.ps1", "Configure-Admrail-LAN.cmd", "PORTABLE-README.txt")) {
    if (-not (Test-Path (Join-Path $Stage $Name))) { throw "Portable package is missing required item: $Name" }
  }

  $ForbiddenPackageFiles = @(Get-ChildItem -LiteralPath $Stage -File -Recurse -Force | Where-Object {
    $_.Extension -in @(".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".dump") -or
    $_.Name -eq ".env" -or
    $_.Name -eq ".first-setup-state.json" -or
    ($_.Name -like ".env.*" -and $_.Name -ne ".env.example") -or
    (($_.FullName.Substring($Stage.Length) -split "[\\\\/]") | Where-Object {
      $_ -in @("__pycache__", ".pytest_cache", ".secrets", ".cache", "data", "backups", "media", "logs")
    }).Count -gt 0
  })
  if ($ForbiddenPackageFiles.Count -gt 0) {
    throw "Portable package contains forbidden local/cache files: $($ForbiddenPackageFiles[0].FullName)"
  }

  if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
  Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $ZipPath -CompressionLevel Optimal
  $Hash = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash
  Set-Content -LiteralPath "$ZipPath.sha256" -Value "$Hash  $(Split-Path -Leaf $ZipPath)" -Encoding ASCII
  Write-Host "Portable Windows package created: $ZipPath" -ForegroundColor Green
  Write-Host "SHA256: $Hash"
}
finally {
  foreach ($Key in $EnvKeys) {
    if ($null -eq $PreviousEnv[$Key]) { Remove-Item "Env:\$Key" -ErrorAction SilentlyContinue }
    else { Set-Item "Env:\$Key" -Value $PreviousEnv[$Key] }
  }
  if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force }
  if (Test-Path -LiteralPath $EmbedZip) { Remove-Item -LiteralPath $EmbedZip -Force }
}