from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords

from .validators import validate_uae_trn

PENDING_TRN = "Pending FTA Registration"
PENDING_LICENSE = "Pending Issuance"


class Client(models.Model):
    """UAE client entity: trade licence, TRNs, jurisdiction and compliance profile."""

    class Jurisdiction(models.TextChoices):
        MAINLAND = "Mainland", _("Mainland (DED)")
        FREE_ZONE = "Free Zone", _("Free Zone (Standard)")
        DESIGNATED_FREE_ZONE = "Designated Free Zone", _("Designated Free Zone (VAT Fenced)")
        OFFSHORE = "Offshore", _("Offshore Entity")

    class Emirate(models.TextChoices):
        DUBAI = "Dubai", _("Dubai")
        ABU_DHABI = "Abu Dhabi", _("Abu Dhabi")
        SHARJAH = "Sharjah", _("Sharjah")
        AJMAN = "Ajman", _("Ajman")
        RAS_AL_KHAIMAH = "Ras Al Khaimah", _("Ras Al Khaimah")
        FUJAIRAH = "Fujairah", _("Fujairah")
        UMM_AL_QUWAIN = "Umm Al Quwain", _("Umm Al Quwain")

    class LicensingAuthority(models.TextChoices):
        DED_DUBAI = "DED Dubai", _("Department of Economy and Tourism (DED Dubai)")
        DED_ABU_DHABI = "Abu Dhabi DED", _("Abu Dhabi Department of Economic Development")
        DMCC = "DMCC", _("Dubai Multi Commodities Centre (DMCC)")
        DIFC = "DIFC", _("Dubai International Financial Centre (DIFC)")
        ADGM = "ADGM", _("Abu Dhabi Global Market (ADGM)")
        JAFZA = "JAFZA", _("Jebel Ali Free Zone (JAFZA)")
        DAFZA = "DAFZA", _("Dubai Airport Freezone (DAFZA)")
        RAKEZ = "RAKEZ", _("Ras Al Khaimah Economic Zone (RAKEZ)")
        SEDD_SHARJAH = "Sharjah SEDD", _("Sharjah Economic Development Department")
        MEYDAN = "Meydan Free Zone", _("Meydan Free Zone")
        IFZA = "IFZA", _("International Free Zone Authority (IFZA)")
        OTHER = "Other", _("Other Authority")

    class EntityType(models.TextChoices):
        LLC = "LLC", _("Limited Liability Company (LLC)")
        SOLE_ESTABLISHMENT = "Sole Establishment", _("Sole Establishment (Individual)")
        CIVIL_COMPANY = "Civil Company", _("Civil Company / Professional Firm")
        FZE = "FZE", _("Free Zone Establishment (Single Shareholder)")
        FZ_LLC = "FZ-LLC", _("Free Zone Limited Liability Company")
        BRANCH_FOREIGN = "Branch of Foreign Company", _("Branch of Foreign Company")
        BRANCH_MAINLAND = "Branch of Mainland Company", _("Branch of Mainland Company")
        PJSC = "PJSC", _("Public Joint Stock Company")

    class Status(models.TextChoices):
        ACTIVE = "Active", _("Active Client")
        INACTIVE = "Inactive", _("Inactive")
        UNDER_AUDIT = "Under Audit", _("Under FTA Audit")
        ARCHIVED = "Archived", _("Archived (Records Retained)")

    class FilingFrequency(models.TextChoices):
        QUARTERLY = "Quarterly", _("Quarterly (standard FTA tax period)")
        MONTHLY = "Monthly", _("Monthly (assigned by the FTA)")
        OTHER = "Other", _("Other period assigned by the FTA")

    class EInvoicingBand(models.TextChoices):
        UNKNOWN = "", _("Not assessed yet")
        LARGE = "large", _("Revenue AED 50 million or more (Phase 1)")
        OTHER = "other", _("Revenue below AED 50 million (Phase 2)")
        GOVERNMENT = "government", _("Government entity (Phase 3)")
        EXCLUDED = "excluded", _("Out of scope / excluded")

    class CTRateBasis(models.TextChoices):
        STANDARD = "Standard 9%", _("Standard: 0% up to AED 375,000, 9% above")
        SBR = "0% Small Business Relief (SBR)", _("Small Business Relief (revenue up to AED 3M)")
        QFZP = "0% Qualifying Free Zone Person", _("Qualifying Free Zone Person (0% on qualifying income)")

    # Legal identity
    legal_name = models.CharField(max_length=255, help_text=_("Official legal name in English as per licence."))
    trade_name = models.CharField(max_length=255, blank=True, help_text=_("Doing Business As (DBA) trade name."))
    arabic_name = models.CharField(max_length=255, blank=True, help_text=_("Official Arabic trade name."))

    # Tax and commercial registrations
    is_trn_pending = models.BooleanField(
        default=False, help_text=_("Tick if FTA registration is in progress and no TRN has been issued yet.")
    )
    trn = models.CharField(
        max_length=40, blank=True, default=PENDING_TRN, validators=[validate_uae_trn], db_index=True,
        help_text=_("15-digit UAE Tax Registration Number starting with '100'."),
    )
    corporate_tax_trn = models.CharField(
        max_length=40, blank=True, default=PENDING_TRN, help_text=_("Corporate Tax Registration Number issued by FTA.")
    )
    trade_license_no = models.CharField(
        max_length=60, blank=True, default=PENDING_LICENSE, db_index=True,
        help_text=_("Commercial trade licence number issued by the licensing authority."),
    )
    licensing_authority = models.CharField(max_length=50, choices=LicensingAuthority.choices, default=LicensingAuthority.DED_DUBAI)
    jurisdiction = models.CharField(max_length=30, choices=Jurisdiction.choices, default=Jurisdiction.MAINLAND)
    emirate = models.CharField(max_length=25, choices=Emirate.choices, default=Emirate.DUBAI)
    entity_type = models.CharField(max_length=40, choices=EntityType.choices, default=EntityType.LLC)

    # Compliance profile
    fy_end_date = models.CharField(
        max_length=30, default="December 31", help_text=_("Financial year end (e.g. December 31, March 31, June 30).")
    )
    is_vat_registered = models.BooleanField(default=False, help_text=_("Is the client registered for UAE VAT?"))
    vat_effective_date = models.DateField(null=True, blank=True, help_text=_("VAT registration effective date."))
    vat_filing_frequency = models.CharField(
        max_length=50, choices=FilingFrequency.choices, default=FilingFrequency.QUARTERLY, blank=True,
        help_text=_("VAT tax period assigned by the FTA."),
    )
    vat_first_due_date = models.DateField(null=True, blank=True, help_text=_("First VAT return due date."))
    vat_next_period_start = models.DateField(
        null=True, blank=True,
        help_text=_("Start date of the next VAT period. The system creates each VAT return when its period begins."),
    )
    vat_scope_of_work = models.TextField(blank=True, help_text=_("Engagement scope for VAT."))

    is_corporate_tax_registered = models.BooleanField(default=False, help_text=_("Registered for UAE Corporate Tax?"))
    ct_period_start = models.DateField(null=True, blank=True, help_text=_("First Corporate Tax period start date."))
    ct_period_end = models.DateField(null=True, blank=True, help_text=_("First Corporate Tax period end date."))
    ct_statutory_due_date = models.DateField(
        null=True, blank=True, help_text=_("Corporate Tax return due date (9 months after period end; filled automatically).")
    )
    ct_scope_of_work = models.TextField(blank=True, help_text=_("Engagement scope for Corporate Tax."))
    ct_tax_rate = models.CharField(
        max_length=50, choices=CTRateBasis.choices, default=CTRateBasis.STANDARD, blank=True,
        help_text=_("Expected Corporate Tax basis (confirmed in each filing)."),
    )
    qualifying_free_zone_person = models.BooleanField(
        default=False, help_text=_("Expected to meet the Qualifying Free Zone Person conditions.")
    )

    # UAE e-invoicing readiness
    einvoicing_band = models.CharField(max_length=20, choices=EInvoicingBand.choices, blank=True, default="",
                                       help_text=_("Decides the client's e-invoicing deadlines."))
    einvoicing_asp = models.CharField(max_length=120, blank=True, help_text=_("Accredited Service Provider chosen."))
    einvoicing_asp_appointed_on = models.DateField(null=True, blank=True)
    einvoicing_live_on = models.DateField(null=True, blank=True, help_text=_("Date the client started issuing e-invoices."))

    # Primary contact
    contact_person = models.CharField(max_length=150)
    phone = models.CharField(max_length=30)
    email = models.EmailField()
    physical_address = models.TextField(help_text=_("Office or warehouse unit, building and area in the UAE."))

    # Practice assignment
    assigned_consultant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_clients"
    )
    team = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="team_clients",
        help_text=_("Other staff who may see and work on this client."),
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords(excluded_fields=["updated_at"])

    class Meta:
        verbose_name = _("Client")
        verbose_name_plural = _("Clients")
        ordering = ["legal_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["trn"],
                condition=~Q(trn="") & ~Q(trn__istartswith="pending"),
                name="unique_client_trn_when_issued",
                violation_error_message="Another client already has this TRN.",
            )
        ]

    def __str__(self):
        return f"{self.legal_name} (TRN: {self.trn})"

    def get_absolute_url(self):
        return reverse("clients:detail", kwargs={"pk": self.pk})

    @property
    def has_valid_trn(self):
        import re

        return bool(re.fullmatch(r"100\d{12}", (self.trn or "").replace(" ", "")))

    @property
    def financial_records_summary(self):
        """Counts of statutory records. Uses annotations when the queryset provides them."""
        counts = {
            "vat_count": getattr(self, "vat_count", None),
            "ct_count": getattr(self, "ct_count", None),
            "invoice_count": getattr(self, "invoice_count", None),
            "payment_count": getattr(self, "payment_count", None),
            "document_count": getattr(self, "document_count", None),
        }
        related = {
            "vat_count": "vat_returns", "ct_count": "corporate_tax_filings", "invoice_count": "invoices",
            "payment_count": "payments", "document_count": "documents",
        }
        for key, value in counts.items():
            if value is None:
                counts[key] = getattr(self, related[key]).count()
        counts["total_financial_records"] = sum(counts.values())
        return counts

    @property
    def has_financial_records(self):
        """Any VAT return, CT filing, invoice, payment or document blocks permanent deletion."""
        return self.financial_records_summary["total_financial_records"] > 0

    def archive(self):
        self.status = self.Status.ARCHIVED
        self.save(update_fields=["status", "updated_at"])

    def restore(self):
        self.status = self.Status.ACTIVE
        self.save(update_fields=["status", "updated_at"])


def annotate_record_counts(queryset):
    """Add record counts in one query instead of five per client."""
    from django.db.models import Count, IntegerField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    def count_of(model_path, fk="client"):
        from django.apps import apps

        model = apps.get_model(model_path)
        sub = (
            model.objects.filter(**{fk: OuterRef("pk")})
            .order_by()
            .values(fk)
            .annotate(n=Count("pk"))
            .values("n")
        )
        return Coalesce(Subquery(sub, output_field=IntegerField()), 0)

    return queryset.annotate(
        vat_count=count_of("vat.VAT201Return"),
        ct_count=count_of("corporatetax.CorporateTaxFiling"),
        invoice_count=count_of("billing.Invoice"),
        payment_count=count_of("billing.PaymentReceipt"),
        document_count=count_of("documents.ClientDocument"),
    )


class ClientContact(models.Model):
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=30)
    email = models.EmailField()
    is_primary = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} - {self.client.legal_name}"
