"""
Django settings for Trackwise Tax Consultant UAE.

Every value that differs between a laptop and production is read from the
environment (or a local .env file). Production is the default: DEBUG is off
unless DEBUG=True is set explicitly, and the app refuses to start without a
SECRET_KEY when DEBUG is off.
"""

import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.database import database_from_url
from config.supabase_keys import read_supabase_keys

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "t", "yes", "y", "on")


def env_int(name, default):
    value = os.getenv(name)
    return int(value) if value not in (None, "") else default


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core security
# ---------------------------------------------------------------------------
DEBUG = env_bool("DEBUG", False)

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        # Local development only. Never used when DEBUG is off.
        SECRET_KEY = "django-insecure-local-development-only-change-me"
    else:
        raise ImproperlyConfigured(
            "SECRET_KEY is not set. Add a long random SECRET_KEY to your environment or .env file "
            "(python -c \"import secrets; print(secrets.token_urlsafe(64))\")."
        )

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME:
    if RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    origin = f"https://{RENDER_EXTERNAL_HOSTNAME}"
    if origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(origin)

# Vercel sets these on every deployment: the unique deployment URL, the branch URL
# and the production domain. Trust all of them so production and previews both work.
ON_VERCEL = bool(os.getenv("VERCEL"))
VERCEL_PRODUCTION_HOSTNAME = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "")
for _vercel_host in (os.getenv("VERCEL_URL"), os.getenv("VERCEL_BRANCH_URL"), VERCEL_PRODUCTION_HOSTNAME):
    if not _vercel_host:
        continue
    if _vercel_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_vercel_host)
    if f"https://{_vercel_host}" not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(f"https://{_vercel_host}")

# Number of reverse proxies in front of the app (Render = 1, Vercel = 1). Used to read the
# real client IP from X-Forwarded-For for audit logs and login lockout.
TRUSTED_PROXY_COUNT = env_int("TRUSTED_PROXY_COUNT", 1 if ON_VERCEL else 0)

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Security
    "axes",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "simple_history",
    # Trackwise apps
    "apps.core.apps.CoreConfig",
    "apps.accounts.apps.AccountsConfig",
    "apps.clients.apps.ClientsConfig",
    "apps.vat.apps.VatConfig",
    "apps.corporatetax.apps.CorporatetaxConfig",
    "apps.billing.apps.BillingConfig",
    "apps.documents.apps.DocumentsConfig",
    "apps.reports.apps.ReportsConfig",
    "apps.compliance.apps.ComplianceConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.SessionIdleTimeoutMiddleware",
    "apps.core.middleware.TwoFactorEnforcementMiddleware",
    # Must be last: turns lockouts into a response.
    "axes.middleware.AxesMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

ROOT_URLCONF = "config.urls"
ADMIN_URL = os.getenv("ADMIN_URL", "admin/").strip("/") + "/"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "config.context_processors.uae_firm_info",
                "apps.core.context_processors.access",
                "apps.core.context_processors.site",
            ],
        },
    },
]

# Vercel prefers ASGI_APPLICATION when it is set; this app is synchronous, so it runs on WSGI
# (config/asgi.py is still available to ASGI servers that import it directly).
WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database: DATABASE_URL (PostgreSQL) or USE_SQLITE=True for a local install
# ---------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL")
USE_SQLITE = env_bool("USE_SQLITE", False)

if DATABASE_URL:
    DATABASES = {
        "default": database_from_url(
            DATABASE_URL,
            password=os.getenv("SUPABASE_DB_PASSWORD", "").strip(),
            conn_max_age=env_int("DB_CONN_MAX_AGE", 60),
        )
    }
elif USE_SQLITE or DEBUG:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": Path(os.getenv("SQLITE_PATH", BASE_DIR / "db.sqlite3")),
        }
    }
else:
    raise ImproperlyConfigured("Set DATABASE_URL (PostgreSQL) or USE_SQLITE=True.")

AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Passwords, sessions and login protection
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "reports:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

SESSION_COOKIE_AGE = env_int("SESSION_COOKIE_AGE_SECONDS", 8 * 60 * 60)  # absolute limit: 8 hours
SESSION_IDLE_TIMEOUT = env_int("SESSION_IDLE_TIMEOUT_SECONDS", 30 * 60)  # logged out after 30 idle minutes
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"

# django-axes: lock a username from an IP address after repeated failures.
AXES_FAILURE_LIMIT = env_int("LOGIN_FAILURE_LIMIT", 5)
AXES_COOLOFF_TIME = timedelta(minutes=env_int("LOGIN_LOCKOUT_MINUTES", 15))
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"
AXES_CLIENT_IP_CALLABLE = "apps.core.utils.get_client_ip"
AXES_USERNAME_CALLABLE = "apps.accounts.forms.axes_username"
AXES_SENSITIVE_PARAMETERS = ["password", "otp_token"]

