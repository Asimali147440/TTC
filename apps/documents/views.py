import logging
import os

from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import ListView

from apps.accounts.models import AuditLog
from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, ClientScopedMixin, visible_client_ids
from apps.core.supabase_storage import StorageUnavailable

from .forms import ClientDocumentForm
from .models import ClientDocument

logger = logging.getLogger(__name__)


class DocumentListView(CapabilityRequiredMixin, ClientScopedMixin, ListView):
    model = ClientDocument
    template_name = "documents/document_list.html"
    context_object_name = "documents"
    paginate_by = 25

    def get_queryset(self):
        qs = super().get_queryset().select_related("client", "uploaded_by")
        category = self.request.GET.get("category", "").strip()
        client_id = self.request.GET.get("client", "").strip()
        if category:
            qs = qs.filter(category=category)
        if client_id.isdigit():
            qs = qs.filter(client_id=client_id)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("upload_form", ClientDocumentForm(user=self.request.user,
                                                             initial={"client": self.request.GET.get("client")}))
        context["selected_category"] = self.request.GET.get("category", "")
        context["categories"] = ClientDocument.Category.choices
        return context


class DocumentUploadView(CapabilityRequiredMixin, View):
    required_capability = "upload_documents"

    def post(self, request):
        form = ClientDocumentForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            doc = form.save(commit=False)
            doc.uploaded_by = request.user
            doc.fingerprint(request.FILES["document_file"])
            try:
                with transaction.atomic():
                    doc.save()
            except StorageUnavailable:
                logger.exception("Document upload to Supabase Storage failed")
                messages.error(request, "The document was not uploaded: file storage is not available. Try again shortly.")
                return redirect("documents:list")
            log_event(request, AuditLog.Action.DOCUMENT_UPLOADED, "ClientDocument", doc.pk,
                      f"Uploaded '{doc.title}' ({doc.category}, {doc.original_filename}, {doc.file_size} bytes, "
                      f"sha256 {doc.sha256[:16]}…) for {doc.client.legal_name}.")
            messages.success(request, f"'{doc.title}' uploaded to the vault.")
            return redirect("documents:list")
        view = DocumentListView()
        view.setup(request)
        view.object_list = view.get_queryset()
        context = view.get_context_data(upload_form=form)
        messages.error(request, "The document was not uploaded. See the errors in the form.")
        return render(request, "documents/document_list.html", context, status=400)


class DocumentDownloadView(CapabilityRequiredMixin, View):
    """The only way to read a stored document: login, client permission, audit entry."""

    def get(self, request, pk):
        doc = get_object_or_404(ClientDocument.objects.filter(client__in=visible_client_ids(request.user)), pk=pk)
        if not doc.document_file:
            raise Http404("No file attached.")
        try:
            handle = doc.document_file.open("rb")
        except FileNotFoundError:
            raise Http404("The file is missing from storage.")
        except StorageUnavailable:
            logger.exception("Document download from Supabase Storage failed")
            messages.error(request, "File storage is not available. Try again shortly.")
            return redirect("documents:list")
        log_event(request, AuditLog.Action.DOCUMENT_DOWNLOADED, "ClientDocument", doc.pk,
                  f"Downloaded '{doc.title}' for {doc.client.legal_name}.")
        filename = doc.original_filename or os.path.basename(doc.document_file.name)
        response = FileResponse(handle, as_attachment=True, filename=filename)
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
