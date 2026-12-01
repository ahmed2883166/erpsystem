param(
    [string]$TargetDatabaseName = "admrail_restore_validation",
    [string]$AdminUser = "postgres"
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "backup-restore-common.ps1")

$BackendDirectory = Join-Path $PSScriptRoot "..\backend"
$EnvFile = Join-Path $BackendDirectory ".env"
$Values = Read-DotEnvFile -Path $EnvFile
$AppDatabase = $Values["POSTGRES_DB"]
$AppUser = $Values["POSTGRES_USER"]
$AppPassword = $Values["POSTGRES_PASSWORD"]
$PgHost = if ($Values["POSTGRES_HOST"]) { $Values["POSTGRES_HOST"] } else { "127.0.0.1" }
$PgPort = if ($Values["POSTGRES_PORT"]) { $Values["POSTGRES_PORT"] } else { "5432" }

if (-not $AppDatabase -or -not $AppUser -or -not $AppPassword) {
    throw "POSTGRES_DB, POSTGRES_USER and POSTGRES_PASSWORD must be configured in backend/.env."
}
if ($TargetDatabaseName -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$') { throw "Target database name is invalid." }
if ($TargetDatabaseName -eq $AppDatabase) { throw "The restore-validation database must never be the production database." }
if ($Values["POSTGRES_RESTORE_TEST_DB"] -and $Values["POSTGRES_RESTORE_TEST_DB"] -ne $TargetDatabaseName) {
    throw "POSTGRES_RESTORE_TEST_DB in .env does not match the requested target database."
}

$Psql = Get-PgTool -Name "psql"
$Createdb = Get-PgTool -Name "createdb"
$SecurePassword = Read-Host "Enter the PostgreSQL administrator password for one-time setup" -AsSecureString
$Bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecurePassword)
$AdminPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($Bstr)
$CredentialDirectory = Join-Path $env:LOCALAPPDATA "AdmRail\Secrets"
New-Item -ItemType Directory -Path $CredentialDirectory -Force | Out-Null
$CredentialFile = Join-Path $CredentialDirectory "postgres-admin.cred"

try {
    $env:PGPASSWORD = $AdminPassword
    $Owner = & $Psql --host $PgHost --port $PgPort --username $AdminUser --no-password --dbname postgres --tuples-only --no-align --command "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$TargetDatabaseName';"
    if ($LASTEXITCODE -ne 0) { throw "Could not inspect PostgreSQL databases." }
    $Owner = ($Owner | Out-String).Trim()

    if ($Owner) {
        if ($Owner -ne $AppUser) { throw "Existing validation database is not owned by the application role." }
    }
    else {
        & $Createdb --host $PgHost --port $PgPort --username $AdminUser --no-password --owner $AppUser --template template0 $TargetDatabaseName
        if ($LASTEXITCODE -ne 0) { throw "Could not create the isolated restore-validation database." }
    }

    $env:PGPASSWORD = $AppPassword
    $ConnectionTest = & $Psql --host $PgHost --port $PgPort --username $AppUser --no-password --dbname $TargetDatabaseName --tuples-only --no-align --command "SELECT 1;"
    if ($LASTEXITCODE -ne 0 -or ($ConnectionTest | Out-String).Trim() -ne "1") {
        throw "The application role cannot connect to the restore-validation database."
    }

    $SecurePassword | ConvertFrom-SecureString | Set-Content -LiteralPath $CredentialFile -Encoding UTF8
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls.exe $CredentialDirectory /inheritance:r /grant:r "$($Identity):(OI)(CI)F" "SYSTEM:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not restrict access to the encrypted PostgreSQL credential." }

    if (-not $Values["POSTGRES_RESTORE_TEST_DB"]) {
        Add-Content -LiteralPath $EnvFile -Value ([Environment]::NewLine + "POSTGRES_RESTORE_TEST_DB=$TargetDatabaseName") -Encoding UTF8
    }
    Write-Host "Restore-validation database and encrypted admin credential are ready."
    Write-Warning "The validation database will hold a full copy of company data; protect it like production data."
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    if ($Bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr) }
}
