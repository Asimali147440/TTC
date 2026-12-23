from django.contrib import admin

from .models import ClientDocument


@admin.register(ClientDocument)
class ClientDocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "client", "category", "financial_year", "uploaded_by", "uploaded_at")
    list_filter = ("category", "financial_year")
    search_fields = ("title", "client__legal_name")
    readonly_fields = ("original_filename", "file_size", "sha256", "uploaded_by", "uploaded_at")
    exclude = ("document_file",)  # files are opened only through the audited download view

    def has_delete_permission(self, request, obj=None):
        return False
