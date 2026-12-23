from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views import View


def healthz(request):
    """Health check for the hosting platform: app and database reachable."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:  # pragma: no cover
        return JsonResponse({"status": "database unavailable"}, status=503)


def error_403(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    return render(request, "errors/500.html", status=500)


def web_manifest(request):
    """Lets staff add Trackwise to a phone or desktop home screen like an app. No offline caching on purpose:
    client data must never be stored on a lost phone."""
    from django.templatetags.static import static

    name = settings.FIRM_NAME or "Trackwise Tax"
    data = {
        "name": name,
        "short_name": (settings.FIRM_SHORT_NAME if getattr(settings, "FIRM_SHORT_NAME", "") else "Trackwise")[:12],
        "description": "UAE VAT and Corporate Tax practice management",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0f172a",
        "theme_color": "#0f172a",
        "icons": [
            {"src": static("icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("icons/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    response = JsonResponse(data, content_type="application/manifest+json")
    response["Cache-Control"] = "public, max-age=86400"
    return response


class SystemImportView(View):
    """Admin only, and only on a new installation: load an export from the Windows (or another) installation."""

    template_name = "core/system_import.html"

    def dispatch(self, request, *args, **kwargs):
        from apps.core.permissions import can, deny

        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        if not can(request.user, "manage_users"):
            deny(request, "System import needs the Admin role")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        from apps.core.transfer import site_is_empty

        return render(request, self.template_name, {"empty": site_is_empty(), "max_mb": settings.IMPORT_MAX_MB})

    def post(self, request):
        from django.contrib import messages
        from django.shortcuts import redirect

        from apps.core.transfer import TransferError, import_bundle, site_is_empty

        upload = request.FILES.get("bundle")
        context = {"empty": site_is_empty(), "max_mb": settings.IMPORT_MAX_MB}
        if not context["empty"]:
            messages.error(request, "This server already holds client records, so nothing was imported.")
            return render(request, self.template_name, context)
        if upload is None or request.POST.get("confirm") != "IMPORT":
            messages.error(request, "Choose the export file and type IMPORT to confirm.")
            return render(request, self.template_name, context)
        if upload.size > settings.IMPORT_MAX_MB * 1024 * 1024:
            messages.error(request, f"The file is larger than {settings.IMPORT_MAX_MB} MB. Use the command-line import (HOSTING.md).")
            return render(request, self.template_name, context)
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".zip") as tmp:
            for chunk in upload.chunks():
                tmp.write(chunk)
            tmp.flush()
            try:
                import_bundle(tmp.name)
            except TransferError as exc:
                messages.error(request, str(exc))
                return render(request, self.template_name, context)
        # The import replaced every account and session, so this browser is signed out.
        return redirect(f"{reverse('accounts:login')}?imported=1")
