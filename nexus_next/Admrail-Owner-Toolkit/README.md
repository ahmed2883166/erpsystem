# Admrail Owner Toolkit

The Owner Toolkit is a local Windows maintenance utility for the software owner. It is separate from the ERP user interface and must not be distributed to ordinary company users.

## Install and start

1. Download and extract the complete Admrail source/package ZIP.
2. Keep the `Admrail-Owner-Toolkit` folder inside the extracted `nexus_next` application folder.
3. Run `Start-Owner-Toolkit.cmd`.
4. On first launch, create an owner PIN with at least 12 characters.

The toolkit locates the application by searching parent folders for `backend\manage.py`. Diagnostics can run before Python or `backend\.env` has been configured. The numbered options are part of the owner-only maintenance toolkit; the ERP application itself remains a separate program.

## Main menu

The main screen contains **eight options**. Related setup actions are grouped in option 6 so the owner does not have to navigate a long list.

1. **Diagnostics and database status** — read-only checks for application paths, Python, PostgreSQL, database login, database size, visible tables, and migration history.
2. **Guided setup / repair and start AdmRail** — checks PostgreSQL 16, Python 3.12, the existing environment file, and application database login. If the application password no longer matches PostgreSQL, it can repair only that role password after validating the PostgreSQL administrator login. It preserves all existing Django/MFA/field encryption keys, never drops an existing database, backs up a populated database before migrations, requires the exact confirmation `APPLY`, initializes reference data and the first administrator/platform owner when needed, installs locked frontend dependencies with `npm.cmd ci`, and starts the local backend/frontend.
3. **Create encrypted backup** — runs the verified encrypted backup workflow. A configured backup destination and initialized offline recovery key are required.
4. **Restore backup to a NEW database** — restores an encrypted backup or PostgreSQL dump into a separately named database. The active database is not overwritten or switched.
5. **Database and PostgreSQL role management** — opens the separate owner-only manager for database listing, safe schema updates, create/rename/delete with safeguards, role management, password changes, and restore to a separate database.
6. **Python and environment setup** — opens a small submenu to install/repair the Python 3.12 virtual environment or validate/create `backend\\.env`. An existing environment file is validated without being overwritten. New encryption keys are generated only when no environment file exists.
7. **Configure encrypted backup location** — discovers available drives, recommends a non-system drive, tests write access, and saves the selected absolute local or network path in the backup configuration.
8. **View toolkit/application logs** — lists recent toolkit and application logs.

The guided workflow refuses to migrate an existing database that contains tables but has no Django migration history, or whose owner does not match the configured application role. It stops rather than guessing.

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
- Existing `backend\.env` files are never overwritten by option 6. Existing encryption keys are not regenerated because they may be required to decrypt stored application data.
- The application database role is not granted PostgreSQL superuser, CREATEDB, or CREATEROLE privileges automatically.
- The active application database is protected from deletion. Database replacement uses a separate new database and retains the old database until successful verification and explicit confirmation.
- Temporary SQL and plaintext backup files are removed after use. Access to sensitive temporary files is restricted where supported.
- Password rotation attempts to roll the PostgreSQL role password back if updating `backend\.env` fails.
- Never place `backend\.env`, owner PIN files, backup recovery files, encryption keys, or actual database backups in a public repository or share them with users.
- The toolkit and restore/migration workflows must be validated on the target Windows/PostgreSQL installation before production use.

## Downloading the complete source

The complete repository branch ZIP includes the application source, scripts, toolkit, and documentation. It does not include local secrets or database contents that are excluded from version control.
