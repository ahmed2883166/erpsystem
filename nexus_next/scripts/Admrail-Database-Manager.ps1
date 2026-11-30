#requires -Version 5.1
# Admrail ERP v2 - English PostgreSQL maintenance utility.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$EnvFile = Join-Path $Backend ".env"
$Python = Join-Path $Root "runtime\python.exe"
if (-not (Test-Path $Python)) { $Python = Join-Path $Backend ".venv\Scripts\python.exe" }

function Read-Config {
    if (-not (Test-Path $EnvFile)) { throw "backend\.env was not found." }
    $c = @{}
    foreach ($line in Get-Content $EnvFile) {
        if ($line -match '^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$') {
            $v = $Matches[2].Trim()
            if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) { $v = $v.Substring(1,$v.Length-2) }
            $c[$Matches[1]] = $v
        }
    }
    foreach ($k in @("POSTGRES_DB","POSTGRES_USER","POSTGRES_PASSWORD")) { if (-not $c[$k]) { throw "Required setting $k is missing from backend\.env." } }
    if (-not $c.POSTGRES_HOST) { $c.POSTGRES_HOST = "127.0.0.1" }
    if (-not $c.POSTGRES_PORT) { $c.POSTGRES_PORT = "5432" }
    return $c
}
function Save-ConfigValue([string]$Key,[string]$Value) {
    $originalAcl = Get-Acl -LiteralPath $EnvFile
    $out = [System.Collections.Generic.List[string]]::new(); $found = $false
    foreach ($line in Get-Content -LiteralPath $EnvFile) {
        if ($line -match ('^\s*(?:export\s+)?' + [regex]::Escape($Key) + '\s*=')) { $out.Add("$Key=$Value"); $found = $true } else { $out.Add($line) }
    }
    if (-not $found) { $out.Add("$Key=$Value") }
    $tmp = "$EnvFile.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllLines($tmp,$out,(New-Object System.Text.UTF8Encoding($false)))
        Set-Acl -LiteralPath $tmp -AclObject $originalAcl
        Move-Item -LiteralPath $tmp -Destination $EnvFile -Force
    } finally {
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
    }
}
function Get-PgTool([string]$Name) {
    $allowed = @('pg_dump', 'pg_restore', 'psql', 'createdb')
    if ($allowed -notcontains $Name) { throw "Unsupported PostgreSQL tool: $Name" }
    $roots = @()
    if ($env:ProgramFiles) { $roots += (Join-Path $env:ProgramFiles 'PostgreSQL') }
    if ($env:ProgramW6432 -and $env:ProgramW6432 -ne $env:ProgramFiles) { $roots += (Join-Path $env:ProgramW6432 'PostgreSQL') }
    $versions = @('16', '17', '18', '15', '14')
    foreach ($root in $roots) {
        foreach ($version in $versions) {
            $candidate = Join-Path $root ($version + '\bin\' + $Name + '.exe')
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return (Resolve-Path -LiteralPath $candidate).Path }
        }
    }
    throw "Trusted PostgreSQL $Name.exe was not found under Program Files\PostgreSQL. Install the official PostgreSQL client tools."
}
function Assert-AppStopped {
    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if ($listener) { throw "Stop Admrail on the server first. Port 8000 is still listening." }
}
function Read-AdminPassword {
    $s = Read-Host "Enter PostgreSQL administrator (postgres) password" -AsSecureString
    $p = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { $script:AdminPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($p) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p) }
    if (-not $script:AdminPassword) { throw "PostgreSQL administrator password is required." }
    $null = Invoke-Psql "SELECT 1;"
}
function Invoke-Psql([string]$Sql,[string]$Db="postgres") {
    $c = Read-Config; $psql = Get-PgTool "psql"
    $env:PGPASSWORD = $script:AdminPassword
    $o = & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d $Db -Atc $Sql 2>&1
    if ($LASTEXITCODE -ne 0) { throw ("PostgreSQL command failed: " + ($o -join " ")) }
    return (($o | Out-String).Trim())
}
function Quote-Name([string]$n) { return '"' + $n.Replace('"','""') + '"' }
function New-DbPassword {
    $b = New-Object byte[] 36; $r = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $r.GetBytes($b) } finally { $r.Dispose() }
    return [Convert]::ToBase64String($b).TrimEnd('=').Replace('+','A').Replace('/','B')
}
function Ensure-BackupEncryption {
    $keyFile = Join-Path $Backend ".secrets\backup-key.dpapi"
    if (Test-Path -LiteralPath $keyFile -PathType Leaf) { return }
    Write-Host "Backup encryption must be initialized once before creating encrypted backups." -ForegroundColor Yellow
    Write-Host "Save the recovery file to an offline USB drive. Do not store it beside the database."
    $recoveryFile = Read-Host "Full recovery-file path on the USB drive (example: E:\Admrail-Recovery\backup-key.recovery)"
    if ([string]::IsNullOrWhiteSpace($recoveryFile)) { throw "Cancelled. No backup was created and the database was not changed." }
    $initializer = Join-Path $PSScriptRoot "initialize-backup-encryption.ps1"
    if (-not (Test-Path -LiteralPath $initializer -PathType Leaf)) { throw "Backup encryption initializer was not found." }
    & $initializer -RecoveryFile $recoveryFile
    if (-not (Test-Path -LiteralPath $keyFile -PathType Leaf)) { throw "Backup encryption initialization did not complete." }
}
function Save-VerifiedBackup([string]$Db) {
    $c = Read-Config; $dump = Get-PgTool "pg_dump"; $restore = Get-PgTool "pg_restore"
    $py = $script:Python
    if (-not (Test-Path $py)) { throw "Application Python runtime was not found." }
    $folder = Read-Host "Encrypted backup destination on a non-system drive (example: D:\Admrail-Backups)"
    if (-not $folder) { throw "Backup destination is required." }
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    if ([IO.Path]::GetPathRoot($folder).TrimEnd('\') -ieq "C:") { throw "Choose a backup drive other than C:." }
    Ensure-BackupEncryption
    $tag = Get-Date -Format "yyyyMMdd_HHmmss"
    $plain = Join-Path $env:TEMP "admrail-$tag.dump"
    $enc = Join-Path $folder "admrail-$Db-$tag.dump.nexusenc"
    try {
        $env:PGPASSWORD = $script:AdminPassword
        & $dump --host=$($c.POSTGRES_HOST) --port=$($c.POSTGRES_PORT) --username=postgres --dbname=$Db --format=custom --no-password --file=$plain
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $plain)) { throw "pg_dump failed to create the backup archive." }
        & $restore --list $plain | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL backup archive verification failed." }
        Push-Location $Backend
        try { & $py manage.py encrypt_backup_file --input $plain --output $enc; if ($LASTEXITCODE -ne 0) { throw "Django migration or system check failed. The encrypted backup was retained." } } finally { Pop-Location }
        if (-not (Test-Path $enc) -or (Get-Item $enc).Length -lt 1024) { throw "Encrypted backup file is missing or invalid." }
        Write-Host "Encrypted backup saved and verified: $enc" -ForegroundColor Green
        return $enc
    } finally {
        if (Test-Path $plain) { Remove-Item $plain -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Update-Db {
    Assert-AppStopped
    $c = Read-Config
    Write-Host "Updating the current database schema while preserving all existing data." -ForegroundColor Cyan
    $null = Save-VerifiedBackup $c.POSTGRES_DB
    Push-Location $Backend
    try {
        & $Python manage.py migrate --noinput
        if ($LASTEXITCODE -ne 0) { throw "Django migration or reference-data initialization failed. The encrypted backup was retained." }
        & $Python manage.py seed_reference_data
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the requested operation." }
        & $Python manage.py check
        if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." }
    } finally { Pop-Location }
    Write-Host "Database update and verification completed successfully. No data was deleted." -ForegroundColor Green
}
function Show-DbStatus {
    $c = Read-Config
    $v = Invoke-Psql "SELECT json_build_object('database',current_database(),'size',pg_size_pretty(pg_database_size(current_database())),'connections',(SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()))::text;" $c.POSTGRES_DB
    ($v | ConvertFrom-Json) | Format-List
}
function Create-Db {
    Assert-AppStopped
    $c = Read-Config; $name = (Read-Host "New database name").Trim()
    if ($name -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$') { throw "Could not update backend\.env. The database rename was rolled back." }
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$($name.Replace("'","''"))';"
    if ($exists) { throw "A database with this name already exists." }
    $null = Invoke-Psql ("CREATE DATABASE " + (Quote-Name $name) + " OWNER " + (Quote-Name $c.POSTGRES_USER) + " ENCODING 'UTF8' TEMPLATE template0;")
    Write-Host "An empty database was created. The active database connection was not changed." -ForegroundColor Green
    $go = Read-Host "Switch Admrail to this database and initialize its tables? Type YES"
    if ($go -ceq "YES") {
        $null = Save-VerifiedBackup $c.POSTGRES_DB
        Save-ConfigValue "POSTGRES_DB" $name
        try {
            Push-Location $Backend
            try { & $Python manage.py migrate --noinput; if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." }; & $Python manage.py seed_reference_data; if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." } } finally { Pop-Location }
        } catch { Save-ConfigValue "POSTGRES_DB" $c.POSTGRES_DB; throw "New database initialization failed. The application connection was rolled back to the previous database." }
        Write-Host "Admrail is now connected to the new database. The previous database was preserved." -ForegroundColor Green
    }
}
function Get-DatabaseNames {
    $raw = Invoke-Psql "SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn AND datname <> 'postgres' ORDER BY datname;"
    return @($raw -split "\r?\n" | Where-Object { $_ })
}
function Show-DatabaseList {
    $config = Read-Config
    $names = @(Get-DatabaseNames)
    Write-Host ""
    Write-Host "Databases on the PostgreSQL server:" -ForegroundColor Cyan
    if ($names.Count -eq 0) { Write-Host "No PostgreSQL databases were found."; return }
    foreach ($name in $names) {
        $marker = if ($name -eq $config.POSTGRES_DB) { "  <== ACTIVE ADMRAIL DATABASE" } else { "" }
        $escaped = $name.Replace("'","''")
        $size = Invoke-Psql "SELECT pg_size_pretty(pg_database_size('$escaped'));"
        Write-Host (" - {0}   ({1}){2}" -f $name,$size,$marker)
    }
}
function Connect-ExistingDatabase {
    Assert-AppStopped
    $config = Read-Config
    $names = @(Get-DatabaseNames)
    if ($names.Count -eq 0) { throw "No databases were discovered on the current PostgreSQL server." }
    $rows = @()
    foreach ($dbName in $names) {
        $safe = $dbName.Replace("'","''")
        $json = Invoke-Psql "SELECT json_build_object('name',datname,'owner',pg_get_userbyid(datdba),'encoding',pg_encoding_to_char(encoding),'size',pg_size_pretty(pg_database_size(datname)))::text FROM pg_database WHERE datname='$safe';"
        if ($json) { $rows += ($json | ConvertFrom-Json) }
    }
    Write-Host "Discovered PostgreSQL databases:" -ForegroundColor Cyan
    for ($i = 0; $i -lt $rows.Count; $i++) {
        $r = $rows[$i]
        $active = if ($r.name -eq $config.POSTGRES_DB) { " [ACTIVE]" } else { "" }
        Write-Host ("[{0}] {1} | Owner: {2} | Encoding: {3} | Size: {4}{5}" -f ($i + 1),$r.name,$r.owner,$r.encoding,$r.size,$active)
    }
    Write-Host "[M] Enter a database name manually"
    $pick = (Read-Host "Select a database number or M (Enter to cancel)").Trim()
    if (-not $pick) { return }
    if ($pick -match "^[Mm]$") {
        $target = (Read-Host "Existing database name").Trim()
    } elseif ($pick -match "^\d+$" -and [int]$pick -ge 1 -and [int]$pick -le $rows.Count) {
        $target = [string]$rows[[int]$pick - 1].name
    } else { throw "Invalid database selection." }
    if ($target -notmatch "^[A-Za-z0-9_][A-Za-z0-9_$-]{0,62}$") { throw "Database name is invalid." }
    $safeTarget = $target.Replace("'","''")
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname='$safeTarget' AND datallowconn;"
    if (-not $exists) { throw "Database [$target] does not exist or does not allow connections." }
    if ($target -eq $config.POSTGRES_DB) { Write-Host "This is already the active database." -ForegroundColor Green; return }
    $schemaText = Invoke-Psql "SELECT json_build_object('has_migrations',to_regclass('public.django_migrations') IS NOT NULL,'table_count',(SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'))::text;" $target
    $schema = $schemaText | ConvertFrom-Json
    if (-not $schema.has_migrations -and [int]$schema.table_count -gt 0) { throw "The selected database contains tables but no Django migration history. It was not modified." }
    $backup = Save-VerifiedBackup $target
    try {
        Save-ConfigValue "POSTGRES_DB" $target
        Push-Location $Backend
        try {
            $plan = & $Python manage.py migrate --plan 2>&1
            $code = $LASTEXITCODE
            $plan | ForEach-Object { Write-Host $_ }
            if ($code -ne 0) { throw "Could not inspect the Django migration plan." }
            & $Python manage.py check
            if ($LASTEXITCODE -ne 0) { throw "Django system check failed against the selected database." }
        } finally { Pop-Location }
        Write-Host "Encrypted backup saved and verified: $backup" -ForegroundColor Green
        if ((Read-Host "Type APPLY to apply the migration plan and connect Admrail") -cne "APPLY") {
            Save-ConfigValue "POSTGRES_DB" $config.POSTGRES_DB
            Write-Host "Cancelled. Admrail was reconnected to the previous database and no migrations were applied." -ForegroundColor Cyan
            return
        }
        Push-Location $Backend
        try {
            & $Python manage.py migrate --noinput
            if ($LASTEXITCODE -ne 0) { throw "Migration execution failed. The encrypted backup was retained." }
            & $Python manage.py check
            if ($LASTEXITCODE -ne 0) { throw "Final Django system check failed after migration." }
        } finally { Pop-Location }
        Write-Host "Admrail is now connected to database [$target]. No database was deleted." -ForegroundColor Green
    } catch {
        Save-ConfigValue "POSTGRES_DB" $config.POSTGRES_DB
        throw "Connection was rolled back to [$($config.POSTGRES_DB)]. Backup: $backup. Details: $($_.Exception.Message)"
    }
}
function Install-FreshDatabase {
    Assert-AppStopped
    $config = Read-Config
    $names = @(Get-DatabaseNames)
    if ($names.Count -eq 0) { throw "No PostgreSQL databases are available to rename." }
    Write-Host "Select the database to manage:" -ForegroundColor Cyan
    for ($i = 0; $i -lt $names.Count; $i++) {
        $marker = if ($names[$i] -eq $config.POSTGRES_DB) { "  <== CURRENTLY ACTIVE" } else { "" }
        Write-Host ("[{0}] {1}{2}" -f ($i + 1),$names[$i],$marker)
    }
    $pick = (Read-Host "Database number (Enter to cancel)").Trim()
    if (-not $pick) { return }
    if ($pick -notmatch '^\d+$' -or [int]$pick -lt 1 -or [int]$pick -gt $names.Count) {
        throw "Database operation failed or the selection is invalid."
    }
    $oldDb = $names[[int]$pick - 1]
    $newDb = (Read-Host "New database name").Trim()
    if ($newDb -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $newDb -eq $oldDb) {
        throw "Database operation failed or the selection is invalid."
    }
    $escapedNew = $newDb.Replace("'","''")
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$escapedNew';"
    if ($exists) { throw "The new database already exists. Choose a different name." }

    Write-Host "A verified encrypted backup will be created before initializing the new database." -ForegroundColor Yellow
    Write-Host "The old database will only be deleted after successful initialization and two confirmations." -ForegroundColor Yellow
    $backup = Save-VerifiedBackup $oldDb
    $null = Invoke-Psql ("CREATE DATABASE " + (Quote-Name $newDb) + " OWNER " + (Quote-Name $config.POSTGRES_USER) + " ENCODING 'UTF8' TEMPLATE template0;")
    try {
        Save-ConfigValue "POSTGRES_DB" $newDb
        Push-Location $Backend
        try {
            & $Python manage.py migrate --noinput
            if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." }
            & $Python manage.py seed_reference_data
            if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." }
            & $Python manage.py check
            if ($LASTEXITCODE -ne 0) { throw "Operation failed. Review the details above." }
        } finally { Pop-Location }
    } catch {
        Save-ConfigValue "POSTGRES_DB" $config.POSTGRES_DB
        throw "New database initialization failed. The application connection was rolled back to the previous database."
    }

    Write-Host "New database initialized and Admrail is connected to it." -ForegroundColor Green
    Write-Host "Encrypted backup: $backup" -ForegroundColor Green
    Write-Host "WARNING: the old database is only eligible for deletion after the new database is initialized." -ForegroundColor Yellow
    if ((Read-Host "Type YES to delete the old database after verifying the new one") -cne "YES") {
        Write-Host "Cancelled. Existing data was preserved." -ForegroundColor Cyan
        return
    }
    if ((Read-Host "Type the exact old database name [$oldDb] to confirm deletion") -cne $oldDb) {
        Write-Host "Operation completed successfully." -ForegroundColor Cyan
        return
    }
    if ((Read-Config).POSTGRES_DB -eq $oldDb) { throw "Deletion refused because the selected database is still active." }
    $escapedOld = $oldDb.Replace("'","''")
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$escapedOld' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("DROP DATABASE " + (Quote-Name $oldDb) + " WITH (FORCE);")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Rename-Db {
    Assert-AppStopped
    $c = Read-Config
    $names = @(Get-DatabaseNames)
    if ($names.Count -eq 0) { throw "No PostgreSQL databases are available." }
    Write-Host "Select the database to rename:" -ForegroundColor Cyan
    for ($i=0; $i -lt $names.Count; $i++) {
        $marker = if ($names[$i] -eq $c.POSTGRES_DB) { "  <== ACTIVE ADMRAIL DATABASE" } else { "" }
        Write-Host ("[{0}] {1}{2}" -f ($i+1),$names[$i],$marker)
    }
    $pick = (Read-Host "Database number (Enter to cancel)").Trim()
    if (-not $pick) { return }
    if ($pick -notmatch '^\d+
    $old = [string]$names[[int]$pick-1]
    $new = (Read-Host "New database name").Trim()
    if ($new -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $new -eq $old) { throw "Operation failed. Review the error details above." }
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$($new.Replace("'","''"))';"
    if ($exists) { throw "A database with this name already exists." }
    $null = Save-VerifiedBackup $old
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($old.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $old) + " RENAME TO " + (Quote-Name $new) + ";")
    if ($old -eq $c.POSTGRES_DB) {
        try { Save-ConfigValue "POSTGRES_DB" $new }
        catch {
            $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $new) + " RENAME TO " + (Quote-Name $old) + ";")
            throw "Operation failed. Review the error details above."
        }
        Write-Host "The active Admrail database was renamed and backend\.env was updated." -ForegroundColor Green
    } else {
        Write-Host "The selected database was renamed. The active Admrail connection was unchanged." -ForegroundColor Green
    }
}
function Delete-Db {
    Assert-AppStopped
    $c = Read-Config
    $raw = Invoke-Psql "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY datname;"
    $list = @($raw -split "\r?\n" | Where-Object { $_ })
    for ($i=0; $i -lt $list.Count; $i++) { Write-Host "[$($i+1)] $($list[$i])" }
    $n = Read-Host "Database number (Enter to cancel)"
    if (-not $n) { return }
    if ($n -notmatch '^\d+
    $target = $list[[int]$n-1]
    if ($target -eq $c.POSTGRES_DB) { throw "Deletion refused: this is the active Admrail database." }
    $null = Save-VerifiedBackup $target
    Write-Host "WARNING: this operation may permanently remove data." -ForegroundColor Red
    if ((Read-Host "Type the exact database name to confirm deletion: $target") -cne $target) { Write-Host "Cancelled. Existing data was preserved."; return }
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($target.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("DROP DATABASE " + (Quote-Name $target) + " WITH (FORCE);")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Change-DbPassword {
    Assert-AppStopped
    $c = Read-Config
    $role = $c.POSTGRES_USER
    $oldPassword = $c.POSTGRES_PASSWORD
    $newPassword = New-DbPassword
    $sqlFile = Join-Path $env:TEMP ("admrail-secret-" + [guid]::NewGuid().ToString("N") + ".sql")
    $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        $sql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $newPassword.Replace("'","''") + "';"
        [IO.File]::WriteAllText($sqlFile,$sql,(New-Object System.Text.UTF8Encoding($false)))
        & icacls.exe $sqlFile /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $psql = Get-PgTool "psql"
        $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the application-role password change." }
        try { Save-ConfigValue "POSTGRES_PASSWORD" $newPassword }
        catch {
            $rollbackSql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $oldPassword.Replace("'","''") + "';"
            [IO.File]::WriteAllText($sqlFile,$rollbackSql,(New-Object System.Text.UTF8Encoding($false)))
            & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
            if ($LASTEXITCODE -ne 0) {
                throw "CRITICAL: backend\.env update and PostgreSQL password rollback both failed. Keep the database intact and recover the role password before restarting Admrail."
            }
            throw "backend\.env could not be updated. PostgreSQL password was rolled back to its previous value."
        }
        Write-Host "Application database role password changed and backend\.env was updated." -ForegroundColor Green
        Write-Host "Keep backend\.env private. Do not share it." -ForegroundColor Yellow
    } finally {
        if (Test-Path -LiteralPath $sqlFile) { Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        $newPassword = $null
        $oldPassword = $null
    }
}
function Reset-AppPassword {
    Assert-AppStopped
    $u = Read-Host "Admrail application username"
    if (-not $u) { throw "Application username is required." }
    Push-Location $Backend
    try { & $Python manage.py changepassword $u; if ($LASTEXITCODE -ne 0) { throw "Password" } } finally { Pop-Location }
}
function Get-LoginRoles {
    $config = Read-Config
    $appRole = $config.POSTGRES_USER.Replace("'","''")
    $raw = Invoke-Psql "SELECT rolname FROM pg_roles WHERE NOT rolsuper AND NOT rolreplication AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND rolname !~ '^pg_' AND rolname <> '$appRole' ORDER BY rolname;"
    return @($raw -split "\r?\n" | Where-Object { $_ })
}
function Show-LoginRoles {
    $sql = "SELECT rolname || ' | ' || CASE WHEN rolsuper OR rolreplication OR rolbypassrls OR rolcreatedb OR rolcreaterole THEN 'ELEVATED' ELSE 'STANDARD' END || ' | ' || CASE WHEN rolcanlogin THEN 'LOGIN ENABLED' ELSE 'LOGIN DISABLED' END FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname;"
    $raw = Invoke-Psql $sql
    Write-Host "PostgreSQL roles and permissions:" -ForegroundColor Cyan
    if (-not $raw) { Write-Host "No PostgreSQL roles were found."; return }
    $raw -split "\r?\n" | ForEach-Object { Write-Host (" - " + $_) }
}
function Invoke-RoleSqlFile([string]$Sql) {
    $file = Join-Path $env:TEMP ("admrail-role-" + [guid]::NewGuid().ToString("N") + ".sql")
    try {
        [IO.File]::WriteAllText($file,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls.exe $file /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $c = Read-Config; $psql = Get-PgTool "psql"; $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $file
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the SQL operation." }
    } finally {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Read-RolePassword([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function Create-LoginRole {
    $name = (Read-Host "New PostgreSQL role name").Trim()
    if ($name -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $name -match '^pg_') {
        throw "Role name must start with an English letter and contain only letters, digits, or underscores."
    }
    $exists = Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname='$($name.Replace("'","''"))';"
    if ($exists) { throw "A PostgreSQL role with this name already exists." }
    $password = Read-RolePassword "New role password"
    if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
    $confirm = Read-RolePassword "Confirm new role password"
    if ($password -cne $confirm) { $password = $null; $confirm = $null; throw "The passwords do not match." }
    $quoted = Quote-Name $name
    $escapedPassword = $password.Replace("'","''")
    try { Invoke-RoleSqlFile ("CREATE ROLE " + $quoted + " LOGIN PASSWORD '" + $escapedPassword + "';") }
    finally { $password = $null; $confirm = $null; $escapedPassword = $null }
    Write-Host "PostgreSQL login role created. No administrative or database privileges were granted automatically." -ForegroundColor Green
}
function Select-LoginRole {
    $roles = @(Get-LoginRoles)
    if ($roles.Count -eq 0) { throw "No standard login roles are available to select." }
    for ($i=0; $i -lt $roles.Count; $i++) { Write-Host ("[{0}] {1}" -f ($i+1),$roles[$i]) }
    $choice = (Read-Host "Role number (Enter to cancel)").Trim()
    if (-not $choice) { return $null }
    if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $roles.Count) {
        throw "Invalid role selection."
    }
    return [string]$roles[[int]$choice-1]
}
function Update-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    Write-Host "1) Change password"
    Write-Host "2) Disable login"
    Write-Host "3) Enable login"
    $action = Read-Host "Select action"
    $quoted = Quote-Name $name
    $config = Read-Config
    if ($action -eq "2" -and $name -eq $config.POSTGRES_USER) {
        throw "The active Admrail application role cannot be disabled; doing so would stop the application."
    }
    switch ($action) {
        "1" {
            $password = Read-RolePassword "New password"
            if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
            $escaped = $password.Replace("'","''")
            try { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " PASSWORD '" + $escaped + "';") }
            finally { $password = $null; $escaped = $null }
        }
        "2" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " NOLOGIN;") }
        "3" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " LOGIN;") }
        default { throw "Invalid role action." }
    }
    Write-Host "PostgreSQL role update completed." -ForegroundColor Green
}
function Remove-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    $escaped = $name.Replace("'","''")
    $info = (Invoke-Psql "SELECT json_build_object('superuser',rolsuper,'replication',rolreplication,'bypassrls',rolbypassrls,'createdb',rolcreatedb,'createrole',rolcreaterole)::text FROM pg_roles WHERE rolname='$escaped';") | ConvertFrom-Json
    if (-not $info -or $info.superuser -or $info.replication -or $info.bypassrls -or $info.createdb -or $info.createrole) { throw "Deletion refused: this role has elevated privileges." }
    $config = Read-Config
    if ($name -eq $config.POSTGRES_USER) { throw "Deletion refused: this is the active Admrail database role." }
    $owned = [int](Invoke-Psql "SELECT count(*) FROM pg_database WHERE datdba=(SELECT oid FROM pg_roles WHERE rolname='$escaped');")
    if ($owned -gt 0) { throw "Deletion refused: this role owns a database. Review and transfer ownership first." }
    Write-Host "PostgreSQL will drop only the role. Dependent privileges or objects will not be removed automatically." -ForegroundColor Yellow
    if ((Read-Host "Type DELETE ROLE $name to confirm") -cne "DELETE ROLE $name") { Write-Host "Cancelled. Existing data was preserved."; return }
    Invoke-RoleSqlFile ("DROP ROLE " + (Quote-Name $name) + ";")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Manage-LoginRoles {
    while ($true) {
        Clear-Host
        Write-Host "PostgreSQL Role Management" -ForegroundColor Cyan
        Write-Host "1) List roles"
        Write-Host "2) Create role"
        Write-Host "3) Alter role (password / enable / disable login)"
        Write-Host "4) Drop unused role"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-LoginRoles }
                "2" { Create-LoginRole }
                "3" { Update-LoginRole }
                "4" { Remove-LoginRole }
                "0" { return }
                default { Write-Host "Invalid selection." }
            }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
try {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Running" })
    if ($services.Count -eq 0) { throw "No running PostgreSQL Windows service was found." }
    if (-not (Test-Path $Python)) { throw "Application Python runtime was not found. Run Owner Toolkit option 7." }
    Read-AdminPassword
    while ($true) {
        Clear-Host
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "Admrail ERP v2 - PostgreSQL Database Manager" -ForegroundColor Cyan
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "1 - Check connection and database status"
        Write-Host "2 - Update current database (preserve data)"
        Write-Host "3 - Create a new database"
        Write-Host "4 - Rename a database"
        Write-Host "5 - Delete inactive old database after encrypted backup"
        Write-Host "6 - Change Admrail PostgreSQL user password"
        Write-Host "7 - Change Admrail application user password"
        Write-Host "8 - Restore backup to a separate database"
        Write-Host "9 - List databases and show active database"
        Write-Host "10 - Initialize new database; optionally delete old database after success"
        Write-Host "11 - Manage PostgreSQL roles"
        Write-Host "12 - Discover and connect an existing database"
        Write-Host "0 - Exit"
        Write-Host "Note: a forgotten postgres password requires Windows administrator recovery. This tool does not bypass PostgreSQL security." -ForegroundColor Yellow
        $choice = Read-Host "Select operation"
        try {
            switch ($choice) {
                "1" { Show-DbStatus }
                "2" { Update-Db }
                "3" { Create-Db }
                "4" { Rename-Db }
                "5" { Delete-Db }
                "6" { Change-DbPassword }
                "7" { Reset-AppPassword }
                "8" {
                    $file = Read-Host "Full path to the backup file"
                    $target = Read-Host "Database name"
                    $restore = Join-Path $PSScriptRoot "restore-postgres-to-new-db.ps1"
                    if ($target) { & $restore -BackupFile $file -TargetDatabase $target } else { & $restore -BackupFile $file }
                }
                "9" { Show-DatabaseList }
                "10" { Install-FreshDatabase }
                "11" { Manage-LoginRoles }
                "12" { Connect-ExistingDatabase }
                "0" { break }
                default { Write-Host "Select an item from the list above." }
            }
            if ($choice -eq "0") { break }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        [void](Read-Host "Press Enter to continue")
    }
} catch {
    Write-Host ("Database manager stopped: " + $_.Exception.Message) -ForegroundColor Red
    [void](Read-Host "Press Enter to close")
    exit 1
} finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue; $script:AdminPassword = $null }
 -or [int]$pick -lt 1 -or [int]$pick -gt $names.Count) { throw "Invalid database selection." }
    $old = [string]$names[[int]$pick-1]
    $new = (Read-Host "New database name").Trim()
    if ($new -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $new -eq $old) { throw "Operation failed. Review the error details above." }
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$($new.Replace("'","''"))';"
    if ($exists) { throw "Operation failed. Review the error details above." }
    $null = Save-VerifiedBackup $old
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($old.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $old) + " RENAME TO " + (Quote-Name $new) + ";")
    if ($old -eq $c.POSTGRES_DB) {
        try { Save-ConfigValue "POSTGRES_DB" $new }
        catch {
            $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $new) + " RENAME TO " + (Quote-Name $old) + ";")
            throw "Operation failed. Review the error details above."
        }
        Write-Host "The active Admrail database was renamed and backend\.env was updated." -ForegroundColor Green
    } else {
        Write-Host "The selected database was renamed. The active Admrail connection was unchanged." -ForegroundColor Green
    }
}
function Delete-Db {
    Assert-AppStopped
    $c = Read-Config
    $raw = Invoke-Psql "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY datname;"
    $list = @($raw -split "\r?\n" | Where-Object { $_ })
    for ($i=0; $i -lt $list.Count; $i++) { Write-Host "[$($i+1)] $($list[$i])" }
    $n = Read-Host "Database number (Enter to cancel)"
    if (-not $n) { return }
    if ($n -notmatch '^\d+$' -or [int]$n -lt 1 -or [int]$n -gt $list.Count) { throw "Please review the operation details." }
    $target = $list[[int]$n-1]
    if ($target -eq $c.POSTGRES_DB) { throw "Database operation" }
    $null = Save-VerifiedBackup $target
    Write-Host "WARNING: this operation may permanently remove data." -ForegroundColor Red
    if ((Read-Host "Type the exact database name to confirm deletion: $target") -cne $target) { Write-Host "Cancelled. Existing data was preserved."; return }
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($target.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("DROP DATABASE " + (Quote-Name $target) + " WITH (FORCE);")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Change-DbPassword {
    Assert-AppStopped
    $c = Read-Config
    $role = $c.POSTGRES_USER
    $oldPassword = $c.POSTGRES_PASSWORD
    $newPassword = New-DbPassword
    $sqlFile = Join-Path $env:TEMP ("admrail-secret-" + [guid]::NewGuid().ToString("N") + ".sql")
    $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        $sql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $newPassword.Replace("'","''") + "';"
        [IO.File]::WriteAllText($sqlFile,$sql,(New-Object System.Text.UTF8Encoding($false)))
        & icacls.exe $sqlFile /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $psql = Get-PgTool "psql"
        $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the application-role password change." }
        try { Save-ConfigValue "POSTGRES_PASSWORD" $newPassword }
        catch {
            $rollbackSql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $oldPassword.Replace("'","''") + "';"
            [IO.File]::WriteAllText($sqlFile,$rollbackSql,(New-Object System.Text.UTF8Encoding($false)))
            & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
            if ($LASTEXITCODE -ne 0) {
                throw "CRITICAL: backend\.env update and PostgreSQL password rollback both failed. Keep the database intact and recover the role password before restarting Admrail."
            }
            throw "backend\.env could not be updated. PostgreSQL password was rolled back to its previous value."
        }
        Write-Host "Application database role password changed and backend\.env was updated." -ForegroundColor Green
        Write-Host "Keep backend\.env private. Do not share it." -ForegroundColor Yellow
    } finally {
        if (Test-Path -LiteralPath $sqlFile) { Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        $newPassword = $null
        $oldPassword = $null
    }
}
function Reset-AppPassword {
    Assert-AppStopped
    $u = Read-Host "Admrail application username"
    if (-not $u) { throw "Application username is required." }
    Push-Location $Backend
    try { & $Python manage.py changepassword $u; if ($LASTEXITCODE -ne 0) { throw "Password" } } finally { Pop-Location }
}
function Get-LoginRoles {
    $config = Read-Config
    $appRole = $config.POSTGRES_USER.Replace("'","''")
    $raw = Invoke-Psql "SELECT rolname FROM pg_roles WHERE NOT rolsuper AND NOT rolreplication AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND rolname !~ '^pg_' AND rolname <> '$appRole' ORDER BY rolname;"
    return @($raw -split "\r?\n" | Where-Object { $_ })
}
function Show-LoginRoles {
    $sql = "SELECT rolname || ' | ' || CASE WHEN rolsuper OR rolreplication OR rolbypassrls OR rolcreatedb OR rolcreaterole THEN 'ELEVATED' ELSE 'STANDARD' END || ' | ' || CASE WHEN rolcanlogin THEN 'LOGIN ENABLED' ELSE 'LOGIN DISABLED' END FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname;"
    $raw = Invoke-Psql $sql
    Write-Host "PostgreSQL roles and permissions:" -ForegroundColor Cyan
    if (-not $raw) { Write-Host "No PostgreSQL roles were found."; return }
    $raw -split "\r?\n" | ForEach-Object { Write-Host (" - " + $_) }
}
function Invoke-RoleSqlFile([string]$Sql) {
    $file = Join-Path $env:TEMP ("admrail-role-" + [guid]::NewGuid().ToString("N") + ".sql")
    try {
        [IO.File]::WriteAllText($file,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls.exe $file /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $c = Read-Config; $psql = Get-PgTool "psql"; $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $file
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the SQL operation." }
    } finally {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Read-RolePassword([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function Create-LoginRole {
    $name = (Read-Host "New PostgreSQL role name").Trim()
    if ($name -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $name -match '^pg_') {
        throw "Role name must start with an English letter and contain only letters, digits, or underscores."
    }
    $exists = Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname='$($name.Replace("'","''"))';"
    if ($exists) { throw "A PostgreSQL role with this name already exists." }
    $password = Read-RolePassword "New role password"
    if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
    $confirm = Read-RolePassword "Confirm new role password"
    if ($password -cne $confirm) { $password = $null; $confirm = $null; throw "The passwords do not match." }
    $quoted = Quote-Name $name
    $escapedPassword = $password.Replace("'","''")
    try { Invoke-RoleSqlFile ("CREATE ROLE " + $quoted + " LOGIN PASSWORD '" + $escapedPassword + "';") }
    finally { $password = $null; $confirm = $null; $escapedPassword = $null }
    Write-Host "PostgreSQL login role created. No administrative or database privileges were granted automatically." -ForegroundColor Green
}
function Select-LoginRole {
    $roles = @(Get-LoginRoles)
    if ($roles.Count -eq 0) { throw "No standard login roles are available to select." }
    for ($i=0; $i -lt $roles.Count; $i++) { Write-Host ("[{0}] {1}" -f ($i+1),$roles[$i]) }
    $choice = (Read-Host "Role number (Enter to cancel)").Trim()
    if (-not $choice) { return $null }
    if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $roles.Count) {
        throw "Invalid role selection."
    }
    return [string]$roles[[int]$choice-1]
}
function Update-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    Write-Host "1) Change password"
    Write-Host "2) Disable login"
    Write-Host "3) Enable login"
    $action = Read-Host "Select action"
    $quoted = Quote-Name $name
    $config = Read-Config
    if ($action -eq "2" -and $name -eq $config.POSTGRES_USER) {
        throw "The active Admrail application role cannot be disabled; doing so would stop the application."
    }
    switch ($action) {
        "1" {
            $password = Read-RolePassword "New password"
            if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
            $escaped = $password.Replace("'","''")
            try { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " PASSWORD '" + $escaped + "';") }
            finally { $password = $null; $escaped = $null }
        }
        "2" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " NOLOGIN;") }
        "3" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " LOGIN;") }
        default { throw "Invalid role action." }
    }
    Write-Host "PostgreSQL role update completed." -ForegroundColor Green
}
function Remove-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    $escaped = $name.Replace("'","''")
    $info = (Invoke-Psql "SELECT json_build_object('superuser',rolsuper,'replication',rolreplication,'bypassrls',rolbypassrls,'createdb',rolcreatedb,'createrole',rolcreaterole)::text FROM pg_roles WHERE rolname='$escaped';") | ConvertFrom-Json
    if (-not $info -or $info.superuser -or $info.replication -or $info.bypassrls -or $info.createdb -or $info.createrole) { throw "Deletion refused: this role has elevated privileges." }
    $config = Read-Config
    if ($name -eq $config.POSTGRES_USER) { throw "Deletion refused: this is the active Admrail database role." }
    $owned = [int](Invoke-Psql "SELECT count(*) FROM pg_database WHERE datdba=(SELECT oid FROM pg_roles WHERE rolname='$escaped');")
    if ($owned -gt 0) { throw "Deletion refused: this role owns a database. Review and transfer ownership first." }
    Write-Host "PostgreSQL will drop only the role. Dependent privileges or objects will not be removed automatically." -ForegroundColor Yellow
    if ((Read-Host "Type DELETE ROLE $name to confirm") -cne "DELETE ROLE $name") { Write-Host "Cancelled. Existing data was preserved."; return }
    Invoke-RoleSqlFile ("DROP ROLE " + (Quote-Name $name) + ";")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Manage-LoginRoles {
    while ($true) {
        Clear-Host
        Write-Host "PostgreSQL Role Management" -ForegroundColor Cyan
        Write-Host "1) List roles"
        Write-Host "2) Create role"
        Write-Host "3) Alter role (password / enable / disable login)"
        Write-Host "4) Drop unused role"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-LoginRoles }
                "2" { Create-LoginRole }
                "3" { Update-LoginRole }
                "4" { Remove-LoginRole }
                "0" { return }
                default { Write-Host "Invalid selection." }
            }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
