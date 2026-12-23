from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from apps.accounts.models import AuditLog
from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, ClientScopedMixin, visible_client_ids

from apps.compliance.penalties import estimate_for_ct
from apps.core.history import change_rows

from .forms import CorporateTaxFilingForm
from .models import CorporateTaxFiling


def record_workflow(request, obj, previous_status):
    now = timezone.now()
    if obj.status == CorporateTaxFiling.Status.PARTNER_REVIEW and previous_status != obj.status:
        obj.approved_by, obj.approved_at = request.user, now
        log_event(request, AuditLog.Action.RETURN_APPROVED, "CorporateTaxFiling", obj.pk,
                  f"Approved CT return {obj.financial_year_label} for {obj.client.legal_name}.")
    if obj.status in CorporateTaxFiling.FILED_STATUSES and previous_status not in CorporateTaxFiling.FILED_STATUSES:
        obj.filed_at = now
        if obj.approved_by is None:
            obj.approved_by, obj.approved_at = request.user, now
        log_event(request, AuditLog.Action.RETURN_FILED, "CorporateTaxFiling", obj.pk,
                  f"Marked CT return {obj.financial_year_label} for {obj.client.legal_name} as filed ({obj.fta_ack_number}).")


class CorporateTaxDashboardView(CapabilityRequiredMixin, ClientScopedMixin, ListView):
    model = CorporateTaxFiling
    template_name = "corporatetax/ct_dashboard.html"
    context_object_name = "ct_filings"
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset().select_related("client")
        if self.request.GET.get("status"):
            qs = qs.filter(status=self.request.GET["status"].strip())
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(client__legal_name__icontains=q) | Q(client__trn__icontains=q) | Q(fta_ack_number__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scoped = CorporateTaxFiling.objects.filter(client__in=visible_client_ids(self.request.user))
        open_filings = scoped.exclude(status__in=CorporateTaxFiling.FILED_STATUSES)
        today = timezone.localdate()
        context.update(
            pending_count=open_filings.count(),
            overdue_count=open_filings.filter(statutory_due_date__lt=today).count(),
            filed_count=scoped.filter(status__in=CorporateTaxFiling.FILED_STATUSES).count(),
            total_ct_liability_aed=open_filings.aggregate(total=Sum("tax_liability_aed"))["total"] or 0,
            selected_status=self.request.GET.get("status", ""),
            search_query=self.request.GET.get("q", ""),
            today=today,
        )
        return context


class CorporateTaxDetailView(CapabilityRequiredMixin, ClientScopedMixin, DetailView):
    model = CorporateTaxFiling
    template_name = "corporatetax/ct_detail.html"
    context_object_name = "filing"

    def get_queryset(self):
        return super().get_queryset().select_related("client", "prepared_by", "approved_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["penalty"], context["penalty_note"] = estimate_for_ct(self.object, timezone.localdate())
        context["history_rows"] = change_rows(self.object)
        return context


class CorporateTaxCreateView(CapabilityRequiredMixin, CreateView):
    required_capability = "prepare_returns"
    model = CorporateTaxFiling
    form_class = CorporateTaxFilingForm
    template_name = "corporatetax/ct_form.html"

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
        log_event(self.request, AuditLog.Action.CT_RETURN_UPDATED, "CorporateTaxFiling", obj.pk,
                  f"Created CT computation {obj.financial_year_label} for {obj.client.legal_name} "
                  f"(tax AED {obj.tax_liability_aed}, regime: {obj.tax_regime_applied}).")
        record_workflow(self.request, obj, None)
        obj.save()
        messages.success(self.request, f"Corporate Tax filing for '{obj.client.legal_name}' saved.")
        return response


class CorporateTaxUpdateView(CapabilityRequiredMixin, ClientScopedMixin, UpdateView):
    required_capability = "prepare_returns"
    model = CorporateTaxFiling
    form_class = CorporateTaxFilingForm
    template_name = "corporatetax/ct_form.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            obj = self.get_object()
            if obj.is_filed:
                messages.error(request, "This return has been filed and is locked. An Admin can reopen it if it must be amended.")
                return redirect("corporatetax:detail", pk=obj.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        previous_status = CorporateTaxFiling.objects.get(pk=self.object.pk).status
        changed = ", ".join(form.changed_data) or "no fields"
        response = super().form_valid(form)
        obj = self.object
        log_event(self.request, AuditLog.Action.CT_RETURN_UPDATED, "CorporateTaxFiling", obj.pk,
                  f"Updated CT computation {obj.financial_year_label} for {obj.client.legal_name}: {changed}. "
                  f"Tax AED {obj.tax_liability_aed}; status {obj.status}.")
        record_workflow(self.request, obj, previous_status)
        obj.save()
        messages.success(self.request, f"Corporate Tax filing for '{obj.client.legal_name}' updated.")
        return response


class CorporateTaxReopenView(CapabilityRequiredMixin, View):
    required_capability = "reopen_returns"

    def post(self, request, pk):
        obj = get_object_or_404(CorporateTaxFiling.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "Give a reason for reopening the return.")
            return redirect("corporatetax:detail", pk=pk)
        previous = obj.status
        obj.status = CorporateTaxFiling.Status.PARTNER_REVIEW
        obj.filed_at = None
        obj.save()
        log_event(request, AuditLog.Action.RETURN_REOPENED, "CorporateTaxFiling", obj.pk,
                  f"Reopened CT return {obj.financial_year_label} for {obj.client.legal_name} (was {previous}). Reason: {reason[:300]}")
        messages.warning(request, "Return reopened for amendment.")
        return redirect("corporatetax:update", pk=pk)
