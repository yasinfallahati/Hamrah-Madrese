from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("online-billing/", include("online_billing.urls")),
    path("online-classes/", include("online_classes.urls")),
    path("parents/", include("parent_portal.urls")),
    path("", include("deputy.urls")),
]
