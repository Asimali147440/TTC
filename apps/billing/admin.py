from django.contrib import admin

from .models import Invoice, InvoiceItem, PaymentReceipt


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 0
    readonly_fields = ("line_subtotal_aed", "vat_amount_aed", "total_amount_aed")


class PaymentReceiptInline(admin.TabularInline):
    model = PaymentReceipt
    extra = 0
    can_delete = False
    readonly_fields = ("amount_aed", "payment_date", "payment_method", "reference_number", "client", "recorded_by")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "client", "date", "due_date", "subtotal_aed", "vat_amount_aed", "total_amount_aed", "paid_amount_aed", "status")
    list_filter = ("status", "date", "due_date")
    search_fields = ("invoice_number", "client__legal_name", "client__trn")
    readonly_fields = ("invoice_number", "subtotal_aed", "vat_amount_aed", "total_amount_aed", "paid_amount_aed",
                       "status", "cancelled_reason", "cancelled_at", "created_by")
    inlines = [InvoiceItemInline, PaymentReceiptInline]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentReceipt)
class PaymentReceiptAdmin(admin.ModelAdmin):
    list_display = ("invoice", "client", "amount_aed", "payment_date", "payment_method", "reference_number")
    list_filter = ("payment_method", "payment_date")
    search_fields = ("invoice__invoice_number", "client__legal_name", "reference_number")
    readonly_fields = ("client", "recorded_by")
