from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("invoices/", views.InvoiceListView.as_view(), name="invoice_list"),
    path("invoices/create/", views.InvoiceCreateView.as_view(), name="invoice_create"),
    path("invoices/<int:pk>/", views.InvoiceDetailView.as_view(), name="invoice_detail"),
    path("invoices/<int:pk>/edit/", views.InvoiceUpdateView.as_view(), name="invoice_update"),
    path("invoices/<int:pk>/cancel/", views.InvoiceCancelView.as_view(), name="invoice_cancel"),
    path("invoices/<int:pk>/print/", views.InvoicePrintView.as_view(), name="invoice_print"),
    path("payments/record/", views.PaymentRecordView.as_view(), name="payment_record"),
    path("invoices/<int:pk>/credit-note/", views.CreditNoteCreateView.as_view(), name="credit_note_create"),
    path("credit-notes/", views.CreditNoteListView.as_view(), name="credit_note_list"),
    path("credit-notes/<int:pk>/", views.CreditNoteDetailView.as_view(), name="credit_note_detail"),
    path("credit-notes/<int:pk>/print/", views.CreditNotePrintView.as_view(), name="credit_note_print"),
    path("recurring/", views.RecurringListView.as_view(), name="recurring_list"),
    path("recurring/add/", views.RecurringEditView.as_view(), name="recurring_create"),
    path("recurring/<int:pk>/edit/", views.RecurringEditView.as_view(), name="recurring_update"),
    path("recurring/issue/", views.RecurringIssueView.as_view(), name="recurring_issue"),
    path("receivables/", views.AgeingReportView.as_view(), name="ageing"),
    path("receivables/export.csv", views.AgeingExportView.as_view(), name="ageing_export"),
    path("statement/<int:pk>/", views.ClientStatementView.as_view(), name="statement"),
]
