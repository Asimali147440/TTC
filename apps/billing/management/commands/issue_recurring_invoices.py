from django.core.management.base import BaseCommand

from apps.accounts.models import AuditLog
from apps.billing.models import issue_due_recurring
from apps.core.audit import log_event


class Command(BaseCommand):
    help = "Issue every recurring invoice that has fallen due. Run daily."

    def handle(self, *args, **options):
        issued = issue_due_recurring()
        for invoice in issued:
            log_event(None, AuditLog.Action.RECURRING_INVOICE_ISSUED, "Invoice", invoice.pk,
                      f"Daily job issued {invoice.invoice_number} for {invoice.client.legal_name}: AED {invoice.total_amount_aed}.")
        self.stdout.write(self.style.SUCCESS(f"Issued {len(issued)} recurring invoice(s)."))
