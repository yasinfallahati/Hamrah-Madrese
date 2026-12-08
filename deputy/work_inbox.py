"""School-scoped, actionable exceptions for the deputy's working day."""
from datetime import timedelta

from django.db.models import Count, Exists, OuterRef
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from .feature_access import has_school_feature
from .models import AccessRequest, Attendance, AttendanceSubmission, SchoolAccount, Student, TimetableSlot, weekday_index
from .substitution_models import TeacherSubstitution
from parent_portal.models import AbsenceExplanation
from .school_day import sheet_url
from .views import deputy_only, school_required

DISPLAY_LIMIT = 40
ABSENCE_WINDOW_DAYS = 14
ABSENCE_MIN_DAYS = 3


def missing_slots(school, today, time_now):
    completed = AttendanceSubmission.objects.filter(
        school=school, date=today, school_class_id=OuterRef("school_class_id"), bell_id=OuterRef("bell_id"),
        status__in=(AttendanceSubmission.PENDING, AttendanceSubmission.APPROVED),
    )
    recorded = Attendance.objects.filter(
        school=school, student__school=school, date=today, approved=True,
        student__school_class_id=OuterRef("school_class_id"), bell_id=OuterRef("bell_id"),
    )
    return TimetableSlot.objects.filter(
        school_class__school=school, bell__school=school, teacher__school=school,
        weekday=weekday_index(today), bell__end_time__lte=time_now,
    ).filter(~Exists(completed), ~Exists(recorded)).select_related(
        "school_class", "bell", "teacher__user",
    ).order_by("bell__start_time", "school_class__name", "pk")


def repeated_absences(school, today):
    return Student.objects.filter(
        school=school, school_class__school=school, is_active=True, records__school=school,
        records__date__range=(today - timedelta(days=ABSENCE_WINDOW_DAYS - 1), today),
        records__status=Attendance.ABSENT, records__approved=True,
    ).annotate(absence_days=Count("records__date", distinct=True)).filter(
        absence_days__gte=ABSENCE_MIN_DAYS,
    ).select_related("school_class").order_by("-absence_days", "pk")


@require_safe
@school_required
@deputy_only
def deputy_work_inbox(request):
    today = timezone.localdate()
    now = timezone.localtime().time()
    school, account = request.school, request.school_account
    context = {"today": today, "display_limit": DISPLAY_LIMIT}
    if has_school_feature(account, "attendance"):
        slots = list(missing_slots(school, today, now)[:DISPLAY_LIMIT])
        replacements = {
            change.slot_id: change.substitute for change in TeacherSubstitution.objects.filter(
                slot_id__in=[slot.pk for slot in slots], date=today,
                substitute__school=school, substitute__role=SchoolAccount.TEACHER,
                substitute__is_active=True, substitute__user__is_active=True,
            ).select_related("substitute__user")
        }
        context["missing"] = [
            {"slot": slot, "teacher": replacements.get(slot.pk, slot.teacher),
             "url": sheet_url(slot.school_class_id, today, slot.bell)}
            for slot in slots
        ]
        context["attendance_pending"] = AttendanceSubmission.objects.filter(
            school=school, school_class__school=school, teacher__school=school,
            status=AttendanceSubmission.PENDING,
        ).count()
    if has_school_feature(account, "access"):
        context["access_pending"] = AccessRequest.objects.filter(
            school=school, school_class__school=school, teacher__school=school,
            status=AccessRequest.PENDING,
        ).count()
    if has_school_feature(account, "records"):
        context["frequent"] = list(repeated_absences(school, today)[:DISPLAY_LIMIT])
    if has_school_feature(account, "parent_portal"):
        context["guardian_pending"] = AbsenceExplanation.objects.filter(
            link__student__school=school, attendance__school=school, reviewed_at__isnull=True,
        ).count()
    context["has_tasks"] = any(context.get(k) for k in (
        "missing", "attendance_pending", "access_pending", "frequent", "guardian_pending",
    ))
    return render(request, "deputy/work_inbox.html", context)
