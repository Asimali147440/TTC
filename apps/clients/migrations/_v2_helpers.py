"""
Shared helpers for the version 2 client migrations.

Version 2: real date fields, fixed choice lists, and one client per TRN.

Text dates from version 1 are converted where they can be read; anything that
cannot be read is copied into the client's notes so no information is lost.
"""
from datetime import datetime

from django.db.models import Count

DATE_FIELDS = ["vat_effective_date", "vat_first_due_date", "ct_period_start", "ct_period_end", "ct_statutory_due_date"]
FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d.%m.%Y"]

FREQUENCY_MAP = {
    "quarterly (standard fta)": "Quarterly", "quarterly": "Quarterly",
    "monthly (high turnover)": "Monthly", "monthly": "Monthly",
    "biannual": "Other", "": "Quarterly",
}
RATE_VALUES = {"Standard 9%", "0% Small Business Relief (SBR)", "0% Qualifying Free Zone Person"}


def parse(text):
    text = (text or "").strip()
    if not text:
        return None
    for fmt in FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return False


def check_duplicate_trns(apps, schema_editor):
    Client = apps.get_model("clients", "Client")
    dupes = (
        Client.objects.exclude(trn="").exclude(trn__istartswith="pending")
        .values("trn").annotate(n=Count("id")).filter(n__gt=1)
    )
    if dupes:
        listing = ", ".join(f"{d['trn']} ({d['n']} clients)" for d in dupes)
        raise RuntimeError(
            "Cannot upgrade: some clients share a TRN. Fix these in version 1 first, then run migrate again: " + listing
        )


def convert_dates(apps, schema_editor):
    Client = apps.get_model("clients", "Client")
    for client in Client.objects.all().iterator():
        changes = {}
        unreadable = []
        for name in DATE_FIELDS:
            value = parse(getattr(client, name))
            if value is False:
                unreadable.append(f"{name.replace('_', ' ')}: {getattr(client, name)}")
                value = None
            changes[f"{name}_new"] = value
        freq = (client.vat_filing_frequency or "").strip().lower()
        changes["vat_filing_frequency"] = FREQUENCY_MAP.get(freq, "Other")
        if client.ct_tax_rate not in RATE_VALUES:
            changes["ct_tax_rate"] = "Standard 9%"
        if unreadable:
            changes["notes"] = (client.notes + "\n" if client.notes else "") + \
                "[Upgrade note] Dates that could not be read: " + "; ".join(unreadable)
        Client.objects.filter(pk=client.pk).update(**changes)