# Two-factor authentication: roles that must use an authenticator app.
TWO_FACTOR_REQUIRED_ROLES = env_list("TWO_FACTOR_REQUIRED_ROLES", "ADMIN,TAX_PARTNER")
OTP_TOTP_ISSUER = os.getenv("OTP_ISSUER", "Trackwise Tax UAE")

# Consultants and staff auditors see only clients assigned to them.
RESTRICT_CLIENT_ACCESS_TO_ASSIGNED = env_bool("RESTRICT_CLIENT_ACCESS_TO_ASSIGNED", True)

# API rate limit per user (requests per minute).
API_RATE_LIMIT_PER_MINUTE = env_int("API_RATE_LIMIT_PER_MINUTE", 120)

# ---------------------------------------------------------------------------
# HTTPS and browser security headers
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = env_bool("SECURE_COOKIES", True)
    CSRF_COOKIE_SECURE = env_bool("SECURE_COOKIES", True)
    SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)
    SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
    # includeSubDomains / preload are opt-in: they affect every subdomain of your domain
    # and cannot be used on a shared host such as *.onrender.com.
    SILENCED_SYSTEM_CHECKS = [
        *(["security.W005"] if not SECURE_HSTS_INCLUDE_SUBDOMAINS else []),
        *(["security.W021"] if not SECURE_HSTS_PRELOAD else []),
    ]

# Content Security Policy. Everything (Bootstrap and icons included) is served from this site,
# so no third-party script or style can load, and inline scripts are blocked.
CONTENT_SECURITY_POLICY = os.getenv(
    "CONTENT_SECURITY_POLICY",
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
    "form-action 'self'; frame-ancestors 'none'",
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"

# ---------------------------------------------------------------------------
# Localisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Dubai"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static and uploaded files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Uploaded client documents are PRIVATE. They are never served from a public
# URL; they are only streamed by a login- and permission-checked view.
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "media"))
MEDIA_URL = "/private-media-not-served/"

# With both values set, documents go to a private Supabase Storage bucket instead of MEDIA_ROOT.
SUPABASE_URL, SUPABASE_SECRET_KEY = read_supabase_keys(
    os.getenv("SUPABASE_URL", ""), os.getenv("SUPABASE_SECRET_KEY", "")
)
SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET", "") or "client-documents"

STORAGES = {
    "default": {
        "BACKEND": "apps.core.supabase_storage.SupabaseStorage"
        if SUPABASE_URL
        else "django.core.files.storage.FileSystemStorage"
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

DOCUMENT_MAX_UPLOAD_MB = env_int("DOCUMENT_MAX_UPLOAD_MB", 10)
DOCUMENT_ALLOWED_EXTENSIONS = ["pdf", "jpg", "jpeg", "png", "xlsx", "docx", "csv"]
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_PERMISSIONS = 0o640

# ---------------------------------------------------------------------------
# Logging (security events go to the console, which Render keeps)
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "axes": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "trackwise.security": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
    "root": {"handlers": ["console"], "level": "WARNING"},
}

# ---------------------------------------------------------------------------
# UAE tax parameters (Decimal, never float). Change here when the law changes.
# ---------------------------------------------------------------------------
CURRENCY_CODE = "AED"
VAT_STANDARD_RATE = Decimal(os.getenv("VAT_STANDARD_RATE", "0.05"))
VAT_RETURN_DUE_DAYS = 28  # return and payment due within 28 days of period end
CORPORATE_TAX_RATE = Decimal(os.getenv("CORPORATE_TAX_RATE", "0.09"))
CORPORATE_TAX_THRESHOLD_AED = Decimal(os.getenv("CORPORATE_TAX_THRESHOLD_AED", "375000"))
CT_RETURN_DUE_MONTHS = 9
CT_LOSS_OFFSET_CAP = Decimal("0.75")  # losses may offset up to 75% of taxable income
SMALL_BUSINESS_RELIEF_LIMIT_AED = Decimal(os.getenv("SMALL_BUSINESS_RELIEF_LIMIT_AED", "3000000"))
SMALL_BUSINESS_RELIEF_FIRST_PERIOD_START = date(2023, 6, 1)
# Ministerial Decision No. 131 of 2026 extended SBR to periods ending on or before 31 Dec 2029.
SMALL_BUSINESS_RELIEF_LAST_PERIOD_END = date.fromisoformat(os.getenv("SBR_LAST_PERIOD_END", "2029-12-31"))
QFZP_DE_MINIMIS_PERCENT = Decimal("0.05")
QFZP_DE_MINIMIS_CAP_AED = Decimal("5000000")

# ---------------------------------------------------------------------------
# Firm details (printed on tax invoices). No made-up defaults: invoices will
# not print until FIRM_NAME, FIRM_TRN and FIRM_ADDRESS are set.
# ---------------------------------------------------------------------------
FIRM_NAME = os.getenv("FIRM_NAME", "")
FIRM_TRN = os.getenv("FIRM_TRN", "")
FIRM_CORPORATE_TAX_TRN = os.getenv("FIRM_CORPORATE_TAX_TRN", "")
FIRM_TRADE_LICENSE = os.getenv("FIRM_TRADE_LICENSE", "")
FIRM_LICENSING_AUTHORITY = os.getenv("FIRM_LICENSING_AUTHORITY", "")
FIRM_EMIRATE = os.getenv("FIRM_EMIRATE", "")
FIRM_EMAIL = os.getenv("FIRM_EMAIL", "")
FIRM_PHONE = os.getenv("FIRM_PHONE", "")
FIRM_ADDRESS = os.getenv("FIRM_ADDRESS", "")
FIRM_BANK_NAME = os.getenv("FIRM_BANK_NAME", "")
FIRM_BANK_ACCOUNT_NAME = os.getenv("FIRM_BANK_ACCOUNT_NAME", "")
FIRM_IBAN = os.getenv("FIRM_IBAN", "")
INVOICE_PREFIX = os.getenv("INVOICE_PREFIX", "TTC")
INVOICE_PAYMENT_TERMS_DAYS = env_int("INVOICE_PAYMENT_TERMS_DAYS", 15)


# ---------------------------------------------------------------------------
# Web address and email (version 3)
# ---------------------------------------------------------------------------
# Public address of the app, used in emails and calendar links, e.g. https://tax.yourfirm.ae
SITE_URL = os.getenv("SITE_URL", "").rstrip("/")
if not SITE_URL and RENDER_EXTERNAL_HOSTNAME:
    SITE_URL = f"https://{RENDER_EXTERNAL_HOSTNAME}"
if not SITE_URL and VERCEL_PRODUCTION_HOSTNAME:
    SITE_URL = f"https://{VERCEL_PRODUCTION_HOSTNAME}"
if SITE_URL:
    # One setting is enough for a custom domain: trust its host and origin too.
    from urllib.parse import urlsplit

    _site = urlsplit(SITE_URL)
    if _site.hostname and _site.hostname not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_site.hostname)
    if f"{_site.scheme}://{_site.netloc}" not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(f"{_site.scheme}://{_site.netloc}")

EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "no-reply@localhost")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_SUBJECT_PREFIX = "[Trackwise] "
EMAIL_CONFIGURED = bool(EMAIL_HOST)
if EMAIL_CONFIGURED:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
elif DEBUG:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    # Never print password links into server logs. Without SMTP, invitation links are
    # shown once to the administrator instead.
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"

PASSWORD_RESET_TIMEOUT = 72 * 60 * 60  # invitation and reset links work for 3 days
PASSWORD_RESET_REQUESTS_PER_HOUR = env_int("PASSWORD_RESET_REQUESTS_PER_HOUR", 5)

# ---------------------------------------------------------------------------
# Compliance calendar, reminders and penalty estimates (version 3)
# ---------------------------------------------------------------------------
CALENDAR_HORIZON_DAYS = env_int("CALENDAR_HORIZON_DAYS", 90)
REMINDER_DAYS_AHEAD = env_int("REMINDER_DAYS_AHEAD", 7)

# Late payment of tax: a monthly penalty at 14% per annum for each month or part of a month
# (Corporate Tax: Cabinet Decision No. 75 of 2023; VAT: Cabinet Decision No. 129 of 2025,
# in force from 14 April 2026). Late CT return: AED 500 a month for 12 months, then AED 1,000.
LATE_PAYMENT_ANNUAL_RATE = Decimal("0.14")
VAT_LATE_PAYMENT_REGIME_FROM = date(2026, 4, 14)
CT_LATE_FILING_MONTHLY_AED = (Decimal("500"), Decimal("1000"))

# UAE e-invoicing phases (Ministerial Decisions No. 243 and 244 of 2025, as amended in 2026).
EINVOICING_PHASES = {
    "large": {"label": "Revenue of AED 50 million or more", "asp_by": date(2026, 10, 30), "live_on": date(2027, 1, 1)},
    "other": {"label": "Revenue below AED 50 million", "asp_by": date(2027, 3, 31), "live_on": date(2027, 7, 1)},
    "government": {"label": "Government entity", "asp_by": date(2027, 3, 31), "live_on": date(2027, 10, 1)},
}
EINVOICING_DELAY_PENALTY_MONTHLY_AED = Decimal("5000")

CREDIT_NOTE_PREFIX = os.getenv("CREDIT_NOTE_PREFIX", "CN")

# Largest export file accepted by the web import page (Admin, new installations only)
IMPORT_MAX_MB = env_int("IMPORT_MAX_MB", 200)

# ---------------------------------------------------------------------------
# Optional error monitoring
# ---------------------------------------------------------------------------
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
if SENTRY_DSN:
    import sentry_sdk

    # Client data must not leave the server inside error reports: no user details, cookies,
    # headers, query strings, request bodies, SQL parameters or local variables.
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        traces_sample_rate=0.0,
        max_request_body_size="never",
        environment=os.getenv("SENTRY_ENVIRONMENT", "production"),
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [],
            "url_query_params": {"mode": "off"},
            "database_query_data": False,
            "stack_frame_variables": False,
        },
    )
