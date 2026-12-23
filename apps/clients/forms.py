from django import forms

from apps.accounts.models import User
from apps.core.permissions import can
from apps.core.utils import add_months

from .models import PENDING_LICENSE, PENDING_TRN, Client
from .validators import validate_uae_trn

DATE = {"class": "form-control", "type": "date"}


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = [
            "legal_name", "trade_name", "arabic_name",
            "is_trn_pending", "trn", "corporate_tax_trn", "trade_license_no", "licensing_authority",
            "jurisdiction", "emirate", "entity_type", "fy_end_date",
            "is_vat_registered", "vat_effective_date", "vat_filing_frequency", "vat_first_due_date", "vat_next_period_start",
            "vat_scope_of_work",
            "is_corporate_tax_registered", "ct_period_start", "ct_period_end", "ct_statutory_due_date",
            "ct_scope_of_work", "ct_tax_rate", "qualifying_free_zone_person",
            "einvoicing_band", "einvoicing_asp", "einvoicing_asp_appointed_on", "einvoicing_live_on",
            "contact_person", "phone", "email", "physical_address",
            "assigned_consultant", "team", "status", "notes",
        ]
        widgets = {
            "legal_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Al-Bustan Logistics LLC"}),
            "trade_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Trade name if different"}),
            "arabic_name": forms.TextInput(attrs={"class": "form-control", "dir": "rtl", "placeholder": "الاسم باللغة العربية"}),
            "is_trn_pending": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "trn": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "100XXXXXXXXXXXX", "data-format": "trn"}),
            "corporate_tax_trn": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "Corporate Tax TRN or Pending"}),
            "trade_license_no": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "e.g. CN-1049281"}),
            "licensing_authority": forms.Select(attrs={"class": "form-select"}),
            "jurisdiction": forms.Select(attrs={"class": "form-select"}),
            "emirate": forms.Select(attrs={"class": "form-select"}),
            "entity_type": forms.Select(attrs={"class": "form-select"}),
            "fy_end_date": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. December 31"}),
            "is_vat_registered": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "vat_effective_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "vat_filing_frequency": forms.Select(attrs={"class": "form-select"}),
            "vat_first_due_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "vat_next_period_start": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "einvoicing_band": forms.Select(attrs={"class": "form-select"}),
            "einvoicing_asp": forms.TextInput(attrs={"class": "form-control", "placeholder": "Provider name"}),
            "einvoicing_asp_appointed_on": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "einvoicing_live_on": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "vat_scope_of_work": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "e.g. Quarterly VAT 201 preparation and EmaraTax filing"}),
            "is_corporate_tax_registered": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "ct_period_start": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "ct_period_end": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "ct_statutory_due_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "ct_scope_of_work": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "e.g. Annual CT return, SBR election, QFZP assessment"}),
            "ct_tax_rate": forms.Select(attrs={"class": "form-select"}),
            "qualifying_free_zone_person": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "contact_person": forms.TextInput(attrs={"class": "form-control", "placeholder": "Primary authorised officer"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+971 4 000 0000"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "accounts@client.ae"}),
            "physical_address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "assigned_consultant": forms.Select(attrs={"class": "form-select"}),
            "team": forms.SelectMultiple(attrs={"class": "form-select", "size": 4}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Internal notes"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        staff = User.objects.filter(is_active=True, is_active_consultant=True).order_by("first_name", "username")
        self.fields["assigned_consultant"].queryset = staff
        self.fields["team"].queryset = staff
        if user is not None and not can(user, "assign_clients"):
            # Consultants cannot reassign clients or archive them through the edit form.
            self.fields["assigned_consultant"].disabled = True
            self.fields["team"].disabled = True
            self.fields["status"].disabled = True
            if not self.instance.pk:
                self.initial["assigned_consultant"] = user.pk

    def clean_trn(self):
        return (self.cleaned_data.get("trn") or "").replace(" ", "").strip()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        data = super().clean()
        pending = data.get("is_trn_pending")
        trn = data.get("trn") or ""

        if pending:
            data["trn"] = PENDING_TRN
            if not (data.get("corporate_tax_trn") or "").strip():
                data["corporate_tax_trn"] = PENDING_TRN
            if not (data.get("trade_license_no") or "").strip():
                data["trade_license_no"] = PENDING_LICENSE
        else:
            if not trn or trn.lower().startswith("pending"):
                if data.get("is_vat_registered"):
                    self.add_error("trn", "A VAT-registered client needs its 15-digit TRN (or tick 'TRN pending').")
                else:
                    data["trn"] = ""
            else:
                try:
                    validate_uae_trn(trn)
                except forms.ValidationError as exc:
                    self.add_error("trn", exc)

        start, end = data.get("ct_period_start"), data.get("ct_period_end")
        if start and end and end < start:
            self.add_error("ct_period_end", "The period end must be after the start.")
        if end and not data.get("ct_statutory_due_date"):
            data["ct_statutory_due_date"] = add_months(end, 9)

        if data.get("einvoicing_live_on") and not data.get("einvoicing_asp_appointed_on"):
            self.add_error("einvoicing_asp_appointed_on", "Record when the service provider was appointed.")
        if data.get("qualifying_free_zone_person") and data.get("jurisdiction") == Client.Jurisdiction.MAINLAND:
            self.add_error("qualifying_free_zone_person", "Only a free zone entity can be a Qualifying Free Zone Person.")
        return data


# Map between the JSON API's camelCase names and form field names.
API_FIELD_MAP = {
    "legalName": "legal_name", "tradeName": "trade_name", "arabicName": "arabic_name",
    "isTrnPending": "is_trn_pending", "trn": "trn", "corporateTaxTrn": "corporate_tax_trn",
    "tradeLicenseNo": "trade_license_no", "licensingAuthority": "licensing_authority",
    "jurisdiction": "jurisdiction", "emirate": "emirate", "entityType": "entity_type",
    "fyEndMonth": "fy_end_date", "isVatRegistered": "is_vat_registered",
    "vatEffectiveDate": "vat_effective_date", "vatFilingFrequency": "vat_filing_frequency",
    "vatFirstDueDate": "vat_first_due_date", "vatNextPeriodStart": "vat_next_period_start",
    "vatScopeOfWork": "vat_scope_of_work",
    "einvoicingBand": "einvoicing_band", "einvoicingAsp": "einvoicing_asp",
    "einvoicingAspAppointedOn": "einvoicing_asp_appointed_on", "einvoicingLiveOn": "einvoicing_live_on",
    "isCorporateTaxRegistered": "is_corporate_tax_registered", "ctPeriodStart": "ct_period_start",
    "ctPeriodEnd": "ct_period_end", "ctStatutoryDueDate": "ct_statutory_due_date",
    "ctScopeOfWork": "ct_scope_of_work", "ctTaxRate": "ct_tax_rate",
    "qualifyingFreeZonePerson": "qualifying_free_zone_person", "contactPerson": "contact_person",
    "phone": "phone", "email": "email", "physicalAddress": "physical_address",
    "assignedConsultantId": "assigned_consultant", "teamIds": "team", "status": "status", "notes": "notes",
}
