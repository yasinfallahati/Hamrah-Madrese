from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.permissions import is_deputy, is_student, is_teacher, school_for_user
from academics.models import SchoolClass
from .forms import AnnouncementForm
from .models import Announcement
from .models import AnnouncementRead


@login_required
def announcement_list(request):
    if is_student(request.user):
        classes = SchoolClass.objects.filter(enrollments__student=request.user)
    elif is_teacher(request.user):
        classes = SchoolClass.objects.filter(teaching_assignments__teacher=request.user)
    elif is_deputy(request.user):
        classes = SchoolClass.objects.filter(school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    announcements = Announcement.objects.filter(
        Q(target_scope="school", school=school_for_user(request.user))
        | Q(target_scope="class", target_class__in=classes)
    ).filter(published_at__lte=timezone.now()).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    ).select_related("target_class", "created_by").distinct().order_by("-published_at")
    read_ids = set(AnnouncementRead.objects.filter(
        user=request.user,
        announcement__in=announcements,
    ).values_list("announcement_id", flat=True))
    announcements = list(announcements)
    for announcement in announcements:
        announcement.is_read = announcement.pk in read_ids
    return render(request, 'announcements/list.html', {'announcements': announcements})


@login_required
@require_http_methods(["GET", "POST"])
def create_announcement(request):
    if not is_deputy(request.user):
        return render(request, "errors/403.html", status=403)
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    form = AnnouncementForm(request.POST or None, school=school)
    if request.method == "POST" and form.is_valid():
        announcement = form.save(commit=False)
        announcement.created_by = request.user
        announcement.school = school
        announcement.save()
        messages.success(request, "اطلاعیه منتشر شد.")
        return redirect("announcement_list")
    return render(request, "announcements/create.html", {"form": form})


@login_required
@require_POST
def mark_announcement_read(request, announcement_id):
    if is_student(request.user):
        classes = SchoolClass.objects.filter(enrollments__student=request.user)
    elif is_teacher(request.user):
        classes = SchoolClass.objects.filter(teaching_assignments__teacher=request.user)
    elif is_deputy(request.user):
        classes = SchoolClass.objects.filter(school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    announcement = get_object_or_404(
        Announcement.objects.filter(
            Q(target_scope="school", school=school_for_user(request.user))
            | Q(target_scope="class", target_class__in=classes)
        ),
        pk=announcement_id,
    )
    AnnouncementRead.objects.get_or_create(user=request.user, announcement=announcement)
    messages.success(request, "اطلاعیه به‌عنوان خوانده‌شده ثبت شد.")
    return redirect("announcement_list")
