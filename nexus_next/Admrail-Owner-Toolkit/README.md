# Admrail Owner Toolkit

The Owner Toolkit is a local Windows maintenance utility for the software owner. It is separate from the ERP user interface and must not be distributed to ordinary company users.

## Install and start

1. Download and extract the complete Admrail source/package ZIP.
2. Keep the `Admrail-Owner-Toolkit` folder inside the extracted `nexus_next` application folder.
3. Run `Start-Owner-Toolkit.cmd`.
4. On first launch, create an owner PIN with at least 12 characters.

The toolkit locates the application by searching parent folders for `backend\manage.py`. Diagnostics can run before Python or `backend\.env` has been configured. The numbered options are part of the owner-only maintenance toolkit; the ERP application itself remains a separate program.

## Main menu

The Owner Toolkit starts with two clear client paths:

1. **New Client** — first-time setup and safe resume if setup was interrupted before `backend\\.env` was written. It checks the embedded Python runtime and bundled libraries, checks the PostgreSQL 16 Windows service and command-line tools, then runs the single supported first-time wizard. The wizard asks the owner to enter the PostgreSQL administrator password securely, creates a dedicated application role and a NEW empty database, generates the application keys, and writes a restricted local checkpoint before creating PostgreSQL objects. If interrupted, it reuses the same generated credentials, verifies database ownership, and resumes only when the existing database is still empty. It refuses to touch an existing role/database when no checkpoint exists, and never deletes a database. Once `backend\\.env` exists, use Existing Client repair instead. Optional LAN configuration and the Control Center are available after setup. The New Client menu also configures the encrypted backup destination, initializes a backup key only when none exists (with an offline recovery file), and runs final diagnostics.
2. **Existing Client** — maintenance for an already configured installation. It provides read-only diagnostics, opens the LAN Control Center, repairs the existing installation and applies migrations only after backup and explicit confirmation, creates encrypted backups, restores only to a NEW database, opens database/role management, verifies the embedded runtime, configures backup storage, initializes a backup key only when none exists, and displays logs.

The toolkit and client package include the Python 3.12 runtime and backend dependencies. A client computer does **not** need a separate Python, pip, Node.js, or npm installation. The package builder machine needs Windows, Python 3.12, and Node.js 22 to build the React frontend and package the embedded runtime; these tools are build-machine prerequisites only. PostgreSQL 16 is an external prerequisite: the software owner installs it and enters the PostgreSQL administrator password in the setup wizard. The toolkit does not install PostgreSQL or change the PostgreSQL administrator password.

The Existing Client repair path does not install frontend packages or run a Vite development server. It verifies the prebuilt frontend and uses the embedded runtime. Existing databases, encryption keys, and backup files are preserved unless an individual database-management operation is explicitly selected and confirmed.

## PostgreSQL Database Manager

The database manager provides the following operations:

1. Check connection and database status using the PostgreSQL administrator login (read-only).
2. Update the current database while preserving data.
3. Create a new database.
4. Rename a selected database.
5. Delete an inactive database after an encrypted backup and exact-name confirmation.
6. Change the Admrail PostgreSQL application-role password.
7. Change an Admrail application user's Django password.
8. Restore a backup to a separate database.
9. List databases and identify the active database.
10. Initialize a new database and optionally delete the old database only after the new one succeeds and two confirmations are supplied.
11. Manage PostgreSQL roles: list, create, enable/disable login, change passwords, and drop unused roles after safety checks.
12. Discover and connect an existing compatible Admrail database after backup, schema checks, and explicit migration confirmation.

## Safety and security

- The toolkit requires the owner PIN before exposing maintenance operations. The PIN is a local access gate, not a replacement for Windows account security or signed releases.
- New Client setup refuses to overwrite an existing `backend\.env`; Existing Client repair preserves existing values and encryption keys. Existing encryption keys are not regenerated because they may be required to decrypt stored application data.
- The application database role is not granted PostgreSQL superuser, CREATEDB, or CREATEROLE privileges automatically.
- The active application database is protected from deletion. Database replacement uses a separate new database and retains the old database until successful verification and explicit confirmation.
- Temporary SQL and plaintext backup files are removed after use. Access to sensitive temporary files is restricted where supported.
- Password rotation attempts to roll the PostgreSQL role password back if updating `backend\.env` fails.
- Never place `backend\.env`, owner PIN files, backup recovery files, encryption keys, or actual database backups in a public repository or share them with users.
- The toolkit and restore/migration workflows must be validated on the target Windows/PostgreSQL installation before production use.

## Downloading the complete source

The complete repository branch ZIP includes the application source, scripts, toolkit, and documentation. It does not include local secrets or database contents that are excluded from version control.


## Automatic accrual posting

Approved periodic accrual schedules can be processed automatically on Windows:

- Owner Toolkit option 9 under New Client, or option 11 under Existing Client, registers the daily Windows task.
- The task runs at 10:15 PM as SYSTEM and calls `manage.py post_due_accruals`.
- Only installments belonging to approved schedules, whose recognition period has ended, and which have not already been posted are eligible.
- Installments are allocated by actual covered days, split at calendar-month and fiscal-year boundaries, and rounded to the base currency; the final installment absorbs the rounding remainder.
- A schedule may span consecutive fiscal years, but every covered day must belong to exactly one open fiscal year and every target period must be open.
- Each installment is posted through the same accounting posting service used by the manual screen. Closed fiscal years/periods and inactive branches are not bypassed.
- Results are appended to `backend\logs\due-accrual-posting.log`.
- The task can be installed again to update its definition. It does not create, delete, or alter schedules or journal entries during installation.
- Use the Windows Task Scheduler to inspect, disable, or remove the task. Do not run the manual and scheduled posting paths against different databases or environments.
