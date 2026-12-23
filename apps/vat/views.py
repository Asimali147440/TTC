from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.accounts.models import AuditLog
from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, ClientScopedMixin, can, visible_client_ids

from apps.compliance.penalties import estimate_for_vat
from apps.core.history import change_rows

from . import importer
from .forms import VAT201ReturnForm
from .models import EMIRATE_BOXES, VATImportBatch, VAT201Return


def record_workflow(request, obj, previous_status):
    """Stamp approver / filing time and write the right audit entries for a status change."""
    now = timezone.now()
    if obj.status == VAT201Return.Status.PARTNER_APPROVED and previous_status != obj.status:
        obj.approved_by, obj.approved_at = request.user, now
        log_event(request, AuditLog.Action.RETURN_APPROVED, "VAT201Return", obj.pk,
                  f"Approved VAT return {obj.tax_period} for {obj.client.legal_name}.")
    if obj.status in VAT201Return.FILED_STATUSES and previous_status not in VAT201Return.FILED_STATUSES:
        obj.filed_at = now
        if obj.approved_by is None:
            obj.approved_by, obj.approved_at = request.user, now
        log_event(request, AuditLog.Action.RETURN_FILED, "VAT201Return", obj.pk,
                  f"Marked VAT return {obj.tax_period} for {obj.client.legal_name} as filed (ARN {obj.emara_tax_arn}).")


