import hashlib
import os
import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.clients.models import Client
from apps.core.validators import validate_document_upload


def private_document_path(instance, filename):
    """Random file name under the client's folder: the stored name reveals nothing and cannot be guessed."""
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"client_vault/{instance.client_id}/{uuid.uuid4().hex}{ext}"


class ClientDocument(models.Model):
    class Category(models.TextChoices):
        TRADE_LICENSE = "Trade License", _("Commercial Trade License (DED / Free Zone)")
        MOA = "MoA / AoA", _("Memorandum & Articles of Association")
        VAT_CERTIFICATE = "VAT Certificate", _("FTA VAT Registration Certificate")
        CT_CERTIFICATE = "CT Certificate", _("Corporate Tax Registration Certificate")
        AUDITED_FINANCIALS = "Audited Financials", _("Audited Financial Statements (P&L & BS)")
        BANK_STATEMENTS = "Bank Statement", _("Corporate Bank Statements")
        TAX_RETURN_RECEIPT = "Filing Receipt", _("EmaraTax Submission Acknowledgment")
        OTHER = "Other", _("Other Compliance Document")

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="documents")
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=40, choices=Category.choices, default=Category.TRADE_LICENSE)
    financial_year = models.CharField(max_length=30, default="FY 2026")
    document_file = models.FileField(upload_to=private_document_path, blank=True, null=True,
                                     validators=[validate_document_upload], max_length=255)
    original_filename = models.CharField(max_length=255, blank=True, editable=False)
    file_size = models.PositiveBigIntegerField(null=True, blank=True, editable=False)
    sha256 = models.CharField(max_length=64, blank=True, editable=False,
                              help_text=_("Fingerprint of the file at upload, to prove it has not changed."))
    description = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Client Document")
        verbose_name_plural = _("Client Documents")
        ordering = ["-uploaded_at"]

    def __str__(self):
        return f"{self.client.legal_name} – {self.title} ({self.category})"

    def fingerprint(self, uploaded):
        digest = hashlib.sha256()
        for chunk in uploaded.chunks():
            digest.update(chunk)
        uploaded.seek(0)
        self.sha256 = digest.hexdigest()
        self.file_size = uploaded.size
        self.original_filename = os.path.basename(uploaded.name)[:255]
