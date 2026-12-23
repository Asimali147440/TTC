# Trackwise Tax Consultant UAE – version 3

Practice-management system for UAE tax consultancies: client KYC registry, VAT 201 returns,
Corporate Tax computations, a compliance calendar, tax invoices, credit notes, recurring billing,
receivables and a private document vault. Staff use it in a web browser on any device.

- **Host it on the web:** [HOSTING.md](HOSTING.md) (Render in about 30 minutes, or your own server in a UAE cloud region with Docker).
- **Use a Supabase database:** [SUPABASE.md](SUPABASE.md).
- **Give staff:** [STAFF_GUIDE.md](STAFF_GUIDE.md) (one page).
- **What changed:** [CHANGELOG.md](CHANGELOG.md). **How data is protected:** [SECURITY.md](SECURITY.md).

> **Tax disclaimer.** The VAT and Corporate Tax calculations and penalty figures are computation
> aids and estimates. A qualified tax professional must review every return before it is filed with
> the FTA, and check penalties against the FTA's own figures.

---

## 0. What is new in version 3

**Staff on the web**
- Invite staff by email: they set their own password through a single-use link (3 days). No passwords are ever sent or seen by admins.
- “Forgot your password?” with rate limiting and no hint of which emails exist.
- Search box on every page (clients, TRNs, licences, invoices, returns, documents), limited to what each person may see.
- Works on phones; can be added to the home screen like an app (no offline copies of client data).

**Compliance**
- Compliance calendar: every open VAT and Corporate Tax return and e-invoicing milestone, overdue items first, with **estimated** penalties (14% a year late-payment rule; AED 500/1,000 a month for late CT returns).
- Returns created automatically when a client's tax period starts (from the client's VAT period and CT year).
- Private calendar feed for Outlook / Google / iPhone with 3-day alarms; daily reminder email.
- E-invoicing readiness: phase per client (AED 50M+ revenue, others, government), ASP appointment and go-live tracking against the phase deadlines.

**VAT 201**
- Every box: 1a–1g by emirate, 2 tourist refunds, 3 reverse charge, 4 zero-rated, 5 exempt, 6 imports, 7 import adjustments, 9 expenses, 10 recoverable reverse-charge and import VAT.
- Fill the boxes from a sales/purchase register (CSV or Excel): checked row by row, preview before anything changes, file fingerprint kept as evidence.

**Billing**
- Tax credit notes (own CN number sequence, limits per VAT category, printable).
- Recurring invoices for retainers (monthly, quarterly, half-yearly, yearly) issued automatically.
- Receivables ageing (current, 1–30, 31–60, 61–90, 90+ days) with CSV export, and printable client statements.
- Change history (who changed what, old → new) on clients, returns, CT filings, invoices, payments and credit notes.

**Hosting**
- Render Blueprint now includes the daily job; Docker kit (`Dockerfile`, `docker-compose.yml`, Caddy for automatic HTTPS) for a UAE-hosted server; encrypted backup and restore scripts.
- Move an existing Windows installation to the server in one file (`export_for_server`, then the import page or `import_from_export`), with checksums and the audit chain intact.

## 1. Version 2 (security and correctness) – still included

**Security**
- Two-factor sign-in (authenticator app + one-time backup codes); required for Admins and Tax Partners.
- Account lockout after 5 failed sign-ins (15 minutes), logged.
- Role permissions enforced on every page and API call; consultants see only their own clients.
- Maker-checker workflow: only a Tax Partner or Admin can approve or mark a return as filed; filed returns are locked.
- Private document vault: uploads are never public, are type- and content-checked, fingerprinted (SHA-256), and every download is logged.
- Tamper-evident audit log (hash chain) with a viewer and `verify_audit_log` command.
- Strict security headers: Content-Security-Policy with no third-party or inline scripts, HSTS, secure cookies, no caching of private pages.
- Sessions end after 30 idle minutes or 8 hours.
- Safe defaults: `DEBUG` off, no wildcard hosts, the app refuses to start without a `SECRET_KEY`.
- Django 5.2 LTS and current packages, with no known vulnerabilities at release (`pip-audit`).

**Correctness**
- VAT 201: output VAT always recalculated; reverse charge counted as output **and** recoverable input; due date = period end + 28 days.
- Corporate Tax: Small Business Relief checks (AED 3M revenue in this and earlier periods, periods ending by 31 Dec 2029, not for QFZPs); Qualifying Free Zone Person split (0% / 9% with no AED 375,000 band) and de minimis test; tax-loss carry-forward capped at 75%.
- Invoices: line items with VAT category, totals calculated by the server, numbers issued per year without gaps or clashes, payments validated, Overdue status, cancellation instead of deletion.
- Records needed for FTA retention (returns, invoices, payments, documents) can no longer be deleted with a client.

## 2. Roles

| Can… | Admin | Tax Partner | Consultant | Staff Auditor |
|---|---|---|---|---|
| See clients | all | all | assigned / team | assigned / team |
| Add and edit clients | yes | yes | yes (own) | – |
| Reassign or archive clients | yes | yes | – | – |
| Delete a client with no records | yes | – | – | – |
| Prepare VAT / CT returns | yes | yes | yes | yes |
| Approve or mark returns filed | yes | yes | – | – |
| Reopen a filed return | yes | – | – | – |
| Invoices and payments | yes | yes | yes | – |
| Cancel invoices, issue credit notes | yes | yes | – | – |
| Export CSV | yes | yes | – | – |
| Manage staff, view audit log | yes | – | – | – |

