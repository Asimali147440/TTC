import logging

from apps.core.utils import get_client_ip

security_log = logging.getLogger("trackwise.security")


def log_event(request, action, resource_type, resource_id="", description="", user=None):
    """Write one audit-log entry (and a console line for the hosting provider's logs)."""
    from apps.accounts.models import AuditLog

    if user is None and request is not None and getattr(request, "user", None) is not None:
        user = request.user if request.user.is_authenticated else None
    entry = AuditLog.objects.create(
        user=user,
        username=(user.get_username() if user else "")[:150],
        action=action,
        resource_type=resource_type[:60],
        resource_id=str(resource_id or "")[:60],
        description=description or "",
        ip_address=get_client_ip(request) if request is not None else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:255] if request is not None else ""),
    )
    if action in AuditLog.SECURITY_ACTIONS:
        security_log.warning("%s user=%s ip=%s %s", action, entry.username or "-", entry.ip_address, description)
    return entry
