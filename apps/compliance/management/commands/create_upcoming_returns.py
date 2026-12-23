from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.clients.models import Client
from apps.compliance import generator


class Command(BaseCommand):
    help = "Create VAT returns and Corporate Tax filings for tax periods that have started. Run daily."

    def handle(self, *args, **options):
        today = timezone.localdate()
        clients = Client.objects.all()
        vat = generator.create_vat_returns(clients, today)
        ct = generator.create_ct_filings(clients, today)
        if vat or ct:
            from apps.accounts.models import AuditLog
            from apps.core.audit import log_event

            log_event(None, AuditLog.Action.RETURNS_GENERATED, "Compliance", "",
                      f"Daily job created {len(vat)} VAT return(s) and {len(ct)} CT filing(s).")
        self.stdout.write(self.style.SUCCESS(f"Created {len(vat)} VAT return(s) and {len(ct)} CT filing(s)."))
