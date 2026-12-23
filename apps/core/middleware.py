import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode


class SecurityHeadersMiddleware:
    """Content-Security-Policy, Permissions-Policy and no caching of private pages."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.CONTENT_SECURITY_POLICY and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = settings.CONTENT_SECURITY_POLICY
        response.setdefault("Permissions-Policy", settings.PERMISSIONS_POLICY)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not request.path.startswith(settings.STATIC_URL):
            response["Cache-Control"] = "no-store, private"
            response["Pragma"] = "no-cache"
        return response


def _is_api(request):
    return request.path.startswith("/clients/api/")


class SessionIdleTimeoutMiddleware:
    """Log a user out after SESSION_IDLE_TIMEOUT seconds without a request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = int(time.time())
            last = request.session.get("last_activity")
            if last and now - last > settings.SESSION_IDLE_TIMEOUT:
                from apps.accounts.models import AuditLog
                from apps.core.audit import log_event

                log_event(request, AuditLog.Action.SESSION_EXPIRED, "Authentication",
                          description="Logged out after inactivity.")
                logout(request)
                if _is_api(request):
                    return JsonResponse({"success": False, "error": "Session expired."}, status=401)
                messages.info(request, "You were logged out after a period of inactivity.")
                return redirect(f"{reverse('accounts:login')}?{urlencode({'next': request.get_full_path()})}")
            if not last or now - last > 60:
                request.session["last_activity"] = now
        return self.get_response(request)


class TwoFactorEnforcementMiddleware:
    """
    After the password step, users with an authenticator must enter a code, and
    users whose role requires two-factor must set one up before doing anything else.
    """

    EXEMPT_URL_NAMES = {
        "accounts:login", "accounts:logout", "accounts:two_factor_verify",
        "accounts:two_factor_setup", "accounts:two_factor_backup_codes", "core:healthz",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and not user.is_verified() and not self._exempt(request):
            from django_otp import user_has_device

            from apps.core.permissions import requires_two_factor

            if user_has_device(user):
                target = "accounts:two_factor_verify"
            elif requires_two_factor(user):
                target = "accounts:two_factor_setup"
            else:
                target = None
            if target:
                if _is_api(request):
                    return JsonResponse({"success": False, "error": "Two-factor verification required."}, status=401)
                return redirect(f"{reverse(target)}?{urlencode({'next': request.get_full_path()})}")
        return self.get_response(request)

    def _exempt(self, request):
        if request.path.startswith(settings.STATIC_URL):
            return True
        match = getattr(request, "resolver_match", None)
        if match is None:
            from django.urls import Resolver404, resolve

            try:
                match = resolve(request.path_info)
            except Resolver404:
                return True
        return match.view_name in self.EXEMPT_URL_NAMES
