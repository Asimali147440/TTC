from axes.signals import user_locked_out
from django.contrib.auth.signals import user_login_failed
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import AuditLog, User, UserProfile


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, raw=False, **kwargs):
    if created and not raw:  # when loading an export, the profile comes from the export
        UserProfile.objects.get_or_create(user=instance)


@receiver(user_login_failed)
def record_failed_login(sender, credentials, request=None, **kwargs):
    from apps.core.audit import log_event

    attempted = str((credentials or {}).get("username", ""))[:150]
    known = User.objects.filter(username=attempted).first()
    log_event(request, AuditLog.Action.LOGIN_FAILED, "Authentication",
              known.pk if known else "", f"Failed login for '{attempted}'.", user=known)


@receiver(user_locked_out)
def record_lockout(sender, request=None, username=None, ip_address=None, **kwargs):
    from apps.core.audit import log_event

    known = User.objects.filter(username=username).first() if username else None
    log_event(request, AuditLog.Action.ACCOUNT_LOCKED, "Authentication", known.pk if known else "",
              f"Login locked for '{username}' from {ip_address} after repeated failures.", user=known)
