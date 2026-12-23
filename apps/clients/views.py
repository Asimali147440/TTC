import json
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.forms.models import model_to_dict
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.accounts.models import AuditLog
from apps.compliance import deadlines
from apps.compliance.einvoicing import readiness as einvoicing_readiness
from apps.core.audit import log_event
from apps.core.history import change_rows
from apps.core.permissions import CapabilityRequiredMixin, can, deny, visible_clients
from apps.core.throttle import api_rate_limit

from .forms import API_FIELD_MAP, ClientForm
from .models import Client, annotate_record_counts


class VisibleClientMixin:
    """Every client view only ever looks inside the clients this user may see."""

    def get_queryset(self):
        return visible_clients(self.request.user).select_related("assigned_consultant")


class ClientListView(CapabilityRequiredMixin, VisibleClientMixin, ListView):
    model = Client
    template_name = "clients/client_list.html"
    context_object_name = "clients"
    paginate_by = 20

    SORTS = {
        "name_asc": "legal_name", "name_desc": "-legal_name", "date_desc": "-created_at",
        "date_asc": "created_at", "trn_asc": "trn",
    }

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.GET
        status = params.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)
        elif params.get("show_archived", "false").lower() != "true":
            qs = qs.exclude(status=Client.Status.ARCHIVED)
        q = params.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(legal_name__icontains=q) | Q(trade_name__icontains=q) | Q(arabic_name__icontains=q)
                | Q(trn__icontains=q) | Q(corporate_tax_trn__icontains=q) | Q(trade_license_no__icontains=q)
                | Q(contact_person__icontains=q) | Q(email__icontains=q)
            )
        jurisdiction = params.get("jurisdiction", "").strip()
        if jurisdiction:
            qs = qs.filter(jurisdiction=jurisdiction)
        return qs.order_by(self.SORTS.get(params.get("sort", "name_asc"), "legal_name"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        counts = visible_clients(self.request.user).aggregate(
            total=Count("pk"),
            active=Count("pk", filter=Q(status=Client.Status.ACTIVE)),
            archived=Count("pk", filter=Q(status=Client.Status.ARCHIVED)),
            mainland=Count("pk", filter=Q(jurisdiction=Client.Jurisdiction.MAINLAND)),
            freezone=Count("pk", filter=Q(jurisdiction__in=[Client.Jurisdiction.FREE_ZONE, Client.Jurisdiction.DESIGNATED_FREE_ZONE])),
        )
        params = self.request.GET
        context.update(
            search_query=params.get("q", ""),
            selected_jurisdiction=params.get("jurisdiction", ""),
            selected_status=params.get("status", ""),
            selected_sort=params.get("sort", "name_asc"),
            total_clients_count=counts["total"],
            active_clients_count=counts["active"],
            archived_clients_count=counts["archived"],
            mainland_count=counts["mainland"],
            freezone_count=counts["freezone"],
        )
        return context


class ClientDetailView(CapabilityRequiredMixin, VisibleClientMixin, DetailView):
    model = Client
    template_name = "clients/client_detail.html"
    context_object_name = "client"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        client = self.object
        context["vat_returns"] = client.vat_returns.order_by("-due_date")[:6]
        context["ct_filings"] = client.corporate_tax_filings.order_by("-statutory_due_date")[:6]
        context["invoices"] = client.invoices.order_by("-date")[:6]
        context["documents"] = client.documents.order_by("-uploaded_at")[:6]
        context["records_summary"] = client.financial_records_summary
        context["history_rows"] = change_rows(client)
        context["einvoicing"] = einvoicing_readiness(client, timezone.localdate())
        context["recurring"] = client.recurring_invoices.filter(active=True)[:5]
        context["upcoming"] = deadlines.collect(self.request.user, timezone.localdate(),
                                                timezone.localdate() + timedelta(days=120), client_ids=[client.pk])[:6]
        return context


class ClientCreateView(CapabilityRequiredMixin, CreateView):
    required_capability = "edit_clients"
    model = Client
    form_class = ClientForm
    template_name = "clients/client_form.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        if not can(self.request.user, "assign_clients"):
            form.instance.assigned_consultant = self.request.user
            form.instance.status = Client.Status.ACTIVE
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.CLIENT_CREATED, "Client", self.object.pk,
                  f"Created client {self.object.legal_name} (TRN: {self.object.trn or 'none'}).")
        messages.success(self.request, f"Client '{self.object.legal_name}' added.")
        return response


class ClientUpdateView(CapabilityRequiredMixin, VisibleClientMixin, UpdateView):
    required_capability = "edit_clients"
    model = Client
    form_class = ClientForm
    template_name = "clients/client_form.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        changed = ", ".join(form.changed_data) or "no fields"
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.CLIENT_UPDATED, "Client", self.object.pk,
                  f"Updated {self.object.legal_name}: {changed}.")
        messages.success(self.request, f"Client '{self.object.legal_name}' updated.")
        return response


