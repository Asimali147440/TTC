"""
Fill the new line fields for existing invoice lines, and recompute paid amounts and statuses.
Invoice totals are left exactly as they were issued.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations
from django.db.models import Sum

CENT = Decimal("0.01")


def m(value):
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def backfill(apps, schema_editor):
    Invoice = apps.get_model("billing", "Invoice")
    InvoiceItem = apps.get_model("billing", "InvoiceItem")
    for item in InvoiceItem.objects.all().iterator():
        line = m(item.quantity * item.unit_price_aed)
        vat = m(line * Decimal("0.05"))
        InvoiceItem.objects.filter(pk=item.pk).update(
            line_subtotal_aed=line, vat_amount_aed=vat, total_amount_aed=line + vat, vat_category="standard")
    today = date.today()
    for inv in Invoice.objects.all().iterator():
        paid = m(inv.payments.aggregate(t=Sum("amount_aed"))["t"])
        status = inv.status
        if status not in ("Cancelled", "Draft"):
            if inv.total_amount_aed > 0 and paid >= inv.total_amount_aed:
                status = "Paid"
            elif inv.due_date and inv.due_date < today:
                status = "Overdue"
            elif paid > 0:
                status = "Partially Paid"
            else:
                status = "Unpaid"
        Invoice.objects.filter(pk=inv.pk).update(paid_amount_aed=paid, status=status)


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_v2_billing")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
