from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = PROJECT_ROOT / "scripts"


@pytest.mark.parametrize(
    ("script_name", "expected_arguments"),
    [
        ("backup-postgres.ps1", ("$PgDumpArguments", "& $PgDumpPath @PgDumpArguments")),
        (
            "restore-postgres-to-new-db.ps1",
            (
                "$CreateDbArguments",
                "& $CreatedbPath @CreateDbArguments",
                "$PgRestoreArguments",
                "& $PgRestorePath @PgRestoreArguments",
                "$PublicTableCountArguments",
                "$MigrationCountArguments",
            ),
        ),
    ],
)
def test_postgres_scripts_pass_scalar_credentials_to_native_commands(
    script_name: str, expected_arguments: tuple[str, ...]
) -> None:
    source = (SCRIPTS / script_name).read_text(encoding="utf-8-sig")
    assert '$PgUser = [string]$Values["POSTGRES_USER"]' in source
    assert '$PgPassword = [string]$Values["POSTGRES_PASSWORD"]' in source
    for expected in expected_arguments:
        assert expected in source
    assert '--username=$Values["POSTGRES_USER"]' not in source
    assert '--owner=$Values["POSTGRES_USER"]' not in source


def test_backup_runner_restricts_existing_dpapi_key_acl() -> None:
    source = (SCRIPTS / "backup-postgres.ps1").read_text(encoding="utf-8-sig")
    assert '$BackupKeyFile = Join-Path $Backend ".secrets\\backup-key.dpapi"' in source
    assert '$KeyDirectoryOwner = (Get-Acl -LiteralPath $BackupKeyDirectory).Owner' in source
    assert '$KeyFileOwner = (Get-Acl -LiteralPath $BackupKeyFile).Owner' in source
    assert 'SYSTEM:(OI)(CI)(F)' in source
    assert 'SYSTEM:(F)' in source

def test_monthly_restore_validation_task_uses_the_dpapi_owning_user() -> None:
    source = (SCRIPTS / "install-monthly-restore-validation-task.ps1").read_text(
        encoding="utf-8-sig"
    )
    assert 'Join-Path $env:LOCALAPPDATA "AdmRail\\Secrets\\postgres-admin.cred"' in source
    assert 'New-ScheduledTaskTrigger -Monthly -DaysOfMonth 1 -At "11:00PM"' in source
    assert "New-ScheduledTaskPrincipal -UserId $CurrentIdentity -LogonType Interactive" in source
    assert "New-ScheduledTaskPrincipal -UserId \"SYSTEM\"" not in source
    assert '$TargetDatabase -eq $Values["POSTGRES_DB"]' in source
