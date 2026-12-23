# Connect Trackwise to Supabase (Mac and Windows)

Supabase is built into the app. You paste four values into one settings file, `.env`; the set-up does the rest.

| Line in `.env` | What to paste | Where to find it in Supabase |
|---|---|---|
| `DATABASE_URL=` | Connection string, starts with `postgresql://` | **Connect** button > **Session pooler** |
| `SUPABASE_DB_PASSWORD=` | Database password (not your Supabase login) | Set when you created the project. Forgotten: [Database Settings](https://supabase.com/dashboard/project/_/database/settings) > reset |
| `SUPABASE_URL=` | Project URL, `https://abcdefgh.supabase.co` | **Connect** button |
| `SUPABASE_SECRET_KEY=` | **Secret key**, starts with `sb_secret_` | **Settings > API Keys** (create one if there is none) |

**Do not use the Publishable key** (`sb_publishable_`) or the old `anon` key: Trackwise refuses them, because the browser never
talks to Supabase directly. An old `service_role` key works, but Supabase is retiring it in early 2027.

The first two values hold your records. The last two store uploaded documents in a private Supabase bucket called
`client-documents`, which the set-up creates. Leave both blank to keep documents in the `media` folder instead.

## Set up

**Mac:** install Python 3.13 from https://www.python.org/downloads/ if needed. Open **Terminal**, type `bash ` (with a space),
drag `connect_supabase.command` into the window and press Enter. When the settings file opens, paste the values, save (Cmd+S),
go back to Terminal and press Enter. To open the app afterwards, do the same with `start_mac.command`.

**Windows:** double-click `connect_supabase.bat`, paste the values in Notepad, save and close it. Afterwards use `start_windows.bat`.

The script tests the connection and key, creates the tables and bucket, and asks for an administrator if there is none.
If this computer already has Trackwise data, it offers to copy it.

Values look like this. Leave `[YOUR-PASSWORD]` as it is; Trackwise puts the password in:
```
DATABASE_URL=postgresql://postgres.abcdefgh:[YOUR-PASSWORD]@aws-0-region.pooler.supabase.com:5432/postgres
SUPABASE_DB_PASSWORD=your-database-password
SUPABASE_URL=https://abcdefgh.supabase.co
SUPABASE_SECRET_KEY=sb_secret_...
```

## Tables

**You do not need to add any table by hand.** The set-up creates all 41. To create them yourself instead, open
**SQL Editor** in Supabase, paste all of `deploy/supabase_tables.sql` and click **Run**, then run the set-up as usual.
Do not create or change tables in the Table Editor: the app needs exactly these columns.

| Area | Tables |
|---|---|
| Staff and audit | `accounts_user`, `accounts_userprofile`, `accounts_auditlog`, `accounts_auditchainhead`, `accounts_user_groups`, `accounts_user_user_permissions` |
| Clients | `clients_client`, `clients_client_team`, `clients_clientcontact`, `clients_historicalclient` |
| VAT | `vat_vat201return`, `vat_vatimportbatch`, `vat_historicalvat201return` |
| Corporate Tax | `corporatetax_corporatetaxfiling`, `corporatetax_historicalcorporatetaxfiling` |
| Billing | `billing_invoice`, `billing_invoiceitem`, `billing_invoicesequence`, `billing_paymentreceipt`, `billing_creditnote`, `billing_creditnoteitem`, `billing_recurringinvoice`, `billing_recurringinvoiceline`, `billing_historicalinvoice`, `billing_historicalpaymentreceipt`, `billing_historicalcreditnote` |
| Documents | `documents_clientdocument` |
| Sign-in security | `otp_totp_totpdevice`, `otp_static_staticdevice`, `otp_static_statictoken`, `axes_accessattempt`, `axes_accessattemptexpiration`, `axes_accessfailurelog`, `axes_accesslog` |
| System | `auth_group`, `auth_group_permissions`, `auth_permission`, `django_admin_log`, `django_content_type`, `django_migrations`, `django_session` |

## Good to know
- **Keep `.env` private.** The secret key and password give full access. Never put them in a chat, an email or GitHub.
- **Data location:** client records and documents will be stored in the project's region. Confirm with Legal first.
- **Backups:** documents in the bucket are not part of a database backup. `manage.py export_for_server` packs both.
- **Data API:** Trackwise closes its tables to Supabase's public web API after every migration.
- **Render:** set the four values on the web service and the daily job, and remove `fromDatabase` and `databases:` from `render.yaml`.
- **Docker:** `docker-compose.yml` runs its own database and overrides `DATABASE_URL`.
- Test again at any time: `venv/bin/python manage.py check_database` (Windows: `venv\Scripts\python manage.py check_database`).
