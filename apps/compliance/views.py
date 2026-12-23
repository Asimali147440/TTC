import secrets
from collections import OrderedDict
from datetime import timedelta
from itertools import chain

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.models import AuditLog, UserProfile
from apps.billing.models import Invoice
from apps.clients.models import Client
from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, visible_client_ids, visible_clients
from apps.core.utils import absolute_url
from apps.corporatetax.models import CorporateTaxFiling
from apps.documents.models import ClientDocument
from apps.vat.models import VAT201Return

from . import deadlines, einvoicing, generator, ical


class CalendarView(CapabilityRequiredMixin, TemplateView):
    template_name = "compliance/calendar.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        try:
            days = max(7, min(int(self.request.GET.get("days", settings.CALENDAR_HORIZON_DAYS)), 400))
        except ValueError:
            days = settings.CALENDAR_HORIZON_DAYS
        ids = visible_client_ids(self.request.user)
        if self.request.GET.get("mine") == "1":
            ids = Client.objects.filter(Q(assigned_consultant=self.request.user) | Q(team=self.request.user)).values("pk")
        items = deadlines.collect(self.request.user, today, today + timedelta(days=days), client_ids=ids)
        kind = self.request.GET.get("kind", "")
        if kind:
            items = [d for d in items if d.kind == kind]
        overdue = [d for d in items if d.overdue]
        months = OrderedDict()
        for d in items:
            if not d.overdue:
                months.setdefault(d.date.strftime("%B %Y"), []).append(d)
        context.update(
            today=today, days=days, kind=kind, mine=self.request.GET.get("mine") == "1",
            overdue=overdue, months=months, total=len(items),
            penalty_total=sum((d.penalty for d in overdue), 0),
            kinds=["VAT return", "Corporate Tax return", "E-invoicing"],
        )
        return context


class GenerateReturnsView(CapabilityRequiredMixin, View):
    required_capability = "prepare_returns"

    def post(self, request):
        today = timezone.localdate()
        clients = visible_clients(request.user)
        vat = generator.create_vat_returns(clients, today)
        ct = generator.create_ct_filings(clients, today)
        if vat or ct:
            log_event(request, AuditLog.Action.RETURNS_GENERATED, "Compliance", "",
                      f"Created {len(vat)} VAT return(s) and {len(ct)} CT filing(s) from client tax calendars.")
            messages.success(request, f"Created {len(vat)} VAT return(s) and {len(ct)} Corporate Tax filing(s).")
        else:
            messages.info(request, "Nothing to create: every started tax period already has a return. "
                                   "Set 'Next VAT period starts' and CT periods on each client to use this.")
        return redirect(request.POST.get("next") or "compliance:calendar")


class CalendarFeedView(View):
    """Private iCalendar feed (Outlook, Google, Apple). The secret token in the link is the key."""

    def get(self, request, token):
        if len(token) < 32:
            raise Http404
        key = f"icsfeed:{token[:16]}"
        hits = cache.get_or_set(key, 0, 3600)
        if hits > 120:
            return HttpResponse("Too many requests.", status=429, content_type="text/plain")
        cache.incr(key)
        profile = UserProfile.objects.select_related("user").filter(calendar_token=token, user__is_active=True).first()
        if profile is None:
            raise Http404
        user = profile.user
        today = timezone.localdate()
        items = deadlines.collect(user, today, today + timedelta(days=400))
        body = ical.build(items, f"Tax deadlines – {settings.FIRM_NAME or 'Trackwise'}", absolute_url("", request))
        response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
        response["Content-Disposition"] = 'inline; filename="tax-deadlines.ics"'
        response["Cache-Control"] = "private, no-store"
        return response


class CalendarTokenView(CapabilityRequiredMixin, View):
    def post(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        had = bool(profile.calendar_token)
        if request.POST.get("action") == "remove":
            profile.calendar_token = None
            message = "Calendar link switched off."
        else:
            profile.calendar_token = secrets.token_urlsafe(32)
            message = "New calendar link created." + (" The old link no longer works." if had else "")
        profile.save(update_fields=["calendar_token"])
        log_event(request, AuditLog.Action.CALENDAR_FEED_RESET, "UserProfile", request.user.pk, message)
        messages.success(request, message)
        return redirect("accounts:profile")


class EInvoicingView(CapabilityRequiredMixin, TemplateView):
    template_name = "compliance/einvoicing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        rows = []
        for client in visible_clients(self.request.user).filter(status=Client.Status.ACTIVE).select_related("assigned_consultant").order_by("legal_name"):
            rows.append((client, einvoicing.readiness(client, today)))
        order = {"ASP overdue": 0, "go-live overdue": 1, "not assessed": 2, "on track": 3, "live": 4, "excluded": 5}
        rows.sort(key=lambda r: (order.get(r[1].status, 9), r[1].next_date or today, r[0].legal_name))
        counts = {}
        for _, r in rows:
            counts[r.status] = counts.get(r.status, 0) + 1
        context.update(rows=rows, counts=counts, today=today, phases=settings.EINVOICING_PHASES,
                       penalty=settings.EINVOICING_DELAY_PENALTY_MONTHLY_AED)
        return context


class SearchView(CapabilityRequiredMixin, TemplateView):
    template_name = "compliance/search.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        q = self.request.GET.get("q", "").strip()[:100]
        context["q"] = q
        if len(q) < 2:
            context["groups"] = []
            return context
        ids = visible_client_ids(self.request.user)
        clients = visible_clients(self.request.user).filter(
            Q(legal_name__icontains=q) | Q(trade_name__icontains=q) | Q(arabic_name__icontains=q) | Q(trn__icontains=q)
            | Q(corporate_tax_trn__icontains=q) | Q(trade_license_no__icontains=q) | Q(email__icontains=q)
            | Q(contact_person__icontains=q))[:10]
        invoices = Invoice.objects.filter(client__in=ids).filter(
            Q(invoice_number__icontains=q) | Q(client__legal_name__icontains=q)).select_related("client")[:10]
        vat = VAT201Return.objects.filter(client__in=ids).filter(
            Q(tax_period__icontains=q) | Q(emara_tax_arn__icontains=q) | Q(client__legal_name__icontains=q)).select_related("client")[:10]
        ct = CorporateTaxFiling.objects.filter(client__in=ids).filter(
            Q(financial_year_label__icontains=q) | Q(fta_ack_number__icontains=q) | Q(client__legal_name__icontains=q)).select_related("client")[:10]
        docs = ClientDocument.objects.filter(client__in=ids).filter(
            Q(title__icontains=q) | Q(original_filename__icontains=q) | Q(client__legal_name__icontains=q)).select_related("client")[:10]
        groups = [
            ("Clients", [(c.legal_name, c.trn or c.trade_license_no, c.get_absolute_url()) for c in clients]),
            ("Tax invoices", [(i.invoice_number, i.client.legal_name, i.get_absolute_url()) for i in invoices]),
            ("VAT returns", [(r.tax_period, r.client.legal_name, r.get_absolute_url()) for r in vat]),
            ("Corporate Tax", [(f.financial_year_label, f.client.legal_name, f.get_absolute_url()) for f in ct]),
            ("Documents", [(d.title, d.client.legal_name, reverse("documents:download", args=[d.pk])) for d in docs]),
        ]
        context["groups"] = [g for g in groups if g[1]]
        context["count"] = sum(len(g[1]) for g in context["groups"])
        return context
