from django.contrib import admin

from .models import VAT201Return


@admin.register(VAT201Return)
class VAT201ReturnAdmin(admin.ModelAdmin):
    list_display = ("client", "tax_period", "due_date", "total_output_vat_aed", "net_vat_due_aed", "status", "emara_tax_arn")
    list_filter = ("status", "return_frequency", "due_date")
    search_fields = ("client__legal_name", "client__trn", "emara_tax_arn", "tax_period")
    readonly_fields = ("standard_rated_vat_aed", "reverse_charge_vat_aed", "total_output_vat_aed",
                       "reverse_charge_input_vat_aed", "total_input_vat_aed", "net_vat_due_aed",
                       "prepared_by", "approved_by", "approved_at", "filed_at")
