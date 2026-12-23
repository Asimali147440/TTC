from django import forms

from apps.core.permissions import can, visible_clients

from .models import CorporateTaxFiling

MONEY = {"class": "form-control font-monospace", "step": "0.01"}
DATE = {"class": "form-control", "type": "date"}
CHECK = {"class": "form-check-input"}


class CorporateTaxFilingForm(forms.ModelForm):
    class Meta:
        model = CorporateTaxFiling
        fields = [
            "client", "financial_year_label", "period_start", "period_end", "statutory_due_date",
            "total_revenue_aed", "accounting_net_profit_aed", "exempt_income_aed", "non_deductible_expenses_aed",
            "tax_losses_brought_forward_aed", "sbr_relief_elected", "qualifying_free_zone_person",
            "qfzp_non_qualifying_revenue_aed", "qfzp_non_qualifying_income_aed",
            "status", "fta_ack_number", "notes",
        ]
        widgets = {
            "client": forms.Select(attrs={"class": "form-select"}),
            "financial_year_label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. FY 2025 (01 Jan - 31 Dec 2025)"}),
            "period_start": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "period_end": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "statutory_due_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "total_revenue_aed": forms.NumberInput(attrs=MONEY),
            "accounting_net_profit_aed": forms.NumberInput(attrs=MONEY),
            "exempt_income_aed": forms.NumberInput(attrs=MONEY),
            "non_deductible_expenses_aed": forms.NumberInput(attrs=MONEY),
            "tax_losses_brought_forward_aed": forms.NumberInput(attrs={**MONEY, "min": "0"}),
            "sbr_relief_elected": forms.CheckboxInput(attrs=CHECK),
            "qualifying_free_zone_person": forms.CheckboxInput(attrs=CHECK),
            "qfzp_non_qualifying_revenue_aed": forms.NumberInput(attrs={**MONEY, "min": "0"}),
            "qfzp_non_qualifying_income_aed": forms.NumberInput(attrs={**MONEY, "min": "0"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "fta_ack_number": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "FTA acknowledgement number"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user is not None:
            qs = visible_clients(user).exclude(status="Archived")
            if self.instance.pk and self.instance.client_id:
                qs = (qs | visible_clients(user).filter(pk=self.instance.client_id)).distinct()
            self.fields["client"].queryset = qs.order_by("legal_name")
            if not can(user, "approve_returns"):
                allowed = [c for c in CorporateTaxFiling.Status.choices if c[0] not in CorporateTaxFiling.PARTNER_ONLY_STATUSES]
                if self.instance.pk and self.instance.status in CorporateTaxFiling.PARTNER_ONLY_STATUSES:
                    allowed.append((self.instance.status, self.instance.get_status_display()))
                self.fields["status"].choices = allowed

    def clean_status(self):
        status = self.cleaned_data["status"]
        if (self.user is not None and status in CorporateTaxFiling.PARTNER_ONLY_STATUSES
                and not can(self.user, "approve_returns")
                and not (self.instance.pk and self.instance.status == status)):
            raise forms.ValidationError("Only a Tax Partner or Admin can approve or file a return.")
        return status

    def clean(self):
        data = super().clean()
        for name in ("tax_losses_brought_forward_aed", "qfzp_non_qualifying_revenue_aed", "qfzp_non_qualifying_income_aed"):
            if data.get(name) is not None and data[name] < 0:
                self.add_error(name, "Cannot be negative.")
        if data.get("sbr_relief_elected") and data.get("qualifying_free_zone_person"):
            self.add_error("sbr_relief_elected", "A Qualifying Free Zone Person cannot elect Small Business Relief.")
        return data
