"""
URL configuration for Trackwise Tax Consultant UAE.

Uploaded documents are deliberately NOT served here: they are private and are
streamed only by documents:download after a login and permission check.
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from apps.core import views as core_views

admin.site.site_header = "Trackwise Tax Consultant UAE – Administration"
admin.site.site_title = "Trackwise Admin"

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("", RedirectView.as_view(pattern_name="reports:dashboard", permanent=False), name="home"),
    path("healthz/", include("apps.core.urls", namespace="core")),
    path("manifest.webmanifest", core_views.web_manifest, name="web_manifest"),
    path("setup/import/", core_views.SystemImportView.as_view(), name="system_import"),
    path("accounts/", include("apps.accounts.urls", namespace="accounts")),
    path("dashboard/", include("apps.reports.urls", namespace="reports")),
    path("clients/", include("apps.clients.urls", namespace="clients")),
    path("vat/", include("apps.vat.urls", namespace="vat")),
    path("corporate-tax/", include("apps.corporatetax.urls", namespace="corporatetax")),
    path("billing/", include("apps.billing.urls", namespace="billing")),
    path("documents/", include("apps.documents.urls", namespace="documents")),
    path("compliance/", include("apps.compliance.urls", namespace="compliance")),
]

handler403 = "apps.core.views.error_403"
handler404 = "apps.core.views.error_404"
handler500 = "apps.core.views.error_500"