class VATDashboardView(CapabilityRequiredMixin, ClientScopedMixin, ListView):
    model = VAT201Return
    template_name = "vat/vat_dashboard.html"
    context_object_name = "vat_returns"
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset().select_related("client", "prepared_by")
        params = self.request.GET
        if params.get("status"):
            qs = qs.filter(status=params["status"].strip())
        if params.get("period"):
            qs = qs.filter(tax_period__icontains=params["period"].strip())
        q = params.get("q", "").strip()
        if q:
            qs = qs.filter(Q(client__legal_name__icontains=q) | Q(client__trn__icontains=q) | Q(emara_tax_arn__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scoped = VAT201Return.objects.filter(client__in=visible_client_ids(self.request.user))
        open_returns = scoped.exclude(status__in=VAT201Return.FILED_STATUSES)
        today = timezone.localdate()
        context.update(
            pending_count=open_returns.count(),
            overdue_count=open_returns.filter(due_date__lt=today).count(),
            filed_count=scoped.filter(status__in=VAT201Return.FILED_STATUSES).count(),
            total_net_vat_aed=open_returns.aggregate(total=Sum("net_vat_due_aed"))["total"] or 0,
            selected_status=self.request.GET.get("status", ""),
            search_query=self.request.GET.get("q", ""),
            today=today,
        )
        return context


class VATReturnDetailView(CapabilityRequiredMixin, ClientScopedMixin, DetailView):
    model = VAT201Return
    template_name = "vat/vat_return_detail.html"
    context_object_name = "vat_return"

    def get_queryset(self):
        return super().get_queryset().select_related("client", "prepared_by", "approved_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        obj = self.object
        context["penalty"], context["penalty_note"] = estimate_for_vat(obj, timezone.localdate())
        context["imports"] = obj.imports.select_related("imported_by")[:10]
        context["history_rows"] = change_rows(obj)
        preview = self.request.session.get(f"vat_import_{obj.pk}")
        context["import_preview"] = preview
        if preview:
            context["import_lines"] = [(IMPORT_LABELS.get(f, f), v) for f, v in preview["totals"].items() if v != "0.00"]
        return context


IMPORT_LABELS = {
    **{field: f"{box} {name}" for box, name, field in EMIRATE_BOXES},
    "tourist_refunds_aed": "2 Tourist refunds",
    "reverse_charge_supplies_aed": "3 Reverse charge",
    "zero_rated_supplies_aed": "4 Zero-rated",
    "exempt_supplies_aed": "5 Exempt",
    "imports_aed": "6 Imports",
    "standard_rated_expenses_aed": "9 Standard-rated expenses",
    "recoverable_input_vat_aed": "9 Recoverable VAT",
}


class VATImportTemplateView(CapabilityRequiredMixin, View):
    def get(self, request):
        response = HttpResponse(importer.template_csv(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="vat-register-template.csv"'
        return response


class VATImportView(CapabilityRequiredMixin, View):
    """Step 1: upload and check the register. Step 2: apply the totals to the return."""

    required_capability = "prepare_returns"

    def _return(self, request, pk):
        obj = get_object_or_404(VAT201Return.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        if obj.is_filed:
            messages.error(request, "This return is filed and locked.")
            return None
        return obj

    def post(self, request, pk):
        obj = self._return(request, pk)
        if obj is None:
            return redirect("vat:detail", pk=pk)
        key = f"vat_import_{obj.pk}"
        action = request.POST.get("action", "check")

        if action == "discard":
            request.session.pop(key, None)
            return redirect("vat:detail", pk=pk)

        if action == "apply":
            preview = request.session.get(key)
            if not preview or preview.get("errors"):
                messages.error(request, "Upload and check a file first.")
                return redirect("vat:detail", pk=pk)
            with transaction.atomic():
                obj = VAT201Return.objects.select_for_update().get(pk=obj.pk)
                for field, value in preview["totals"].items():
                    setattr(obj, field, Decimal(value))
                obj.save()
                VATImportBatch.objects.create(vat_return=obj, filename=preview["filename"][:255], sha256=preview["sha256"],
                                              rows=preview["rows"], totals=preview["totals"], imported_by=request.user)
            request.session.pop(key, None)
            log_event(request, AuditLog.Action.VAT_DATA_IMPORTED, "VAT201Return", obj.pk,
                      f"Imported {preview['rows']} rows from {preview['filename']} (sha256 {preview['sha256'][:12]}…) "
                      f"into VAT return {obj.tax_period} for {obj.client.legal_name}.")
            messages.success(request, f"Imported {preview['rows']} rows. The boxes were replaced with the file's totals; "
                                      "review them and adjust Box 7 or Box 10 if needed.")
            return redirect("vat:detail", pk=pk)

        upload = request.FILES.get("register")
        if not upload:
            messages.error(request, "Choose a .csv or .xlsx file.")
            return redirect("vat:detail", pk=pk)
        try:
            result = importer.parse(upload, obj.period_start, obj.period_end)
        except importer.ImportError_ as exc:
            messages.error(request, str(exc))
            return redirect("vat:detail", pk=pk)
        if result.rows == 0 and not result.errors:
            messages.error(request, "No usable rows found in the file.")
            return redirect("vat:detail", pk=pk)
        request.session[key] = {
            "filename": result.filename, "sha256": result.sha256, "rows": result.rows, "skipped": result.skipped,
            "errors": result.errors, "totals": result.totals,
            "duplicate": obj.imports.filter(sha256=result.sha256).exists(),
        }
        return redirect(f"{reverse('vat:detail', args=[pk])}#import")


class VATReturnCreateView(CapabilityRequiredMixin, CreateView):
    required_capability = "prepare_returns"
    model = VAT201Return
    form_class = VAT201ReturnForm
    template_name = "vat/vat_return_form.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get("client"):
            initial["client"] = self.request.GET["client"]
        return initial

    def form_valid(self, form):
        form.instance.prepared_by = self.request.user
        response = super().form_valid(form)
        obj = self.object
        log_event(self.request, AuditLog.Action.VAT_RETURN_UPDATED, "VAT201Return", obj.pk,
                  f"Created VAT return {obj.tax_period} for {obj.client.legal_name} (net VAT AED {obj.net_vat_due_aed}).")
        record_workflow(self.request, obj, None)
        obj.save()
        messages.success(self.request, f"VAT return for '{obj.client.legal_name}' saved.")
        return response


class VATReturnUpdateView(CapabilityRequiredMixin, ClientScopedMixin, UpdateView):
    required_capability = "prepare_returns"
    model = VAT201Return
    form_class = VAT201ReturnForm
    template_name = "vat/vat_return_form.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            obj = self.get_object()
            if obj.is_filed:
                messages.error(request, "This return has been filed and is locked. An Admin can reopen it if it must be amended.")
                return redirect("vat:detail", pk=obj.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        previous_status = VAT201Return.objects.get(pk=self.object.pk).status
        changed = ", ".join(form.changed_data) or "no fields"
        response = super().form_valid(form)
        obj = self.object
        log_event(self.request, AuditLog.Action.VAT_RETURN_UPDATED, "VAT201Return", obj.pk,
                  f"Updated VAT return {obj.tax_period} for {obj.client.legal_name}: {changed}. Status: {obj.status}.")
        record_workflow(self.request, obj, previous_status)
        obj.save()
        messages.success(self.request, f"VAT return for '{obj.client.legal_name}' updated.")
        return response


class VATReturnReopenView(CapabilityRequiredMixin, View):
    """Admin only: unlock a filed return so it can be amended (reason required)."""

    required_capability = "reopen_returns"

    def post(self, request, pk):
        obj = get_object_or_404(VAT201Return.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "Give a reason for reopening the return.")
            return redirect("vat:detail", pk=pk)
        previous = obj.status
        obj.status = VAT201Return.Status.PARTNER_APPROVED
        obj.filed_at = None
        obj.save()
        log_event(request, AuditLog.Action.RETURN_REOPENED, "VAT201Return", obj.pk,
                  f"Reopened VAT return {obj.tax_period} for {obj.client.legal_name} (was {previous}). Reason: {reason[:300]}")
        messages.warning(request, "Return reopened for amendment.")
        return redirect("vat:update", pk=pk)
