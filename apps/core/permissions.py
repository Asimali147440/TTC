"""
Role-based access control for Trackwise.

One table (CAPABILITIES) says which role may do what. Views use
CapabilityRequiredMixin or can(); querysets use visible_clients() so that a
consultant never sees, even by guessing an id, a client that is not theirs.

| Capability        | Admin | Tax Partner | Consultant | Staff Auditor |
|-------------------|-------|-------------|------------|---------------|
| view_all_clients  | yes   | yes         | -          | -             |
| edit_clients      | yes   | yes         | yes        | -             |
| assign_clients    | yes   | yes         | -          | -             |
| archive_clients   | yes   | yes         | -          | -             |
| delete_clients    | yes   | -           | -          | -             |
| prepare_returns   | yes   | yes         | yes        | yes           |
| approve_returns   | yes   | yes         | -          | -             |
| reopen_returns    | yes   | -           | -          | -             |
| manage_billing    | yes   | yes         | yes        | -             |
| cancel_invoices   | yes   | yes         | -          | -             |
| issue_credit_notes| yes   | yes         | -          | -             |
| upload_documents  | yes   | yes         | yes        | yes           |
| export_data       | yes   | yes         | -          | -             |
| manage_users      | yes   | -           | -          | -             |
| view_audit_log    | yes   | -           | -          | -             |
"""
from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied

ADMIN = "ADMIN"
TAX_PARTNER = "TAX_PARTNER"
CONSULTANT = "CONSULTANT"
AUDITOR = "AUDITOR"

CAPABILITIES = {
    "view_all_clients": {ADMIN, TAX_PARTNER},
    "edit_clients": {ADMIN, TAX_PARTNER, CONSULTANT},
    "assign_clients": {ADMIN, TAX_PARTNER},
    "archive_clients": {ADMIN, TAX_PARTNER},
    "delete_clients": {ADMIN},
    "prepare_returns": {ADMIN, TAX_PARTNER, CONSULTANT, AUDITOR},
    "approve_returns": {ADMIN, TAX_PARTNER},
    "reopen_returns": {ADMIN},
    "manage_billing": {ADMIN, TAX_PARTNER, CONSULTANT},
    "cancel_invoices": {ADMIN, TAX_PARTNER},
    "issue_credit_notes": {ADMIN, TAX_PARTNER},
    "upload_documents": {ADMIN, TAX_PARTNER, CONSULTANT, AUDITOR},
    "export_data": {ADMIN, TAX_PARTNER},
    "manage_users": {ADMIN},
    "view_audit_log": {ADMIN},
}


def role_of(user):
    if not getattr(user, "is_authenticated", False):
        return None
    if user.is_superuser:
        return ADMIN
    return getattr(user, "role", None)


def can(user, capability):
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability: {capability}")
    return bool(user and user.is_authenticated and user.is_active and role_of(user) in CAPABILITIES[capability])


def requires_two_factor(user):
    return role_of(user) in set(settings.TWO_FACTOR_REQUIRED_ROLES)


def visible_clients(user):
    """Clients this user may see. Admins and partners see all; others see their own."""
    from apps.clients.models import Client

    if not getattr(user, "is_authenticated", False):
        return Client.objects.none()
    if can(user, "view_all_clients") or not settings.RESTRICT_CLIENT_ACCESS_TO_ASSIGNED:
        return Client.objects.all()
    from django.db.models import Q

    return Client.objects.filter(Q(assigned_consultant=user) | Q(team=user)).distinct()


def visible_client_ids(user):
    from apps.clients.models import Client

    if not getattr(user, "is_authenticated", False):
        return Client.objects.none().values("pk")
    if can(user, "view_all_clients") or not settings.RESTRICT_CLIENT_ACCESS_TO_ASSIGNED:
        return Client.objects.values("pk")
    from django.db.models import Q

    return Client.objects.filter(Q(assigned_consultant=user) | Q(team=user)).values("pk")


class CapabilityRequiredMixin(LoginRequiredMixin):
    """Require login, then require a capability. Denials are written to the audit log."""

    required_capability = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if self.required_capability and not can(request.user, self.required_capability):
            deny(request, f"Missing capability '{self.required_capability}' for {request.path}")
        return super().dispatch(request, *args, **kwargs)


def deny(request, reason):
    """Record an access-denied event, then raise 403."""
    from apps.core.audit import log_event
    from apps.accounts.models import AuditLog

    log_event(request, AuditLog.Action.ACCESS_DENIED, "Access", description=reason[:500])
    raise PermissionDenied(reason)


class ClientScopedMixin:
    """For views whose model has a `client` FK: restrict objects to visible clients."""

    def get_queryset(self):
        return super().get_queryset().filter(client__in=visible_client_ids(self.request.user))
