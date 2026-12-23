from django.urls import path

from . import views

app_name = "vat"

urlpatterns = [
    path("", views.VATDashboardView.as_view(), name="dashboard"),
    path("add/", views.VATReturnCreateView.as_view(), name="create"),
    path("<int:pk>/", views.VATReturnDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.VATReturnUpdateView.as_view(), name="update"),
    path("<int:pk>/reopen/", views.VATReturnReopenView.as_view(), name="reopen"),
    path("<int:pk>/import/", views.VATImportView.as_view(), name="import"),
    path("import-template.csv", views.VATImportTemplateView.as_view(), name="import_template"),
]
