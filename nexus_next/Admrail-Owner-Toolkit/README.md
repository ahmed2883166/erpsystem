# Admrail Owner Toolkit

The Owner Toolkit is a local Windows maintenance utility for the software owner. It is separate from the ERP user interface and must not be distributed to ordinary company users.

## Install and start

1. Download and extract the complete Admrail source/package ZIP.
2. Keep the `Admrail-Owner-Toolkit` folder inside the extracted `nexus_next` application folder.
3. Run `Start-Owner-Toolkit.cmd`.
4. On first launch, create an owner PIN with at least 12 characters.

The toolkit locates the application by searching parent folders for `backend\manage.py`. Diagnostics can run before Python or `backend\.env` has been configured. The numbered options are part of the owner-only maintenance toolkit; the ERP application itself remains a separate program.

## Main menu

1. **Diagnostics** — checks application paths, Python runtime, PostgreSQL service/client tools, validates the configured PostgreSQL application-role connection, and reports database size, visible table count, Django migration-table presence, and the data directory when PostgreSQL exposes it. It does not print credentials.
2. **Create encrypted backup** — calls the application's encrypted backup workflow. A configured backup destination and initialized offline recovery key are required. Configure the destination with option 10; the toolkit detects available drives instead of assuming a particular drive letter.
3. **Restore to a NEW database** — restores a backup to a separately named database. It does not overwrite or switch the active database.
4. **Apply Django migrations** — runs Django checks, displays the migration plan, creates an encrypted backup first, and requires the exact confirmation `APPLY`.
5. **View toolkit/application logs** — lists the latest toolkit and application log files with their names, sizes, and timestamps.
6. **Database and PostgreSQL role management** — opens the owner-only PostgreSQL manager.
7. **Install or repair Python 3.12 environment** — creates `backend\.venv` if needed, installs `backend\requirements.txt`, and verifies Django and psycopg imports.
8. **Validate or create backend environment configuration** — validates an existing `backend\.env` without changing it. If the file is missing, it creates one from `backend\.env.example`, generates independent Django/encryption keys, asks for the PostgreSQL database/role settings, and restricts the file with Windows ACLs. It does not test the database login, create a database, or run migrations; use option 11 for the guided workflow.
9. **Database connection and storage status (read-only)** — tests the exact database and application role in `backend\.env`, reports connection success/failure and a safe error, database size, PostgreSQL version/data directory (when visible to the role), public table count, and Django migration-history status. It never creates, deletes, migrates, or changes data.
10. **Configure backup location** — discovers ready fixed/removable drives, recommends a non-system drive with available space, lets the owner enter any absolute local or network folder, creates it, tests write access, and saves the backup path in the existing backup-configuration record. If the owner chooses `C:`, the toolkit requires an explicit warning confirmation. This changes backup settings only, not ERP transactions.
11. **Guided setup / repair** — runs the dedicated `Invoke-Guided-Setup.ps1` helper and checks PostgreSQL 16, Python 3.12, the existing environment file, and the application database login. If the application password no longer matches PostgreSQL, it securely asks for the PostgreSQL administrator password, rotates only the application-role password, and updates that one setting in `backend\.env` while preserving all Django/MFA/field encryption keys. It creates the configured database only if it is missing; it never drops or replaces an existing database. Existing databases with tables require a fresh encrypted backup before migration checks. It then runs Django checks, shows the migration plan, requires the exact confirmation `APPLY`, applies migrations and reference data, creates the first administrator/platform owner when needed, installs locked frontend dependencies with `npm.cmd ci`, and starts the local backend/frontend. If the database contains tables without Django migration history or is owned by another role, it stops without attempting automatic changes.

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
- Existing `backend\.env` files are never overwritten by option 8. Existing encryption keys are not regenerated because they may be required to decrypt stored application data.
- The application database role is not granted PostgreSQL superuser, CREATEDB, or CREATEROLE privileges automatically.
- The active application database is protected from deletion. Database replacement uses a separate new database and retains the old database until successful verification and explicit confirmation.
- Temporary SQL and plaintext backup files are removed after use. Access to sensitive temporary files is restricted where supported.
- Password rotation attempts to roll the PostgreSQL role password back if updating `backend\.env` fails.
- Never place `backend\.env`, owner PIN files, backup recovery files, encryption keys, or actual database backups in a public repository or share them with users.
- The toolkit and restore/migration workflows must be validated on the target Windows/PostgreSQL installation before production use.

## Downloading the complete source

The complete repository branch ZIP includes the application source, scripts, toolkit, and documentation. It does not include local secrets or database contents that are excluded from version control.
