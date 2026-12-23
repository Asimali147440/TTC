"""Docker health check: ask the app's /healthz/ the way Caddy would (same Host header, HTTPS forwarded)."""
import os
import sys
import urllib.request
from urllib.parse import urlsplit

host = urlsplit(os.getenv("SITE_URL", "")).netloc or "localhost"
request = urllib.request.Request("http://127.0.0.1:8000/healthz/", headers={"Host": host, "X-Forwarded-Proto": "https"})
try:
    with urllib.request.urlopen(request, timeout=4) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception:
    sys.exit(1)
