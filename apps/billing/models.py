import calendar
import re
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from simple_history.models import HistoricalRecords

from apps.clients.models import Client
from apps.core.utils import add_months, money

ZERO = Decimal("0.00")


class InvoiceSequence(models.Model):
    """One counter per document kind and year. Locked while a number is issued, so two users never get the same number."""

    KIND_INVOICE = "INV"
    KIND_CREDIT_NOTE = "CN"

    kind = models.CharField(max_length=4, default=KIND_INVOICE)
    year = models.PositiveIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "year"], name="unique_sequence_kind_year")]

    def __str__(self):
        return f"{self.kind} {self.year}: {self.last_number}"


def _next_number(kind, prefix, issue_date, model, field):
    year = issue_date.year
    with transaction.atomic():
        seq, _ = InvoiceSequence.objects.select_for_update().get_or_create(kind=kind, year=year)
        pattern = re.compile(rf"^{re.escape(prefix)}/{year}/(\d+)$")
        existing = [
            int(m.group(1))
            for m in (pattern.match(n) for n in model.objects.filter(**{f"{field}__startswith": f"{prefix}/{year}/"})
                      .values_list(field, flat=True))
            if m
        ]
        number = max([seq.last_number, *existing]) + 1
        seq.last_number = number
        seq.save(update_fields=["last_number"])
        return f"{prefix}/{year}/{number:04d}"


def next_invoice_number(issue_date):
    return _next_number(InvoiceSequence.KIND_INVOICE, settings.INVOICE_PREFIX, issue_date, Invoice, "invoice_number")


def next_credit_note_number(issue_date):
    return _next_number(InvoiceSequence.KIND_CREDIT_NOTE, settings.CREDIT_NOTE_PREFIX, issue_date, CreditNote, "number")


