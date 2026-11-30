[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Python","Environment")]
    [string]$Action,
    [Parameter(Mandatory = $true)]
    [string]$AppRoot
)
$ErrorActionPreference = "Stop"
$AppRoot = [IO.Path]::GetFullPath($AppRoot)
$Backend = Join-Path $AppRoot "backend"
if (-not (Test-Path -LiteralPath (Join-Path $Backend "manage.py") -PathType Leaf)) {
    throw "The selected application folder does not contain backend\manage.py."
}

function Get-SetupPython {
    $Launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($Launcher) {
        & $Launcher.Source -3.12 --version *> $null
        if ($LASTEXITCODE -eq 0) { return @{ Path = $Launcher.Source; Prefix = @("-3.12") } }
    }
    $Command = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($Command) {
        $Version = & $Command.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        if ($LASTEXITCODE -eq 0 -and $Version.Trim() -eq "3.12") { return @{ Path = $Command.Source; Prefix = @() } }
    }
    throw "Python 3.12 was not found. Install Python 3.12 for Windows and retry."
}
function Get-AppPython {
    $Candidate = Join-Path $Backend ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $Candidate -PathType Leaf)) { $Candidate = Join-Path $AppRoot "runtime\python.exe" }
    if (-not (Test-Path -LiteralPath $Candidate -PathType Leaf)) { throw "Python runtime is missing. Run option 6, then choose Python setup." }
    return $Candidate
}
function Convert-SecureStringToPlainText([Security.SecureString]$Secure) {
    $Pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Pointer) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Pointer) }
}
function Initialize-Python {
    $Requirements = Join-Path $Backend "requirements.txt"
    if (-not (Test-Path -LiteralPath $Requirements -PathType Leaf)) { throw "backend\requirements.txt is missing." }
    $VenvPython = Join-Path $Backend ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        $Setup = Get-SetupPython
        Write-Host "Creating backend\.venv..." -ForegroundColor Cyan
        $Arguments = @()
        $Arguments += $Setup.Prefix
        $Arguments += @("-m","venv",(Join-Path $Backend ".venv"))
        & $Setup.Path @Arguments
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
            throw "Could not create the Python virtual environment."
        }
    }
    Write-Host "Installing backend requirements..." -ForegroundColor Cyan
    & $VenvPython -m pip install --disable-pip-version-check -r $Requirements
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed. No database or environment file was changed." }
    & $VenvPython -c "import django, psycopg; print('Python dependencies verified.')"
    if ($LASTEXITCODE -ne 0) { throw "Python dependency verification failed." }
    Write-Host "Python 3.12 environment is ready." -ForegroundColor Green
}
function Configure-Environment {
    $EnvFile = Join-Path $Backend ".env"
    if (Test-Path -LiteralPath $EnvFile -PathType Leaf) {
        $Values = @{}
        foreach ($Line in Get-Content -LiteralPath $EnvFile) {
            if ($Line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') {
                $Values[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
            }
        }
        $Required = @("DJANGO_SECRET_KEY","MFA_ENCRYPTION_KEY","FIELD_ENCRYPTION_KEY","FIELD_HASH_KEY","POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")
        $Missing = @($Required | Where-Object { -not $Values[$_] -or $Values[$_] -match '^replace-' })
        if ($Missing.Count -gt 0) {
            throw "backend\.env already exists but is incomplete ($($Missing -join ', ')). It was not overwritten because existing encryption keys may protect stored data."
        }
        $HostValue = if ($Values.POSTGRES_HOST) { $Values.POSTGRES_HOST } else { "127.0.0.1" }
        $PortValue = if ($Values.POSTGRES_PORT) { $Values.POSTGRES_PORT } else { "5432" }
        Write-Host "Existing backend\.env validated. No changes were made." -ForegroundColor Green
        Write-Host "Database: $($Values.POSTGRES_DB)"
        Write-Host "Application role: $($Values.POSTGRES_USER)"
        Write-Host "Host: $HostValue  Port: $PortValue"
        Write-Host "Passwords and encryption keys remain hidden."
        return
    }

    $Example = Join-Path $Backend ".env.example"
    if (-not (Test-Path -LiteralPath $Example -PathType Leaf)) { throw "backend\.env.example is missing." }
    $Python = Get-AppPython
    $Database = (Read-Host "PostgreSQL database name (example: admrail_db)").Trim()
    if ($Database -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Database name must contain 3-63 English letters, digits, or underscores." }
    $Role = (Read-Host "PostgreSQL application role (example: admrail_app)").Trim()
    if ($Role -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Application role name is invalid." }
    $HostName = (Read-Host "PostgreSQL host [127.0.0.1]").Trim()
    if (-not $HostName) { $HostName = "127.0.0.1" }
    $Port = (Read-Host "PostgreSQL port [5432]").Trim()
    if (-not $Port) { $Port = "5432" }
    $PortNumber = 0
    if (-not [int]::TryParse($Port,[ref]$PortNumber) -or $PortNumber -lt 1 -or $PortNumber -gt 65535) {
        throw "PostgreSQL port must be between 1 and 65535."
    }
    $SecurePassword = Read-Host "PostgreSQL application role password" -AsSecureString
    $Password = Convert-SecureStringToPlainText $SecurePassword
    if ([string]::IsNullOrWhiteSpace($Password) -or $Password -match '[\r\n#"]') {
        $Password = $null
        throw "Password is empty or contains unsupported characters. Use a strong password without spaces, #, double quotes, or line breaks."
    }
    $Keys = @(& $Python -c "import secrets; print(secrets.token_urlsafe(64)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(48))")
    if ($LASTEXITCODE -ne 0 -or $Keys.Count -ne 4) {
        $Password = $null
        throw "Could not generate independent application and encryption keys."
    }
    $Replacement = @{
        "DJANGO_SECRET_KEY" = $Keys[0]
        "MFA_ENCRYPTION_KEY" = $Keys[1]
        "FIELD_ENCRYPTION_KEY" = $Keys[2]
        "FIELD_HASH_KEY" = $Keys[3]
        "POSTGRES_DB" = $Database
        "POSTGRES_USER" = $Role
        "POSTGRES_PASSWORD" = $Password
        "POSTGRES_HOST" = $HostName
        "POSTGRES_PORT" = $Port
    }
    $Text = Get-Content -LiteralPath $Example -Raw
    foreach ($Key in $Replacement.Keys) {
        $Pattern = "(?m)^" + [regex]::Escape($Key) + "=.*$"
        $Value = [string]$Replacement[$Key]
        $Text = [regex]::Replace($Text,$Pattern,[System.Text.RegularExpressions.MatchEvaluator]{ param($Match) "$Key=$Value" })
    }
    $Temporary = "$EnvFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($Temporary,$Text,(New-Object System.Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $Temporary -Destination $EnvFile -ErrorAction Stop
        $Protector = Join-Path $AppRoot "scripts\Protect-Admrail-SecretFile.ps1"
        if (-not (Test-Path -LiteralPath $Protector -PathType Leaf)) { throw "Secret-file permission utility is missing." }
        & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File $Protector -Path $EnvFile
        if ($LASTEXITCODE -ne 0) { throw "Could not restrict backend\.env permissions." }
    } finally {
        if (Test-Path -LiteralPath $Temporary) { Remove-Item -LiteralPath $Temporary -Force -ErrorAction SilentlyContinue }
        $Password = $null
        $SecurePassword = $null
    }
    Write-Host "backend\.env created and protected with Windows file permissions." -ForegroundColor Green
    Write-Host "No database was created, deleted, or migrated." -ForegroundColor Yellow
}

switch ($Action) {
    "Python" { Initialize-Python }
    "Environment" { Configure-Environment }
}
