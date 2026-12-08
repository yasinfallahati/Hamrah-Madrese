import hashlib
import re
import secrets
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from deputy.models import Announcement, Attendance, Student
from deputy.utils import client_ip
from deputy.views import deputy_only, school_required

from .models import AbsenceExplanation, GuardianLink, Invitation


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def guardian_links(user):
    return GuardianLink.objects.filter(
        guardian=user, is_active=True, student__is_active=True,
        student__school__is_active=True, student__school__approval_status="approved",
    ).filter(Q(student__school__access_until__isnull=True) | Q(student__school__access_until__gte=timezone.localdate()))


def guardian_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("parent_portal:login")
        if request.user.is_staff or request.user.is_superuser or hasattr(request.user, "school_account"):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def page(request, template, context, **kwargs):
    response = render(request, f"parent_portal/{template}.html", context, **kwargs)
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def rate_limited(request):
    ip = client_ip(request)
    username = request.POST.get("username", "")[:150].strip().casefold()
    key = f"parent-signin-{digest(f'{ip}:{username}')}"
    if cache.add(key, 1, 15 * 60):
        return False
    try:
        return cache.incr(key) > 5
    except ValueError:
        return False


@never_cache
@require_http_methods(["GET", "POST"])
def sign_in(request):
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST":
        if len(request.POST.get("password", "")) > 128:
            return page(request, "auth", {"form": AuthenticationForm(request), "limited": True}, status=400)
        if rate_limited(request):
            return page(request, "auth", {"form": form, "limited": True}, status=429)
        if form.is_valid():
            user = form.get_user()
            if user.is_staff or user.is_superuser or hasattr(user, "school_account") or not guardian_links(user).exists():
                form.add_error(None, "نام کاربری یا رمز معتبر نیست، یا دسترسی فعال اولیا ندارید.")
            else:
                login(request, user)
                return redirect("parent_portal:home")
    return page(request, "auth", {"form": form})


@never_cache
@require_http_methods(["GET", "POST"])
def accept(request, token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise Http404
    if request.user.is_authenticated:
        return page(request, "auth", {"signed_in": True}, status=409)
    candidates = Invitation.objects.filter(
        token_digest=digest(token), consumed_at__isnull=True, expires_at__gt=timezone.now(),
        student__is_active=True, student__school__is_active=True,
        student__school__approval_status="approved",
    ).filter(Q(student__school__access_until__isnull=True) | Q(student__school__access_until__gte=timezone.localdate()))
    if not candidates.exists():
        return page(request, "auth", {"invalid_invite": True}, status=404)
    if request.method == "POST" and any(len(request.POST.get(key, "")) > 128 for key in ("password1", "password2")):
        return page(request, "auth", {"form": UserCreationForm(), "activation": True}, status=400)
    form = UserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                # Atomic update lets only one redemption succeed, including on SQLite.
                if candidates.update(consumed_at=timezone.now()) != 1:
                    return page(request, "auth", {"invalid_invite": True}, status=404)
                invitation = Invitation.objects.get(token_digest=digest(token))
                user = form.save()
                GuardianLink.objects.create(guardian=user, student=invitation.student)
        except IntegrityError:
            form.add_error(None, "ساخت حساب ممکن نشد. یک نام کاربری تازه امتحان کنید.")
        else:
            messages.success(request, "حساب اولیا ساخته شد. با نام کاربری و رمز خود وارد شوید.")
            return redirect("parent_portal:login")
    return page(request, "auth", {"form": form, "activation": True})


@require_POST
def sign_out(request):
    logout(request)
    return redirect("parent_portal:login")


@never_cache
@guardian_required
def home(request):
    return page(request, "home", {"links": guardian_links(request.user).select_related("student", "student__school")})


@never_cache
@guardian_required
def child(request, pk):
    link = get_object_or_404(guardian_links(request.user).select_related("student", "student__school"), pk=pk)
    student = link.student
    attendance = Attendance.objects.filter(student=student, school=student.school, approved=True).select_related("bell")
    announcements = Announcement.objects.filter(school=student.school, audience=Announcement.PARENTS, recipients__gt=0).filter(
        Q(classes__isnull=True) | Q(classes=student.school_class_id)
    ).distinct()
    recent_attendance = list(attendance[:60])
    explanations = {row.attendance_id: row for row in link.absenceexplanation_set.filter(
        attendance_id__in=[record.pk for record in recent_attendance]
    )}
    return page(request, "child", {"link": link, "records": [
        (record, explanations.get(record.pk)) for record in recent_attendance
    ], "announcements": announcements[:30]})


@never_cache
@guardian_required
@require_POST
def explain(request, pk, attendance_id):
    link = get_object_or_404(guardian_links(request.user).select_related("student"), pk=pk)
    entry = get_object_or_404(Attendance, pk=attendance_id, student=link.student,
                              school_id=link.student.school_id, approved=True, status=Attendance.ABSENT)
    reason = request.POST.get("reason", "").strip()
    if not 3 <= len(reason) <= 600:
        messages.error(request, "علت غیبت باید ۳ تا ۶۰۰ نویسه باشد.")
    else:
        _, created = AbsenceExplanation.objects.get_or_create(link=link, attendance=entry, defaults={"text": reason})
        if created:
            messages.success(request, "توضیح برای مدرسه ثبت شد. وضعیت غیبت تغییر نکرد.")
        else:
            messages.warning(request, "برای این غیبت قبلاً توضیح ثبت کرده‌اید.")
    return redirect("parent_portal:child", pk=pk)


@never_cache
@school_required
@deputy_only
@require_http_methods(["GET", "POST"])
def school(request):
    from deputy.feature_access import has_school_feature
    if not has_school_feature(request.school_account, "parent_portal"):
        raise PermissionDenied
    students = Student.objects.filter(school=request.school, is_active=True)
    explanations = AbsenceExplanation.objects.filter(
        link__student__school=request.school, attendance__school=request.school,
    ).select_related("link__student", "attendance")
    scoped_links = GuardianLink.objects.filter(student__school=request.school).select_related("student", "guardian")
    invite_url = None
    if request.method == "POST":
        action = request.POST.get("action")
        item_id = request.POST.get("id", "")
        if not item_id.isascii() or not item_id.isdecimal() or len(item_id) > 18:
            raise Http404
        if action == "invite":
            student = get_object_or_404(students, pk=item_id)
            token = secrets.token_urlsafe(32)
            with transaction.atomic():
                Student.objects.select_for_update().get(pk=student.pk)
                Invitation.objects.filter(student=student, consumed_at__isnull=True).update(expires_at=timezone.now())
                Invitation.objects.create(student=student, created_by=request.user, token_digest=digest(token),
                                          expires_at=timezone.now() + timedelta(days=2))
            invite_url = request.build_absolute_uri(reverse("parent_portal:accept", kwargs={"token": token}))
        elif action == "review":
            item = get_object_or_404(explanations, pk=item_id)
            AbsenceExplanation.objects.filter(pk=item.pk, reviewed_at__isnull=True).update(
                reviewed_at=timezone.now(), reviewed_by=request.user
            )
            return redirect("parent_portal:school")
        elif action == "revoke":
            link = get_object_or_404(scoped_links, pk=item_id, is_active=True)
            GuardianLink.objects.filter(pk=link.pk).update(is_active=False)
            return redirect("parent_portal:school")
        else:
            raise Http404
    return page(request, "school", {"students": students, "invite_url": invite_url,
                                   "explanations": explanations[:100], "guardian_accounts": scoped_links.filter(is_active=True)})
