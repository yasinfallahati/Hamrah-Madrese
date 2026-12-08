import re

import jdatetime

from django.urls import reverse
from django.utils import timezone

from .models import (
    AccessRequest,
    ProgressReport,
    Announcement,
    Attendance,
    AttendanceSubmission,
    PaymentRequest,
    PlatformSettings,
    School,
    SchoolAccount,
    SchoolClass,
    SMSLog,
    StudentExit,
    SupportThread,
)
from .feature_access import is_scoped_deputy, visible_school_features
from .utils import jalali, jalali_display, jalali_month_label, parse_jalali


WEEKDAY_LETTERS = ["ش", "ی", "د", "س", "چ", "پ", "ج"]
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def parse_month_key(text, today):
    """'1405-08' -> (1405, 8); a missing or malformed value means the month of today."""
    match = re.fullmatch(r"(\d{4})-(\d{1,2})", text or "")
    if match and 1 <= int(match.group(2)) <= 12 and 1200 <= int(match.group(1)) <= 1600:
        return int(match.group(1)), int(match.group(2))
    current = jdatetime.date.fromgregorian(date=today)
    return current.year, current.month


def _marked_days(school, account, start, end):
    """Days of a month where something happened, for the deputy's calendar dots."""
    if school is None or account is None or account.role not in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
        return set()
    days = set(Attendance.objects.filter(school=school, approved=True, date__range=(start, end)).values_list("date", flat=True))
    days |= set(StudentExit.objects.filter(school=school, date__range=(start, end)).values_list("date", flat=True))
    return days


def rail_calendar(school, account, year, month, today, selected=None):
    """A Jalali month as calendar cells, with links when the viewer belongs to a school."""
    first = jdatetime.date(year, month, 1)
    next_first = jdatetime.date(year + 1, 1, 1) if month == 12 else jdatetime.date(year, month + 1, 1)
    last_day = (next_first - jdatetime.timedelta(days=1)).day
    marked = _marked_days(school, account, first.togregorian(), (next_first - jdatetime.timedelta(days=1)).togregorian())
    # jdatetime counts the week from Saturday, like this calendar's columns.
    days = [None] * first.weekday()
    for number in range(1, last_day + 1):
        day = jdatetime.date(year, month, number).togregorian()
        days.append({
            "day": number,
            "label": str(number).translate(_FA_DIGITS),
            "date": jalali(day),
            "is_today": day == today,
            "is_selected": day == selected and day != today,
            "is_friday": (first.weekday() + number - 1) % 7 == 6,
            "has_events": day in marked,
        })
    days.extend([None] * ((-len(days)) % 7))
    previous = (year - 1, 12) if month == 1 else (year, month - 1)
    following = (year + 1, 1) if month == 12 else (year, month + 1)
    return {
        "label": jalali_month_label(first.togregorian()).translate(_FA_DIGITS),
        "weekdays": WEEKDAY_LETTERS,
        "days": days,
        "prev": f"{previous[0]}-{previous[1]:02d}",
        "next": f"{following[0]}-{following[1]:02d}",
        "linked": school is not None,
        "selected": jalali(selected) if selected else "",
        "is_current": selected in (None, today) and first.togregorian() <= today <= (next_first - jdatetime.timedelta(days=1)).togregorian(),
    }