class ClientArchiveView(CapabilityRequiredMixin, View):
    required_capability = "archive_clients"

    def post(self, request, pk):
        client = get_object_or_404(visible_clients(request.user), pk=pk)
        client.archive()
        log_event(request, AuditLog.Action.CLIENT_ARCHIVED, "Client", client.pk,
                  f"Archived {client.legal_name}; all records retained.")
        messages.success(request, f"'{client.legal_name}' archived. Its records are kept.")
        return redirect("clients:list")


class ClientRestoreView(CapabilityRequiredMixin, View):
    required_capability = "archive_clients"

    def post(self, request, pk):
        client = get_object_or_404(visible_clients(request.user), pk=pk)
        client.restore()
        log_event(request, AuditLog.Action.CLIENT_RESTORED, "Client", client.pk, f"Restored {client.legal_name}.")
        messages.success(request, f"'{client.legal_name}' restored to Active.")
        return redirect("clients:list")


class ClientDeleteView(CapabilityRequiredMixin, VisibleClientMixin, DeleteView):
    """Permanent deletion: Admin only, and only for a client with no records of any kind."""

    required_capability = "delete_clients"
    model = Client
    template_name = "clients/client_confirm_delete.html"
    success_url = reverse_lazy("clients:list")

    def form_valid(self, form):
        client = self.object
        if client.has_financial_records:
            total = client.financial_records_summary["total_financial_records"]
            messages.error(self.request, f"'{client.legal_name}' has {total} record(s) that must be kept. Archive it instead.")
            return redirect("clients:detail", pk=client.pk)
        name, pk, trn = client.legal_name, client.pk, client.trn
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.CLIENT_DELETED, "Client", pk,
                  f"Permanently deleted {name} (TRN: {trn or 'none'}); it had no records.")
        messages.warning(self.request, f"'{name}' was permanently deleted.")
        return response


# ==============================================================================
# JSON API (session login + CSRF token; same permissions as the web pages)
# ==============================================================================
def client_to_dict(c):
    summary = c.financial_records_summary
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "id": c.pk,
        "legalName": c.legal_name,
        "tradeName": c.trade_name,
        "arabicName": c.arabic_name,
        "isTrnPending": c.is_trn_pending,
        "trn": c.trn,
        "corporateTaxTrn": c.corporate_tax_trn,
        "tradeLicenseNo": c.trade_license_no,
        "licensingAuthority": c.licensing_authority,
        "jurisdiction": c.jurisdiction,
        "emirate": c.emirate,
        "entityType": c.entity_type,
        "fyEndMonth": c.fy_end_date,
        "isVatRegistered": c.is_vat_registered,
        "vatEffectiveDate": iso(c.vat_effective_date),
        "vatFilingFrequency": c.vat_filing_frequency,
        "vatFirstDueDate": iso(c.vat_first_due_date),
        "vatNextPeriodStart": iso(c.vat_next_period_start),
        "einvoicingBand": c.einvoicing_band,
        "einvoicingAsp": c.einvoicing_asp,
        "einvoicingAspAppointedOn": iso(c.einvoicing_asp_appointed_on),
        "einvoicingLiveOn": iso(c.einvoicing_live_on),
        "vatScopeOfWork": c.vat_scope_of_work,
        "isCorporateTaxRegistered": c.is_corporate_tax_registered,
        "ctPeriodStart": iso(c.ct_period_start),
        "ctPeriodEnd": iso(c.ct_period_end),
        "ctStatutoryDueDate": iso(c.ct_statutory_due_date),
        "ctScopeOfWork": c.ct_scope_of_work,
        "ctTaxRate": c.ct_tax_rate,
        "qualifyingFreeZonePerson": c.qualifying_free_zone_person,
        "contactPerson": c.contact_person,
        "phone": c.phone,
        "email": c.email,
        "physicalAddress": c.physical_address,
        "assignedConsultantId": c.assigned_consultant_id,
        "teamIds": [u.pk for u in c.team.all()],
        "status": c.status,
        "hasFinancialRecords": summary["total_financial_records"] > 0,
        "financialRecordsSummary": summary,
        "createdAt": c.created_at.isoformat() if c.created_at else None,
        "updatedAt": c.updated_at.isoformat() if c.updated_at else None,
    }


