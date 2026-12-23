from django import forms
from django.conf import settings

from apps.core.permissions import visible_clients

from .models import ClientDocument


class ClientDocumentForm(forms.ModelForm):
    class Meta:
        model = ClientDocument
        fields = ["client", "title", "category", "financial_year", "document_file", "description"]
        widgets = {
            "client": forms.Select(attrs={"class": "form-select"}),
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. 2026 trade licence renewal"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "financial_year": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. FY 2026"}),
            "document_file": forms.FileInput(attrs={
                "class": "form-control",
                "accept": ",".join("." + e for e in settings.DOCUMENT_ALLOWED_EXTENSIONS),
            }),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document_file"].required = True
        self.fields["document_file"].help_text = (
            f"PDF, image, Excel, Word or CSV, up to {settings.DOCUMENT_MAX_UPLOAD_MB} MB. Stored privately."
        )
        if user is not None:
            self.fields["client"].queryset = visible_clients(user).order_by("legal_name")
