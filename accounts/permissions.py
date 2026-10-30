from functools import wraps
from django.contrib.auth.decorators import user_passes_test
from django.http import HttpResponseForbidden


def is_admin(user):
    return user.is_authenticated and user.is_active and user.role == "admin" and user.account_status == "active"


def is_deputy(user):
    return user.is_authenticated and user.is_active and user.role == "deputy" and user.account_status == "active"


def is_teacher(user):
    return user.is_authenticated and user.is_active and user.role == "teacher" and user.account_status == "active"


def is_student(user):
    return user.is_authenticated and user.is_active and user.role == "student" and user.account_status == "active"


def role_required(predicate):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login

                return redirect_to_login(request.get_full_path())
            if not predicate(request.user):
                return HttpResponseForbidden()
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


require_admin = role_required(is_admin)
require_deputy = role_required(is_deputy)
require_teacher = role_required(is_teacher)
require_student = role_required(is_student)


def school_for_user(user):
    if user.role == "deputy":
        profile = getattr(user, "deputy_profile", None)
        return profile.school if profile else user.school
    if user.role == "teacher":
        profile = getattr(user, "teacher_profile", None)
        return profile.school if profile and profile.school_id else user.school
    if user.role == "student":
        profile = getattr(user, "student_profile", None)
        return profile.school if profile and profile.school_id else user.school
    return user.school
