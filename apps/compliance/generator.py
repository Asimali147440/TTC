"""Create the next VAT returns and Corporate Tax filings from each client's tax calendar."""
from datetime import timedelta

from apps.clients.models import Client
from apps.core.utils import add_months
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return

MAX_VAT_PERIODS_PER_RUN = 24
MAX_CT_PERIODS_PER_RUN = 10


def vat_period_label(start, end):
    if start.month == end.month and start.year == end.year:
        return f"{start:%B %Y}"
    return f"{start:%b} – {end:%b %Y} ({start:%d %b} – {end:%d %b %Y})"


def create_vat_returns(clients, today):
    created = []
    for client in clients.filter(is_vat_registered=True, status=Client.Status.ACTIVE).exclude(vat_next_period_start=None):
        months = {"Monthly": 1, "Quarterly": 3}.get(client.vat_filing_frequency)
        if not months:
            continue
        start = client.vat_next_period_start
        made = 0
        while start <= today and made < MAX_VAT_PERIODS_PER_RUN:
            end = add_months(start, months) - timedelta(days=1)
            overlaps = VAT201Return.objects.filter(client=client, period_start__lte=end, period_end__gte=start).exists()
            if not overlaps:
                created.append(VAT201Return.objects.create(
                    client=client, tax_period=vat_period_label(start, end), period_start=start, period_end=end,
                    return_frequency="Monthly" if months == 1 else "Quarterly",
                ))
                made += 1
            start = end + timedelta(days=1)
        if start != client.vat_next_period_start:
            Client.objects.filter(pk=client.pk).update(vat_next_period_start=start)
    return created


def create_ct_filings(clients, today):
    created = []
    qs = clients.filter(is_corporate_tax_registered=True, status=Client.Status.ACTIVE)
    for client in qs.exclude(ct_period_start=None).exclude(ct_period_end=None):
        start, end = client.ct_period_start, client.ct_period_end
        made = 0
        while start <= today and made < MAX_CT_PERIODS_PER_RUN:
            if not CorporateTaxFiling.objects.filter(client=client, period_start=start).exists():
                created.append(CorporateTaxFiling.objects.create(
                    client=client, period_start=start, period_end=end,
                    financial_year_label=f"FY {end.year} ({start:%d %b %Y} – {end:%d %b %Y})",
                    qualifying_free_zone_person=client.qualifying_free_zone_person,
                ))
                made += 1
            start = end + timedelta(days=1)
            end = add_months(start, 12) - timedelta(days=1)
    return created
