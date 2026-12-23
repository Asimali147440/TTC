import csv
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, ListView, TemplateView

from apps.accounts.models import AuditLog
from apps.core.audit import log_event
from apps.clients.models import Client
from apps.core.history import change_rows
from apps.core.permissions import CapabilityRequiredMixin, ClientScopedMixin, can, visible_client_ids, visible_clients
from apps.core.utils import csv_safe
from config.context_processors import firm_profile_complete

from .forms import (CancelInvoiceForm, CreditNoteForm, CreditNoteItemFormSet, InvoiceForm, InvoiceItemFormSet,
                    PaymentReceiptForm, RecurringInvoiceForm, RecurringLineFormSet)
from .models import CreditNote, Invoice, InvoiceItem, PaymentReceipt, RecurringInvoice, issue_due_recurring


class InvoiceListView(CapabilityRequiredMixin, ClientScopedMixin, ListView):
    model = Invoice
    template_name = "billing/invoice_list.html"
    context_object_name = "invoices"
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset().select_related("client")
        status = self.request.GET.get("status", "").strip()
        today = timezone.localdate()
        if status == Invoice.Status.OVERDUE:
            qs = qs.filter(due_date__lt=today).exclude(status__in=[Invoice.Status.PAID, Invoice.Status.CANCELLED,
                                                                 Invoice.Status.DRAFT, Invoice.Status.CREDITED])
        elif status:
            qs = qs.filter(status=status)
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(invoice_number__icontains=q) | Q(client__legal_name__icontains=q) | Q(client__trn__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        live = Invoice.objects.filter(client__in=visible_client_ids(self.request.user)).exclude(status=Invoice.Status.CANCELLED)
        totals = live.aggregate(invoiced=Sum("total_amount_aed"), paid=Sum("paid_amount_aed"),
                                credited=Sum("credited_amount_aed"))
        invoiced, paid, credited = totals["invoiced"] or 0, totals["paid"] or 0, totals["credited"] or 0
        open_ = live.exclude(status__in=[Invoice.Status.PAID, Invoice.Status.CREDITED, Invoice.Status.DRAFT])
        outstanding = open_.aggregate(t=Sum(F("total_amount_aed") - F("credited_amount_aed") - F("paid_amount_aed")))["t"] or 0
        context.update(
            total_invoiced_aed=invoiced - credited,
            total_paid_aed=paid,
            outstanding_aed=max(0, outstanding),
            overdue_count=open_.filter(due_date__lt=timezone.localdate()).count(),
            selected_status=self.request.GET.get("status", ""),
            search_query=self.request.GET.get("q", ""),
        )
        return context


class InvoiceDetailView(CapabilityRequiredMixin, ClientScopedMixin, DetailView):
    model = Invoice
    template_name = "billing/invoice_detail.html"
    context_object_name = "invoice"

    def get_queryset(self):
        return super().get_queryset().select_related("client", "created_by", "recurring").prefetch_related(
            "items", "payments", "credit_notes")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_form"] = CancelInvoiceForm()
        context["history_rows"] = change_rows(self.object)
        context["can_credit"] = (self.object.status not in (Invoice.Status.CANCELLED, Invoice.Status.DRAFT)
                                 and any(v > 0 for v in self.object.creditable_by_category().values()))
        return context


class InvoicePrintView(InvoiceDetailView):
    template_name = "billing/invoice_print.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["firm_ready"] = firm_profile_complete()
        return context


class InvoiceEditMixin(CapabilityRequiredMixin):
    required_capability = "manage_billing"
    template_name = "billing/invoice_form.html"

    def render_form(self, form, formset, invoice=None):
        return render(self.request, self.template_name, {"form": form, "formset": formset, "invoice": invoice})

    def save(self, form, formset, created):
        with transaction.atomic():
            invoice = form.save(commit=False)
            if created:
                invoice.created_by = self.request.user
            invoice.save()
            formset.instance = invoice
            formset.save()
            invoice.recalculate()
        action = AuditLog.Action.INVOICE_GENERATED if created else AuditLog.Action.INVOICE_UPDATED
        log_event(self.request, action, "Invoice", invoice.pk,
                  f"{'Issued' if created else 'Edited'} tax invoice {invoice.invoice_number} for "
                  f"{invoice.client.legal_name}: subtotal AED {invoice.subtotal_aed}, VAT AED {invoice.vat_amount_aed}, "
                  f"total AED {invoice.total_amount_aed}.")
        return invoice


class InvoiceCreateView(InvoiceEditMixin, View):
    def get(self, request):
        initial = {"client": request.GET.get("client")} if request.GET.get("client") else None
        return self.render_form(InvoiceForm(user=request.user, initial=initial), InvoiceItemFormSet(prefix="items"))

    def post(self, request):
        form = InvoiceForm(request.POST, user=request.user)
        formset = InvoiceItemFormSet(request.POST, prefix="items")
        if form.is_valid() and formset.is_valid():
            invoice = self.save(form, formset, created=True)
            messages.success(request, f"Tax invoice {invoice.invoice_number} issued.")
            return redirect("billing:invoice_detail", pk=invoice.pk)
        return self.render_form(form, formset)


class InvoiceUpdateView(InvoiceEditMixin, View):
    def get_invoice(self, request, pk):
        invoice = get_object_or_404(Invoice.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        if invoice.is_locked:
            messages.error(request, "This invoice has payments or is cancelled, so it can no longer be edited.")
            return invoice, redirect("billing:invoice_detail", pk=pk)
        return invoice, None

    def get(self, request, pk):
        invoice, blocked = self.get_invoice(request, pk)
        if blocked:
            return blocked
        return self.render_form(InvoiceForm(instance=invoice, user=request.user),
                                InvoiceItemFormSet(instance=invoice, prefix="items"), invoice)

    def post(self, request, pk):
        invoice, blocked = self.get_invoice(request, pk)
        if blocked:
            return blocked
        form = InvoiceForm(request.POST, instance=invoice, user=request.user)
        formset = InvoiceItemFormSet(request.POST, instance=invoice, prefix="items")
        if form.is_valid() and formset.is_valid():
            self.save(form, formset, created=False)
            messages.success(request, f"Tax invoice {invoice.invoice_number} updated.")
            return redirect("billing:invoice_detail", pk=invoice.pk)
        return self.render_form(form, formset, invoice)


class InvoiceCancelView(CapabilityRequiredMixin, View):
    required_capability = "cancel_invoices"

    def post(self, request, pk):
        invoice = get_object_or_404(Invoice.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        form = CancelInvoiceForm(request.POST)
        if invoice.payments.exists():
            messages.error(request, "An invoice with payments cannot be cancelled.")
        elif invoice.status == Invoice.Status.CANCELLED:
            messages.info(request, "This invoice is already cancelled.")
        elif not form.is_valid():
            messages.error(request, "Give a reason for cancelling the invoice.")
        else:
            invoice.status = Invoice.Status.CANCELLED
            invoice.cancelled_reason = form.cleaned_data["reason"]
            invoice.cancelled_at = timezone.now()
            invoice.save(update_fields=["status", "cancelled_reason", "cancelled_at", "updated_at"])
            log_event(request, AuditLog.Action.INVOICE_CANCELLED, "Invoice", invoice.pk,
                      f"Cancelled {invoice.invoice_number}. Reason: {invoice.cancelled_reason}")
            messages.warning(request, f"Invoice {invoice.invoice_number} cancelled. Its number stays in the sequence.")
        return redirect("billing:invoice_detail", pk=pk)


class PaymentRecordView(CapabilityRequiredMixin, View):
    required_capability = "manage_billing"
    template_name = "billing/payment_form.html"
    success_url = reverse_lazy("billing:invoice_list")

    def get(self, request):
        initial = {"invoice": request.GET.get("invoice")} if request.GET.get("invoice") else None
        return render(request, self.template_name, {"form": PaymentReceiptForm(user=request.user, initial=initial)})

    def post(self, request):
        form = PaymentReceiptForm(request.POST, user=request.user)
        if form.is_valid():
            receipt = form.save(commit=False)
            receipt.recorded_by = request.user
            receipt.save()
            log_event(request, AuditLog.Action.PAYMENT_RECORDED, "PaymentReceipt", receipt.pk,
                      f"Recorded AED {receipt.amount_aed} ({receipt.payment_method}, ref {receipt.reference_number}) "
                      f"against {receipt.invoice.invoice_number}.")
            messages.success(request, f"Payment of AED {receipt.amount_aed:,.2f} recorded against {receipt.invoice.invoice_number}.")
            return redirect("billing:invoice_detail", pk=receipt.invoice_id)
        return render(request, self.template_name, {"form": form})


# ---------------------------------------------------------------------------
# Tax credit notes
# ---------------------------------------------------------------------------
class CreditNoteCreateView(CapabilityRequiredMixin, View):
    required_capability = "issue_credit_notes"
    template_name = "billing/credit_note_form.html"

    def _invoice(self, request, pk):
        return get_object_or_404(Invoice.objects.filter(client__in=visible_client_ids(request.user))
                                 .select_related("client"), pk=pk)

    def _render(self, request, invoice, form, formset):
        available = invoice.creditable_by_category()
        labels = dict(InvoiceItem.VatCategory.choices)
        return render(request, self.template_name, {
            "invoice": invoice, "form": form, "formset": formset,
            "available": [(labels.get(k, k), v) for k, v in available.items() if v > 0],
        })

    def _blocked(self, request, invoice):
        if invoice.status in (Invoice.Status.CANCELLED, Invoice.Status.DRAFT):
            messages.error(request, "A cancelled or draft invoice cannot be credited.")
            return True
        if not any(v > 0 for v in invoice.creditable_by_category().values()):
            messages.info(request, "This invoice has already been credited in full.")
            return True
        return False

    def get(self, request, pk):
        invoice = self._invoice(request, pk)
        if self._blocked(request, invoice):
            return redirect("billing:invoice_detail", pk=pk)
        if request.GET.get("full") == "1":
            labels = dict(InvoiceItem.VatCategory.choices)
            initial = [{"description": f"Credit of {invoice.invoice_number} ({labels.get(k, k)})", "vat_category": k,
                        "net_amount_aed": v} for k, v in invoice.creditable_by_category().items() if v > 0]
        else:
            initial = [{"description": f"Adjustment to {invoice.invoice_number}", "vat_category": "standard"}]
        formset = CreditNoteItemFormSet(prefix="items", invoice=invoice, initial=initial)
        formset.extra = len(initial)
        formset.min_num = 0
        return self._render(request, invoice, CreditNoteForm(invoice=invoice), formset)

    def post(self, request, pk):
        invoice = self._invoice(request, pk)
        if self._blocked(request, invoice):
            return redirect("billing:invoice_detail", pk=pk)
        form = CreditNoteForm(request.POST, invoice=invoice)
        formset = CreditNoteItemFormSet(request.POST, prefix="items", invoice=invoice)
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                Invoice.objects.select_for_update().filter(pk=invoice.pk).first()
                formset.full_clean()  # re-check the limits inside the lock
                if not formset.is_valid():
                    return self._render(request, invoice, form, formset)
                note = form.save(commit=False)
                note.invoice = invoice
                note.created_by = request.user
                note.save()
                formset.instance = note
                formset.save()
                note.recalculate()
                invoice.recalculate()
            log_event(request, AuditLog.Action.CREDIT_NOTE_ISSUED, "CreditNote", note.pk,
                      f"Issued tax credit note {note.number} against {invoice.invoice_number} for "
                      f"{invoice.client.legal_name}: AED {note.total_amount_aed} (VAT AED {note.vat_amount_aed}). Reason: {note.reason}")
            messages.success(request, f"Tax credit note {note.number} issued.")
            return redirect("billing:credit_note_detail", pk=note.pk)
        return self._render(request, invoice, form, formset)


class CreditNoteListView(CapabilityRequiredMixin, ListView):
    template_name = "billing/credit_note_list.html"
    context_object_name = "credit_notes"
    paginate_by = 25

    def get_queryset(self):
        qs = CreditNote.objects.filter(client__in=visible_client_ids(self.request.user)).select_related("client", "invoice")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(number__icontains=q) | Q(invoice__invoice_number__icontains=q) | Q(client__legal_name__icontains=q))
        return qs


class CreditNoteDetailView(CapabilityRequiredMixin, ClientScopedMixin, DetailView):
    model = CreditNote
    template_name = "billing/credit_note_detail.html"
    context_object_name = "note"

    def get_queryset(self):
        return super().get_queryset().select_related("client", "invoice", "created_by").prefetch_related("items")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["firm_ready"] = firm_profile_complete()
        return context


class CreditNotePrintView(CreditNoteDetailView):
    template_name = "billing/credit_note_print.html"


# ---------------------------------------------------------------------------
# Recurring invoices
# ---------------------------------------------------------------------------
class RecurringListView(CapabilityRequiredMixin, ListView):
    template_name = "billing/recurring_list.html"
    context_object_name = "templates"

    def get_queryset(self):
        return (RecurringInvoice.objects.filter(client__in=visible_client_ids(self.request.user))
                .select_related("client").prefetch_related("lines"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["due_count"] = sum(1 for t in context["templates"] if t.is_due)
        return context


class RecurringEditView(CapabilityRequiredMixin, View):
    required_capability = "manage_billing"
    template_name = "billing/recurring_form.html"

    def _object(self, request, pk):
        if pk is None:
            return None
        return get_object_or_404(RecurringInvoice.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)

    def get(self, request, pk=None):
        obj = self._object(request, pk)
        initial = {"client": request.GET.get("client")} if request.GET.get("client") and obj is None else None
        form = RecurringInvoiceForm(instance=obj, user=request.user, initial=initial)
        formset = RecurringLineFormSet(instance=obj, prefix="items")
        return render(request, self.template_name, {"form": form, "formset": formset, "object": obj})

    def post(self, request, pk=None):
        obj = self._object(request, pk)
        form = RecurringInvoiceForm(request.POST, instance=obj, user=request.user)
        formset = RecurringLineFormSet(request.POST, instance=obj, prefix="items")
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                template = form.save(commit=False)
                if obj is None:
                    template.created_by = request.user
                template.save()
                formset.instance = template
                formset.save()
            messages.success(request, f"Recurring invoice “{template.name}” saved. Next invoice on {template.next_issue_date:%d %b %Y}.")
            return redirect("billing:recurring_list")
        return render(request, self.template_name, {"form": form, "formset": formset, "object": obj})


class RecurringIssueView(CapabilityRequiredMixin, View):
    """Issue every invoice that has fallen due (also run daily by the scheduler)."""

    required_capability = "manage_billing"

    def post(self, request):
        issued = issue_due_recurring(clients=visible_clients(request.user), user=request.user)
        for invoice in issued:
            log_event(request, AuditLog.Action.RECURRING_INVOICE_ISSUED, "Invoice", invoice.pk,
                      f"Issued {invoice.invoice_number} for {invoice.client.legal_name} from recurring "
                      f"“{invoice.recurring.name if invoice.recurring else ''}”: AED {invoice.total_amount_aed}.")
        if issued:
            messages.success(request, f"Issued {len(issued)} invoice(s): " + ", ".join(i.invoice_number for i in issued[:10]))
        else:
            messages.info(request, "No recurring invoices are due today.")
        return redirect("billing:recurring_list")


# ---------------------------------------------------------------------------
# Receivables ageing and client statements
# ---------------------------------------------------------------------------
BUCKETS = [("current", "Not yet due"), ("d1_30", "1–30 days"), ("d31_60", "31–60 days"),
           ("d61_90", "61–90 days"), ("d90", "Over 90 days")]


def _bucket(days_over):
    if days_over <= 0:
        return "current"
    if days_over <= 30:
        return "d1_30"
    if days_over <= 60:
        return "d31_60"
    if days_over <= 90:
        return "d61_90"
    return "d90"


def ageing_rows(user, as_of):
    open_invoices = (Invoice.objects.filter(client__in=visible_client_ids(user), date__lte=as_of)
                     .exclude(status__in=[Invoice.Status.CANCELLED, Invoice.Status.DRAFT, Invoice.Status.PAID,
                                          Invoice.Status.CREDITED])
                     .select_related("client", "client__assigned_consultant"))
    clients = {}
    totals = {key: Decimal("0") for key, _ in BUCKETS}
    totals["total"] = Decimal("0")
    for inv in open_invoices:
        balance = inv.balance_due_aed
        if balance <= 0:
            continue
        key = _bucket((as_of - inv.due_date).days if inv.due_date else 0)
        row = clients.setdefault(inv.client_id, {"client": inv.client, "invoices": [], "total": Decimal("0"),
                                                 **{k: Decimal("0") for k, _ in BUCKETS}})
        row[key] += balance
        row["total"] += balance
        row["invoices"].append((inv, key, balance))
        totals[key] += balance
        totals["total"] += balance
    rows = sorted(clients.values(), key=lambda r: (-r["d90"], -r["total"]))
    return rows, totals


class AgeingReportView(CapabilityRequiredMixin, TemplateView):
    template_name = "billing/ageing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        rows, totals = ageing_rows(self.request.user, today)
        context.update(rows=rows, totals=totals, buckets=BUCKETS, today=today,
                       bucket_totals=[(label, totals[key]) for key, label in BUCKETS])
        return context


class AgeingExportView(CapabilityRequiredMixin, View):
    required_capability = "export_data"

    def get(self, request):
        today = timezone.localdate()
        rows, totals = ageing_rows(request.user, today)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="receivables_ageing_{today:%Y%m%d}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(["Client", "TRN", *[label for _, label in BUCKETS], "Total (AED)"])
        for r in rows:
            writer.writerow([csv_safe(r["client"].legal_name), csv_safe(r["client"].trn), *[r[k] for k, _ in BUCKETS], r["total"]])
        writer.writerow(["Total", "", *[totals[k] for k, _ in BUCKETS], totals["total"]])
        log_event(request, AuditLog.Action.DATA_EXPORTED, "Invoice", "", f"Exported receivables ageing ({len(rows)} clients).")
        return response


def statement_lines(client, start, end):
    """Opening balance, dated ledger lines with running balance, closing balance."""
    invoices = client.invoices.exclude(status__in=[Invoice.Status.CANCELLED, Invoice.Status.DRAFT])
    notes = client.credit_notes.select_related("invoice")
    payments = client.payments.select_related("invoice")

    def before(qs, field, amount):
        return qs.filter(**{f"{field}__lt": start}).aggregate(t=Sum(amount))["t"] or Decimal("0")

    opening = (before(invoices, "date", "total_amount_aed") - before(notes, "date", "total_amount_aed")
               - before(payments, "payment_date", "amount_aed"))
    events = []
    for inv in invoices.filter(date__gte=start, date__lte=end):
        events.append((inv.date, 0, "Tax invoice", inv.invoice_number, inv.get_absolute_url(), inv.total_amount_aed, Decimal("0")))
    for cn in notes.filter(date__gte=start, date__lte=end):
        events.append((cn.date, 1, "Credit note", f"{cn.number} (for {cn.invoice.invoice_number})", cn.get_absolute_url(),
                       Decimal("0"), cn.total_amount_aed))
    for p in payments.filter(payment_date__gte=start, payment_date__lte=end):
        events.append((p.payment_date, 2, f"Payment – {p.get_payment_method_display()}",
                       f"{p.reference_number} (for {p.invoice.invoice_number})", p.invoice.get_absolute_url(),
                       Decimal("0"), p.amount_aed))
    events.sort(key=lambda e: (e[0], e[1]))
    balance = opening
    lines = []
    for when, _, kind, ref, url, debit, credit in events:
        balance += debit - credit
        lines.append({"date": when, "kind": kind, "ref": ref, "url": url, "debit": debit, "credit": credit, "balance": balance})
    return opening, lines, balance


class ClientStatementView(CapabilityRequiredMixin, TemplateView):
    template_name = "billing/statement.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        client = get_object_or_404(visible_clients(self.request.user), pk=self.kwargs["pk"])
        today = timezone.localdate()

        def parse(name, default):
            try:
                return date.fromisoformat(self.request.GET.get(name, ""))
            except ValueError:
                return default

        start = parse("from", date(today.year - 1, today.month, 1))
        end = parse("to", today)
        if end < start:
            start, end = end, start
        opening, lines, closing = statement_lines(client, start, end)
        rows, _ = ageing_rows(self.request.user, today)
        ageing = next((r for r in rows if r["client"].pk == client.pk), None)
        context.update(client=client, start=start, end=end, opening=opening, lines=lines, closing=closing,
                       ageing=[(label, ageing[key]) for key, label in BUCKETS] if ageing else None,
                       firm_ready=firm_profile_complete(), printing=self.request.GET.get("print") == "1",
                       today=today)
        return context

    def get_template_names(self):
        return ["billing/statement_print.html"] if self.request.GET.get("print") == "1" else [self.template_name]
