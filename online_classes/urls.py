from django.urls import path

from . import views

app_name = "online_classes"
urlpatterns = [
    path("teacher/", views.teacher, name="teacher"),
    path("join/<uuid:slug>/", views.join, name="join"),
    path("join/<uuid:slug>/api/", views.api, name="api"),
]
