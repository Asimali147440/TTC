import csv
from datetime import timedelta

from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.models import AuditLog
from apps.billing.models import Invoice, RecurringInvoice
from apps.clients.models import Client
from apps.compliance import deadlines, einvoicing
from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, can, visible_client_ids, visible_clients
from apps.core.utils import csv_safe
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return


class DashboardView(CapabilityRequiredMixin, TemplateView):
    template_name = "dashboard/index.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        client_ids = visible_client_ids(user)

        counts = visible_clients(user).aggregate(
            total=Count("pk"),
            active=Count("pk", filter=Q(status=Client.Status.ACTIVE)),
            mainland=Count("pk", filter=Q(jurisdiction=Client.Jurisdiction.MAINLAND)),
            freezone=Count("pk", filter=Q(jurisdiction__in=[Client.Jurisdiction.FREE_ZONE, Client.Jurisdiction.DESIGNATED_FREE_ZONE])),
        )
        context.update(total_clients=counts["total"], active_clients=counts["active"],
                       mainland_clients=counts["mainland"], freezone_clients=counts["freezone"])

        vat = VAT201Return.objects.filter(client__in=client_ids)
        vat_open = vat.exclude(status__in=VAT201Return.FILED_STATUSES)
        context.update(
            pending_vat_count=vat_open.count(),
            overdue_vat_count=vat_open.filter(due_date__lt=today).count(),
            filed_vat_count=vat.filter(status__in=VAT201Return.FILED_STATUSES).count(),
            upcoming_vat_returns=vat_open.select_related("client").order_by("due_date")[:5],
        )

        ct = CorporateTaxFiling.objects.filter(client__in=client_ids)
        ct_open = ct.exclude(status__in=CorporateTaxFiling.FILED_STATUSES)
        context.update(
            pending_ct_count=ct_open.count(),
            overdue_ct_count=ct_open.filter(statutory_due_date__lt=today).count(),
            filed_ct_count=ct.filter(status__in=CorporateTaxFiling.FILED_STATUSES).count(),
            upcoming_ct_filings=ct_open.select_related("client").order_by("statutory_due_date")[:5],
        )

        invoices = Invoice.objects.filter(client__in=client_ids).exclude(status=Invoice.Status.CANCELLED)
        totals = invoices.aggregate(billed=Sum("total_amount_aed"), collected=Sum("paid_amount_aed"),
                                    credited=Sum("credited_amount_aed"))
        billed, collected = (totals["billed"] or 0) - (totals["credited"] or 0), totals["collected"] or 0
        open_invoices = invoices.exclude(status__in=[Invoice.Status.PAID, Invoice.Status.CREDITED, Invoice.Status.DRAFT])
        outstanding = open_invoices.aggregate(
            t=Sum(F("total_amount_aed") - F("credited_amount_aed") - F("paid_amount_aed")))["t"] or 0
        context.update(
            total_billed_aed=billed,
            total_collected_aed=collected,
            outstanding_aed=max(0, outstanding),
            overdue_invoice_count=open_invoices.filter(due_date__lt=today).count(),
            recent_invoices=invoices.select_related("client")[:5],
        )

        logs = AuditLog.objects.select_related("user")
        if not can(user, "view_audit_log"):
            logs = logs.filter(user=user)
        context["recent_audit_logs"] = logs[:8]
        context["today"] = today

        # v3: one list of what needs doing next, for this user's clients only.
        mine = Client.objects.filter(Q(assigned_consultant=user) | Q(team=user)).values("pk")
        my_items = deadlines.collect(user, today, today + timedelta(days=30), client_ids=mine, include_einvoicing=True)
        context["my_deadlines"] = my_items[:8]
        context["my_overdue_count"] = sum(1 for d in my_items if d.overdue)
        ready = [einvoicing.readiness(c, today) for c in visible_clients(user).filter(status=Client.Status.ACTIVE)]
        context["einvoicing_summary"] = {
            "overdue": sum(1 for r in ready if r.status in ("ASP overdue", "go-live overdue")),
            "unassessed": sum(1 for r in ready if r.status == "not assessed"),
            "live": sum(1 for r in ready if r.status == "live"),
        }
        context["recurring_due"] = RecurringInvoice.objects.filter(
            client__in=client_ids, active=True, next_issue_date__lte=today).count()
        return context


class ReportSummaryView(CapabilityRequiredMixin, TemplateView):
    template_name = "reports/summary.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        clients = visible_clients(user)
        client_ids = visible_client_ids(user)
        context["clients_by_jurisdiction"] = clients.values("jurisdiction").annotate(total=Count("id")).order_by("jurisdiction")
        context["clients_by_emirate"] = clients.values("emirate").annotate(total=Count("id")).order_by("emirate")
        context["vat_by_status"] = (VAT201Return.objects.filter(client__in=client_ids).values("status")
                                    .annotate(total=Count("id"), vat_sum=Sum("net_vat_due_aed")).order_by("status"))
        context["ct_by_status"] = (CorporateTaxFiling.objects.filter(client__in=client_ids).values("status")
                                   .annotate(total=Count("id"), tax_sum=Sum("tax_liability_aed")).order_by("status"))
        return context


def csv_response(filename):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")  # BOM so Excel opens Arabic names correctly
    return response


class ExportClientsCSVView(CapabilityRequiredMixin, View):
    required_capability = "export_data"

    def get(self, request, *args, **kwargs):
        response = csv_response(f"trackwise_clients_{timezone.localdate():%Y%m%d}.csv")
        writer = csv.writer(response)
        writer.writerow(["Legal Name", "TRN", "Trade License No", "Authority", "Jurisdiction", "Emirate", "Status",
                         "Contact Person", "Email", "Phone"])
        rows = 0
        for c in visible_clients(request.user).order_by("legal_name"):
            writer.writerow([csv_safe(v) for v in (c.legal_name, c.trn, c.trade_license_no, c.licensing_authority,
                                                   c.jurisdiction, c.emirate, c.status, c.contact_person, c.email, c.phone)])
            rows += 1
        log_event(request, AuditLog.Action.DATA_EXPORTED, "Client", "", f"Exported {rows} clients to CSV.")
        return response


class ExportVATCSVView(CapabilityRequiredMixin, View):
    required_capability = "export_data"

    def get(self, request, *args, **kwargs):
        response = csv_response(f"trackwise_vat_returns_{timezone.localdate():%Y%m%d}.csv")
        writer = csv.writer(response)
        writer.writerow(["Client Name", "TRN", "Period", "Period Start", "Period End", "Due Date",
                         "Standard Supplies (AED)", "Output VAT (AED)", "Input VAT (AED)", "Net VAT Due (AED)",
                         "Status", "EmaraTax Reference"])
        rows = 0
        for v in VAT201Return.objects.filter(client__in=visible_client_ids(request.user)).select_related("client"):
            writer.writerow([csv_safe(x) for x in (
                v.client.legal_name, v.client.trn, v.tax_period, v.period_start, v.period_end, v.due_date,
                v.standard_rated_supplies_aed, v.total_output_vat_aed, v.total_input_vat_aed, v.net_vat_due_aed,
                v.status, v.emara_tax_arn)])
            rows += 1
        log_event(request, AuditLog.Action.DATA_EXPORTED, "VAT201Return", "", f"Exported {rows} VAT returns to CSV.")
        return response
