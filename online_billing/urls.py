from django.urls import path

from . import views

app_name = "online_billing"
urlpatterns = [
    path("", views.plans, name="plans"),
    path("review/", views.review_list, name="review_list"),
    path("review/<int:pk>/<str:action>/", views.review, name="review"),
]