def api_error(message, status, **extra):
    return JsonResponse({"success": False, "error": message, **extra}, status=status)


def form_errors(form):
    reverse_map = {v: k for k, v in API_FIELD_MAP.items()}
    return {reverse_map.get(field, field): [str(e) for e in errors] for field, errors in form.errors.items()}


class ClientAPIBase(View):
    http_method_names = ["get", "post", "put", "delete"]

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return api_error("Authentication required.", 401)
        if not request.user.is_verified() and request.user.has_two_factor:
            return api_error("Two-factor verification required.", 401)
        return super().dispatch(request, *args, **kwargs)

    def require(self, request, capability):
        if not can(request.user, capability):
            from django.core.exceptions import PermissionDenied

            try:
                deny(request, f"API: missing capability '{capability}'")
            except PermissionDenied:
                return api_error("You do not have permission for this action.", 403)
        return None

    def body(self, request):
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def scoped(self, request):
        return annotate_record_counts(visible_clients(request.user)).prefetch_related("team")


class ClientAPIListCreateView(ClientAPIBase):
    """GET /clients/api/?q=&status=&jurisdiction=&page=  ·  POST /clients/api/"""

    @api_rate_limit
    def get(self, request):
        qs = self.scoped(request)
        q = request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(legal_name__icontains=q) | Q(trade_name__icontains=q) | Q(trn__icontains=q)
                           | Q(trade_license_no__icontains=q) | Q(contact_person__icontains=q))
        for param, field in (("jurisdiction", "jurisdiction"), ("status", "status")):
            value = request.GET.get(param, "").strip()
            if value and value != "All":
                qs = qs.filter(**{field: value})
        sort = {"name_desc": "-legal_name", "date_desc": "-created_at", "trn_asc": "trn"}.get(request.GET.get("sort"), "legal_name")
        page = Paginator(qs.order_by(sort), 50).get_page(request.GET.get("page"))
        return JsonResponse({
            "success": True,
            "count": page.paginator.count,
            "page": page.number,
            "pages": page.paginator.num_pages,
            "clients": [client_to_dict(c) for c in page.object_list],
        })

    @api_rate_limit
    def post(self, request):
        denied = self.require(request, "edit_clients")
        if denied:
            return denied
        body = self.body(request)
        if body is None:
            return api_error("Request body must be a JSON object.", 400)
        data = {API_FIELD_MAP[k]: v for k, v in body.items() if k in API_FIELD_MAP}
        data.setdefault("licensing_authority", Client.LicensingAuthority.DED_DUBAI)
        data.setdefault("jurisdiction", Client.Jurisdiction.MAINLAND)
        data.setdefault("emirate", Client.Emirate.DUBAI)
        data.setdefault("entity_type", Client.EntityType.LLC)
        data.setdefault("fy_end_date", "December 31")
        data.setdefault("status", Client.Status.ACTIVE)
        data.setdefault("vat_filing_frequency", Client.FilingFrequency.QUARTERLY)
        data.setdefault("ct_tax_rate", Client.CTRateBasis.STANDARD)
        form = ClientForm(data=data, user=request.user)
        if not form.is_valid():
            return api_error("Validation failed.", 400, fields=form_errors(form))
        client = form.save(commit=False)
        if not can(request.user, "assign_clients"):
            client.assigned_consultant = request.user
        client.save()
        log_event(request, AuditLog.Action.CLIENT_CREATED, "Client", client.pk, f"Created {client.legal_name} via API.")
        return JsonResponse({"success": True, "client": client_to_dict(annotate_record_counts(Client.objects).get(pk=client.pk))}, status=201)


