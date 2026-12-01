# AdmRail ERP v2 — automated operational checks

All commands below run against the admrail-v2 version. The restore test never targets the production database.

## Daily rollup verification and alerts

1. Configure ROLLUP_ALERT_EMAILS, EMAIL_HOST, EMAIL_PORT, and SMTP credentials in backend/.env.
2. Run scripts/install-rollup-verification-task.ps1 once to install the daily verification task.
3. A mismatch or verification exception is written to the task log and emailed to the configured recipients. The command leaves the rollup marked incomplete; reconcile it before relying on it.

If SMTP is not configured, the command still fails safely and records that the alert could not be sent.

## Monthly encrypted-backup restore test

The restore test uses a separate database named admrail_restore_validation (or the value in POSTGRES_RESTORE_TEST_DB). It never restores over POSTGRES_DB.

1. Run scripts/initialize-backup-restore-validation.ps1 once. It asks for the PostgreSQL administrator password only to create the validation database and stores it encrypted with Windows DPAPI for the current Windows user. The password is not stored in plaintext or in backend/.env.
2. The validation database stores a full copy of the latest backup. Restrict access to it exactly as you would production data.
3. Run scripts/run-monthly-backup-restore-validation.ps1 to create an encrypted backup, decrypt it using the local DPAPI key, recreate the isolated validation database, restore the backup, and run Django/ORM checks.
4. The monthly scheduled task overwrites only this validation database. The production database is never the restore target. Run the task as the same Windows user that initialized the DPAPI credential.

## Weekly load benchmark

Install GitHub CLI and authenticate once as the Windows account that will run the scheduled task:

~~~powershell
gh auth login
~~~

Then run:

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-automated-checks.ps1
~~~

By default, the weekly task runs Sunday at 02:30 and dispatches admrail-concurrent-users.yml against admrail-v2. The monthly restore task runs on day 1 at 03:00. Both times can be changed through the installer's parameters.

The tasks run under the current Windows user and only when that user is logged on. Logs are stored under backend/logs/scheduled-checks and backend/logs/backup-restore-validation.

## Stable hash key

Keep FIELD_HASH_KEY unchanged after data has been stored. Changing it breaks exact-match searches for hashed national IDs. Field-encryption keys may be rotated using the documented MultiFernet process; hash keys are not part of that rotation.


## Shared report cache

Set REDIS_URL in backend/.env to a local Redis-compatible service (for example, redis://127.0.0.1:6379/0) when running multiple application processes. The application then uses Django's RedisCache backend. If REDIS_URL is blank, the shared PostgreSQL DatabaseCache remains enabled; it is slower but works without a separate cache service. MFA failure counters are database-backed and do not depend on Redis.

The concurrent-user CI benchmark uses a Redis service, 32 Waitress threads, and a 32-connection PostgreSQL pool to measure a 100-user stress profile. Production pool size should be tuned to the PostgreSQL server's available connections and RAM; do not copy the CI values blindly.


For a production server, start with ADMRAIL_WEB_THREADS=32 and POSTGRES_POOL_MAX_SIZE=32. The production launcher accepts 8–64 workers and requires the pool size to match the worker count. Increase above 32 only after measuring the target PostgreSQL server; more workers can increase contention rather than improve throughput. If REDIS_URL is configured, the launcher verifies Redis connectivity before applying migrations or starting Waitress.


## Payroll rule-set approval

PayrollRuleSet stores country-specific rates and tax brackets in its company-owned JSON configuration. These values are not automatically synchronized with tax authorities. Before the first payroll run and whenever a new effective-date version is created, a payroll accountant must verify the applicable tax brackets, deductions, social-insurance/GOSI rates and wage ceilings for that country and period. Do not treat the presence of validated JSON as legal approval; the actual company database values still require accountant sign-off.

## Encryption-key rotation

For field encryption, put the new Fernet key first in FIELD_ENCRYPTION_KEYS and retain previous keys after it so old ciphertext remains readable. Configure MFA_ENCRYPTION_KEYS the same way for TOTP secrets. New writes use the first key.

1. Take and verify an encrypted database backup.
2. Add the new key first and retain all previous keys after it.
3. Run `python manage.py rotate_encryption_keys --dry-run` to inspect the number of values that would be rotated.
4. Run `python manage.py rotate_encryption_keys` during a maintenance window. The command rotates employee-sensitive fields and MFA secrets in batches (default 500; configurable up to 5000).
5. Verify that affected employee records and MFA users can still be read and that MFA login works before removing any old key.

Do not remove an old key until rotation and readback verification are complete. The command does not rotate the separate backup-encryption key. FIELD_HASH_KEY is separate and must remain unchanged because changing it breaks searches against existing hashed national identifiers.
