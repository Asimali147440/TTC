# Changelog

## Unreleased

- Supabase database support: `connect_supabase.bat`, `check_database`, `upload_documents`, `SUPABASE_DB_PASSWORD`, SUPABASE.md.
- Uploaded documents can be stored in a private Supabase Storage bucket (`SUPABASE_URL`, `SUPABASE_SECRET_KEY`).
- `deploy/supabase_tables.sql` creates every table by hand; Mac scripts `connect_supabase.command` and `start_mac.command`.
- Tables are closed to Supabase's Data API roles after every migration.
- Fixed: percent-encoded characters in the `DATABASE_URL` user name and password are now decoded.

## 3.0.0 – December 2026

### Staff on the web
- Staff invitations: admins invite by email; staff choose their own password via a single-use link (3 days). Without email configured, the link is shown once to the admin. Resend invite / send reset link from the staff page.
- Self-service password reset, throttled per IP, same answer for known and unknown addresses, audited.
- Global search (clients, TRN, CT TRN, licence, email, contact, invoices, returns, filings, documents), scoped to each user.
- Installable web app: manifest, icons, theme colour; mobile-friendly navbar. No service worker or offline cache, by design.
- Copy-to-clipboard buttons.

### Compliance
- Compliance calendar (overdue + next 30/90/180/365 days, filter by type and “only my clients”) with penalty estimates.
- Penalty estimator: late payment at 14% a year per month or part (CT, and VAT from 14 Apr 2026); late CT return AED 500 a month for 12 months then AED 1,000. VAT notes flag the earlier regime for dues before 14 Apr 2026 and that late-filing penalties are not included.
- Automatic creation of VAT returns (monthly/quarterly) and CT filings when a period starts; button plus daily job; audited.
- Private iCalendar feed per user (token, rate-limited, revocable, stops when the account is deactivated) with 3-day alarms.
- Morning reminder email per user (opt-out on profile).
- E-invoicing readiness per client: revenue band, ASP, appointment and go-live dates; phase deadlines (ASP by 30 Oct 2026 / go-live 1 Jan 2027 for AED 50M+; 31 Mar 2027 / 1 Jul 2027 for others; 31 Mar 2027 / 1 Oct 2027 for government).
- Dashboard: “My deadlines – next 30 days”, e-invoicing summary, recurring invoices due.
- `daily_jobs` command bundling every scheduled task.

### VAT 201
- Box 1a–1g by emirate (Box 1 total now calculated), Box 2 tourist refunds (negative VAT), Box 6 imports, Box 7 import adjustments; Box 10 recovers reverse-charge **and** import VAT at the recoverable percentage.
- Sales/purchase register import (CSV or XLSX, up to 20,000 rows / 5 MB): header aliases, emirate codes, date and amount formats, period check, row-level errors, preview, apply, SHA-256 evidence, duplicate-file warning, audited. Template download.
- Migration moves the v2 Box 1 total to the client's emirate.

### Billing
- Tax credit notes with their own number sequence (`CREDIT_NOTE_PREFIX`), per-category credit limits, “credit everything” shortcut, refund-due notice, printable Tax Credit Note; partner/admin only; immutable; audited.
- Invoice status “Credited”; balances, payments and reports net of credit notes.
- Recurring invoices with `{period}` placeholder, month-end anchoring, end dates, catch-up limits; issue button and daily job; audited.
- Receivables ageing report with CSV export (partners/admins) and per-client statement of account (screen and print).
- Change history (django-simple-history) on clients, VAT returns, CT filings, invoices, payments and credit notes, shown as “who changed what”.
- Invoice totals are saved only when they change, so daily jobs do not fill the history.

