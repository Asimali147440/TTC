from django.urls import path
from . import views

app_name = 'clients'

urlpatterns = [
    # Template-based views
    path('', views.ClientListView.as_view(), name='list'),
    path('add/', views.ClientCreateView.as_view(), name='create'),
    path('<int:pk>/', views.ClientDetailView.as_view(), name='detail'),
    path('<int:pk>/edit/', views.ClientUpdateView.as_view(), name='update'),
    path('<int:pk>/delete/', views.ClientDeleteView.as_view(), name='delete'),
    path('<int:pk>/archive/', views.ClientArchiveView.as_view(), name='archive'),
    path('<int:pk>/restore/', views.ClientRestoreView.as_view(), name='restore'),

    # REST API endpoints for Frontend / External Integration
    path('api/', views.ClientAPIListCreateView.as_view(), name='api_list_create'),
    path('api/<int:pk>/', views.ClientAPIDetailUpdateDeleteView.as_view(), name='api_detail_update_delete'),
    path('api/<int:pk>/archive/', views.ClientAPIArchiveView.as_view(), name='api_archive'),
    path('api/<int:pk>/restore/', views.ClientAPIRestoreView.as_view(), name='api_restore'),
]
