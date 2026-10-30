from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import DeputyProfile, StudentProfile, TeacherProfile, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    fieldsets = BaseUserAdmin.fieldsets + (
        ("اطلاعات مدرسه", {"fields": ("role", "account_status", "school", "phone_number", "national_code")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("اطلاعات مدرسه", {"fields": ("role", "account_status", "school")}),
    )
    list_display = ["username", "role", "account_status", "is_active", "email"]
    list_filter = ["role", "account_status", "is_active"]
    search_fields = ["username", "email", "first_name", "last_name"]


admin.site.register(TeacherProfile)
admin.site.register(StudentProfile)
admin.site.register(DeputyProfile)
