"""UAE e-invoicing readiness: which phase a client is in and whether it is on track."""
from dataclasses import dataclass

from django.conf import settings


@dataclass
class Readiness:
    phase: str
    label: str
    asp_by: object
    live_on: object
    status: str        # "not assessed", "live", "on track", "ASP overdue", "go-live overdue", "excluded"
    level: str         # bootstrap colour
    next_date: object
    next_action: str


def readiness(client, today):
    band = client.einvoicing_band
    if not band:
        return Readiness("", "Not assessed", None, None, "not assessed", "secondary", None, "Record the client's revenue band")
    if band == "excluded":
        return Readiness(band, "Out of scope", None, None, "excluded", "light", None, "")
    phase = settings.EINVOICING_PHASES[band]
    asp_by, live_on = phase["asp_by"], phase["live_on"]
    if client.einvoicing_live_on:
        return Readiness(band, phase["label"], asp_by, live_on, "live", "success", None, "")
    if not client.einvoicing_asp_appointed_on:
        if today > asp_by:
            return Readiness(band, phase["label"], asp_by, live_on, "ASP overdue", "danger", asp_by,
                             "Appoint an Accredited Service Provider now")
        return Readiness(band, phase["label"], asp_by, live_on, "on track", "warning", asp_by,
                         "Appoint an Accredited Service Provider")
    if today > live_on:
        return Readiness(band, phase["label"], asp_by, live_on, "go-live overdue", "danger", live_on,
                         "Start issuing e-invoices through the ASP")
    return Readiness(band, phase["label"], asp_by, live_on, "on track", "info", live_on, "Go live with e-invoicing")