def panel_sidebar(request):
    user = request.user
    if not user.is_authenticated:
        return {}

    today = timezone.localdate()
    school = getattr(request, "school", None)
    account = getattr(request, "school_account", None) or getattr(user, "school_account", None)
    scoped = is_scoped_deputy(account)
    match = request.resolver_match
    selected = parse_jalali(request.GET.get("date")) if match and match.url_name == "dashboard" else None
    shown = jdatetime.date.fromgregorian(date=selected or today)
    context = {
        "panel_sidebar_calendar": rail_calendar(school, account, shown.year, shown.month, today, selected),
        "panel_sidebar_support_unread": (
            SupportThread.objects.filter(unread_by_staff=True).count()
            if user.is_superuser
            else SupportThread.objects.filter(user=user, unread_by_user=True).count()
        ),
        "panel_sidebar_today": jalali_display(today, include_weekday=True),
        "panel_sidebar_today_short": jalali_display(today),
        "panel_sidebar_agenda": [],
        "panel_sidebar_announcements": [],
        "panel_sidebar_pending_count": 0,
        "panel_sidebar_is_admin": False,
        "school_features": visible_school_features(account),
        "scoped_deputy": scoped,
    }
    if scoped:
        return context

    if school is not None and account is not None:
        if account.role in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
            from online_billing.services import has_online_access
            context["online_class_available"] = has_online_access(school)
        context["panel_sidebar_announcements"] = Announcement.objects.filter(
            school=school,
        ).order_by("-created_at")[:4]
        submissions = AttendanceSubmission.objects.filter(school=school).select_related(
            "school_class",
        )
        if account.role in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
            days_left = school.days_left(today)
            if days_left is not None:
                warn_days = PlatformSettings.get().expiry_warning_days
                context["subscription_notice"] = {
                    "days_left": days_left,
                    "expired": days_left < 0,
                    "trial": school.on_trial,
                    "until": jalali_display(school.access_until),
                    "show": days_left < 0 or school.on_trial or days_left <= warn_days,
                }
            pending = submissions.filter(
                status=AttendanceSubmission.PENDING,
            ).order_by("-date", "-submitted_at")
            context["panel_sidebar_pending_count"] = pending.count()
            context["panel_sidebar_progress_pending"] = ProgressReport.objects.filter(
                school=school, status=ProgressReport.PENDING,
            ).exists()
            context["panel_sidebar_access_pending"] = AccessRequest.objects.filter(
                school=school, status=AccessRequest.PENDING,
            ).count()
            today_classes = SchoolClass.objects.filter(school=school)
            today_absences = Attendance.objects.filter(
                school=school,
                date=today,
                approved=True,
                status=Attendance.ABSENT,
            ).count()
            today_sms = SMSLog.objects.filter(school=school, created_at__date=today).count()
            context["panel_sidebar_agenda"] = [
                {
                    "title": "ثبت حضور و غیاب امروز",
                    "meta": f"{today_classes.count()} کلاس · ورود به ثبت روزانه",
                    "url": reverse("attendance"),
                    "status": "open",
                },
                {
                    "title": "تأیید حضور و غیاب دبیران",
                    "meta": (
                        f"{pending.count()} مورد در انتظار"
                        if context["panel_sidebar_pending_count"]
                        else "موردی در انتظار تأیید نیست"
                    ),
                    "url": reverse("attendance_approvals"),
                    "status": "pending" if context["panel_sidebar_pending_count"] else "done",
                },
                {
                    "title": "بررسی غایبان امروز",
                    "meta": f"{today_absences} غیبت ثبت‌شده",
                    "url": reverse("records"),
                    "status": "pending" if today_absences else "done",
                },
                {
                    "title": "پیگیری پیامک‌های امروز",
                    "meta": f"{today_sms} پیامک ثبت‌شده",
                    "url": reverse("sms"),
                    "status": "open",
                },
            ]
            context["panel_sidebar_agenda_title"] = "کارهای امروز"
            context["panel_sidebar_messages_url"] = reverse("announcements")
        else:
            own_submissions = submissions.filter(
                teacher=account,
            ).order_by("-date", "-submitted_at")[:4]
            context["panel_sidebar_agenda"] = [
                {
                    "title": submission.school_class.name,
                    "meta": f"{submission.get_status_display()} · {jalali(submission.date)}",
                    "url": reverse("teacher_attendance"),
                    "status": submission.status,
                }
                for submission in own_submissions
            ]
            context["panel_sidebar_agenda_title"] = "آخرین حضور و غیاب‌ها"
    elif user.is_superuser:
        context["panel_sidebar_is_admin"] = True
        context["panel_sidebar_schools"] = School.objects.filter(
            is_active=True,
        ).order_by("-created_at")[:4]
        context["panel_sidebar_school_count"] = School.objects.filter(is_active=True).count()
        context["panel_sidebar_pending_payments"] = PaymentRequest.objects.filter(
            status=PaymentRequest.PENDING,
        ).count()
        context["panel_sidebar_pending_schools"] = School.objects.filter(approval_status=School.PENDING).count()

    return context
