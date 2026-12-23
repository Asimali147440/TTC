"""All upcoming and overdue deadlines a user can see, from one place (calendar page, feed, emails)."""
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse

from apps.clients.models import Client
from apps.core.permissions import visible_client_ids, visible_clients
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return

from . import einvoicing, penalties


@dataclass
class Deadline:
    date: object
    kind: str
    title: str
    client: object
    url: str
    uid: str
    amount: Decimal = None
    penalty: Decimal = Decimal("0.00")
    penalty_note: str = ""
    today: object = None
    assignee: object = None
    tags: list = field(default_factory=list)

    @property
    def days_left(self):
        return (self.date - self.today).days

    @property
    def overdue(self):
        return self.date < self.today

    @property
    def urgency(self):
        if self.overdue:
            return "danger"
        if self.days_left <= 7:
            return "warning"
        return "secondary"


def collect(user, today, until, client_ids=None, include_einvoicing=True):
    """Deadlines up to `until`, plus everything already overdue, for clients the user may see."""
    ids = client_ids if client_ids is not None else visible_client_ids(user)
    items = []

    vat = (VAT201Return.objects.filter(client__in=ids, due_date__lte=until)
           .exclude(status__in=VAT201Return.FILED_STATUSES).select_related("client", "client__assigned_consultant"))
    for r in vat:
        amount, note = penalties.estimate_for_vat(r, today)
        items.append(Deadline(r.due_date, "VAT return", f"VAT return {r.tax_period}", r.client,
                              reverse("vat:detail", args=[r.pk]), f"vat-{r.pk}", r.net_vat_due_aed, amount, note,
                              today, r.client.assigned_consultant, [r.status]))

    ct = (CorporateTaxFiling.objects.filter(client__in=ids, statutory_due_date__lte=until)
          .exclude(status__in=CorporateTaxFiling.FILED_STATUSES).select_related("client", "client__assigned_consultant"))
    for f in ct:
        amount, note = penalties.estimate_for_ct(f, today)
        items.append(Deadline(f.statutory_due_date, "Corporate Tax return", f"CT return {f.financial_year_label}",
                              f.client, reverse("corporatetax:detail", args=[f.pk]), f"ct-{f.pk}", f.tax_liability_aed,
                              amount, note, today, f.client.assigned_consultant, [f.status]))

    if include_einvoicing:
        clients = (Client.objects.filter(pk__in=ids, status=Client.Status.ACTIVE)
                   .exclude(einvoicing_band="").exclude(einvoicing_band="excluded")
                   .filter(einvoicing_live_on=None).select_related("assigned_consultant"))
        for c in clients:
            r = einvoicing.readiness(c, today)
            if not r.asp_by:
                continue
            url = reverse("compliance:einvoicing")
            if not c.einvoicing_asp_appointed_on and r.asp_by <= until:
                items.append(Deadline(r.asp_by, "E-invoicing", "Appoint e-invoicing service provider (ASP)", c, url,
                                      f"einv-asp-{c.pk}", None, Decimal("0.00"), "", today, c.assigned_consultant))
            if r.live_on <= until:
                items.append(Deadline(r.live_on, "E-invoicing", "E-invoicing go-live", c, url, f"einv-live-{c.pk}",
                                      None, Decimal("0.00"), "", today, c.assigned_consultant))

    items.sort(key=lambda d: (d.date, d.client.legal_name))
    return items


def for_user_digest(user, today, days_ahead):
    """Reminder email content: own clients' deadlines; partners/admins also see everything overdue."""
    from django.db.models import Q

    from apps.core.permissions import can

    own_ids = Client.objects.filter(Q(assigned_consultant=user) | Q(team=user)).values("pk")
    items = collect(user, today, today + timedelta(days=days_ahead), client_ids=own_ids)
    if can(user, "view_all_clients"):
        seen = {d.uid for d in items}
        items += [d for d in collect(user, today, today, client_ids=visible_clients(user).values("pk"))
                  if d.overdue and d.uid not in seen]
        items.sort(key=lambda d: (d.date, d.client.legal_name))
    return items
