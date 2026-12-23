from django.urls import path

from . import views

app_name = "compliance"

urlpatterns = [
    path("calendar/", views.CalendarView.as_view(), name="calendar"),
    path("calendar/generate/", views.GenerateReturnsView.as_view(), name="generate_returns"),
    path("calendar/link/", views.CalendarTokenView.as_view(), name="calendar_token"),
    path("feed/<str:token>.ics", views.CalendarFeedView.as_view(), name="calendar_feed"),
    path("e-invoicing/", views.EInvoicingView.as_view(), name="einvoicing"),
    path("search/", views.SearchView.as_view(), name="search"),
]
