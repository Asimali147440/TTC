import ipaddress
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

TWO_PLACES = Decimal("0.01")


def money(value):
    """Round an amount to fils (2 decimal places), half up, as the FTA expects."""
    return (Decimal(value or 0)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _valid_ip(value):
    try:
        return str(ipaddress.ip_address(value.strip()))
    except (ValueError, AttributeError):
        return None


def get_client_ip(request):
    """The visitor's IP address, trusting X-Forwarded-For only for known proxies."""
    count = getattr(settings, "TRUSTED_PROXY_COUNT", 0)
    if count > 0:
        forwarded = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(forwarded) >= count:
            ip = _valid_ip(forwarded[-count])
            if ip:
                return ip
    return _valid_ip(request.META.get("REMOTE_ADDR", "")) or None


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Stop spreadsheet apps from running a cell as a formula (CSV injection)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return value  # numbers and dates are written as-is
    text = value
    if text.startswith(FORMULA_PREFIXES):
        return "'" + text
    return text


def add_months(day, months):
    """Same day N months later, clamped to the month's last day (31 Dec + 9 = 30 Sep)."""
    import calendar
    from datetime import date

    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def absolute_url(path, request=None):
    """Full link for emails and calendar feeds (SITE_URL, else the current request's host).
    absolute_url("") is the site root without a trailing slash, so site + "/path/" joins cleanly."""
    path = "/" + path.lstrip("/") if path else ""
    if settings.SITE_URL:
        return settings.SITE_URL.rstrip("/") + path
    if request is not None:
        return request.build_absolute_uri("/").rstrip("/") + path
    return path
