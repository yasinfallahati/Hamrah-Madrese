from django.urls import path

from . import views

urlpatterns = [
    path('logs/', views.sms_log_view, name='sms_log_view'),
    path('<int:log_id>/retry/', views.retry_sms, name='retry_sms'),
]
