"""Checks the Supabase API values from .env and explains mistakes in plain words."""
import base64
import json
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured


def _legacy_role(key):
    try:
        payload = key.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("role")
    except (IndexError, ValueError, AttributeError):
        return None


def read_supabase_keys(url, secret_key):
    """Returns (url, secret_key), or ("", "") when both are blank and documents stay in the media folder."""
    url, secret_key = url.strip().rstrip("/"), secret_key.strip()
    if not url and not secret_key:
        return "", ""
    if not url or not secret_key:
        raise ImproperlyConfigured("Fill in both SUPABASE_URL and SUPABASE_SECRET_KEY in .env, or leave both blank.")
    parts = urlparse(url)
    local = parts.hostname in ("localhost", "127.0.0.1")
    if not parts.hostname or not (parts.scheme == "https" or (local and parts.scheme == "http")) or parts.path:
        raise ImproperlyConfigured("SUPABASE_URL must look like https://abcdefgh.supabase.co with nothing after it.")
    if not secret_key.startswith("sb_secret_") and _legacy_role(secret_key) != "service_role":
        raise ImproperlyConfigured(
            "SUPABASE_SECRET_KEY must be the Secret key (it starts with sb_secret_), not the Publishable or anon key. "
            "Find it in Supabase > Settings > API Keys."
        )
    return url, secret_key
