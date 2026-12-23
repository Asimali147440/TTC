from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Invoice, InvoiceItem, PaymentReceipt


@receiver(post_delete, sender=PaymentReceipt)
def payment_deleted(sender, instance, **kwargs):
    instance.invoice.recalculate()


@receiver([post_save, post_delete], sender=InvoiceItem)
def invoice_line_changed(sender, instance, raw=False, **kwargs):
    if raw:  # loading a backup or export: totals are already in the data
        return
    try:
        invoice = Invoice.objects.get(pk=instance.invoice_id)
    except Invoice.DoesNotExist:  # the invoice itself is being deleted
        return
    invoice.recalculate()
