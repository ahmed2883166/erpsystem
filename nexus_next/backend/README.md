# Admrail ERP v2 backend

Python 3.12+ and Django 5.2 LTS. PostgreSQL is the only supported application database.

## Local setup (PowerShell)
From the `nexus_next` directory, run:
```powershell
.\start-local.ps1
```
The helper requires an already installed and running PostgreSQL 16 Windows service, installs backend/frontend dependencies, applies pending migrations, seeds reference currencies, and starts both development servers. It does not install or start Docker, create a PostgreSQL role/database, reset data, or connect to the legacy SQLite database.

The connection is read from `backend/.env`. On first local setup, `start-local.ps1` creates this file from `.env.example` when needed and generates a unique random `DJANGO_SECRET_KEY` on the machine; you only need to configure the PostgreSQL connection values. Keep `.env` private and never commit it. The application servers bind to `127.0.0.1` by default.

If no administrator exists, the startup helper opens a separate PowerShell window and runs the administrator creation prompt.

To stop the application, close the two server windows or press Ctrl+C in each. The PostgreSQL Windows service and its data remain untouched.

Run backend checks from this directory:
```powershell
.\.venv\Scripts\Activate.ps1
python manage.py check
python manage.py makemigrations --check --dry-run accounts companies accounting
python manage.py migrate
python manage.py test
```

The accounting API is under `/api/accounting/`:
- `accounts/` — chart of accounts
- `account-roles/` — semantic account mappings
- `cost-centers/` — cost centers
- `journal-entries/` — journal drafts, posting, and totals

The setup API is under `/api/setup/`:
- `currencies/`
- `companies/`
- `branches/`
- `fiscal-years/`

Authenticated users can read setup records. Company administrators can manage their own company profile, branches, fiscal years, and memberships within their company scope; system-wide currency and company creation remain restricted to staff users. Accounting write actions use Django model permissions; assign permissions through groups rather than granting staff access to ordinary business users.

## First test company
1. Open `http://127.0.0.1:5173/admin/` and sign in with the superuser created above.
2. In Currencies, confirm EGP or SAR exists (the startup helper seeds EGP, SAR, USD, and EUR).
3. Create a Company and select its base currency, country (Egypt or Saudi Arabia), and activity.
4. Create its head-office Branch and an open FiscalYear with valid start/end dates.
5. Create at least two active, detailed, postable ChartOfAccount records for the company (for example, Cash and Owner's Equity). For group accounts, set `is_group=True` and `allow_posting=False`.
6. Open `http://127.0.0.1:5173/` in the same browser profile. The app uses the Django session established by the admin login.
7. Create a balanced journal draft, review it, save it, open Review from the journal list, and post it. Then open the trial balance.

Use a superuser only for the first local acceptance test. Before shared LAN use, create least-privilege groups and users, and complete the LAN security review.
Keep the server bound to localhost until LAN security acceptance is complete. Never connect this project to the legacy database during development.

## Isolated realistic load-test dataset

To create a repeatable test company (never against the existing live company), run from this directory:

```powershell
python manage.py seed_realistic_test_data --confirm --company-code ADMRAIL-LOADTEST
```

The command creates or reuses only the explicitly named test company. It refuses to mix seed records into a company that already has non-test branches, preserves existing records, and never deletes data. The fixture contains 150 chart-of-account records, 5 branches, 50 products, 100 customers, 100 suppliers, 100 employees, 100 sales orders, 100 purchase orders, a payroll cycle with 100 employee results, 5 cash accounts, and 100 draft treasury receipts. Operational documents remain drafts; the command does not post journals, alter the user's existing company, or reset a database. It is idempotent and verifies expected counts before returning success.
