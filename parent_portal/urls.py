from django.urls import path

from . import views

app_name = "parent_portal"
urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.sign_in, name="login"),
    path("logout/", views.sign_out, name="logout"),
    path("invite/<str:token>/", views.accept, name="accept"),
    path("children/<int:pk>/", views.child, name="child"),
    path("children/<int:pk>/explain/<int:attendance_id>/", views.explain, name="explain"),
    path("school/", views.school, name="school"),
]
