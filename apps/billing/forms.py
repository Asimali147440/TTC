from datetime import timedelta
from decimal import Decimal

from django import forms
from django.conf import settings
from django.forms import inlineformset_factory
from django.utils import timezone

from apps.core.permissions import visible_client_ids, visible_clients

from .models import CreditNote, CreditNoteItem, Invoice, InvoiceItem, PaymentReceipt, RecurringInvoice, RecurringInvoiceLine

DATE = {"class": "form-control", "type": "date"}
MONEY = {"class": "form-control font-monospace", "step": "0.01"}


class InvoiceForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["client", "date", "supply_date", "due_date", "notes"]
        widgets = {
            "client": forms.Select(attrs={"class": "form-select"}),
            "date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "supply_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "due_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["client"].queryset = visible_clients(user).exclude(status="Archived").order_by("legal_name")
        if not self.instance.pk:
            today = timezone.localdate()
            self.initial.setdefault("date", today)
            self.initial.setdefault("due_date", today + timedelta(days=settings.INVOICE_PAYMENT_TERMS_DAYS))
            if settings.FIRM_BANK_ACCOUNT_NAME:
                self.initial.setdefault(
                    "notes", f"Payment due within {settings.INVOICE_PAYMENT_TERMS_DAYS} days. "
                             f"Bank transfer to {settings.FIRM_BANK_ACCOUNT_NAME}.")


class InvoiceItemForm(forms.ModelForm):
    class Meta:
        model = InvoiceItem
        fields = ["description", "quantity", "unit_price_aed", "vat_category"]
        widgets = {
            "description": forms.TextInput(attrs={"class": "form-control", "placeholder": "Service description"}),
            "quantity": forms.NumberInput(attrs={**MONEY, "min": "0.01", "data-line": "qty"}),
            "unit_price_aed": forms.NumberInput(attrs={**MONEY, "min": "0", "data-line": "price"}),
            "vat_category": forms.Select(attrs={"class": "form-select", "data-line": "vat"}),
        }


InvoiceItemFormSet = inlineformset_factory(
    Invoice, InvoiceItem, form=InvoiceItemForm, extra=0, min_num=1, validate_min=True, can_delete=True, max_num=50,
)


class PaymentReceiptForm(forms.ModelForm):
    class Meta:
        model = PaymentReceipt
        fields = ["invoice", "amount_aed", "payment_date", "payment_method", "reference_number", "notes"]
        widgets = {
            "invoice": forms.Select(attrs={"class": "form-select"}),
            "amount_aed": forms.NumberInput(attrs={**MONEY, "min": "0.01"}),
            "payment_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "payment_method": forms.Select(attrs={"class": "form-select"}),
            "reference_number": forms.TextInput(attrs={"class": "form-control font-monospace", "placeholder": "Bank ref / cheque no."}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Invoice.objects.select_related("client").exclude(
            status__in=[Invoice.Status.PAID, Invoice.Status.CANCELLED, Invoice.Status.CREDITED])
        if user is not None:
            qs = qs.filter(client__in=visible_client_ids(user))
        self.fields["invoice"].queryset = qs.order_by("-date")
        self.fields["invoice"].label_from_instance = (
            lambda inv: f"{inv.invoice_number} – {inv.client.legal_name} (balance AED {inv.balance_due_aed:,.2f})"
        )
        self.initial.setdefault("payment_date", timezone.localdate())

    def clean_payment_date(self):
        value = self.cleaned_data["payment_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("A payment cannot be dated in the future.")
        return value


class CancelInvoiceForm(forms.Form):
    reason = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"class": "form-control"}))


# ---------------------------------------------------------------------------
# Tax credit notes
# ---------------------------------------------------------------------------
class CreditNoteForm(forms.ModelForm):
    class Meta:
        model = CreditNote
        fields = ["date", "reason"]
        widgets = {
            "date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "reason": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Fee reduced as agreed; service not delivered"}),
        }

    def __init__(self, *args, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.invoice = invoice
        self.initial.setdefault("date", timezone.localdate())

    def clean_date(self):
        value = self.cleaned_data["date"]
        if self.invoice and value < self.invoice.date:
            raise forms.ValidationError("A credit note cannot be dated before its invoice.")
        if value > timezone.localdate():
            raise forms.ValidationError("A credit note cannot be dated in the future.")
        return value


class CreditNoteItemForm(forms.ModelForm):
    class Meta:
        model = CreditNoteItem
        fields = ["description", "vat_category", "net_amount_aed"]
        widgets = {
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "vat_category": forms.Select(attrs={"class": "form-select", "data-line": "vat"}),
            "net_amount_aed": forms.NumberInput(attrs={**MONEY, "min": "0.01", "data-line": "price"}),
        }

    def clean_net_amount_aed(self):
        value = self.cleaned_data["net_amount_aed"]
        if value is not None and value <= 0:
            raise forms.ValidationError("Enter an amount above zero (excluding VAT).")
        return value


class BaseCreditNoteItemFormSet(forms.BaseInlineFormSet):
    def __init__(self, *args, invoice=None, **kwargs):
        self.invoice = invoice
        super().__init__(*args, **kwargs)

    def clean(self):
        super().clean()
        if any(self.errors) or self.invoice is None:
            return
        wanted = {}
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            cat = form.cleaned_data["vat_category"]
            wanted[cat] = wanted.get(cat, Decimal("0")) + form.cleaned_data["net_amount_aed"]
        if not wanted:
            raise forms.ValidationError("Add at least one line.")
        available = self.invoice.creditable_by_category()
        labels = dict(InvoiceItem.VatCategory.choices)
        for cat, amount in wanted.items():
            if amount > available.get(cat, Decimal("0")):
                raise forms.ValidationError(
                    f"{labels.get(cat, cat)}: you can credit at most AED {available.get(cat, Decimal('0')):,.2f} "
                    f"(the invoiced amount less earlier credit notes).")


CreditNoteItemFormSet = inlineformset_factory(
    CreditNote, CreditNoteItem, form=CreditNoteItemForm, formset=BaseCreditNoteItemFormSet,
    extra=0, min_num=1, validate_min=True, can_delete=True, max_num=50,
)


# ---------------------------------------------------------------------------
# Recurring invoices
# ---------------------------------------------------------------------------
class RecurringInvoiceForm(forms.ModelForm):
    class Meta:
        model = RecurringInvoice
        fields = ["client", "name", "frequency", "next_issue_date", "end_date", "payment_terms_days", "notes", "active"]
        widgets = {
            "client": forms.Select(attrs={"class": "form-select"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "frequency": forms.Select(attrs={"class": "form-select"}),
            "next_issue_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs=DATE, format="%Y-%m-%d"),
            "payment_terms_days": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "365"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["client"].queryset = visible_clients(user).exclude(status="Archived").order_by("legal_name")
        if not self.instance.pk:
            self.initial.setdefault("next_issue_date", timezone.localdate())
            self.initial.setdefault("payment_terms_days", settings.INVOICE_PAYMENT_TERMS_DAYS)

    def clean(self):
        data = super().clean()
        if data.get("end_date") and data.get("next_issue_date") and data["end_date"] < data["next_issue_date"]:
            self.add_error("end_date", "The end date is before the next issue date.")
        return data


class RecurringLineForm(forms.ModelForm):
    class Meta:
        model = RecurringInvoiceLine
        fields = ["description", "quantity", "unit_price_aed", "vat_category"]
        widgets = InvoiceItemForm.Meta.widgets


RecurringLineFormSet = inlineformset_factory(
    RecurringInvoice, RecurringInvoiceLine, form=RecurringLineForm, extra=0, min_num=1, validate_min=True,
    can_delete=True, max_num=30,
)
