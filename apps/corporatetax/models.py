from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from apps.clients.models import Client
from apps.core.utils import add_months

from . import engine

AED = dict(max_digits=15, decimal_places=2, default=Decimal("0.00"))


class CorporateTaxFiling(models.Model):
    """UAE Corporate Tax return (Federal Decree-Law No. 47 of 2022). Tax is computed by engine.compute()."""

    class Status(models.TextChoices):
        PENDING_BOOKS = "Pending Books", _("Pending Final Financials")
        AUDIT_ADJUSTMENTS = "Tax Audit / Adjustments", _("Tax Adjustments in Progress")
        DRAFT_COMPUTATION = "Draft CT Computation", _("Draft CT Computation Ready")
        PARTNER_REVIEW = "Partner Review", _("Approved by Tax Partner")
        FILED_FTA = "Filed & Paid", _("Filed on FTA EmaraTax")

    PARTNER_ONLY_STATUSES = {Status.PARTNER_REVIEW, Status.FILED_FTA}
    FILED_STATUSES = {Status.FILED_FTA}

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="corporate_tax_filings")
    financial_year_label = models.CharField(max_length=80, help_text=_("e.g. FY 2025 (01 Jan 2025 - 31 Dec 2025)"))
    period_start = models.DateField()
    period_end = models.DateField()
    statutory_due_date = models.DateField(blank=True, help_text=_("9 months after the period end (filled automatically)."))

    # Figures entered by the consultant
    total_revenue_aed = models.DecimalField(**AED, help_text=_("Total revenue for the period (for the SBR and QFZP tests)."))
    accounting_net_profit_aed = models.DecimalField(**AED, help_text=_("Accounting net profit or loss per the financial statements."))
    exempt_income_aed = models.DecimalField(**AED, help_text=_("Exempt income (e.g. qualifying dividends and participation gains)."))
    non_deductible_expenses_aed = models.DecimalField(**AED, help_text=_("Non-deductible expenses (e.g. 50% of entertainment, fines)."))
    tax_losses_brought_forward_aed = models.DecimalField(**AED, help_text=_("Unused tax losses from earlier periods."))

    sbr_relief_elected = models.BooleanField(default=False, help_text=_("Elect Small Business Relief (revenue up to AED 3 million)."))
    qualifying_free_zone_person = models.BooleanField(default=False, help_text=_("Qualifying Free Zone Person for this period."))
    qfzp_non_qualifying_revenue_aed = models.DecimalField(**AED, help_text=_("Non-qualifying revenue (for the de minimis test)."))
    qfzp_non_qualifying_income_aed = models.DecimalField(**AED, help_text=_("Taxable income that is not qualifying income (taxed at 9%)."))

    # Calculated
    taxable_income_aed = models.DecimalField(**AED, editable=False, help_text=_("Adjusted taxable income before losses."))
    tax_losses_utilised_aed = models.DecimalField(**AED, editable=False)
    taxable_income_after_losses_aed = models.DecimalField(**AED, editable=False)
    statutory_threshold_deduction_aed = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("375000.00"), editable=False)
    tax_liability_aed = models.DecimalField(**AED, editable=False, help_text=_("Corporate Tax payable in AED."))
    tax_losses_carried_forward_aed = models.DecimalField(**AED, editable=False)
    tax_regime_applied = models.CharField(max_length=60, blank=True, editable=False)
    qfzp_de_minimis_met = models.BooleanField(null=True, blank=True, editable=False)
    computation_notes = models.TextField(blank=True, editable=False)

    # Workflow
    status = models.CharField(max_length=35, choices=Status.choices, default=Status.PENDING_BOOKS)
    fta_ack_number = models.CharField(max_length=50, blank=True, help_text=_("FTA Corporate Tax acknowledgement number."))
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="prepared_ct_filings", editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="approved_ct_filings", editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    filed_at = models.DateTimeField(null=True, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords(excluded_fields=["updated_at"])

    class Meta:
        verbose_name = _("Corporate Tax Filing")
        verbose_name_plural = _("Corporate Tax Filings")
        ordering = ["statutory_due_date", "client__legal_name"]

    def __str__(self):
        return f"{self.client.legal_name} – {self.financial_year_label} ({self.status})"

    def get_absolute_url(self):
        return reverse("corporatetax:detail", kwargs={"pk": self.pk})

    @property
    def is_filed(self):
        return self.status in self.FILED_STATUSES

    def prior_revenues(self):
        if not (self.client_id and self.period_start):
            return []
        return list(
            CorporateTaxFiling.objects.filter(client_id=self.client_id, period_end__lt=self.period_start)
            .exclude(pk=self.pk)
            .values_list("total_revenue_aed", flat=True)
        )

    def engine_inputs(self):
        return engine.CTInputs(
            period_start=self.period_start,
            period_end=self.period_end,
            accounting_net_profit=self.accounting_net_profit_aed,
            exempt_income=self.exempt_income_aed,
            non_deductible_expenses=self.non_deductible_expenses_aed,
            total_revenue=self.total_revenue_aed,
            sbr_elected=self.sbr_relief_elected,
            qfzp=self.qualifying_free_zone_person,
            qfzp_non_qualifying_revenue=self.qfzp_non_qualifying_revenue_aed,
            qfzp_non_qualifying_income=self.qfzp_non_qualifying_income_aed,
            losses_brought_forward=self.tax_losses_brought_forward_aed,
            prior_period_revenues=self.prior_revenues(),
        )

    def clean(self):
        errors = {}
        if self.period_start and self.period_end and self.period_end < self.period_start:
            errors["period_end"] = "The period end must be after the start."
        if self.sbr_relief_elected and self.period_start and self.period_end:
            reasons = engine.sbr_ineligibility_reasons(self.engine_inputs())
            if reasons:
                errors["sbr_relief_elected"] = reasons
        if self.qualifying_free_zone_person and self.client_id and self.client.jurisdiction == Client.Jurisdiction.MAINLAND:
            errors["qualifying_free_zone_person"] = "A mainland entity cannot be a Qualifying Free Zone Person."
        if self.status in self.FILED_STATUSES and not (self.fta_ack_number or "").strip():
            errors["fta_ack_number"] = "Enter the FTA acknowledgement number before marking the return as filed."
        if errors:
            raise ValidationError(errors)

    def calculate(self):
        if self.period_end and not self.statutory_due_date:
            self.statutory_due_date = add_months(self.period_end, settings.CT_RETURN_DUE_MONTHS)
        result = engine.compute(self.engine_inputs())
        self.taxable_income_aed = result.taxable_income
        self.tax_losses_utilised_aed = result.losses_utilised
        self.taxable_income_after_losses_aed = result.taxable_income_after_losses
        self.statutory_threshold_deduction_aed = result.threshold_applied
        self.tax_liability_aed = result.tax_liability
        self.tax_losses_carried_forward_aed = result.losses_carried_forward
        self.tax_regime_applied = result.regime
        self.qfzp_de_minimis_met = result.qfzp_de_minimis_met
        self.computation_notes = "\n".join(result.notes)
        return result

    def save(self, *args, **kwargs):
        self.calculate()
        super().save(*args, **kwargs)
