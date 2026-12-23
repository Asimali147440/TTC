import hashlib

from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    """Staff user with a practice role. Roles map to capabilities in apps.core.permissions."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", _("Managing Partner / Admin")
        TAX_PARTNER = "TAX_PARTNER", _("Tax Partner (FTA Signatory)")
        CONSULTANT = "CONSULTANT", _("Senior Tax Consultant")
        AUDITOR = "AUDITOR", _("Staff Auditor / Accountant")

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CONSULTANT,
        help_text=_("Designates the user's operational role and authorization level."),
    )
    employee_id = models.CharField(
        max_length=20, unique=True, null=True, blank=True,
        help_text=_("Internal employee identification code (e.g. TTC-101)."),
    )
    phone_number = models.CharField(max_length=20, blank=True, help_text=_("UAE Contact Phone (e.g. +971 50 123 4567)."))
    fta_agent_number = models.CharField(
        max_length=30, blank=True, null=True,
        help_text=_("FTA Registered Tax Agent Number (TAN), if accredited by UAE FTA."),
    )
    is_active_consultant = models.BooleanField(
        default=True, help_text=_("Designates whether this consultant can be assigned client returns.")
    )

    class Meta:
        verbose_name = _("User")
        verbose_name_plural = _("Users")
        ordering = ["-date_joined"]

    def __str__(self):
        full_name = self.get_full_name()
        return f"{full_name or self.username} ({self.get_role_display()})"

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN  # a superuser is always an Admin in the app
        super().save(*args, **kwargs)

    @property
    def effective_role(self):
        return self.Role.ADMIN if self.is_superuser else self.role

    @property
    def is_admin_or_partner(self):
        return self.effective_role in (self.Role.ADMIN, self.Role.TAX_PARTNER)

    @property
    def can_sign_fta_returns(self):
        return self.is_admin_or_partner or bool(self.fta_agent_number)

    @property
    def can_manage_users(self):
        return self.effective_role == self.Role.ADMIN

    @property
    def has_two_factor(self):
        from django_otp import user_has_device

        return user_has_device(self)


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    designation = models.CharField(max_length=100, default="Tax Consultant")
    department = models.CharField(
        max_length=80,
        default="Direct & Indirect Tax",
        choices=[
            ("Direct & Indirect Tax", "Direct & Indirect Tax (VAT & CT)"),
            ("Corporate Tax Advisory", "Corporate Tax Advisory"),
            ("VAT Compliance", "VAT Compliance & EmaraTax"),
            ("Accounting & Bookkeeping", "Accounting & Bookkeeping"),
            ("Operations & Billing", "Operations & Billing"),
        ],
    )
    bio = models.TextField(blank=True, help_text=_("Brief professional summary."))
    email_reminders = models.BooleanField(default=True, help_text=_("Email me a daily list of my upcoming and overdue deadlines."))
    calendar_token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False,
                                      help_text=_("Secret key for my calendar feed. Reset it if the link is shared by mistake."))
    avatar = models.ImageField(upload_to="profiles/avatars/", blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profile of {self.user.username}"


def audit_entry_hash(prev_hash, created_at, user_id, username, action, resource_type, resource_id, description, ip):
    """SHA-256 over the entry and the previous entry's hash: editing any row breaks the chain."""
    payload = "\x1f".join(
        [
            prev_hash or "",
            created_at.isoformat(),
            str(user_id or ""),
            username or "",
            action or "",
            resource_type or "",
            resource_id or "",
            description or "",
            str(ip or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionError("Audit log entries are append-only.")

    def delete(self):
        raise PermissionError("Audit log entries are append-only.")


class AuditChainHead(models.Model):
    """Single row holding the newest entry hash; locking it serialises appends."""

    last_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        verbose_name = _("Audit chain head")


class AuditLog(models.Model):
    """
    Append-only, tamper-evident audit trail. Each entry stores a hash of itself
    and of the previous entry; `manage.py verify_audit_log` re-checks the chain.
    """

    class Action(models.TextChoices):
        LOGIN = "LOGIN", _("User Logged In")
        LOGOUT = "LOGOUT", _("User Logged Out")
        LOGIN_FAILED = "LOGIN_FAILED", _("Failed Login Attempt")
        ACCOUNT_LOCKED = "ACCOUNT_LOCKED", _("Account Locked After Failed Logins")
        SESSION_EXPIRED = "SESSION_EXPIRED", _("Session Expired (Inactivity)")
        PASSWORD_CHANGED = "PASSWORD_CHANGED", _("Password Changed")
        TWO_FACTOR_ENABLED = "TWO_FACTOR_ENABLED", _("Two-Factor Authentication Enabled")
        TWO_FACTOR_FAILED = "TWO_FACTOR_FAILED", _("Two-Factor Code Rejected")
        TWO_FACTOR_RESET = "TWO_FACTOR_RESET", _("Two-Factor Authentication Reset")
        BACKUP_CODES_REGENERATED = "BACKUP_CODES_REGENERATED", _("Backup Codes Regenerated")
        ACCESS_DENIED = "ACCESS_DENIED", _("Access Denied")
        USER_CREATED = "USER_CREATED", _("Staff Account Created")
        USER_UPDATED = "USER_UPDATED", _("Staff Account Updated")
        PROFILE_UPDATED = "PROFILE_UPDATED", _("Own Profile Updated")
        CLIENT_CREATED = "CLIENT_CREATED", _("Client Profile Created")
        CLIENT_UPDATED = "CLIENT_UPDATED", _("Client Profile Updated")
        CLIENT_DELETED = "CLIENT_DELETED", _("Client Profile Deleted")
        CLIENT_ARCHIVED = "CLIENT_ARCHIVED", _("Client Profile Archived")
        CLIENT_RESTORED = "CLIENT_RESTORED", _("Client Profile Restored")
        VAT_RETURN_UPDATED = "VAT_RETURN_UPDATED", _("VAT 201 Return Created or Modified")
        CT_RETURN_UPDATED = "CT_RETURN_UPDATED", _("Corporate Tax Return Created or Modified")
        RETURN_APPROVED = "RETURN_APPROVED", _("Return Approved by Partner")
        RETURN_FILED = "RETURN_FILED", _("Return Marked as Filed")
        RETURN_REOPENED = "RETURN_REOPENED", _("Filed Return Reopened")
        INVOICE_GENERATED = "INVOICE_GENERATED", _("Tax Invoice Generated")
        INVOICE_UPDATED = "INVOICE_UPDATED", _("Tax Invoice Updated")
        INVOICE_CANCELLED = "INVOICE_CANCELLED", _("Tax Invoice Cancelled")
        PAYMENT_RECORDED = "PAYMENT_RECORDED", _("Fee Payment Recorded")
        DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED", _("Client Document Uploaded")
        DOCUMENT_DOWNLOADED = "DOCUMENT_DOWNLOADED", _("Client Document Downloaded")
        DATA_EXPORTED = "DATA_EXPORTED", _("Data Exported")
        INVITATION_SENT = "INVITATION_SENT", _("Staff Invitation Sent")
        PASSWORD_RESET_REQUESTED = "PASSWORD_RESET_REQUESTED", _("Password Reset Requested")
        CALENDAR_FEED_RESET = "CALENDAR_FEED_RESET", _("Calendar Feed Link Reset")
        RETURNS_GENERATED = "RETURNS_GENERATED", _("Upcoming Returns Created")
        VAT_DATA_IMPORTED = "VAT_DATA_IMPORTED", _("VAT Transactions Imported")
        CREDIT_NOTE_ISSUED = "CREDIT_NOTE_ISSUED", _("Tax Credit Note Issued")
        RECURRING_INVOICE_ISSUED = "RECURRING_INVOICE_ISSUED", _("Recurring Invoice Issued")
        SYSTEM_EXPORTED = "SYSTEM_EXPORTED", _("Whole Installation Exported")
        SYSTEM_IMPORTED = "SYSTEM_IMPORTED", _("Whole Installation Imported")

    SECURITY_ACTIONS = {
        "LOGIN_FAILED", "ACCOUNT_LOCKED", "ACCESS_DENIED", "TWO_FACTOR_FAILED",
        "TWO_FACTOR_RESET", "PASSWORD_CHANGED", "DATA_EXPORTED", "RETURN_REOPENED",
        "PASSWORD_RESET_REQUESTED", "CALENDAR_FEED_RESET", "SYSTEM_EXPORTED", "SYSTEM_IMPORTED",
    }

    user = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="audit_logs")
    username = models.CharField(max_length=150, blank=True, help_text=_("Username at the time of the event."))
    action = models.CharField(max_length=40, choices=Action.choices)
    resource_type = models.CharField(max_length=60, help_text=_("e.g. Client, VATReturn, Invoice"))
    resource_id = models.CharField(max_length=60, blank=True)
    description = models.TextField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False, db_index=True)
    prev_hash = models.CharField(max_length=64, blank=True, editable=False)
    entry_hash = models.CharField(max_length=64, blank=True, editable=False)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        verbose_name = _("Audit Log")
        verbose_name_plural = _("Audit Logs")
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["action", "created_at"])]

    def __str__(self):
        who = self.username or (self.user.username if self.user else "System")
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {who} - {self.get_action_display()}"

    def compute_hash(self):
        return audit_entry_hash(
            self.prev_hash, self.created_at, self.user_id, self.username, self.action,
            self.resource_type, self.resource_id, self.description, self.ip_address,
        )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit log entries are append-only.")
        if self.user_id and not self.username:
            self.username = self.user.get_username()
        with transaction.atomic():
            head, _ = AuditChainHead.objects.select_for_update().get_or_create(pk=1)
            self.prev_hash = head.last_hash
            self.entry_hash = self.compute_hash()
            super().save(*args, **kwargs)
            head.last_hash = self.entry_hash
            head.save(update_fields=["last_hash"])

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit log entries are append-only.")
