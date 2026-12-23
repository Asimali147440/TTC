from django import forms

from apps.core.permissions import can, visible_clients

from .models import EMIRATE_BOXES, VAT201Return

MONEY = {"class": "form-control font-monospace", "step": "0.01"}
DATE = {"class": "form-control", "type": "date"}


class VAT201ReturnForm(forms.ModelForm):
    class Meta:
        model = VAT201Return
        fields = [
            "client", "tax_period", "period_start", "period_end", "due_date", "return_frequency",
            *[field for _, _, field in EMIRATE_BOXES], "tourist_refunds_aed",
            "reverse_charge_supplies_aed", "zero_rated_supplies_aed", "exempt_supplies_aed",
            "imports_aed", "import_adjustments_aed",
            "standard_rated_expenses_aed", "recoverable_input_vat_aed",
            "reverse_charge_recoverable_percent", "status", "emara_tax_arn", "notes",
        ]
        widgets = {
            "client": forms.Select(attrs={"class": "form-select"}),
            "tax_period": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Q3 2026 (01 Jul - 30 Sep 2026)"}),
            "period_start": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "period_end": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "due_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "return_frequency": forms.Select(attrs={"class": "form-select"}),
            **{field: forms.NumberInput(attrs=MONEY) for _, _, field in EMIRATE_BOXES},
            "tourist_refunds_aed": forms.NumberInput(attrs=MONEY),
            "imports_aed": forms.NumberInput(attrs=MONEY),
            "import_adjustments_aed": forms.NumberInput(attrs=MONEY),
            "reverse_charge_supplies_aed": forms.NumberInput(attrs=MONEY),
            "zero_rated_supplies_aed": forms.NumberInput(attrs=MONEY),
            "exempt_supplies_aed": forms.NumberInput(attrs=MONEY),
            "standard_rated_expenses_aed": forms.NumberInput(attrs=MONEY),
            "recoverable_input_vat_aed": forms.NumberInput(attrs=MONEY),
            "reverse_charge_recoverable_percent": forms.NumberInput(attrs={**MONEY, "min": "0", "max": "100"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "emara_tax_arn": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "EmaraTax reference"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["client"].queryset = visible_clients(user).exclude(status="Archived").order_by("legal_name") \
            if user is not None else self.fields["client"].queryset
        if self.instance.pk and self.instance.client_id:
            # Keep the current client selectable even if it was archived later.
            self.fields["client"].queryset = (self.fields["client"].queryset | visible_clients(user).filter(pk=self.instance.client_id)).distinct()
        if user is not None and not can(user, "approve_returns"):
            allowed = [c for c in VAT201Return.Status.choices if c[0] not in VAT201Return.PARTNER_ONLY_STATUSES]
            if self.instance.pk and self.instance.status in VAT201Return.PARTNER_ONLY_STATUSES:
                allowed.append((self.instance.status, self.instance.get_status_display()))
            self.fields["status"].choices = allowed

    @property
    def emirate_fields(self):
        return [(box, name, self[field]) for box, name, field in EMIRATE_BOXES]

    def clean_status(self):
        status = self.cleaned_data["status"]
        if (self.user is not None and status in VAT201Return.PARTNER_ONLY_STATUSES
                and not can(self.user, "approve_returns")
                and not (self.instance.pk and self.instance.status == status)):
            raise forms.ValidationError("Only a Tax Partner or Admin can approve or file a return.")
        return status
