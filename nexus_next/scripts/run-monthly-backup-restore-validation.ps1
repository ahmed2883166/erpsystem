param([string]$TargetDatabaseName = "")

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
if (-not $TargetDatabaseName) {
    $TargetDatabaseName = if ($Values["POSTGRES_RESTORE_TEST_DB"]) { $Values["POSTGRES_RESTORE_TEST_DB"] } else { "admrail_restore_validation" }
}
if (-not $AppDatabase -or -not $AppUser -or -not $AppPassword) { throw "PostgreSQL settings are missing from backend/.env." }
if ($TargetDatabaseName -eq $AppDatabase) { throw "Refusing to restore over the production database." }
if ($TargetDatabaseName -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$') { throw "Restore-validation database name is invalid." }

$CredentialFile = Join-Path $env:LOCALAPPDATA "AdmRail\Secrets\postgres-admin.cred"
if (-not (Test-Path -LiteralPath $CredentialFile)) {
    throw "Encrypted PostgreSQL admin credential is missing. Run initialize-backup-restore-validation.ps1 once."
}
$LogDirectory = Join-Path $BackendDirectory "logs\backup-restore-validation"
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
$LogFile = Join-Path $LogDirectory ("restore-validation-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
$DecryptedDirectory = Join-Path $env:LOCALAPPDATA "AdmRail\RestoreValidation"
New-Item -ItemType Directory -Path $DecryptedDirectory -Force | Out-Null
$DecryptedBackup = Join-Path $DecryptedDirectory ("restore-" + [Guid]::NewGuid().ToString("N") + ".dump")
$OriginalDatabase = $env:POSTGRES_DB
$AdminPtr = [IntPtr]::Zero
$AdminPassword = $null

try {
    $PowerShell = (Get-Command powershell.exe -ErrorAction Stop).Source
    $BackupScript = Join-Path $PSScriptRoot "backup-postgres.ps1"
    $BackupOutput = & $PowerShell -NoProfile -ExecutionPolicy Bypass -File $BackupScript 2>&1
    $BackupExitCode = $LASTEXITCODE
    $BackupOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
    if ($BackupExitCode -ne 0) { throw "Encrypted PostgreSQL backup creation failed; see $LogFile." }

    $BackupMatch = [regex]::Match(($BackupOutput -join [Environment]::NewLine), "Encrypted backup verified:\s*(.+)")
    if (-not $BackupMatch.Success) { throw "Backup script did not report a verified encrypted backup path." }
    $EncryptedBackup = $BackupMatch.Groups[1].Value.Trim()
    if (-not (Test-Path -LiteralPath $EncryptedBackup)) { throw "Encrypted backup file was not found." }

    $Python = Join-Path $BackendDirectory ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $Python)) { $Python = (Get-Command python -ErrorAction Stop).Source }
    $PgRestore = Get-PgTool -Name "pg_restore"
    $Createdb = Get-PgTool -Name "createdb"
    $Dropdb = Get-PgTool -Name "dropdb"

    $EncryptedAdmin = Get-Content -LiteralPath $CredentialFile -Raw | ConvertTo-SecureString
    $AdminPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($EncryptedAdmin)
    $AdminPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($AdminPtr)

    Push-Location $BackendDirectory
    try {
        & $Python manage.py decrypt_backup_file --input $EncryptedBackup --output $DecryptedBackup
        if ($LASTEXITCODE -ne 0) { throw "Backup decryption/integrity verification failed." }

        $env:PGPASSWORD = $AdminPassword
        & $Dropdb --host $PgHost --port $PgPort --username "postgres" --no-password --if-exists $TargetDatabaseName
        if ($LASTEXITCODE -ne 0) { throw "Could not reset the isolated restore-validation database." }
        & $Createdb --host $PgHost --port $PgPort --username "postgres" --no-password --owner $AppUser --template template0 $TargetDatabaseName
        if ($LASTEXITCODE -ne 0) { throw "Could not recreate the isolated restore-validation database." }

        $env:PGPASSWORD = $AppPassword
        $RestoreOutput = & $PgRestore --host $PgHost --port $PgPort --username $AppUser --no-password --exit-on-error --no-owner --dbname $TargetDatabaseName $DecryptedBackup 2>&1
        $RestoreExitCode = $LASTEXITCODE
        $RestoreOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
        if ($RestoreExitCode -ne 0) { throw "pg_restore failed; the production database was not modified." }

        $env:POSTGRES_DB = $TargetDatabaseName
        $CheckOutput = & $Python manage.py check --database default 2>&1
        $CheckExitCode = $LASTEXITCODE
        $CheckOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
        if ($CheckExitCode -ne 0) { throw "Django system checks failed against the restored database." }

        $ValidationCode = @'
from django.db import connection
from companies.models import Company
from accounting.models import JournalEntry

with connection.cursor() as cursor:
    cursor.execute("SELECT COUNT(*) FROM django_migrations")
    migration_count = cursor.fetchone()[0]

if migration_count < 1:
    raise RuntimeError("Restored database has no applied migrations.")

print(
    "RESTORE_VALIDATION_OK",
    "migrations=", migration_count,
    "companies=", Company.objects.count(),
    "journal_entries=", JournalEntry.objects.count(),
)
'@
        $ValidationOutput = & $Python manage.py shell -c $ValidationCode 2>&1
        $ValidationOutput | Out-File -LiteralPath $LogFile -Append -Encoding UTF8
        if ($LASTEXITCODE -ne 0 -or -not (($ValidationOutput -join [Environment]::NewLine).Contains("RESTORE_VALIDATION_OK"))) {
            throw "Restored database ORM verification failed."
        }
    }
    finally { Pop-Location }

    Add-Content -LiteralPath $LogFile -Value "MONTHLY_RESTORE_VALIDATION_SUCCESS database=$TargetDatabaseName backup=$EncryptedBackup"
    Write-Host "Monthly backup/restore validation succeeded. Log: $LogFile"
}
catch {
    Add-Content -LiteralPath $LogFile -Value ("MONTHLY_RESTORE_VALIDATION_FAILED " + $_.Exception.GetType().Name + ": " + $_.Exception.Message)
    throw
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    if ($OriginalDatabase) { $env:POSTGRES_DB = $OriginalDatabase } else { Remove-Item Env:POSTGRES_DB -ErrorAction SilentlyContinue }
    if ($AdminPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($AdminPtr) }
    $AdminPassword = $null
    if (Test-Path -LiteralPath $DecryptedBackup) { Remove-Item -LiteralPath $DecryptedBackup -Force -ErrorAction SilentlyContinue }
}
