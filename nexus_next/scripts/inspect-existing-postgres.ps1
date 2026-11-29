[CmdletBinding()]
param(
    [string]$HostName = "127.0.0.1",
    [ValidateRange(1, 65535)][int]$Port = 5432,
    [Parameter(Mandatory = $true)][ValidatePattern("^[A-Za-z0-9_][A-Za-z0-9_$-]{0,62}$")][string]$Database,
    [Parameter(Mandatory = $true)][ValidatePattern("^[A-Za-z0-9_][A-Za-z0-9_$-]{0,62}$")][string]$ApplicationRole,
    [string]$AdminRole = "postgres"
)
$ErrorActionPreference = "Stop"
function Find-Psql {
    $command = Get-Command "psql.exe" -ErrorAction SilentlyContinue
    if (-not $command) { $command = Get-Command "psql" -ErrorAction SilentlyContinue }
    if ($command) { return $command.Source }
    $defaultPath = "C:\Program Files\PostgreSQL\16\bin\psql.exe"
    if (Test-Path -LiteralPath $defaultPath) { return $defaultPath }
    throw "psql was not found. Install PostgreSQL Command Line Tools or add psql.exe to PATH."
}
function Invoke-ReadOnlyQuery([string]$Sql) {
    $output = & $script:PsqlPath -X -A -t -F "|" -v ON_ERROR_STOP=1 -h $HostName -p $Port -U $AdminRole -d $Database -c $Sql 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Read-only PostgreSQL inspection failed: $($output -join ' ')" }
    return @($output | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
}
Write-Host "AdmRail PostgreSQL read-only preflight" -ForegroundColor Cyan
Write-Host "This script does not create, alter, migrate, reset, or delete anything." -ForegroundColor Yellow
Write-Host ("Target: {0}:{1} / database: {2} / application role: {3}" -f $HostName, $Port, $Database, $ApplicationRole)
$securePassword = Read-Host "PostgreSQL administrator password (input is hidden)" -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $script:PsqlPath = Find-Psql
    $databaseSql = @"
SELECT current_database(),
       pg_get_userbyid(d.datdba),
       d.datallowconn,
       current_user,
       current_setting('server_version'),
       has_database_privilege(current_user, current_database(), 'CONNECT'),
       has_database_privilege(current_user, current_database(), 'CREATE'),
       has_database_privilege(current_user, current_database(), 'TEMP')
FROM pg_database d
WHERE d.datname = current_database();
"@
    $databaseInfo = Invoke-ReadOnlyQuery $databaseSql
    if ($databaseInfo.Count -ne 1) { throw "Could not determine target database metadata." }
    $safeRole = $ApplicationRole.Replace("'", "''")
    $roleSql = @"
SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole
FROM pg_roles
WHERE rolname = '$safeRole';
"@
    $roleInfo = Invoke-ReadOnlyQuery $roleSql
    $applicationPrivileges = @()
    if ($roleInfo.Count -gt 0) {
        $applicationPrivileges = Invoke-ReadOnlyQuery "SELECT has_database_privilege('$safeRole', current_database(), 'CONNECT'), has_database_privilege('$safeRole', current_database(), 'CREATE'), has_database_privilege('$safeRole', current_database(), 'TEMP');"
    }
    $tableSql = @"
SELECT n.nspname, count(c.oid)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg_toast%'
GROUP BY n.nspname
ORDER BY n.nspname;
"@
    $tableInfo = Invoke-ReadOnlyQuery $tableSql
    $connectionInfo = Invoke-ReadOnlyQuery "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database();"
    $parts = $databaseInfo[0] -split '\|', 8
    Write-Host ""
    Write-Host "DATABASE" -ForegroundColor Cyan
    [pscustomobject]@{
        Database = $parts[0]; Owner = $parts[1]; AllowsConnections = $parts[2]
        ConnectedAs = $parts[3]; PostgreSQLVersion = $parts[4]
        AdminCanConnect = $parts[5]; AdminCanCreateObjects = $parts[6]; AdminCanUseTempObjects = $parts[7]
        CurrentConnections = $connectionInfo[0]
    } | Format-List
    Write-Host "APPLICATION ROLE" -ForegroundColor Cyan
    if ($roleInfo.Count -eq 0) { Write-Host "Role '$ApplicationRole' does not exist." }
    else {
        $role = $roleInfo[0] -split '\|', 5
        [pscustomobject]@{
            Role = $role[0]; CanLogin = $role[1]; IsSuperuser = $role[2]
            CanCreateDatabases = $role[3]; CanCreateRoles = $role[4]
        } | Format-List
        if ($applicationPrivileges.Count -eq 1) {
            $privileges = $applicationPrivileges[0] -split '\\|', 3
            Write-Host "APPLICATION DATABASE PRIVILEGES" -ForegroundColor Cyan
            [pscustomobject]@{
                CanConnect = $privileges[0]
                CanCreateObjects = $privileges[1]
                CanUseTempObjects = $privileges[2]
            } | Format-List
        }
    }
    Write-Host "USER TABLES BY SCHEMA" -ForegroundColor Cyan
    if ($tableInfo.Count -eq 0) { Write-Host "No user tables found." }
    else {
        foreach ($line in $tableInfo) {
            $item = $line -split '\|', 2
            Write-Host ("{0}: {1}" -f $item[0], $item[1])
        }
    }
    Write-Host ""
    Write-Host "Inspection completed. No database changes were made." -ForegroundColor Green
    Write-Host "Review the owner, role, and table counts before any setup or migration."
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $securePassword.Dispose()
}
