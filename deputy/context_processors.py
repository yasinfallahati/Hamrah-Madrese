import jdatetime

from django.urls import reverse
from django.utils import timezone

from .models import (
    Announcement,
    Attendance,
    AttendanceSubmission,
    PaymentRequest,
    PlatformSettings,
    School,
    SchoolAccount,
    SchoolClass,
    SMSLog,
    SupportThread,
)
from .utils import jalali, jalali_display, jalali_month_label


def _jalali_calendar(today):
    current = jdatetime.date.fromgregorian(date=today, locale="fa_IR")
    first = current.replace(day=1)
    offset = (first.weekday() + 2) % 7
    month_days = 31 if current.month <= 6 else 30
    if current.month == 12:
        next_month = jdatetime.date(current.year + 1, 1, 1)
    elif current.month == 11:
        next_month = jdatetime.date(current.year, 12, 1)
    else:
        next_month = jdatetime.date(current.year, current.month + 1, 1)
    last_month_day = (next_month - jdatetime.timedelta(days=1)).day
    days = [None] * offset + [
        {"day": day, "is_today": day == current.day}
        for day in range(1, min(month_days, last_month_day) + 1)
    ]
    days.extend([None] * ((-len(days)) % 7))
    return current, days


def panel_sidebar(request):
    user = request.user
    if not user.is_authenticated:
        return {}

    today = timezone.localdate()
    _, calendar_days = _jalali_calendar(today)
    context = {
        "panel_sidebar_support_unread": (
            SupportThread.objects.filter(unread_by_staff=True).count()
            if user.is_superuser
            else SupportThread.objects.filter(user=user, unread_by_user=True).count()
        ),
        "panel_sidebar_today": jalali_display(today, include_weekday=True),
        "panel_sidebar_today_short": jalali_display(today),
        "panel_sidebar_month": jalali_month_label(today).translate(
            str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
        ),
        "panel_sidebar_weekdays": ["ش", "ی", "د", "س", "چ", "پ", "ج"],
        "panel_sidebar_days": calendar_days,
        "panel_sidebar_agenda": [],
        "panel_sidebar_announcements": [],
        "panel_sidebar_pending_count": 0,
        "panel_sidebar_is_admin": False,
    }

    school = getattr(request, "school", None)
    account = getattr(request, "school_account", None)
    if school is not None and account is not None:
        context["panel_sidebar_announcements"] = Announcement.objects.filter(
            school=school,
        ).order_by("-created_at")[:4]
        submissions = AttendanceSubmission.objects.filter(school=school).select_related(
            "school_class",
        )
        if account.role == SchoolAccount.DEPUTY:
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