### Hosting
- `render.yaml`: shared settings group, daily cron job, email and `SITE_URL` settings, history backfill on deploy.
- Docker kit: `Dockerfile` (non-root, health check), `docker-compose.yml` (PostgreSQL, app, scheduler, Caddy with automatic HTTPS), encrypted `deploy/backup.sh` and `deploy/restore.sh`.
- `SITE_URL` alone now configures the allowed host and CSRF origin.
- Moving an installation: `export_for_server` (all records as full-precision XML, documents, SHA-256 manifest; two-factor secrets left out by default) and `import_from_export` / an Admin-only web page that works only on an empty installation, checks every checksum, rejects unsafe paths, loads in one transaction and re-verifies the audit chain.
- Fixed: signal handlers now ignore fixture loading (`raw`), and the invoice-line handler no longer hides database errors.
- `HOSTING.md` and `STAFF_GUIDE.md`.
- New packages: django-simple-history 3.13.0, openpyxl 3.1.5, sentry-sdk 3.1.0 (optional, off unless `SENTRY_DSN` is set; configured to send no client data).

## 2.0.0 – December 2026

### Security
- Client API now requires sign-in, applies role permissions and client scoping, validates input with the client form, and is rate-limited. (Previously anyone could read, edit, archive or delete clients.)
- Two-factor authentication (TOTP + backup codes), required for Admin and Tax Partner.
- Login lockout with django-axes (5 failures, 15 minutes); failed logins and lockouts audited.
- Role capability table enforced everywhere; consultants and auditors limited to assigned or team clients.
- Maker-checker: partner-only approval and filing; filed returns locked; admin-only reopen with reason.
- Private document storage with audited download view, type/size/signature checks, random names and SHA-256 fingerprints. Uploaded files are no longer publicly served.
- Tamper-evident, append-only audit log with viewer, security-event filter and `verify_audit_log` command.
- Content-Security-Policy without inline or third-party scripts; Bootstrap and Font Awesome self-hosted; all inline JavaScript moved to `static/js/app.js`.
- HSTS, secure cookies, HTTPS redirect, no-store caching for private pages, Permissions-Policy, COOP.
- Session idle timeout (30 min) and maximum age (8 h).
- `DEBUG` off by default; mandatory `SECRET_KEY` in production; no wildcard `ALLOWED_HOSTS`.
- Installer no longer creates or resets a default `Admin@12345` password.
- CSV exports restricted to partners/admins, audited, and protected against formula injection.
- Custom 403/404/500 pages that reveal nothing.
- Django 4.2 (end of life) → 5.2 LTS; Pillow 10.4 → 13.0; python-dotenv 1.0.1 → 1.2.4; psycopg2 removed.

### Fixes
- VAT return and CT filing edits no longer crash after saving; VAT, CT, invoice and audit-log pages added.
- API client creation no longer crashes (`corporateTaxTrn` typo).
- Output VAT recalculated on every save; reverse-charge VAT recovered as input (Box 10); due date auto-filled.
- Corporate Tax: SBR eligibility (revenue, prior periods, 2029 cut-off, not for QFZP); QFZP 0%/9% split and de minimis; 75% loss cap and carry-forward; 9-month due date auto-filled.
- Invoices: server-side totals from line items, VAT categories, per-year sequential numbers, supply date, cancellation, lock after payment.
- Payments: client taken from the invoice; amount must be positive and within the balance; deleting a payment updates the invoice; Overdue status.
- Unique TRN per client; client dates are real dates; choice lists stored consistently.
- Clients with documents or any statutory record cannot be deleted.
- Correct audit action codes for profile and staff changes; real client IP behind a proxy.
- API list uses a constant number of queries.
- Invoice print shows firm and bank details from settings and refuses to print with a placeholder TRN; customer TRN shown only for registered clients.

### Operations
- Migration files committed (with safe data migrations from version 1).
- `build.sh`, updated `render.yaml` (pre-deploy migrations, health check, persistent disk), `.env.example`, `.gitignore`.
- `refresh_invoice_status` and `verify_audit_log` management commands.
- GitHub Actions CI on Python 3.11–3.13 with deployment check and `pip-audit`.
- 75+ automated tests.