try {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Running" })
    if ($services.Count -eq 0) { throw "No running PostgreSQL Windows service was found." }
    if (-not (Test-Path $Python)) { throw "Application Python runtime was not found. Run Owner Toolkit option 7." }
    Read-AdminPassword
    while ($true) {
        Clear-Host
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "Admrail ERP v2 - PostgreSQL Database Manager" -ForegroundColor Cyan
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "1 - Check connection and database status"
        Write-Host "2 - Update current database (preserve data)"
        Write-Host "3 - Create a new database"
        Write-Host "4 - Rename a database"
        Write-Host "5 - Delete inactive old database after encrypted backup"
        Write-Host "6 - Change Admrail PostgreSQL user password"
        Write-Host "7 - Change Admrail application user password"
        Write-Host "8 - Restore backup to a separate database"
        Write-Host "9 - List databases and show active database"
        Write-Host "10 - Initialize new database; optionally delete old database after success"
        Write-Host "11 - Manage PostgreSQL roles"
        Write-Host "12 - Discover and connect an existing database"
        Write-Host "0 - Exit"
        Write-Host "Note: a forgotten postgres password requires Windows administrator recovery. This tool does not bypass PostgreSQL security." -ForegroundColor Yellow
        $choice = Read-Host "Select operation"
        try {
            switch ($choice) {
                "1" { Show-DbStatus }
                "2" { Update-Db }
                "3" { Create-Db }
                "4" { Rename-Db }
                "5" { Delete-Db }
                "6" { Change-DbPassword }
                "7" { Reset-AppPassword }
                "8" {
                    $file = Read-Host "Full path to the backup file"
                    $target = Read-Host "Database name"
                    $restore = Join-Path $PSScriptRoot "restore-postgres-to-new-db.ps1"
                    if ($target) { & $restore -BackupFile $file -TargetDatabase $target } else { & $restore -BackupFile $file }
                }
                "9" { Show-DatabaseList }
                "10" { Install-FreshDatabase }
                "11" { Manage-LoginRoles }
                "12" { Connect-ExistingDatabase }
                "0" { break }
                default { Write-Host "Select an item from the list above." }
            }
            if ($choice -eq "0") { break }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        [void](Read-Host "Press Enter to continue")
    }
} catch {
    Write-Host ("Database manager stopped: " + $_.Exception.Message) -ForegroundColor Red
    [void](Read-Host "Press Enter to close")
    exit 1
} finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue; $script:AdminPassword = $null }
 -or [int]$n -lt 1 -or [int]$n -gt $list.Count) { throw "Invalid database selection." }
    $target = $list[[int]$n-1]
    if ($target -eq $c.POSTGRES_DB) { throw "Database operation" }
    $null = Save-VerifiedBackup $target
    Write-Host "WARNING: this operation may permanently remove data." -ForegroundColor Red
    if ((Read-Host "Type the exact database name to confirm deletion: $target") -cne $target) { Write-Host "Cancelled. Existing data was preserved."; return }
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($target.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("DROP DATABASE " + (Quote-Name $target) + " WITH (FORCE);")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Change-DbPassword {
    Assert-AppStopped
    $c = Read-Config
    $role = $c.POSTGRES_USER
    $oldPassword = $c.POSTGRES_PASSWORD
    $newPassword = New-DbPassword
    $sqlFile = Join-Path $env:TEMP ("admrail-secret-" + [guid]::NewGuid().ToString("N") + ".sql")
    $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        $sql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $newPassword.Replace("'","''") + "';"
        [IO.File]::WriteAllText($sqlFile,$sql,(New-Object System.Text.UTF8Encoding($false)))
        & icacls.exe $sqlFile /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $psql = Get-PgTool "psql"
        $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the application-role password change." }
        try { Save-ConfigValue "POSTGRES_PASSWORD" $newPassword }
        catch {
            $rollbackSql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $oldPassword.Replace("'","''") + "';"
            [IO.File]::WriteAllText($sqlFile,$rollbackSql,(New-Object System.Text.UTF8Encoding($false)))
            & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
            if ($LASTEXITCODE -ne 0) {
                throw "CRITICAL: backend\.env update and PostgreSQL password rollback both failed. Keep the database intact and recover the role password before restarting Admrail."
            }
            throw "backend\.env could not be updated. PostgreSQL password was rolled back to its previous value."
        }
        Write-Host "Application database role password changed and backend\.env was updated." -ForegroundColor Green
        Write-Host "Keep backend\.env private. Do not share it." -ForegroundColor Yellow
    } finally {
        if (Test-Path -LiteralPath $sqlFile) { Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        $newPassword = $null
        $oldPassword = $null
    }
}
function Reset-AppPassword {
    Assert-AppStopped
    $u = Read-Host "Admrail application username"
    if (-not $u) { throw "Application username is required." }
    Push-Location $Backend
    try { & $Python manage.py changepassword $u; if ($LASTEXITCODE -ne 0) { throw "Password" } } finally { Pop-Location }
}
function Get-LoginRoles {
    $config = Read-Config
    $appRole = $config.POSTGRES_USER.Replace("'","''")
    $raw = Invoke-Psql "SELECT rolname FROM pg_roles WHERE NOT rolsuper AND NOT rolreplication AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND rolname !~ '^pg_' AND rolname <> '$appRole' ORDER BY rolname;"
    return @($raw -split "\r?\n" | Where-Object { $_ })
}
function Show-LoginRoles {
    $sql = "SELECT rolname || ' | ' || CASE WHEN rolsuper OR rolreplication OR rolbypassrls OR rolcreatedb OR rolcreaterole THEN 'ELEVATED' ELSE 'STANDARD' END || ' | ' || CASE WHEN rolcanlogin THEN 'LOGIN ENABLED' ELSE 'LOGIN DISABLED' END FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname;"
    $raw = Invoke-Psql $sql
    Write-Host "PostgreSQL roles and permissions:" -ForegroundColor Cyan
    if (-not $raw) { Write-Host "No PostgreSQL roles were found."; return }
    $raw -split "\r?\n" | ForEach-Object { Write-Host (" - " + $_) }
}
function Invoke-RoleSqlFile([string]$Sql) {
    $file = Join-Path $env:TEMP ("admrail-role-" + [guid]::NewGuid().ToString("N") + ".sql")
    try {
        [IO.File]::WriteAllText($file,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls.exe $file /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $c = Read-Config; $psql = Get-PgTool "psql"; $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $file
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the SQL operation." }
    } finally {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Read-RolePassword([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function Create-LoginRole {
    $name = (Read-Host "New PostgreSQL role name").Trim()
    if ($name -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $name -match '^pg_') {
        throw "Role name must start with an English letter and contain only letters, digits, or underscores."
    }
    $exists = Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname='$($name.Replace("'","''"))';"
    if ($exists) { throw "A PostgreSQL role with this name already exists." }
    $password = Read-RolePassword "New role password"
    if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
    $confirm = Read-RolePassword "Confirm new role password"
    if ($password -cne $confirm) { $password = $null; $confirm = $null; throw "The passwords do not match." }
    $quoted = Quote-Name $name
    $escapedPassword = $password.Replace("'","''")
    try { Invoke-RoleSqlFile ("CREATE ROLE " + $quoted + " LOGIN PASSWORD '" + $escapedPassword + "';") }
    finally { $password = $null; $confirm = $null; $escapedPassword = $null }
    Write-Host "PostgreSQL login role created. No administrative or database privileges were granted automatically." -ForegroundColor Green
}
function Select-LoginRole {
    $roles = @(Get-LoginRoles)
    if ($roles.Count -eq 0) { throw "No standard login roles are available to select." }
    for ($i=0; $i -lt $roles.Count; $i++) { Write-Host ("[{0}] {1}" -f ($i+1),$roles[$i]) }
    $choice = (Read-Host "Role number (Enter to cancel)").Trim()
    if (-not $choice) { return $null }
    if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $roles.Count) {
        throw "Invalid role selection."
    }
    return [string]$roles[[int]$choice-1]
}
function Update-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    Write-Host "1) Change password"
    Write-Host "2) Disable login"
    Write-Host "3) Enable login"
    $action = Read-Host "Select action"
    $quoted = Quote-Name $name
    $config = Read-Config
    if ($action -eq "2" -and $name -eq $config.POSTGRES_USER) {
        throw "The active Admrail application role cannot be disabled; doing so would stop the application."
    }
    switch ($action) {
        "1" {
            $password = Read-RolePassword "New password"
            if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
            $escaped = $password.Replace("'","''")
            try { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " PASSWORD '" + $escaped + "';") }
            finally { $password = $null; $escaped = $null }
        }
        "2" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " NOLOGIN;") }
        "3" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " LOGIN;") }
        default { throw "Invalid role action." }
    }
    Write-Host "PostgreSQL role update completed." -ForegroundColor Green
}
function Remove-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    $escaped = $name.Replace("'","''")
    $info = (Invoke-Psql "SELECT json_build_object('superuser',rolsuper,'replication',rolreplication,'bypassrls',rolbypassrls,'createdb',rolcreatedb,'createrole',rolcreaterole)::text FROM pg_roles WHERE rolname='$escaped';") | ConvertFrom-Json
    if (-not $info -or $info.superuser -or $info.replication -or $info.bypassrls -or $info.createdb -or $info.createrole) { throw "Deletion refused: this role has elevated privileges." }
    $config = Read-Config
    if ($name -eq $config.POSTGRES_USER) { throw "Deletion refused: this is the active Admrail database role." }
    $owned = [int](Invoke-Psql "SELECT count(*) FROM pg_database WHERE datdba=(SELECT oid FROM pg_roles WHERE rolname='$escaped');")
    if ($owned -gt 0) { throw "Deletion refused: this role owns a database. Review and transfer ownership first." }
    Write-Host "PostgreSQL will drop only the role. Dependent privileges or objects will not be removed automatically." -ForegroundColor Yellow
    if ((Read-Host "Type DELETE ROLE $name to confirm") -cne "DELETE ROLE $name") { Write-Host "Cancelled. Existing data was preserved."; return }
    Invoke-RoleSqlFile ("DROP ROLE " + (Quote-Name $name) + ";")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Manage-LoginRoles {
    while ($true) {
        Clear-Host
        Write-Host "PostgreSQL Role Management" -ForegroundColor Cyan
        Write-Host "1) List roles"
        Write-Host "2) Create role"
        Write-Host "3) Alter role (password / enable / disable login)"
        Write-Host "4) Drop unused role"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-LoginRoles }
                "2" { Create-LoginRole }
                "3" { Update-LoginRole }
                "4" { Remove-LoginRole }
                "0" { return }
                default { Write-Host "Invalid selection." }
            }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
