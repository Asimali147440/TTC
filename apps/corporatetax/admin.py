from django.contrib import admin

from .models import CorporateTaxFiling


@admin.register(CorporateTaxFiling)
class CorporateTaxFilingAdmin(admin.ModelAdmin):
    list_display = ("client", "financial_year_label", "statutory_due_date", "taxable_income_aed", "tax_liability_aed",
                    "tax_regime_applied", "status", "fta_ack_number")
    list_filter = ("status", "sbr_relief_elected", "qualifying_free_zone_person", "statutory_due_date")
    search_fields = ("client__legal_name", "client__corporate_tax_trn", "fta_ack_number", "financial_year_label")
    readonly_fields = ("taxable_income_aed", "tax_losses_utilised_aed", "taxable_income_after_losses_aed",
                       "statutory_threshold_deduction_aed", "tax_liability_aed", "tax_losses_carried_forward_aed",
                       "tax_regime_applied", "qfzp_de_minimis_met", "computation_notes",
                       "prepared_by", "approved_by", "approved_at", "filed_at")
