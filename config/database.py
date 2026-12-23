"""Turns DATABASE_URL (for example the connection string Supabase shows) into Django settings."""
import re
from urllib.parse import parse_qs, quote, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

# Supabase shows the string with [YOUR-PASSWORD] where the database password belongs.
PASSWORD_PLACEHOLDER = re.compile(r"\[YOUR[^\]@]*PASSWORD\]", re.IGNORECASE)
TRANSACTION_POOLER_PORT = 6543


def database_from_url(database_url, password="", conn_max_age=60):
    """`password` (SUPABASE_DB_PASSWORD) wins over one inside the URL and needs no special encoding."""
    database_url = database_url.strip()
    if not database_url.startswith(("postgresql://", "postgres://")):
        raise ImproperlyConfigured(
            "DATABASE_URL must start with postgresql:// . In Supabase, use the connection string from the Connect "
            "button, not the project URL (https://...) or an API key."
        )
    if PASSWORD_PLACEHOLDER.search(database_url):
        if not password:
            raise ImproperlyConfigured("Paste your Supabase database password after SUPABASE_DB_PASSWORD= in .env.")
        database_url = PASSWORD_PLACEHOLDER.sub(lambda _: quote(password, safe=""), database_url)

    url = urlparse(database_url)
    query = parse_qs(url.query)
    options = {}
    if "sslmode" in query:
        options["sslmode"] = query["sslmode"][0]
    elif url.hostname and url.hostname not in ("localhost", "127.0.0.1"):
        options["sslmode"] = "require"
    port = url.port or 5432
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(url.path.lstrip("/")),
        "USER": unquote(url.username or ""),
        "PASSWORD": password or unquote(url.password or ""),
        "HOST": url.hostname or "localhost",
        "PORT": port,
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": True,
        # A transaction pooler hands each transaction a different connection.
        "DISABLE_SERVER_SIDE_CURSORS": port == TRANSACTION_POOLER_PORT,
        "OPTIONS": options,
    }
