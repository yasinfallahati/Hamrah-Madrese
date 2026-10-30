from django.urls import path

from . import views

urlpatterns = [
    path('list/', views.announcement_list, name='announcement_list'),
    path('create/', views.create_announcement, name='create_announcement'),
    path('<int:announcement_id>/read/', views.mark_announcement_read, name='mark_announcement_read'),
]
