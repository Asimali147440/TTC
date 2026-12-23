from django.urls import path
from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.DashboardView.as_view(), name='dashboard'),
    path('summary/', views.ReportSummaryView.as_view(), name='summary'),
    path('export/clients-csv/', views.ExportClientsCSVView.as_view(), name='export_clients_csv'),
    path('export/vat-csv/', views.ExportVATCSVView.as_view(), name='export_vat_csv'),
]
