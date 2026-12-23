from django.urls import path

from . import views

app_name = "corporatetax"

urlpatterns = [
    path("", views.CorporateTaxDashboardView.as_view(), name="dashboard"),
    path("add/", views.CorporateTaxCreateView.as_view(), name="create"),
    path("<int:pk>/", views.CorporateTaxDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.CorporateTaxUpdateView.as_view(), name="update"),
    path("<int:pk>/reopen/", views.CorporateTaxReopenView.as_view(), name="reopen"),
]