class Invoice(models.Model):
    """UAE tax invoice (Article 59 of the VAT Executive Regulation). Totals always come from the lines."""

    class Status(models.TextChoices):
        DRAFT = "Draft", _("Draft")
        UNPAID = "Unpaid", _("Unpaid")
        PARTIALLY_PAID = "Partially Paid", _("Partially Paid")
        PAID = "Paid", _("Fully Paid")
        OVERDUE = "Overdue", _("Overdue")
        CREDITED = "Credited", _("Credited")
        CANCELLED = "Cancelled", _("Cancelled")

    invoice_number = models.CharField(max_length=50, unique=True, editable=False,
                                      help_text=_("Issued automatically in sequence (e.g. TTC/2026/0001)."))
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="invoices")
    date = models.DateField(help_text=_("Date of issue."))
    supply_date = models.DateField(null=True, blank=True, help_text=_("Date of supply, if different from the issue date."))
    due_date = models.DateField()

    subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    vat_rate = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("0.05"), editable=False,
                                   help_text=_("Legacy single rate, used only for invoices without lines."))
    vat_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    total_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    paid_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    credited_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    recurring = models.ForeignKey("RecurringInvoice", on_delete=models.SET_NULL, null=True, blank=True, editable=False,
                                  related_name="issued_invoices")

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID, editable=False)
    cancelled_reason = models.CharField(max_length=255, blank=True, editable=False)
    cancelled_at = models.DateTimeField(null=True, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords(excluded_fields=["updated_at"])

    class Meta:
        verbose_name = _("Tax Invoice")
        verbose_name_plural = _("Tax Invoices")
        ordering = ["-date", "-invoice_number"]

    def __str__(self):
        return f"{self.invoice_number} – {self.client.legal_name} (AED {self.total_amount_aed})"

    def get_absolute_url(self):
        return reverse("billing:invoice_detail", kwargs={"pk": self.pk})

    def clean(self):
        if self.date and self.due_date and self.due_date < self.date:
            raise ValidationError({"due_date": "The due date cannot be before the invoice date."})

    @property
    def net_amount_aed(self):
        """What the client owes in total after credit notes."""
        return max(ZERO, (self.total_amount_aed or ZERO) - (self.credited_amount_aed or ZERO))

    @property
    def balance_due_aed(self):
        return max(ZERO, self.net_amount_aed - (self.paid_amount_aed or ZERO))

    @property
    def refund_due_aed(self):
        """Paid more than is now owed (e.g. credited after payment)."""
        return max(ZERO, (self.paid_amount_aed or ZERO) - self.net_amount_aed)

    @property
    def is_locked(self):
        """Issued invoices are locked once a payment or credit note exists, or they are cancelled."""
        return self.status == self.Status.CANCELLED or (
            self.pk is not None and (self.payments.exists() or self.credit_notes.exists()))

    @property
    def days_overdue(self):
        if self.balance_due_aed <= 0 or not self.due_date:
            return 0
        return max(0, (timezone.localdate() - self.due_date).days)

    def _status_for(self, today=None):
        if self.status in (self.Status.CANCELLED, self.Status.DRAFT):
            return self.status
        today = today or timezone.localdate()
        if self.total_amount_aed > 0 and self.credited_amount_aed >= self.total_amount_aed:
            return self.Status.CREDITED
        if self.total_amount_aed > 0 and self.paid_amount_aed >= self.net_amount_aed:
            return self.Status.PAID
        if self.due_date and self.due_date < today:
            return self.Status.OVERDUE
        if self.paid_amount_aed > 0:
            return self.Status.PARTIALLY_PAID
        return self.Status.UNPAID

    @property
    def display_status(self):
        return self._status_for()

    TRACKED = ("subtotal_aed", "vat_amount_aed", "total_amount_aed", "paid_amount_aed", "credited_amount_aed", "status")

    def recalculate(self, save=True):
        """Totals from lines (or, for old invoices without lines, from the subtotal), then payment status.
        Saves only when something changed, so the daily job does not fill the change history."""
        before = tuple(getattr(self, f) for f in self.TRACKED)
        lines = list(self.items.all()) if self.pk else []
        if lines:
            self.subtotal_aed = money(sum((i.line_subtotal_aed for i in lines), ZERO))
            self.vat_amount_aed = money(sum((i.vat_amount_aed for i in lines), ZERO))
        else:
            self.vat_amount_aed = money(self.subtotal_aed * self.vat_rate)
        self.total_amount_aed = self.subtotal_aed + self.vat_amount_aed
        if self.pk:
            self.paid_amount_aed = money(self.payments.aggregate(t=Sum("amount_aed"))["t"] or ZERO)
            self.credited_amount_aed = money(self.credit_notes.aggregate(t=Sum("total_amount_aed"))["t"] or ZERO)
        self.status = self._status_for()
        if save and self.pk and tuple(getattr(self, f) for f in self.TRACKED) != before:
            super().save(update_fields=[*self.TRACKED, "updated_at"])

    def creditable_by_category(self):
        """{vat_category: net amount still available to credit}."""
        invoiced = {}
        for item in self.items.all():
            invoiced[item.vat_category] = invoiced.get(item.vat_category, ZERO) + item.line_subtotal_aed
        for line in CreditNoteItem.objects.filter(credit_note__invoice=self):
            invoiced[line.vat_category] = invoiced.get(line.vat_category, ZERO) - line.net_amount_aed
        return {k: max(ZERO, v) for k, v in invoiced.items()}

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = next_invoice_number(self.date or timezone.localdate())
        super().save(*args, **kwargs)


class InvoiceItem(models.Model):
    class VatCategory(models.TextChoices):
        STANDARD = "standard", _("Standard 5%")
        ZERO_RATED = "zero", _("Zero-rated 0%")
        EXEMPT = "exempt", _("Exempt")
        OUT_OF_SCOPE = "out_of_scope", _("Out of scope")

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1.00"))
    unit_price_aed = models.DecimalField(max_digits=12, decimal_places=2)
    vat_category = models.CharField(max_length=20, choices=VatCategory.choices, default=VatCategory.STANDARD)
    line_subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    vat_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    total_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)

    def __str__(self):
        return self.description

    @property
    def vat_rate(self):
        return settings.VAT_STANDARD_RATE if self.vat_category == self.VatCategory.STANDARD else ZERO

    @property
    def vat_rate_percent(self):
        return int(self.vat_rate * 100)

    def clean(self):
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError({"quantity": "Quantity must be more than zero."})
        if self.unit_price_aed is not None and self.unit_price_aed < 0:
            raise ValidationError({"unit_price_aed": "Use a credit note, not a negative price."})

    def save(self, *args, **kwargs):
        self.line_subtotal_aed = money(self.quantity * self.unit_price_aed)
        self.vat_amount_aed = money(self.line_subtotal_aed * self.vat_rate)
        self.total_amount_aed = self.line_subtotal_aed + self.vat_amount_aed
        super().save(*args, **kwargs)


