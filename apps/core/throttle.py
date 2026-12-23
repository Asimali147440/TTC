import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse

from apps.core.utils import get_client_ip


def rate_limited(request, scope="api"):
    """Fixed one-minute window per user (or IP). Returns True when over the limit."""
    limit = settings.API_RATE_LIMIT_PER_MINUTE
    who = f"u{request.user.pk}" if request.user.is_authenticated else f"ip{get_client_ip(request)}"
    key = f"rl:{scope}:{who}:{int(time.time() // 60)}"
    cache.add(key, 0, timeout=70)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=70)
        count = 1
    return count > limit


def api_rate_limit(view_method):
    @wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        if rate_limited(request):
            response = JsonResponse({"success": False, "error": "Too many requests. Try again in a minute."}, status=429)
            response["Retry-After"] = "60"
            return response
        return view_method(self, request, *args, **kwargs)

    return wrapper