A client's **assigned consultant** and **team** members can see it. Set
`RESTRICT_CLIENT_ACCESS_TO_ASSIGNED=False` if everyone should see every client.

## 3. Install on a Windows PC

1. Install **Python 3.12 or 3.13** from python.org (tick *Add Python to PATH*).
2. Extract the zip, then double-click **`install_windows.bat`**. It creates a virtual environment,
   installs packages, writes a `.env` with a new random `SECRET_KEY`, builds the database and asks
   you to create the first administrator (no default password).
3. Open `.env` in Notepad and fill in your firm details (`FIRM_NAME`, `FIRM_TRN`, `FIRM_ADDRESS`,
   bank details). Tax invoices will not print until these are set.
4. Double-click **`start_windows.bat`** and sign in. Administrators and partners set up an
   authenticator app at the first sign-in and receive 10 backup codes.

## 4. Upgrade from version 2 (or 1)

1. **Back up first** (database and documents).
2. Replace the program files with version 3. Keep `.env`, the database and the `media` folder.
3. Run `python manage.py migrate` then `python manage.py populate_history --auto`
   (Render and Docker do both automatically). On Windows, run `install_windows.bat` again.
4. Add `SITE_URL` and the email settings to `.env` (see `.env.example`).
5. On each client, set **Next VAT period starts** and the e-invoicing band so the calendar can work for you.

Version 2 kept VAT Box 1 as one total. The upgrade moves that total to the client's own emirate
line (1a–1g); check returns for clients that sell in more than one emirate.

### From version 1

1. **Back up first**: copy `db.sqlite3` (or take a PostgreSQL backup) and the `media` folder.
2. Replace the program files with version 3. Keep your `.env`, `db.sqlite3` and `media` folder.
3. Add `SECRET_KEY=` with a long random value to `.env` if it is not there
   (`python -c "import secrets; print(secrets.token_urlsafe(64))"`) and add your `FIRM_*` details.
4. Run `install_windows.bat` again (or `python manage.py migrate`).

The upgrade converts the old text dates into real dates (anything unreadable is copied into the
client's notes), hash-chains the existing audit log, and fills in invoice line figures. It stops with
a clear message if two clients share a TRN – fix those in version 1, then run it again. The
installer no longer resets the admin password: use your existing one.

## 5. Put it on the web

See **[HOSTING.md](HOSTING.md)**: Render (Blueprint: web app, database, document disk, daily job)
or your own server with Docker in a UAE cloud region (automatic HTTPS, encrypted backups).
Render has no UAE region, so confirm the data location with Legal before choosing it.

Optional: set `ADMIN_URL` to a hard-to-guess path to move the Django admin off `/admin/`.

## 6. Daily tasks

One command does everything that must happen each day:

```bash
python manage.py daily_jobs          # add --no-email to skip reminder emails
```

It creates returns for tax periods that have started, issues due recurring invoices, marks overdue
invoices, emails deadline reminders and verifies the audit log. Render (cron job) and Docker
(scheduler container) run it at 07:00 UAE time; on Windows use Task Scheduler.
Back up the database and documents daily (HOSTING.md).

## 7. Configuration

All settings are environment variables (or lines in `.env`). See `.env.example` for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `DEBUG` | `False` | `True` only on a local PC |
| `SECRET_KEY` | – | Required when `DEBUG` is off |
| `DATABASE_URL` | – | PostgreSQL in production |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | – | Store documents in a private Supabase bucket (SUPABASE.md) |
| `SUPABASE_DB_PASSWORD` | – | Database password, used with the Supabase connection string (SUPABASE.md) |
| `USE_SQLITE` | `False` | Local single-PC install |
| `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` | localhost | Your domain(s) |
| `TRUSTED_PROXY_COUNT` | `0` | `1` behind Render or a load balancer (real client IPs in the audit log) |
| `MEDIA_ROOT` | `./media` | Where private documents are stored |
| `TWO_FACTOR_REQUIRED_ROLES` | `ADMIN,TAX_PARTNER` | Roles that must use two-factor |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `1800` | Idle sign-out |
| `LOGIN_FAILURE_LIMIT` / `LOGIN_LOCKOUT_MINUTES` | `5` / `15` | Lockout |
| `SBR_LAST_PERIOD_END` | `2029-12-31` | Small Business Relief cut-off (change when the law changes) |
| `SITE_URL` | – | Public address, used in emails and calendar links; also trusted as host/origin |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | – | Outgoing email; without it invitation links are shown on screen |
| `REMINDER_DAYS_AHEAD` | `7` | Days covered by the morning email |
| `CREDIT_NOTE_PREFIX` | `CN` | Credit note numbers, e.g. CN/2026/0001 |
| `IMPORT_MAX_MB` | `200` | Largest export accepted by the one-time “Move data from the PC version” page |
| `SENTRY_DSN` | – | Optional error alerts (sent to Sentry without user details, cookies, headers, request bodies, SQL parameters or local variables) |

## 8. Tests

```bash
DEBUG=True USE_SQLITE=True python manage.py test tests apps
```

120+ tests cover sign-in, invitations, password reset, two-factor, lockout, permissions and client
scoping, the API, the audit chain, VAT 201 boxes and register import, Corporate Tax rules, penalties,
the calendar feed, e-invoicing, invoices, credit notes, recurring billing, ageing, statements,
change history and every page for every role.
`.github/workflows/ci.yml` runs them on Python 3.11–3.13 with a deployment check and `pip-audit`.
# TTC