class PaymentReceipt(models.Model):
    class PaymentMethod(models.TextChoices):
        BANK_TRANSFER = "Bank Transfer", _("Bank transfer (IBAN)")
        CHEQUE = "Cheque", _("Company cheque")
        CREDIT_CARD = "Credit Card", _("Card payment")
        CASH = "Cash", _("Cash (receipted)")

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="payments", editable=False)
    amount_aed = models.DecimalField(max_digits=12, decimal_places=2)
    payment_date = models.DateField()
    payment_method = models.CharField(max_length=30, choices=PaymentMethod.choices, default=PaymentMethod.BANK_TRANSFER)
    reference_number = models.CharField(max_length=60, help_text=_("Bank transfer reference or cheque number."))
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("Payment Receipt")
        verbose_name_plural = _("Payment Receipts")
        ordering = ["-payment_date"]

    def __str__(self):
        return f"Receipt AED {self.amount_aed} for {self.invoice.invoice_number}"

    def clean(self):
        if self.amount_aed is not None and self.amount_aed <= 0:
            raise ValidationError({"amount_aed": "The amount must be more than zero."})
        if self.invoice_id:
            invoice = Invoice.objects.get(pk=self.invoice_id)  # fresh totals, never a stale copy
            if invoice.status == Invoice.Status.CANCELLED:
                raise ValidationError({"invoice": "This invoice is cancelled."})
            already = invoice.payments.exclude(pk=self.pk).aggregate(t=Sum("amount_aed"))["t"] or ZERO
            balance = invoice.net_amount_aed - already
            if self.amount_aed is not None and self.amount_aed > balance:
                raise ValidationError({"amount_aed": f"The amount is more than the balance due (AED {balance:,.2f})."})

    def save(self, *args, **kwargs):
        self.client_id = self.invoice.client_id  # always the invoice's own client
        with transaction.atomic():
            Invoice.objects.select_for_update().filter(pk=self.invoice_id).first()
            super().save(*args, **kwargs)
            self.invoice.recalculate()


class CreditNote(models.Model):
    """UAE Tax Credit Note (Article 60 of the VAT Executive Regulation). Issued against one tax invoice; never edited."""

    number = models.CharField(max_length=50, unique=True, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="credit_notes")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="credit_notes", editable=False)
    date = models.DateField()
    reason = models.CharField(max_length=255, help_text=_("Brief explanation, printed on the credit note."))
    subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    vat_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    total_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    history = HistoricalRecords()

    class Meta:
        verbose_name = _("Tax Credit Note")
        verbose_name_plural = _("Tax Credit Notes")
        ordering = ["-date", "-number"]

    def __str__(self):
        return f"{self.number} – {self.client.legal_name} (AED {self.total_amount_aed})"

    def get_absolute_url(self):
        return reverse("billing:credit_note_detail", kwargs={"pk": self.pk})

    def recalculate(self):
        lines = list(self.items.all())
        self.subtotal_aed = money(sum((i.net_amount_aed for i in lines), ZERO))
        self.vat_amount_aed = money(sum((i.vat_amount_aed for i in lines), ZERO))
        self.total_amount_aed = self.subtotal_aed + self.vat_amount_aed
        super().save(update_fields=["subtotal_aed", "vat_amount_aed", "total_amount_aed"])

    def save(self, *args, **kwargs):
        self.client_id = self.invoice.client_id
        if not self.number:
            self.number = next_credit_note_number(self.date or timezone.localdate())
        super().save(*args, **kwargs)


class CreditNoteItem(models.Model):
    credit_note = models.ForeignKey(CreditNote, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=255)
    vat_category = models.CharField(max_length=20, choices=InvoiceItem.VatCategory.choices,
                                    default=InvoiceItem.VatCategory.STANDARD)
    net_amount_aed = models.DecimalField(max_digits=12, decimal_places=2)
    vat_amount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO, editable=False)

    def __str__(self):
        return self.description

    @property
    def vat_rate_percent(self):
        return 5 if self.vat_category == InvoiceItem.VatCategory.STANDARD else 0

    def save(self, *args, **kwargs):
        rate = settings.VAT_STANDARD_RATE if self.vat_category == InvoiceItem.VatCategory.STANDARD else ZERO
        self.vat_amount_aed = money(self.net_amount_aed * rate)
        super().save(*args, **kwargs)


