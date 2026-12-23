from django.core.management.base import BaseCommand

from apps.billing.models import Invoice


class Command(BaseCommand):
    help = "Recalculate paid amounts and mark unpaid invoices past their due date as Overdue. Run daily."

    def handle(self, *args, **options):
        changed = 0
        for invoice in Invoice.objects.exclude(status__in=[Invoice.Status.PAID, Invoice.Status.CANCELLED, Invoice.Status.CREDITED]):
            before = invoice.status
            invoice.recalculate()
            changed += before != invoice.status
        self.stdout.write(self.style.SUCCESS(f"Invoice statuses refreshed ({changed} changed)."))
