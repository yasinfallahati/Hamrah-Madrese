from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.homework_dashboard, name='homework_dashboard'),
    path('create/', views.create_homework, name='create_homework'),
    path('<int:homework_id>/submit/', views.submit_homework, name='submit_homework'),
]
