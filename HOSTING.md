# Putting Trackwise on the web

Trackwise is a normal web application. Once it is hosted, staff sign in from any browser
(Chrome, Edge, Safari, Firefox) on a PC, Mac, tablet or phone. Nothing is installed on their
computers. This guide covers the two ways to host it, then the steps that are the same for both.

| | Option A: Render (easiest) | Option B: your own server in the UAE |
|---|---|---|
| Effort | About 30 minutes, no server skills | Half a day, basic Linux skills |
| Where data is stored | Frankfurt (EU) or another Render region: Render has no UAE region | A UAE cloud region of your choice |
| Updates, HTTPS, backups of the database | Handled by Render | HTTPS automatic (Caddy); backups by the included script |
| Indicative cost (check current prices) | About USD 15 a month at Render's late-2026 list prices: Starter web service, Basic-256mb database, 1 GB disk, daily job | Depends on the provider: a small VM plus backup storage, typically a few tens of dollars a month |

**Decide the data location first.** Trackwise holds client names, TRNs, financial figures and
documents. Before you choose Option A, ask Legal whether storing this outside the UAE is acceptable
for your firm and your clients' contracts. From the e-invoicing phases onward, e-invoice records
are expected to be stored in the UAE, so firms that will also keep e-invoices in Trackwise should
plan for Option B. This guide is not legal advice.

---

## Option A – Render

1. Put the code in a **private** GitHub repository (never public: it contains your configuration layout).
2. In Render: **New → Blueprint**, pick the repository. Render reads `render.yaml` and creates:
   - the web app (`trackwise-tax-consultant-uae`) with a 1 GB disk for client documents,
   - a PostgreSQL database (`trackwise-uae-postgres`),
   - a daily job (`trackwise-daily-jobs`, 07:00 UAE time),
   - an environment group `trackwise-settings` with a generated `SECRET_KEY`.
3. Render asks for the values marked *sync: false*. Fill in at least:
   - `SITE_URL` – the address staff will use, e.g. `https://trackwise-tax-consultant-uae.onrender.com`
     (change it later when you add your own domain),
   - `FIRM_NAME`, `FIRM_TRN`, `FIRM_ADDRESS` – needed before any tax invoice can be printed,
   - the email settings (step 5 below).
4. Wait for the first deploy to finish (the log ends with “Your service is live”).
   Open `https://<your-address>/healthz/` – it should say `{"status": "ok"}`.
5. Create the first administrator: Render dashboard → the web service → **Shell**, then run
   `python manage.py createsuperuser`. Sign in and set up the authenticator app when asked.

**Your own domain (recommended):** web service → Settings → Custom Domains → add `tax.yourfirm.ae`,
create the DNS record Render shows you, wait for the certificate, then set
`SITE_URL=https://tax.yourfirm.ae` in the environment group and redeploy.

**Backups on Render:** paid Render PostgreSQL instances include point-in-time recovery; how far
back you can go depends on your Render workspace plan. Render also snapshots persistent disks.
Check the current retention in Render's documentation, and keep your own monthly off-site copy:
download a database export from the Render dashboard, or run `pg_dump` against the external connection string.

---

## Option B – your own server in the UAE (Docker)

Any small Linux VM works (2 vCPU, 4 GB RAM, 40 GB disk is plenty for a firm of 50 staff).
Cloud providers with UAE regions include AWS (Middle East (UAE), `me-central-1`),
Microsoft Azure (UAE North, Dubai) and Oracle Cloud (Dubai and Abu Dhabi). Local data-centre
providers also offer VMs.

1. Create the VM (Ubuntu 24.04 LTS is a good default). Open ports **80** and **443** only.
   Restrict SSH (port 22) to your office IP address.
2. Install Docker: follow “Install Docker Engine on Ubuntu” on docs.docker.com.
3. Copy the Trackwise folder to `/opt/trackwise` on the server.
4. Configuration:
   ```sh
   cd /opt/trackwise
   cp .env.example .env
   nano .env
   ```
   Set `DEBUG=False`, remove `USE_SQLITE=True`, and fill in:
   `SECRET_KEY` (run `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`),
   `DOMAIN=tax.yourfirm.ae`, `SITE_URL=https://tax.yourfirm.ae`, `POSTGRES_PASSWORD` (long random),
   `BACKUP_PASSPHRASE` (long random, store it in your password manager), the firm details and email settings.
5. DNS: create an **A record** for `tax.yourfirm.ae` pointing at the server's public IP address.
6. Start everything:
   ```sh
   docker compose up -d --build
   docker compose logs -f web      # wait for "Listening at: http://0.0.0.0:8000"
   ```
   Caddy obtains the HTTPS certificate automatically on the first visit.
7. Create the first administrator:
   ```sh
   docker compose exec web python manage.py createsuperuser
   ```
8. Backups – add to the server's crontab (`crontab -e`), runs at 02:30 UAE time:
   ```
   30 22 * * * cd /opt/trackwise && ./deploy/backup.sh >> backups/backup.log 2>&1
   ```
   Each backup holds the database, every client document and an audit-log check, encrypted with
   `BACKUP_PASSPHRASE`. **Copy the `backups/` folder to a second location** (another region or
   provider). Test a restore on a spare VM at least twice a year:
   `./deploy/restore.sh backups/<file>.tar.gz.enc`.

The `scheduler` container runs the daily jobs at 07:00 UAE time. No other cron entry is needed.

**Updates:** copy the new version over the old files (keep `.env`), then
`docker compose up -d --build`. Migrations run automatically when the web container starts.

---

## Option C – Vercel

