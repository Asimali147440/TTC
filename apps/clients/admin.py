from django.contrib import admin
from .models import Client, ClientContact

class ClientContactInline(admin.TabularInline):
    model = ClientContact
    extra = 1

@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ('legal_name', 'trn', 'trade_license_no', 'licensing_authority', 'jurisdiction', 'emirate', 'status', 'assigned_consultant')
    list_filter = ('jurisdiction', 'emirate', 'licensing_authority', 'status', 'is_vat_registered', 'is_corporate_tax_registered', 'qualifying_free_zone_person')
    search_fields = ('legal_name', 'arabic_name', 'trn', 'corporate_tax_trn', 'trade_license_no', 'contact_person', 'email')
    inlines = [ClientContactInline]
    fieldsets = (
        ('Commercial & Legal Entity', {
            'fields': ('legal_name', 'trade_name', 'arabic_name', 'entity_type', 'trade_license_no', 'licensing_authority', 'jurisdiction', 'emirate')
        }),
        ('UAE FTA Tax Registrations', {
            'fields': ('trn', 'corporate_tax_trn', 'is_vat_registered', 'is_corporate_tax_registered', 'qualifying_free_zone_person', 'fy_end_date')
        }),
        ('Contact Information', {
            'fields': ('contact_person', 'phone', 'email', 'physical_address')
        }),
        ('Practice Assignment & Status', {
            'fields': ('assigned_consultant', 'status', 'notes')
        }),
    )