try {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Running" })
    if ($services.Count -eq 0) { throw "No running PostgreSQL Windows service was found." }
    if (-not (Test-Path $Python)) { throw "Application Python runtime was not found. Run Owner Toolkit option 7." }
    Read-AdminPassword
    while ($true) {
        Clear-Host
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "Admrail ERP v2 - PostgreSQL Database Manager" -ForegroundColor Cyan
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "1 - Check connection and database status"
        Write-Host "2 - Update current database (preserve data)"
        Write-Host "3 - Create a new database"
        Write-Host "4 - Rename a database"
        Write-Host "5 - Delete inactive old database after encrypted backup"
        Write-Host "6 - Change Admrail PostgreSQL user password"
        Write-Host "7 - Change Admrail application user password"
        Write-Host "8 - Restore backup to a separate database"
        Write-Host "9 - List databases and show active database"
        Write-Host "10 - Initialize new database; optionally delete old database after success"
        Write-Host "11 - Manage PostgreSQL roles"
        Write-Host "12 - Discover and connect an existing database"
        Write-Host "0 - Exit"
        Write-Host "Note: a forgotten postgres password requires Windows administrator recovery. This tool does not bypass PostgreSQL security." -ForegroundColor Yellow
        $choice = Read-Host "Select operation"
        try {
            switch ($choice) {
                "1" { Show-DbStatus }
                "2" { Update-Db }
                "3" { Create-Db }
                "4" { Rename-Db }
                "5" { Delete-Db }
                "6" { Change-DbPassword }
                "7" { Reset-AppPassword }
                "8" {
                    $file = Read-Host "Full path to the backup file"
                    $target = Read-Host "Database name"
                    $restore = Join-Path $PSScriptRoot "restore-postgres-to-new-db.ps1"
                    if ($target) { & $restore -BackupFile $file -TargetDatabase $target } else { & $restore -BackupFile $file }
                }
                "9" { Show-DatabaseList }
                "10" { Install-FreshDatabase }
                "11" { Manage-LoginRoles }
                "12" { Connect-ExistingDatabase }
                "0" { break }
                default { Write-Host "Select an item from the list above." }
            }
            if ($choice -eq "0") { break }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        [void](Read-Host "Press Enter to continue")
    }
} catch {
    Write-Host ("Database manager stopped: " + $_.Exception.Message) -ForegroundColor Red
    [void](Read-Host "Press Enter to close")
    exit 1
} finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue; $script:AdminPassword = $null }
 -or [int]$pick -lt 1 -or [int]$pick -gt $names.Count) { throw "Invalid database selection." }
    $old = [string]$names[[int]$pick-1]
    $new = (Read-Host "New database name").Trim()
    if ($new -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $new -eq $old) { throw "Operation failed. Review the error details above." }
    $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$($new.Replace("'","''"))';"
    if ($exists) { throw "Operation failed. Review the error details above." }
    $null = Save-VerifiedBackup $old
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($old.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $old) + " RENAME TO " + (Quote-Name $new) + ";")
    if ($old -eq $c.POSTGRES_DB) {
        try { Save-ConfigValue "POSTGRES_DB" $new }
        catch {
            $null = Invoke-Psql ("ALTER DATABASE " + (Quote-Name $new) + " RENAME TO " + (Quote-Name $old) + ";")
            throw "Operation failed. Review the error details above."
        }
        Write-Host "The active Admrail database was renamed and backend\.env was updated." -ForegroundColor Green
    } else {
        Write-Host "The selected database was renamed. The active Admrail connection was unchanged." -ForegroundColor Green
    }
}
function Delete-Db {
    Assert-AppStopped
    $c = Read-Config
    $raw = Invoke-Psql "SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY datname;"
    $list = @($raw -split "\r?\n" | Where-Object { $_ })
    for ($i=0; $i -lt $list.Count; $i++) { Write-Host "[$($i+1)] $($list[$i])" }
    $n = Read-Host "Database number (Enter to cancel)"
    if (-not $n) { return }
    if ($n -notmatch '^\d+$' -or [int]$n -lt 1 -or [int]$n -gt $list.Count) { throw "Please review the operation details." }
    $target = $list[[int]$n-1]
    if ($target -eq $c.POSTGRES_DB) { throw "Database operation" }
    $null = Save-VerifiedBackup $target
    Write-Host "WARNING: this operation may permanently remove data." -ForegroundColor Red
    if ((Read-Host "Type the exact database name to confirm deletion: $target") -cne $target) { Write-Host "Cancelled. Existing data was preserved."; return }
    $null = Invoke-Psql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$($target.Replace("'","''"))' AND pid <> pg_backend_pid();"
    $null = Invoke-Psql ("DROP DATABASE " + (Quote-Name $target) + " WITH (FORCE);")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Change-DbPassword {
    Assert-AppStopped
    $c = Read-Config
    $role = $c.POSTGRES_USER
    $oldPassword = $c.POSTGRES_PASSWORD
    $newPassword = New-DbPassword
    $sqlFile = Join-Path $env:TEMP ("admrail-secret-" + [guid]::NewGuid().ToString("N") + ".sql")
    $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    try {
        $sql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $newPassword.Replace("'","''") + "';"
        [IO.File]::WriteAllText($sqlFile,$sql,(New-Object System.Text.UTF8Encoding($false)))
        & icacls.exe $sqlFile /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $psql = Get-PgTool "psql"
        $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the application-role password change." }
        try { Save-ConfigValue "POSTGRES_PASSWORD" $newPassword }
        catch {
            $rollbackSql = "ALTER ROLE " + (Quote-Name $role) + " PASSWORD '" + $oldPassword.Replace("'","''") + "';"
            [IO.File]::WriteAllText($sqlFile,$rollbackSql,(New-Object System.Text.UTF8Encoding($false)))
            & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $sqlFile
            if ($LASTEXITCODE -ne 0) {
                throw "CRITICAL: backend\.env update and PostgreSQL password rollback both failed. Keep the database intact and recover the role password before restarting Admrail."
            }
            throw "backend\.env could not be updated. PostgreSQL password was rolled back to its previous value."
        }
        Write-Host "Application database role password changed and backend\.env was updated." -ForegroundColor Green
        Write-Host "Keep backend\.env private. Do not share it." -ForegroundColor Yellow
    } finally {
        if (Test-Path -LiteralPath $sqlFile) { Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
        $newPassword = $null
        $oldPassword = $null
    }
}
function Reset-AppPassword {
    Assert-AppStopped
    $u = Read-Host "Admrail application username"
    if (-not $u) { throw "Application username is required." }
    Push-Location $Backend
    try { & $Python manage.py changepassword $u; if ($LASTEXITCODE -ne 0) { throw "Password" } } finally { Pop-Location }
}
function Get-LoginRoles {
    $config = Read-Config
    $appRole = $config.POSTGRES_USER.Replace("'","''")
    $raw = Invoke-Psql "SELECT rolname FROM pg_roles WHERE NOT rolsuper AND NOT rolreplication AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole AND rolname !~ '^pg_' AND rolname <> '$appRole' ORDER BY rolname;"
    return @($raw -split "\r?\n" | Where-Object { $_ })
}
function Show-LoginRoles {
    $sql = "SELECT rolname || ' | ' || CASE WHEN rolsuper OR rolreplication OR rolbypassrls OR rolcreatedb OR rolcreaterole THEN 'ELEVATED' ELSE 'STANDARD' END || ' | ' || CASE WHEN rolcanlogin THEN 'LOGIN ENABLED' ELSE 'LOGIN DISABLED' END FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname;"
    $raw = Invoke-Psql $sql
    Write-Host "PostgreSQL roles and permissions:" -ForegroundColor Cyan
    if (-not $raw) { Write-Host "No PostgreSQL roles were found."; return }
    $raw -split "\r?\n" | ForEach-Object { Write-Host (" - " + $_) }
}
function Invoke-RoleSqlFile([string]$Sql) {
    $file = Join-Path $env:TEMP ("admrail-role-" + [guid]::NewGuid().ToString("N") + ".sql")
    try {
        [IO.File]::WriteAllText($file,$Sql,(New-Object System.Text.UTF8Encoding($false)))
        $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls.exe $file /inheritance:r /grant:r "$($who):F" "SYSTEM:F" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not secure the temporary SQL file." }
        $c = Read-Config; $psql = Get-PgTool "psql"; $env:PGPASSWORD = $script:AdminPassword
        & $psql -X -q -v ON_ERROR_STOP=1 -h $c.POSTGRES_HOST -p $c.POSTGRES_PORT -U postgres -d postgres -f $file
        if ($LASTEXITCODE -ne 0) { throw "PostgreSQL rejected the SQL operation." }
    } finally {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    }
}
function Read-RolePassword([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
function Create-LoginRole {
    $name = (Read-Host "New PostgreSQL role name").Trim()
    if ($name -notmatch '^[A-Za-z][A-Za-z0-9_]{2,62}$' -or $name -match '^pg_') {
        throw "Role name must start with an English letter and contain only letters, digits, or underscores."
    }
    $exists = Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname='$($name.Replace("'","''"))';"
    if ($exists) { throw "A PostgreSQL role with this name already exists." }
    $password = Read-RolePassword "New role password"
    if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
    $confirm = Read-RolePassword "Confirm new role password"
    if ($password -cne $confirm) { $password = $null; $confirm = $null; throw "The passwords do not match." }
    $quoted = Quote-Name $name
    $escapedPassword = $password.Replace("'","''")
    try { Invoke-RoleSqlFile ("CREATE ROLE " + $quoted + " LOGIN PASSWORD '" + $escapedPassword + "';") }
    finally { $password = $null; $confirm = $null; $escapedPassword = $null }
    Write-Host "PostgreSQL login role created. No administrative or database privileges were granted automatically." -ForegroundColor Green
}
function Select-LoginRole {
    $roles = @(Get-LoginRoles)
    if ($roles.Count -eq 0) { throw "No standard login roles are available to select." }
    for ($i=0; $i -lt $roles.Count; $i++) { Write-Host ("[{0}] {1}" -f ($i+1),$roles[$i]) }
    $choice = (Read-Host "Role number (Enter to cancel)").Trim()
    if (-not $choice) { return $null }
    if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $roles.Count) {
        throw "Invalid role selection."
    }
    return [string]$roles[[int]$choice-1]
}
function Update-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    Write-Host "1) Change password"
    Write-Host "2) Disable login"
    Write-Host "3) Enable login"
    $action = Read-Host "Select action"
    $quoted = Quote-Name $name
    $config = Read-Config
    if ($action -eq "2" -and $name -eq $config.POSTGRES_USER) {
        throw "The active Admrail application role cannot be disabled; doing so would stop the application."
    }
    switch ($action) {
        "1" {
            $password = Read-RolePassword "New password"
            if ($password.Length -lt 12) { $password = $null; throw "Password must contain at least 12 characters." }
            $escaped = $password.Replace("'","''")
            try { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " PASSWORD '" + $escaped + "';") }
            finally { $password = $null; $escaped = $null }
        }
        "2" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " NOLOGIN;") }
        "3" { Invoke-RoleSqlFile ("ALTER ROLE " + $quoted + " LOGIN;") }
        default { throw "Invalid role action." }
    }
    Write-Host "PostgreSQL role update completed." -ForegroundColor Green
}
function Remove-LoginRole {
    $name = Select-LoginRole
    if (-not $name) { return }
    $escaped = $name.Replace("'","''")
    $info = (Invoke-Psql "SELECT json_build_object('superuser',rolsuper,'replication',rolreplication,'bypassrls',rolbypassrls,'createdb',rolcreatedb,'createrole',rolcreaterole)::text FROM pg_roles WHERE rolname='$escaped';") | ConvertFrom-Json
    if (-not $info -or $info.superuser -or $info.replication -or $info.bypassrls -or $info.createdb -or $info.createrole) { throw "Deletion refused: this role has elevated privileges." }
    $config = Read-Config
    if ($name -eq $config.POSTGRES_USER) { throw "Deletion refused: this is the active Admrail database role." }
    $owned = [int](Invoke-Psql "SELECT count(*) FROM pg_database WHERE datdba=(SELECT oid FROM pg_roles WHERE rolname='$escaped');")
    if ($owned -gt 0) { throw "Deletion refused: this role owns a database. Review and transfer ownership first." }
    Write-Host "PostgreSQL will drop only the role. Dependent privileges or objects will not be removed automatically." -ForegroundColor Yellow
    if ((Read-Host "Type DELETE ROLE $name to confirm") -cne "DELETE ROLE $name") { Write-Host "Cancelled. Existing data was preserved."; return }
    Invoke-RoleSqlFile ("DROP ROLE " + (Quote-Name $name) + ";")
    Write-Host "Operation completed successfully." -ForegroundColor Green
}
function Manage-LoginRoles {
    while ($true) {
        Clear-Host
        Write-Host "PostgreSQL Role Management" -ForegroundColor Cyan
        Write-Host "1) List roles"
        Write-Host "2) Create role"
        Write-Host "3) Alter role (password / enable / disable login)"
        Write-Host "4) Drop unused role"
        Write-Host "0) Back"
        $choice = Read-Host "Your choice"
        try {
            switch ($choice) {
                "1" { Show-LoginRoles }
                "2" { Create-LoginRole }
                "3" { Update-LoginRole }
                "4" { Remove-LoginRole }
                "0" { return }
                default { Write-Host "Invalid selection." }
            }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        if ($choice -ne "0") { [void](Read-Host "Press Enter to continue") }
    }
}
try {
    $services = @(Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "Running" })
    if ($services.Count -eq 0) { throw "No running PostgreSQL Windows service was found." }
    if (-not (Test-Path $Python)) { throw "Application Python runtime was not found. Run Owner Toolkit option 7." }
    Read-AdminPassword
    while ($true) {
        Clear-Host
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "Admrail ERP v2 - PostgreSQL Database Manager" -ForegroundColor Cyan
        Write-Host "============================================" -ForegroundColor Cyan
        Write-Host "1 - Check connection and database status"
        Write-Host "2 - Update current database (preserve data)"
        Write-Host "3 - Create a new database"
        Write-Host "4 - Rename a database"
        Write-Host "5 - Delete inactive old database after encrypted backup"
        Write-Host "6 - Change Admrail PostgreSQL user password"
        Write-Host "7 - Change Admrail application user password"
        Write-Host "8 - Restore backup to a separate database"
        Write-Host "9 - List databases and show active database"
        Write-Host "10 - Initialize new database; optionally delete old database after success"
        Write-Host "11 - Manage PostgreSQL roles"
        Write-Host "12 - Discover and connect an existing database"
        Write-Host "0 - Exit"
        Write-Host "Note: a forgotten postgres password requires Windows administrator recovery. This tool does not bypass PostgreSQL security." -ForegroundColor Yellow
        $choice = Read-Host "Select operation"
        try {
            switch ($choice) {
                "1" { Show-DbStatus }
                "2" { Update-Db }
                "3" { Create-Db }
                "4" { Rename-Db }
                "5" { Delete-Db }
                "6" { Change-DbPassword }
                "7" { Reset-AppPassword }
                "8" {
                    $file = Read-Host "Full path to the backup file"
                    $target = Read-Host "Database name"
                    $restore = Join-Path $PSScriptRoot "restore-postgres-to-new-db.ps1"
                    if ($target) { & $restore -BackupFile $file -TargetDatabase $target } else { & $restore -BackupFile $file }
                }
                "9" { Show-DatabaseList }
                "10" { Install-FreshDatabase }
                "11" { Manage-LoginRoles }
                "12" { Connect-ExistingDatabase }
                "0" { break }
                default { Write-Host "Select an item from the list above." }
            }
            if ($choice -eq "0") { break }
        } catch { Write-Host ("Operation failed: " + $_.Exception.Message) -ForegroundColor Red }
        [void](Read-Host "Press Enter to continue")
    }
} catch {
    Write-Host ("Database manager stopped: " + $_.Exception.Message) -ForegroundColor Red
    [void](Read-Host "Press Enter to close")
    exit 1
} finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue; $script:AdminPassword = $null }