`vercel.json` and `.python-version` are already in the repo. Vercel detects Django from
`manage.py`, installs `requirements.txt`, runs `collectstatic` (served from Vercel's CDN), and
runs the app through `config/wsgi.py` as a serverless function.

1. In the Vercel project settings, set **Framework Preset** to *Django* (or leave it as *Other*;
   `vercel.json` sets it) and leave the Build and Output commands empty.
2. Add the same environment variables as `.env.example` for Production **and** Preview:
   `SECRET_KEY`, `DEBUG=False`, `USE_SQLITE=False`, and `DATABASE_URL` set to the Supabase
   **transaction pooler** connection string (`postgresql://...:6543/postgres`). Vercel's
   `*.vercel.app` domains are trusted automatically. Add a custom domain to `ALLOWED_HOSTS`
   and `SITE_URL`.
3. Vercel does not run migrations. After a release that changes the database, run
   `python manage.py migrate` once from your computer with the production `DATABASE_URL`.
4. The function filesystem is temporary. Set `SUPABASE_URL` and `SUPABASE_SECRET_KEY` so uploads
   go to Supabase Storage, and schedule the daily jobs (section 8) with an external cron
   (for example GitHub Actions or Supabase cron).

---

## Steps for both options

### 5. Email (invitations, password resets, daily reminders)

Trackwise sends email through any service that gives you **SMTP** settings:
`EMAIL_HOST`, `EMAIL_PORT` (usually 587), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
`DEFAULT_FROM_EMAIL` (for example `Trackwise <trackwise@yourfirm.ae>`).

- Use a transactional email service (examples: Azure Communication Services Email, Amazon SES,
  Zoho ZeptoMail, Brevo, Mailgun). They give you SMTP credentials and the DNS records (SPF, DKIM)
  that stop the emails landing in spam.
- **Microsoft 365 mailboxes:** Microsoft is switching off password (Basic) sign-in for SMTP.
  It is disabled by default for existing tenants from the end of December 2026, with final removal
  to be announced for the second half of 2027. Do not build on it; use one of the services above.
- Without email settings Trackwise still works: when an administrator invites someone, the
  set-password link is shown once on screen to pass on securely (not by plain email from a personal account).

### 5b. Already using Trackwise on a Windows PC? Move your data

Your clients, returns, invoices, payments, documents, staff accounts and audit log can all move.
Do this **before** anyone starts working on the server, because the import only runs on a new,
empty installation (so nothing can be overwritten by mistake).

1. **On the PC:** copy the new version's files over the old ones (keep `.env`, `db.sqlite3` and
   `media`), run `install_windows.bat` once so both sides run the same version, then open a
   command prompt in the Trackwise folder and run:
   ```
   venv\Scripts\python manage.py export_for_server
   ```
   This checks the audit log and writes `trackwise-export-<date>.zip` with every record, every
   document and SHA-256 checksums. **It is confidential**: keep it on the PC or an encrypted drive,
   never in email, and delete it once the import has been checked.
2. **On the server:** sign in as the administrator you created, open **Staff & Roles → Move data
   from the PC version**, upload the file and type IMPORT. (Docker, or files over 200 MB:
   `docker compose cp trackwise-export-….zip web:/tmp/x.zip` then
   `docker compose exec web python manage.py import_from_export /tmp/x.zip`.)
3. Everything on the server is replaced by the PC's data; you are signed out. Sign in with your
   **old** username and password. Admins and Tax Partners set up their authenticator app again
   (authenticator secrets are not copied unless you export with `--include-2fa`).
4. Check a few clients, an invoice print and one document download, then stop using the PC version.

The audit log keeps its tamper-evident chain across the move; the import refuses a damaged or
altered file and loads nothing in that case.

### 6. Invite your staff

Administrators: **Staff & Roles → Invite staff**. Enter name, work email and role. The person
receives a link (valid 3 days, single use) to choose their own password. You never see or send passwords.

| Role | Can do |
|---|---|
| Admin | Everything, including staff accounts, the audit log and reopening filed returns |
| Tax Partner | All clients; approve and file returns; credit notes; exports |
| Consultant | Their own clients (lead or team member): prepare returns, invoices, documents |
| Staff Auditor | Their assigned clients: prepare returns and upload documents; no billing |

Admins and Tax Partners must use an authenticator app (Microsoft Authenticator, Google
Authenticator, 1Password, etc.). Others can turn it on from their profile.

Give each staff member the one-page [STAFF_GUIDE.md](STAFF_GUIDE.md).

### 7. Before go-live checklist

- [ ] `https://<your-address>/healthz/` answers `ok`
- [ ] Firm details filled in; a test tax invoice prints with your TRN
- [ ] A test invitation email arrives (check the spam folder and fix SPF/DKIM if needed)
- [ ] Every Admin and Tax Partner has set up two-factor and stored their backup codes
- [ ] Backups are running and one restore has been tested (Option B), or the database plan's backups are confirmed (Option A)
- [ ] `python manage.py verify_audit_log` reports the audit log intact
- [ ] Legal has confirmed the data location
- [ ] Old demo data removed (do not run `seed_uae_data` on the live site)
- [ ] If you moved data from the PC: spot checks done and the export file deleted

### 8. Daily jobs (automatic)

`python manage.py daily_jobs` runs every morning and:
1. creates VAT returns and Corporate Tax filings for tax periods that have started,
2. issues recurring invoices that are due,
3. marks unpaid invoices past their due date as Overdue,
4. emails each staff member their overdue and upcoming deadlines (they can turn this off),
5. checks the audit-log hash chain.
