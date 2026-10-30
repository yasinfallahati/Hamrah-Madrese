from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.reports_dashboard, name='reports_dashboard'),
    path('excel/', views.export_excel, name='export_excel'),
]
