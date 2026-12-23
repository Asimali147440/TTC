# Security model

This file explains how Trackwise protects client tax data, and what the operator must still do.

## Built in

| Area | Control |
|---|---|
| Sign-in | Passwords of 12+ characters checked against common-password lists; lockout after 5 failures per user and IP (15 min); failures and lockouts logged. |
| Two-factor | TOTP authenticator apps with 10 single-use backup codes; required for Admin and Tax Partner (configurable); verification throttled and 5 wrong codes sign the user out; admins can reset a lost device (logged). |
| Sessions | HttpOnly, SameSite=Lax, Secure in production; 30-minute idle timeout; 8-hour maximum; ended when the browser closes; session ID rotated at sign-in. |
| Authorisation | One capability table (`apps/core/permissions.py`) enforced on every view and API call; every denial logged. Consultants and staff auditors see only clients they are assigned to or teamed on; other records return 404, so their existence is not revealed. |
| Workflow | Only partners and admins approve or mark returns filed; a filed return is locked; reopening is admin-only, needs a reason, and is logged. Preparer and approver are recorded automatically. |
| Records | Clients with any return, invoice, payment or document cannot be deleted (database-level PROTECT); invoices are cancelled, not deleted; staff accounts are deactivated, not deleted. |
| Documents | Not reachable by URL. Served only by a login- and scope-checked view as a download, with `nosniff` and a sandbox CSP. Upload allow-list (PDF, JPG, PNG, XLSX, DOCX, CSV), size limit, file-signature check, random storage names, SHA-256 fingerprint. |
| Audit log | Append-only (model, queryset and admin all refuse edits and deletes) and hash-chained; `python manage.py verify_audit_log` detects any altered or removed entry. Records user, IP (proxy-aware), user agent and details for logins, failures, lockouts, 2FA events, permission denials, client/return/invoice/payment changes, downloads and exports. |
| Browser | CSP `default-src 'self'` with no inline or third-party scripts (Bootstrap and icons are served locally), `frame-ancestors 'none'`, X-Frame-Options DENY, nosniff, Referrer-Policy same-origin, COOP same-origin, Permissions-Policy, `Cache-Control: no-store` on signed-in pages, HSTS in production. |
| API | Session sign-in + CSRF token, same permissions and scoping as the pages, input validated by the same form, 120 requests/minute per user. |
| Exports | Partner/Admin only, logged with row counts, spreadsheet-formula injection neutralised. |
| Accounts (v3) | Staff are invited, never given a password; set-password and reset links are single-use and expire after 3 days; reset requests are rate-limited and never reveal whether an address exists; all are logged. |
| Calendar feed (v3) | A 43-character random token per user, revocable, rate-limited, invalid as soon as the account is deactivated; shows only that user's clients. Anyone holding the link can read those deadlines, so staff are told to keep it private. |
| Imports (v3) | CSV/XLSX only, 5 MB and 20,000-row limits, file signature checked, nothing changes until a preview is approved, SHA-256 kept with the return. |
| Change history (v3) | Every change to clients, returns, filings, invoices, payments and credit notes is stored with the user and time (old and new values). |
| Phones (v3) | The installable app keeps no offline copy of client data. |
| Moving data (v3) | Export checks the audit chain first and is logged; authenticator secrets are left out by default. Import is Admin-only, works only on an empty installation, rejects unexpected or unsafe paths and oversized archives, checks every SHA-256, loads in one transaction and re-verifies the audit chain before keeping anything. The export file holds every client record: keep it off email and delete it after the move. |
| Configuration | `DEBUG` off by default; start-up fails without `SECRET_KEY` or a database; no wildcard hosts; secrets only in the environment. |
| Dependencies | Pinned, current versions; CI runs `pip-audit`. |

## What the operator must do

- Keep `.env` private; never commit it. Use a long random `SECRET_KEY`.
- Serve the app only over HTTPS in production (Render and the Docker kit's Caddy do this).
- Confirm with Legal where client data may be stored (Render has no UAE region; the Docker kit can run in one).
- Keep `BACKUP_PASSPHRASE` in a password manager and copy encrypted backups off the server.
- Use a transactional email service with SPF and DKIM for invitations and resets.
- `SENTRY_DSN` is optional. If set, error reports leave your server for Sentry. They are configured to leave out user details, cookies, headers, query strings, request bodies, SQL parameters and local variables, but an error message itself can still mention a record name.
- Back up the database **and** the documents folder daily, and test a restore.
- Run `pip-audit -r requirements.txt` monthly and apply Django security releases.
- Review the audit log (Security events filter) weekly and run `verify_audit_log`.
- Deactivate staff accounts on the day someone leaves.
- On a shared office network, run the local server only on `127.0.0.1` (the default in `start_windows.bat`).

## Reporting a problem

Report suspected vulnerabilities privately to the system administrator. Do not open public issues.
