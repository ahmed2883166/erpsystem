# Daily account rollup reconciliation (Windows)

AdmRail includes a management command that compares every monthly account-period rollup with a direct aggregation of posted and reversed journal lines:

    cd .\backend
    ..\.venv\Scripts\python.exe manage.py verify_account_period_balances --limit 50

For a portable Windows package, use ..\runtime\python.exe instead of the virtual-environment interpreter.

## Install the daily task

Run PowerShell as the same Windows account that owns the AdmRail installation and can read backend\.env and connect to the local PostgreSQL service:

    cd .\scripts
    .\install-rollup-verification-task.ps1 -At "02:30"

The task runs daily at 02:30 by default, under the installing account using a passwordless S4U task principal. It does not store the Windows password. The check scans all companies and should run outside business hours. Use a different time with the -At "HH:mm" parameter if needed.

## Logs and failures

Logs are written to backend\logs\rollup-verification\; files older than 30 days are removed. Task Scheduler's Last Run Result is non-zero when the command finds a mismatch or cannot connect/run.

The verifier first marks rollups inactive, then compares them with the journal ledger under the company rollup maintenance locks. If all buckets match, it marks them verified and active again. If any mismatch or database error occurs, rollup reads remain disabled so reports fall back to the journal ledger until the rollups are rebuilt and verified. Do not manually mark a failed rollup as verified.

The task does not send email or external alerts; review the log and Task Scheduler result after a failure.