class ClientAPIDetailUpdateDeleteView(ClientAPIBase):
    """GET / PUT / DELETE /clients/api/<id>/"""

    def get_client(self, request, pk):
        return self.scoped(request).filter(pk=pk).first()

    @api_rate_limit
    def get(self, request, pk):
        client = self.get_client(request, pk)
        if client is None:
            return api_error("Client not found.", 404)
        return JsonResponse({"success": True, "client": client_to_dict(client)})

    @api_rate_limit
    def put(self, request, pk):
        denied = self.require(request, "edit_clients")
        if denied:
            return denied
        client = self.get_client(request, pk)
        if client is None:
            return api_error("Client not found.", 404)
        body = self.body(request)
        if body is None:
            return api_error("Request body must be a JSON object.", 400)
        form_fields = ClientForm._meta.fields
        data = model_to_dict(client, fields=form_fields)
        data["team"] = [u.pk for u in data.get("team", [])]
        data.update({API_FIELD_MAP[k]: v for k, v in body.items() if k in API_FIELD_MAP})
        form = ClientForm(data=data, instance=client, user=request.user)
        if not form.is_valid():
            return api_error("Validation failed.", 400, fields=form_errors(form))
        changed = ", ".join(form.changed_data) or "no fields"
        form.save()
        log_event(request, AuditLog.Action.CLIENT_UPDATED, "Client", client.pk, f"Updated {client.legal_name} via API: {changed}.")
        return JsonResponse({"success": True, "client": client_to_dict(self.get_client(request, pk))})

    @api_rate_limit
    def delete(self, request, pk):
        denied = self.require(request, "delete_clients")
        if denied:
            return denied
        client = self.get_client(request, pk)
        if client is None:
            return api_error("Client not found.", 404)
        summary = client.financial_records_summary
        if summary["total_financial_records"]:
            return api_error("Client has records that must be kept. Archive it instead.", 409,
                             requiresArchive=True, financialRecordsSummary=summary)
        name, trn = client.legal_name, client.trn
        client.delete()
        log_event(request, AuditLog.Action.CLIENT_DELETED, "Client", pk, f"Permanently deleted {name} (TRN: {trn or 'none'}) via API.")
        return JsonResponse({"success": True, "deletedId": pk})


class ClientAPIArchiveView(ClientAPIBase):
    http_method_names = ["post"]

    @api_rate_limit
    def post(self, request, pk):
        denied = self.require(request, "archive_clients")
        if denied:
            return denied
        client = self.scoped(request).filter(pk=pk).first()
        if client is None:
            return api_error("Client not found.", 404)
        client.archive()
        log_event(request, AuditLog.Action.CLIENT_ARCHIVED, "Client", client.pk, f"Archived {client.legal_name} via API.")
        return JsonResponse({"success": True, "client": client_to_dict(client)})


class ClientAPIRestoreView(ClientAPIBase):
    http_method_names = ["post"]

    @api_rate_limit
    def post(self, request, pk):
        denied = self.require(request, "archive_clients")
        if denied:
            return denied
        client = self.scoped(request).filter(pk=pk).first()
        if client is None:
            return api_error("Client not found.", 404)
        client.restore()
        log_event(request, AuditLog.Action.CLIENT_RESTORED, "Client", client.pk, f"Restored {client.legal_name} via API.")
        return JsonResponse({"success": True, "client": client_to_dict(client)})