class RecurringInvoice(models.Model):
    """A template that issues the same invoice every month, quarter or year (e.g. bookkeeping retainers)."""

    class Frequency(models.TextChoices):
        MONTHLY = "monthly", _("Monthly")
        QUARTERLY = "quarterly", _("Quarterly")
        HALF_YEARLY = "half_yearly", _("Every 6 months")
        YEARLY = "yearly", _("Yearly")

    MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="recurring_invoices")
    name = models.CharField(max_length=120, help_text=_("For your list, e.g. 'Monthly bookkeeping retainer'."))
    frequency = models.CharField(max_length=12, choices=Frequency.choices, default=Frequency.MONTHLY)
    next_issue_date = models.DateField(help_text=_("Date the next invoice will be issued."))
    day_of_month = models.PositiveSmallIntegerField(editable=False, default=1,
                                                    help_text=_("Kept so 31 Jan → 28 Feb → 31 Mar does not drift."))
    end_date = models.DateField(null=True, blank=True, help_text=_("Optional. No invoices after this date."))
    payment_terms_days = models.PositiveIntegerField(default=30)
    notes = models.TextField(blank=True, help_text=_("Printed on each invoice."))
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_issued_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["next_issue_date", "client__legal_name"]

    def __str__(self):
        return f"{self.name} – {self.client.legal_name}"

    def save(self, *args, **kwargs):
        if self.next_issue_date and (self._state.adding or kwargs.get("update_fields") is None):
            self.day_of_month = self.next_issue_date.day
        super().save(*args, **kwargs)

    @property
    def is_due(self):
        today = timezone.localdate()
        return self.active and self.next_issue_date <= today and (not self.end_date or self.next_issue_date <= self.end_date)

    @property
    def amount_preview(self):
        total = ZERO
        for line in self.lines.all():
            sub = money(line.quantity * line.unit_price_aed)
            rate = settings.VAT_STANDARD_RATE if line.vat_category == InvoiceItem.VatCategory.STANDARD else ZERO
            total += sub + money(sub * rate)
        return total

    @staticmethod
    def period_words(when, frequency):
        if frequency == "monthly":
            return when.strftime("%B %Y")
        if frequency == "quarterly":
            return f"Q{(when.month - 1) // 3 + 1} {when.year}"
        if frequency == "half_yearly":
            return f"H{1 if when.month <= 6 else 2} {when.year}"
        return str(when.year)

    def issue(self, user=None):
        """Issue one invoice for next_issue_date and move the date on. Returns the invoice."""
        when = self.next_issue_date
        period = self.period_words(when, self.frequency)
        with transaction.atomic():
            invoice = Invoice(client=self.client, date=when, due_date=when + timedelta(days=self.payment_terms_days),
                              notes=self.notes, created_by=user or self.created_by, recurring=self)
            invoice.save()
            for line in self.lines.all():
                InvoiceItem.objects.create(
                    invoice=invoice, description=line.description.replace("{period}", period)[:255],
                    quantity=line.quantity, unit_price_aed=line.unit_price_aed, vat_category=line.vat_category)
            invoice.recalculate()
            nxt = add_months(when, self.MONTHS[self.frequency])
            self.next_issue_date = nxt.replace(day=min(self.day_of_month or nxt.day, calendar.monthrange(nxt.year, nxt.month)[1]))
            self.last_issued_at = timezone.now()
            if self.end_date and self.next_issue_date > self.end_date:
                self.active = False
            self.save(update_fields=["next_issue_date", "last_issued_at", "active"])
        return invoice


class RecurringInvoiceLine(models.Model):
    recurring = models.ForeignKey(RecurringInvoice, on_delete=models.CASCADE, related_name="lines")
    description = models.CharField(max_length=255, help_text=_("Use {period} for the month or quarter, e.g. 'Bookkeeping – {period}'."))
    quantity = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1.00"))
    unit_price_aed = models.DecimalField(max_digits=12, decimal_places=2)
    vat_category = models.CharField(max_length=20, choices=InvoiceItem.VatCategory.choices,
                                    default=InvoiceItem.VatCategory.STANDARD)

    def clean(self):
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError({"quantity": "Quantity must be more than zero."})
        if self.unit_price_aed is not None and self.unit_price_aed < 0:
            raise ValidationError({"unit_price_aed": "The price cannot be negative."})


def issue_due_recurring(clients=None, today=None, user=None, max_per_template=12):
    """Issue every invoice that has fallen due. Returns the list of invoices."""
    today = today or timezone.localdate()
    qs = RecurringInvoice.objects.filter(active=True, next_issue_date__lte=today).select_related("client")
    if clients is not None:
        qs = qs.filter(client__in=clients)
    qs = qs.exclude(client__status=Client.Status.ARCHIVED)
    issued = []
    for template in qs:
        for _ in range(max_per_template):
            template.refresh_from_db()
            if not template.is_due or template.next_issue_date > today:
                break
            issued.append(template.issue(user=user))
    return issued
