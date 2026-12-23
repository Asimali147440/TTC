from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from simple_history.models import HistoricalRecords

from apps.clients.models import Client
from apps.core.utils import money

AED = dict(max_digits=15, decimal_places=2, default=Decimal("0.00"))

# Box 1 of the VAT 201 return is split by emirate (1a–1g), in the FTA's order.
EMIRATE_BOXES = [
    ("1a", "Abu Dhabi", "box1_abu_dhabi_aed"),
    ("1b", "Dubai", "box1_dubai_aed"),
    ("1c", "Sharjah", "box1_sharjah_aed"),
    ("1d", "Ajman", "box1_ajman_aed"),
    ("1e", "Umm Al Quwain", "box1_umm_al_quwain_aed"),
    ("1f", "Ras Al Khaimah", "box1_ras_al_khaimah_aed"),
    ("1g", "Fujairah", "box1_fujairah_aed"),
]
EMIRATE_FIELD = {name: field for _, name, field in EMIRATE_BOXES}


class VAT201Return(models.Model):
    """UAE VAT 201 return (Federal Decree-Law No. 8 of 2017). All tax figures are calculated on save."""

    class ReturnFrequency(models.TextChoices):
        QUARTERLY = "Quarterly", _("Quarterly Return (Assigned by FTA)")
        MONTHLY = "Monthly", _("Monthly Return (Assigned by FTA)")

    class Status(models.TextChoices):
        PENDING = "Pending", _("Pending Client Data")
        DATA_COLLECTED = "Data Collected", _("Invoices & Books Collected")
        DRAFT_PREPARED = "Draft Prepared", _("Draft 201 Computation Ready")
        PARTNER_APPROVED = "Partner Approved", _("Approved by Tax Partner")
        FILED_EMARATAX = "Filed (EmaraTax)", _("Successfully Filed on EmaraTax")
        LATE_FILED = "Late Filed", _("Late Filed (Subject to FTA Penalty)")

    PARTNER_ONLY_STATUSES = {Status.PARTNER_APPROVED, Status.FILED_EMARATAX, Status.LATE_FILED}
    FILED_STATUSES = {Status.FILED_EMARATAX, Status.LATE_FILED}

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="vat_returns")
    tax_period = models.CharField(max_length=80, help_text=_("e.g. Q3 2026 (01 Jul 2026 - 30 Sep 2026)"))
    period_start = models.DateField()
    period_end = models.DateField()
    due_date = models.DateField(blank=True, help_text=_("Return and payment due within 28 days of the period end (filled automatically)."))
    return_frequency = models.CharField(max_length=20, choices=ReturnFrequency.choices, default=ReturnFrequency.QUARTERLY)

    # Outputs – Box 1 by emirate
    box1_abu_dhabi_aed = models.DecimalField(**AED, verbose_name=_("1a Abu Dhabi"))
    box1_dubai_aed = models.DecimalField(**AED, verbose_name=_("1b Dubai"))
    box1_sharjah_aed = models.DecimalField(**AED, verbose_name=_("1c Sharjah"))
    box1_ajman_aed = models.DecimalField(**AED, verbose_name=_("1d Ajman"))
    box1_umm_al_quwain_aed = models.DecimalField(**AED, verbose_name=_("1e Umm Al Quwain"))
    box1_ras_al_khaimah_aed = models.DecimalField(**AED, verbose_name=_("1f Ras Al Khaimah"))
    box1_fujairah_aed = models.DecimalField(**AED, verbose_name=_("1g Fujairah"))
    standard_rated_supplies_aed = models.DecimalField(**AED, editable=False,
                                                      help_text=_("Total standard-rated supplies (sum of Box 1a–1g)."))
    standard_rated_vat_aed = models.DecimalField(**AED, editable=False, help_text=_("5% of standard-rated supplies (calculated)."))
    reverse_charge_supplies_aed = models.DecimalField(**AED,
                                                      help_text=_("Supplies subject to the reverse charge (Box 3)."))
    reverse_charge_vat_aed = models.DecimalField(**AED, editable=False)
    tourist_refunds_aed = models.DecimalField(**AED, help_text=_("Supplies refunded to tourists under the Tax Refunds for Tourists Scheme (Box 2)."))
    tourist_refunds_vat_aed = models.DecimalField(**AED, editable=False)
    zero_rated_supplies_aed = models.DecimalField(**AED, help_text=_("Zero-rated supplies (Box 4)."))
    exempt_supplies_aed = models.DecimalField(**AED, help_text=_("Exempt supplies (Box 5)."))
    imports_aed = models.DecimalField(**AED, help_text=_("Goods imported into the UAE (Box 6)."))
    imports_vat_aed = models.DecimalField(**AED, editable=False)
    import_adjustments_aed = models.DecimalField(**AED, help_text=_("Adjustments to goods imported into the UAE, plus or minus (Box 7)."))
    import_adjustments_vat_aed = models.DecimalField(**AED, editable=False)
    total_output_vat_aed = models.DecimalField(**AED, editable=False)

    # Inputs
    standard_rated_expenses_aed = models.DecimalField(**AED, help_text=_("Standard-rated expenses (Box 9)."))
    recoverable_input_vat_aed = models.DecimalField(**AED,
                                                    help_text=_("Recoverable VAT on standard-rated expenses (Box 9)."))
    reverse_charge_recoverable_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("100.00"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text=_("Share of reverse-charge and import VAT recoverable as input tax (Box 10). 100% for a fully taxable business."),
    )
    reverse_charge_input_vat_aed = models.DecimalField(**AED, editable=False)
    total_input_vat_aed = models.DecimalField(**AED, editable=False)

    net_vat_due_aed = models.DecimalField(
        **{**AED, "editable": False},
        help_text=_("Output VAT minus recoverable input VAT. Positive = payable, negative = refundable."),
    )

    # Workflow
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.PENDING)
    emara_tax_arn = models.CharField(max_length=40, blank=True, help_text=_("EmaraTax reference once submitted."))
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="prepared_vat_returns", editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="approved_vat_returns", editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    filed_at = models.DateTimeField(null=True, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords(excluded_fields=["updated_at"])

    class Meta:
        verbose_name = _("VAT 201 Return")
        verbose_name_plural = _("VAT 201 Returns")
        ordering = ["due_date", "client__legal_name"]

    def __str__(self):
        return f"{self.client.legal_name} – {self.tax_period} ({self.status})"

    @property
    def is_filed(self):
        return self.status in self.FILED_STATUSES

    def clean(self):
        if self.period_start and self.period_end and self.period_end < self.period_start:
            raise ValidationError({"period_end": "The period end must be after the start."})
        if self.status in self.FILED_STATUSES and not self.emara_tax_arn.strip():
            raise ValidationError({"emara_tax_arn": "Enter the EmaraTax reference before marking the return as filed."})
        if self.client_id and self.period_start and self.period_end:
            overlap = VAT201Return.objects.filter(
                client_id=self.client_id, period_start__lte=self.period_end, period_end__gte=self.period_start
            ).exclude(pk=self.pk)
            if overlap.exists():
                raise ValidationError("This client already has a VAT return overlapping these dates.")

    @property
    def emirate_lines(self):
        """[(box, emirate, amount, vat)] for Box 1a–1g."""
        rate = settings.VAT_STANDARD_RATE
        return [(box, name, getattr(self, field), money(getattr(self, field) * rate)) for box, name, field in EMIRATE_BOXES]

    def calculate(self):
        rate = settings.VAT_STANDARD_RATE
        lines = self.emirate_lines
        self.standard_rated_supplies_aed = money(sum((amount for _, _, amount, _ in lines), Decimal("0")))
        self.standard_rated_vat_aed = money(sum((vat for _, _, _, vat in lines), Decimal("0")))
        self.tourist_refunds_vat_aed = -money(self.tourist_refunds_aed * rate)
        self.reverse_charge_vat_aed = money(self.reverse_charge_supplies_aed * rate)
        self.imports_vat_aed = money(self.imports_aed * rate)
        self.import_adjustments_vat_aed = money(self.import_adjustments_aed * rate)
        self.total_output_vat_aed = (self.standard_rated_vat_aed + self.tourist_refunds_vat_aed + self.reverse_charge_vat_aed
                                     + self.imports_vat_aed + self.import_adjustments_vat_aed)
        self_assessed = self.reverse_charge_vat_aed + self.imports_vat_aed + self.import_adjustments_vat_aed
        self.reverse_charge_input_vat_aed = money(self_assessed * self.reverse_charge_recoverable_percent / 100)
        self.total_input_vat_aed = money(self.recoverable_input_vat_aed) + self.reverse_charge_input_vat_aed
        self.net_vat_due_aed = self.total_output_vat_aed - self.total_input_vat_aed
        if self.period_end and not self.due_date:
            self.due_date = self.period_end + timedelta(days=settings.VAT_RETURN_DUE_DAYS)

    def save(self, *args, **kwargs):
        self.calculate()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("vat:detail", kwargs={"pk": self.pk})


class VATImportBatch(models.Model):
    """A sales/purchase register imported into a VAT return (kept as evidence of where the figures came from)."""

    vat_return = models.ForeignKey(VAT201Return, on_delete=models.PROTECT, related_name="imports")
    filename = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    rows = models.PositiveIntegerField()
    totals = models.JSONField(default=dict)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-imported_at"]

    def __str__(self):
        return f"{self.filename} → {self.vat_return}"
