import json
from collections import Counter
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
import secrets
from zipfile import BadZipFile

import jdatetime
from openpyxl.utils.exceptions import InvalidFileException
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .excel import backup_xlsx, import_students, template_xlsx
from .forms import (
    AccountCredentialsForm,
    AnnouncementForm,
    ClassForm,
    GradeScoreEditForm,
    GradeAssessmentForm,
    ImportForm,
    ReportCardIssueForm,
    ReportCardPeriodForm,
    ReportCardScoreEditForm,
    SMSGatewayForm,
    SMSSettingsForm,
    SMSTestForm,
    SchoolRegistrationForm,
    SchoolSubjectForm,
    SchoolAuthenticationForm,
    StudentForm,
    TeacherAccountForm,
    TeacherCredentialUpdateForm,
    TeachingAssignmentForm,
)
from .models import (
    Announcement,
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolRegistration,
    SchoolSubject,
    SMSLog,
    SMSSettings,
    Student,
    StudentGrade,
    TeachingAssignment,
)
from .subject_catalog import SUGGESTED_SUBJECTS
from .sms import provider_label, provider_name, send_sms
from .utils import jalali, parse_jalali, report_period, score_text
from .word import report_card_docx as report_card_docx_bytes

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class SchoolLoginView(LoginView):
    template_name = "deputy/login.html"
    form_class = SchoolAuthenticationForm

    def get_success_url(self):
        if self.request.user.is_superuser:
            return reverse("school_management")
        return super().get_success_url()


def school_registration(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SchoolRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        registration = form.save()
        return render(
            request,
            "deputy/school_registration_submitted.html",
            {"registration": registration},
        )
    return render(request, "deputy/school_registration.html", {"form": form})



def school_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.is_superuser:
            return redirect("school_management")
        account = SchoolAccount.objects.select_related("school").filter(
            user=request.user, is_active=True, school__is_active=True,
        ).first()
        if account is None:
            logout(request)
            messages.error(request, "حساب مدرسه شما فعال نیست.")
            return redirect("login")
        request.school = account.school
        request.school_account = account
        return view(request, *args, **kwargs)

    return wrapped


def deputy_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.school_account.role != SchoolAccount.DEPUTY:
            return HttpResponseForbidden("این بخش فقط برای معاون مدرسه در دسترس است.")
        return view(request, *args, **kwargs)

    return wrapped


def teacher_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.school_account.role != SchoolAccount.TEACHER:
            return HttpResponseForbidden("این بخش فقط برای دبیران در دسترس است.")
        return view(request, *args, **kwargs)

    return wrapped


def platform_admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            return HttpResponseForbidden("دسترسی فقط برای مدیر سامانه مجاز است.")
        return view(request, *args, **kwargs)

    return wrapped



@school_required
def account_settings(request):
    form = AccountCredentialsForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, request.user)
        messages.success(request, "نام کاربری و رمز عبور شما به‌روز شد.")
        return redirect("account_settings")
    return render(request, "deputy/account_settings.html", {"form": form})


@platform_admin_required
def school_management(request):
    schools = School.objects.annotate(
        account_count=Count("accounts", distinct=True),
        class_count=Count("classes", distinct=True),
        student_count=Count("students", distinct=True),
        grade_count=Count(
            "accounts__teaching_assignments__assessments__grades",
            distinct=True,
        ),
    ).prefetch_related(
        "accounts__user",
    )
    registrations = SchoolRegistration.objects.select_related(
        "reviewed_by", "school",
    )
    return render(request, "deputy/school_management.html", {
        "schools": schools,
        "pending_registrations": registrations.filter(
            status=SchoolRegistration.PENDING,
        ),
        "recent_registrations": registrations.exclude(
            status=SchoolRegistration.PENDING,
        )[:20],
        "pending_count": registrations.filter(
            status=SchoolRegistration.PENDING,
        ).count(),
        "student_count": Student.objects.count(),
        "grade_count": StudentGrade.objects.count(),
    })


def _available_school_username(preferred):
    User = get_user_model()
    candidate = preferred
    suffix = 2
    while User.objects.filter(username__iexact=candidate).exists():
        ending = f"-{suffix}"
        candidate = f"{preferred[:150 - len(ending)]}{ending}"
        suffix += 1
    return candidate


@platform_admin_required
@require_POST
@never_cache
def review_school_registration(request, pk, action):
    if action not in {"approve", "reject"}:
        return HttpResponseForbidden("عملیات درخواست نامعتبر است.")

    with transaction.atomic():
        registration = get_object_or_404(
            SchoolRegistration.objects.select_for_update(),
            pk=pk,
            status=SchoolRegistration.PENDING,
        )
        if action == "reject":
            registration.status = SchoolRegistration.REJECTED
            registration.reviewed_by = request.user
            registration.reviewed_at = timezone.now()
            registration.save(update_fields=[
                "status", "reviewed_by", "reviewed_at",
            ])
            messages.success(request, "درخواست ثبت‌نام مدرسه رد شد.")
            return redirect("school_management")

        requested_username = (request.POST.get("username") or registration.username).strip()
        if not requested_username:
            messages.error(request, "نام کاربری برای حساب مدرسه الزامی است.")
            return redirect("school_management")
        password = request.POST.get("password1") or ""
        password2 = request.POST.get("password2") or ""
        if password or password2:
            if password != password2:
                messages.error(request, "تکرار رمز عبور با رمز عبور یکسان نیست.")
                return redirect("school_management")
            if len(password) < 4:
                messages.error(request, "رمز عبور باید حداقل ۴ نویسه باشد.")
                return redirect("school_management")
        else:
            password = secrets.token_urlsafe(15)
        username = _available_school_username(requested_username)
        school = School.objects.create(name=registration.school_name)
        user = get_user_model().objects.create_user(
            username=username,
            email=registration.email,
            first_name=registration.principal_first_name,
            last_name=registration.principal_last_name,
            password=password,
        )
        SchoolAccount.objects.create(
            user=user,
            school=school,
            role=SchoolAccount.DEPUTY,
        )
        registration.status = SchoolRegistration.APPROVED
        registration.school = school
        registration.reviewed_by = request.user
        registration.reviewed_at = timezone.now()
        registration.save(update_fields=[
            "status", "school", "reviewed_by", "reviewed_at",
        ])

    return render(request, "deputy/school_registration_approved.html", {
        "registration": registration,
        "school": school,
        "username": username,
        "password": password,
    })


@platform_admin_required
def platform_school_detail(request, pk):
    school = get_object_or_404(School, pk=pk)
    classes = school.classes.annotate(student_count=Count("students")).order_by(
        "order", "name",
    )
    accounts = school.accounts.select_related("user").order_by(
        "role", "user__last_name", "user__first_name",
    )
    students = school.students.select_related("school_class").order_by(
        "school_class__order", "last_name", "first_name",
    )[:100]
    grades = StudentGrade.objects.filter(
        assessment__assignment__school_account__school=school,
    ).select_related(
        "student", "student__school_class", "assessment",
        "assessment__assignment__subject",
        "assessment__assignment__school_class",
        "assessment__assignment__school_account__user",
    )[:100]
    report_items = ReportCardItem.objects.filter(
        report_card__school=school,
    ).select_related("report_card", "report_card__student")[:100]
    return render(request, "deputy/platform_school_detail.html", {
        "school": school,
        "classes": classes,
        "accounts": accounts,
        "students": students,
        "grades": grades,
        "report_items": report_items,
        "total_students": school.students.count(),
        "total_grades": StudentGrade.objects.filter(
            assessment__assignment__school_account__school=school,
        ).count(),
        "attendance_count": school.attendance_records.count(),
        "announcement_count": school.announcements.count(),
        "sms_count": school.sms_logs.count(),
    })


@platform_admin_required
@require_POST
def platform_grade_edit(request, pk):
    grade = get_object_or_404(
        StudentGrade.objects.select_related(
            "student", "assessment", "assessment__assignment__school_class",
        ),
        pk=pk,
    )
    form = GradeScoreEditForm(request.POST, instance=grade)
    if form.is_valid():
        form.save()
        messages.success(request, "نمرهٔ دانش‌آموز به‌روزرسانی شد.")
    else:
        messages.error(request, "نمره باید عددی بین صفر تا ۲۰ باشد.")
    return redirect("platform_school_detail", pk=grade.student.school_id)


@platform_admin_required
@require_POST
def platform_report_card_score_edit(request, pk):
    item = get_object_or_404(
        ReportCardItem.objects.select_related("report_card"),
        pk=pk,
    )
    form = ReportCardScoreEditForm(request.POST, instance=item)
    if form.is_valid():
        with transaction.atomic():
            form.save()
            report_card = item.report_card
            average = report_card.items.aggregate(value=Avg("score"))["value"]
            report_card.overall_average = average or Decimal("0")
            report_card.save(update_fields=["overall_average"])
        messages.success(request, "نمرهٔ کارنامه و میانگین کل به‌روزرسانی شد.")
    else:
        messages.error(request, "نمرهٔ کارنامه باید عددی بین صفر تا ۲۰ باشد.")
    return redirect(
        "platform_school_detail",
        pk=item.report_card.school_id,
    )


@platform_admin_required
@require_POST
def toggle_school(request, pk):
    school = get_object_or_404(School, pk=pk)
    school.is_active = not school.is_active
    school.save(update_fields=["is_active"])
    messages.success(request, f"دسترسی مدرسه «{school.name}» {'فعال' if school.is_active else 'غیرفعال'} شد.")
    return redirect("school_management")


@platform_admin_required
@require_POST
def toggle_school_account(request, pk):
    account = get_object_or_404(SchoolAccount.objects.select_related("school", "user"), pk=pk)
    account.is_active = not account.is_active
    account.save(update_fields=["is_active"])
    account.user.is_active = account.is_active
    account.user.save(update_fields=["is_active"])
    if account.role == SchoolAccount.TEACHER:
        label = account.user.get_full_name() or account.user.username
    else:
        label = account.user.get_full_name() or f"معاون {account.school.name}"
    messages.success(request, f"حساب «{label}» {'فعال' if account.is_active else 'غیرفعال'} شد.")
    return redirect("school_management")


@school_required
@deputy_only
def teachers(request):
    teacher_form = TeacherAccountForm(school=request.school)
    subject_form = SchoolSubjectForm(school=request.school)
    assignment_form = TeachingAssignmentForm(school=request.school)
    credential_form = None
    credential_teacher_id = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_teacher":
            teacher_form = TeacherAccountForm(request.POST, school=request.school)
            if teacher_form.is_valid():
                account = teacher_form.save()
                messages.success(request, f"حساب دبیر «{account.user.get_full_name()}» ساخته شد.")
                return redirect("teachers")
        elif action == "assign_subject":
            assignment_form = TeachingAssignmentForm(request.POST, school=request.school)
            if assignment_form.is_valid():
                assignment_form.save()
                messages.success(request, "درس به دبیر تخصیص داده شد.")
                return redirect("teachers")
        elif action == "update_teacher":
            account = get_object_or_404(
                SchoolAccount.objects.select_related("user"),
                pk=request.POST.get("teacher_id"),
                school=request.school,
                role=SchoolAccount.TEACHER,
            )
            credential_form = TeacherCredentialUpdateForm(request.POST, user=account.user)
            credential_teacher_id = account.pk
            if credential_form.is_valid():
                credential_form.save()
                messages.success(
                    request,
                    f"نام کاربری و رمز دبیر «{account.user.get_full_name() or account.user.username}» به‌روز شد.",
                )
                return redirect("teachers")
        elif action == "create_subject":
            subject_form = SchoolSubjectForm(request.POST, school=request.school)
            if subject_form.is_valid():
                subject_form.save()
                messages.success(request, "درس به فهرست درس‌های مدرسه اضافه شد.")
                return redirect("teachers")
        elif action == "add_suggested_subjects":
            grade = request.POST.get("grade", "")
            suggested = SUGGESTED_SUBJECTS.get(grade)
            if suggested is None:
                messages.error(request, "پایهٔ انتخاب‌شده معتبر نیست.")
            else:
                subjects = list(suggested["subjects"])
                if grade == "10" and request.POST.get("include_optional") == "yes":
                    subjects.extend(suggested["optional"])
                added_count = sum(
                    SchoolSubject.objects.get_or_create(
                        school=request.school,
                        name=name,
                    )[1]
                    for name in subjects
                )
                messages.success(
                    request,
                    f"{added_count} درس به فهرست مدرسه اضافه شد؛ درس‌های تکراری نادیده گرفته شدند.",
                )
                return redirect("teachers")
        else:
            messages.error(request, "درخواست نامعتبر است.")

    accounts = SchoolAccount.objects.filter(
        school=request.school, role=SchoolAccount.TEACHER,
    ).select_related("user").prefetch_related(
        "teaching_assignments__school_class", "teaching_assignments__subject",
    ).order_by("user__last_name", "user__first_name")
    return render(request, "deputy/teachers.html", {
        "teacher_form": teacher_form,
        "subject_form": subject_form,
        "assignment_form": assignment_form,
        "credential_form": credential_form,
        "credential_teacher_id": credential_teacher_id,
        "subjects": SchoolSubject.objects.filter(school=request.school),
        "suggested_subjects": SUGGESTED_SUBJECTS,
        "teachers": accounts,
    })


@school_required
@deputy_only
@require_POST
def toggle_teacher_account(request, pk):
    account = get_object_or_404(
        SchoolAccount.objects.select_related("user"),
        pk=pk,
        school=request.school,
        role=SchoolAccount.TEACHER,
    )
    account.is_active = not account.is_active
    account.save(update_fields=["is_active"])
    account.user.is_active = account.is_active
    account.user.save(update_fields=["is_active"])
    messages.success(
        request,
        f"حساب دبیر «{account.user.username}» "
        f"{'فعال' if account.is_active else 'غیرفعال'} شد.",
    )
    return redirect("teachers")


@school_required
@deputy_only
def attendance_approvals(request):
    submissions = AttendanceSubmission.objects.filter(
        school=request.school,
    ).select_related(
        "school_class", "teacher__user", "approved_by",
    ).prefetch_related(
        "records__student",
    )
    pending = submissions.filter(status=AttendanceSubmission.PENDING)
    history = submissions.exclude(status=AttendanceSubmission.PENDING)[:50]
    return render(request, "deputy/attendance_approvals.html", {
        "pending": pending,
        "history": history,
    })


@school_required
@deputy_only
@require_POST
def attendance_approval_action(request, pk, action):
    if action not in {"approve", "reject"}:
        return HttpResponseForbidden("عملیات تأیید نامعتبر است.")

    with transaction.atomic():
        submission = get_object_or_404(
            AttendanceSubmission.objects.select_for_update(),
            pk=pk,
            school=request.school,
            status=AttendanceSubmission.PENDING,
        )
        if action == "reject":
            submission.records.filter(approved=False).delete()
            submission.status = AttendanceSubmission.REJECTED
            submission.approved_by = request.user
            submission.approved_at = timezone.now()
            submission.save(update_fields=["status", "approved_by", "approved_at"])
            messages.success(request, "برگه برای اصلاح به دبیر برگشت داده شد.")
            return redirect("attendance_approvals")

        records = list(submission.records.filter(approved=False).select_related(
            "student", "student__school_class",
        ))
        for record in records:
            record.approved = True
        Attendance.objects.bulk_update(records, ["approved"])
        submission.status = AttendanceSubmission.APPROVED
        submission.approved_by = request.user
        submission.approved_at = timezone.now()
        submission.save(update_fields=["status", "approved_by", "approved_at"])

    cfg = SMSSettings.get(request.school)
    sent = simulated = failed = 0
    for record in records:
        should_send = cfg.send_on_absent if record.status == "absent" else cfg.send_on_late
        if not should_send or not record.student.parent_mobile:
            continue
        if record.sms_logs.filter(
            kind=record.status, status__in=["sent", "simulated"],
        ).exists():
            continue
        template = cfg.absent_template if record.status == "absent" else cfg.late_template
        text = template.format(
            name=record.student.full_name,
            klass=submission.school_class.name,
            date=jalali(submission.date),
        )
        sms_log = send_sms(
            record.student.parent_mobile,
            text,
            record.status,
            school=request.school,
            student=record.student,
            attendance=record,
        )
        if sms_log.status == "sent":
            sent += 1
        elif sms_log.status == "simulated":
            simulated += 1
        else:
            failed += 1
    messages.success(
        request,
        f"حضور و غیاب تأیید شد ({sent} پیامک ارسال‌شده، "
        f"{simulated} شبیه‌سازی، {failed} ناموفق).",
    )
    return redirect("attendance_approvals")


def _int_param(value):
    """Query-string id as int, or None when missing or not a number."""
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def _xlsx(data, name):
    r = HttpResponse(data, content_type=XLSX)
    r["Content-Disposition"] = f'attachment; filename="{name}"'
    return r


def _trend(now, before):
    if before == 0:
        return {"dir": "up" if now else "flat", "text": f"+{now} نسبت به دیروز" if now else "بدون تغییر"}
    pct = round((now - before) * 100 / before)
    return {"dir": "up" if pct > 0 else ("down" if pct < 0 else "flat"), "text": f"{'+' if pct > 0 else ''}{pct}٪ نسبت به دیروز"}


@school_required
def dashboard(request):
    if request.school_account.role == SchoolAccount.TEACHER:
        assignments = TeachingAssignment.objects.filter(
            school_account=request.school_account,
        ).select_related("school_class", "subject")
        return render(request, "deputy/teacher_dashboard.html", {
            "assignments": assignments,
            "school": request.school,
        })

    today = timezone.localdate()
    school = request.school
    qs = Attendance.objects.filter(school=school, approved=True)
    today_abs = qs.filter(date=today, status="absent").select_related("student__school_class")
    classes = SchoolClass.objects.filter(school=school).annotate(
        absent=Count("students__records", filter=Q(students__records__approved=True, students__records__status="absent")),
        late=Count("students__records", filter=Q(students__records__approved=True, students__records__status="late")),
        today=Count("students__records", filter=Q(
            students__records__approved=True,
            students__records__status="absent",
            students__records__date=today,
        )),
    )
    # last 30 days
    start = today - timedelta(days=29)
    daily = Counter(qs.filter(date__range=(start, today), status="absent").values_list("date", flat=True))
    day_labels = [jalali(start + timedelta(days=i), "%m/%d") for i in range(30)]
    day_values = [daily.get(start + timedelta(days=i), 0) for i in range(30)]
    week_start = today - timedelta(days=6)
    week_counts = {
        week_start + timedelta(days=i): {Attendance.ABSENT: 0, Attendance.LATE: 0}
        for i in range(7)
    }
    for record_date, status, count in qs.filter(
        date__range=(week_start, today),
    ).values_list("date", "status").annotate(count=Count("id")):
        week_counts[record_date][status] = count
    week_labels = [jalali(week_start + timedelta(days=i), "%m/%d") for i in range(7)]
    week_abs = [week_counts[week_start + timedelta(days=i)][Attendance.ABSENT] for i in range(7)]
    week_late = [week_counts[week_start + timedelta(days=i)][Attendance.LATE] for i in range(7)]
    # monthly (jalali), last 8 months that have data
    months = {}
    for d, st in qs.values_list("date", "status"):
        k = jalali(d, "%Y/%m")
        months.setdefault(k, [0, 0])[0 if st == "absent" else 1] += 1
    mkeys = sorted(months)[-8:]
    top = (Student.objects.filter(school=school).annotate(
        n=Count("records", filter=Q(records__approved=True, records__status="absent")),
    )
           .filter(n__gt=0).order_by("-n")[:8])
    chart = {
        "classes": [c.name for c in classes], "cls_abs": [c.absent for c in classes], "cls_late": [c.late for c in classes],
        "cls_today": [c.today for c in classes],
        "days": week_labels, "day_vals": week_abs, "week_abs": week_abs, "week_late": week_late,
        "month_days": day_labels, "month_day_vals": day_values,
        "months": mkeys, "m_abs": [months[k][0] for k in mkeys], "m_late": [months[k][1] for k in mkeys],
        "top": [s.full_name for s in top], "top_n": [s.n for s in top],
    }
    n_today_abs = today_abs.count()
    n_today_late = qs.filter(date=today, status="late").count()
    chart["today_abs"], chart["today_late"] = n_today_abs, n_today_late
    ctx = {
        "today_j": jalali(today, "%A %d %B %Y"),
        "n_students": Student.objects.filter(school=school, is_active=True).count(),
        "n_classes": SchoolClass.objects.filter(school=school).count(),
        "n_today_abs": n_today_abs,
        "n_today_late": n_today_late,
        "n_sms": SMSLog.objects.filter(school=school).count(),
        "trend_abs": _trend(qs.filter(date=today, status="absent").count(), qs.filter(date=today - timedelta(days=1), status="absent").count()),
        "trend_late": _trend(qs.filter(date=today, status="late").count(), qs.filter(date=today - timedelta(days=1), status="late").count()),
        "week_sms": SMSLog.objects.filter(school=school, created_at__date__gte=today - timedelta(days=6)).count(),
        "rate": round(100 * (1 - today_abs.count() / max(Student.objects.filter(school=school, is_active=True).count(), 1)), 1),
        "today_abs": today_abs,
        "top_students": top,
        "dashboard_classes": SchoolClass.objects.filter(school=school),
        "chart_json": json.dumps(chart, ensure_ascii=False),
        "provider": provider_name(school),
        "school": school,
        "pending_attendance_count": AttendanceSubmission.objects.filter(
            school=school, status=AttendanceSubmission.PENDING,
        ).count(),
    }
    return render(request, "deputy/dashboard.html", ctx)


# ---------- students & classes
@school_required
@deputy_only
def students(request):
    klass = request.GET.get("class")
    if not _int_param(klass):
        klass = None
    q = request.GET.get("q", "").strip()
    qs = Student.objects.filter(school=request.school).select_related("school_class")
    if klass:
        qs = qs.filter(school_class_id=_int_param(klass))
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(parent_mobile__icontains=q))
    return render(request, "deputy/students.html", {
        "students": qs, "classes": SchoolClass.objects.filter(school=request.school).annotate(n=Count("students")), "klass": klass, "q": q,
        "import_form": ImportForm(), "class_form": ClassForm(school=request.school)})


@school_required
@deputy_only
def student_edit(request, pk=None):
    obj = get_object_or_404(Student, pk=pk, school=request.school) if pk else None
    form = StudentForm(request.POST or None, instance=obj, school=request.school)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "اطلاعات دانش‌آموز ذخیره شد.")
        return redirect("students")
    return render(request, "deputy/form.html", {"form": form, "title": "ویرایش دانش‌آموز" if obj else "افزودن دانش‌آموز"})


@school_required
@deputy_only
@require_POST
def class_add(request):
    form = ClassForm(request.POST, school=request.school)
    if form.is_valid():
        school_class = form.save(commit=False)
        school_class.school = request.school
        school_class.save()
        messages.success(request, "کلاس اضافه شد.")
    else:
        messages.error(request, "نام کلاس تکراری یا نامعتبر است.")
    return redirect("students")


@school_required
@deputy_only
@require_POST
def class_delete(request, pk):
    with transaction.atomic():
        school_class = get_object_or_404(
            SchoolClass.objects.select_for_update(),
            pk=pk,
            school=request.school,
        )
        has_dependencies = (
            school_class.students.exists()
            or school_class.attendance_submissions.exists()
            or school_class.teaching_assignments.exists()
            or Announcement.objects.filter(classes=school_class).exists()
        )
        if has_dependencies:
            messages.error(
                request,
                "این کلاس دانش‌آموز، سابقه حضور و غیاب، تخصیص درس یا اطلاعیه مرتبط دارد و قابل حذف نیست.",
            )
            return redirect("students")
        school_class.delete()
    messages.success(request, "کلاس حذف شد.")
    return redirect("students")


@school_required
@deputy_only
@require_POST
def import_view(request):
    form = ImportForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "فایل انتخاب نشد.")
        return redirect("students")
    try:
        c, u, errors = import_students(form.cleaned_data["file"], request.school)
    except (BadZipFile, InvalidFileException, OSError, ValueError):
        messages.error(request, "فایل اکسل قابل خواندن نیست. از فایل نمونه استفاده کنید.")
        return redirect("students")
    messages.success(request, f"{c} دانش‌آموز جدید اضافه و {u} مورد به‌روزرسانی شد.")
    for e in errors[:15]:
        messages.warning(request, e)
    return redirect("students")


@school_required
@deputy_only
def import_template(request):
    return _xlsx(template_xlsx(), "student_template.xlsx")


@school_required
@teacher_only
def teacher_attendance(request):
    assignments = TeachingAssignment.objects.filter(
        school_account=request.school_account,
    ).select_related("school_class")
    classes = SchoolClass.objects.filter(
        teaching_assignments__in=assignments,
    ).distinct()
    today = timezone.localdate()
    date_txt = request.POST.get("date") or request.GET.get("date") or jalali(today)
    day = parse_jalali(date_txt)
    if not day:
        messages.error(request, "تاریخ نامعتبر است؛ مثال: 1405/07/28")
        day = today

    class_id = request.POST.get("class") or request.GET.get("class")
    if class_id:
        klass = get_object_or_404(classes, pk=_int_param(class_id))
    else:
        klass = classes.first()
    if not klass:
        return render(request, "deputy/teacher_attendance.html", {
            "classes": classes, "klass": None, "rows": [], "date_j": jalali(day),
        })

    submission = AttendanceSubmission.objects.filter(
        school=request.school, school_class=klass, date=day,
    ).first()
    if submission and submission.status == AttendanceSubmission.PENDING:
        if submission.teacher_id != request.school_account.pk and request.method == "POST":
            messages.error(request, "این حضور و غیاب را دبیر دیگری ثبت کرده است.")
            return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")
    if submission and submission.status == AttendanceSubmission.APPROVED and request.method == "POST":
        messages.error(request, "حضور و غیاب این کلاس قبلاً تأیید شده است.")
        return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")

    students = list(klass.students.filter(is_active=True))
    submitted_records = {}
    if submission:
        submitted_records = {
            record.student_id: record
            for record in Attendance.objects.filter(
                submission=submission,
            )
        }
    if request.method == "POST":
        if any(
            request.POST.get(f"s{student.pk}", "present") not in {"present", "absent", "late"}
            for student in students
        ):
            messages.error(request, "وضعیت حضور و غیاب نامعتبر است.")
            return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")
        prior_approved = Attendance.objects.filter(
            school=request.school,
            student__school_class=klass,
            date=day,
            approved=True,
        ).exists()
        if prior_approved:
            messages.error(request, "برای این کلاس و تاریخ، حضور و غیاب تأییدشده وجود دارد.")
            return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")

        with transaction.atomic():
            if submission is None:
                submission = AttendanceSubmission.objects.create(
                    school=request.school,
                    school_class=klass,
                    teacher=request.school_account,
                    date=day,
                )
            elif submission.status == AttendanceSubmission.REJECTED:
                submission.status = AttendanceSubmission.PENDING
                submission.teacher = request.school_account
                submission.approved_by = None
                submission.approved_at = None
                submission.save(update_fields=[
                    "status", "teacher", "approved_by", "approved_at", "submitted_at",
                ])

            for student in students:
                value = request.POST.get(f"s{student.pk}", "present")
                record = submitted_records.get(student.pk)
                if value == "present":
                    if record:
                        record.delete()
                elif record:
                    record.status = value
                    record.save(update_fields=["status", "updated_at"])
                else:
                    Attendance.objects.create(
                        school=request.school,
                        student=student,
                        submission=submission,
                        date=day,
                        status=value,
                        approved=False,
                    )
        messages.success(request, "حضور و غیاب برای تأیید معاون ارسال شد؛ پیامک پس از تأیید می‌رود.")
        return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")

    status_by_student = {
        student.pk: record.status
        for student in students
        if (record := submitted_records.get(student.pk))
    }
    rows = [(student, status_by_student.get(student.pk, "present")) for student in students]
    return render(request, "deputy/teacher_attendance.html", {
        "classes": classes,
        "klass": klass,
        "rows": rows,
        "date_j": jalali(day),
        "submission": submission,
        "read_only": bool(submission and submission.status == AttendanceSubmission.APPROVED),
    })


@school_required
@teacher_only
def teacher_grades(request, assignment_id):
    assignment = get_object_or_404(
        TeachingAssignment.objects.select_related("school_class"),
        pk=assignment_id,
        school_account=request.school_account,
    )
    students = list(assignment.school_class.students.filter(is_active=True))
    form = GradeAssessmentForm(request.POST or None, students=students)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            assessment = GradeAssessment.objects.create(
                assignment=assignment,
                title=form.cleaned_data["title"].strip(),
            )
            StudentGrade.objects.bulk_create([
                StudentGrade(
                    assessment=assessment,
                    student=student,
                    score=form.cleaned_data[f"score_{student.pk}"],
                )
                for student in students
                if form.cleaned_data[f"score_{student.pk}"] is not None
            ])
        messages.success(request, "نمره‌ها مستقیماً ذخیره شد.")
        return redirect("teacher_grades", assignment_id=assignment.pk)

    grade_rows = StudentGrade.objects.filter(
        assessment__assignment=assignment,
    ).select_related("student", "assessment")
    by_student = {}
    for grade in grade_rows:
        by_student.setdefault(grade.student_id, []).append(grade)
    rows = []
    grade_form_rows = []
    for student in students:
        grades = by_student.get(student.pk, [])
        average = (
            sum((grade.score for grade in grades), Decimal("0")) / len(grades)
            if grades else None
        )
        rows.append((student, grades, average))
        grade_form_rows.append((
            student,
            form[f"score_{student.pk}"],
            average,
        ))
    return render(request, "deputy/teacher_grades.html", {
        "assignment": assignment,
        "form": form,
        "rows": grade_form_rows,
        "grade_history": rows,
    })


# ---------- attendance
@school_required
def attendance(request):
    if request.school_account.role != SchoolAccount.DEPUTY:
        return HttpResponseForbidden("ثبت حضور و غیاب مستقیم فقط برای معاون مجاز است.")
    school = request.school
    classes = SchoolClass.objects.filter(school=school)
    today = timezone.localdate()
    date_txt = request.POST.get("date") or request.GET.get("date") or jalali(today)
    day = parse_jalali(date_txt)
    if not day:
        messages.error(request, "تاریخ نامعتبر است؛ مثال: 1405/07/28")
        day = today
    klass = None
    cid = request.POST.get("class") or request.GET.get("class")
    if cid:
        klass = get_object_or_404(SchoolClass, pk=_int_param(cid), school=school)
    elif classes:
        klass = classes[0]
    studs = list(klass.students.filter(is_active=True)) if klass else []
    pending_submission = AttendanceSubmission.objects.filter(
        school=school,
        school_class=klass,
        date=day,
        status=AttendanceSubmission.PENDING,
    ).first() if klass else None
    if pending_submission:
        messages.info(request, "برای این کلاس حضور و غیاب در انتظار تأیید است.")
        return redirect("attendance_approvals")
    existing = {a.student_id: a for a in Attendance.objects.filter(school=school, date=day, student__in=studs)}

    if request.method == "POST" and klass:
        cfg = SMSSettings.get(school)
        sent = simulated = failed = changed = 0
        for s in studs:
            val = request.POST.get(f"s{s.pk}", "present")
            rec = existing.get(s.pk)
            if val == "present":
                if rec:
                    rec.delete()
                    changed += 1
                continue
            if val not in ("absent", "late"):
                continue
            if rec and rec.status == val:
                continue
            if rec:
                rec.status = val
                rec.save()
            else:
                rec = Attendance.objects.create(school=school, student=s, date=day, status=val)
            changed += 1
            want = cfg.send_on_absent if val == "absent" else cfg.send_on_late
            if want and s.parent_mobile and not rec.sms_logs.filter(
                kind=val, status__in=["sent", "simulated"],
            ).exists():
                tpl = cfg.absent_template if val == "absent" else cfg.late_template
                text = tpl.format(name=s.full_name, klass=klass.name, date=jalali(day))
                sms_log = send_sms(
                    s.parent_mobile, text, val, school=school, student=s, attendance=rec,
                )
                if sms_log.status == "sent":
                    sent += 1
                elif sms_log.status == "simulated":
                    simulated += 1
                else:
                    failed += 1
        messages.success(
            request,
            f"حضور و غیاب کلاس {klass.name} در {jalali(day)} ثبت شد "
            f"({changed} تغییر، {sent} ارسال‌شده، {simulated} شبیه‌سازی، {failed} ناموفق).",
        )
        return redirect(f"{request.path}?class={klass.pk}&date={jalali(day)}")

    rows = [(s, existing[s.pk].status if s.pk in existing else "present") for s in studs]
    return render(request, "deputy/attendance.html", {
        "classes": classes, "klass": klass, "rows": rows, "date_j": jalali(day), "weekday": jalali(day, "%A"),
        "prev": jalali(day - timedelta(days=1)), "next": jalali(day + timedelta(days=1)), "today": jalali(today)})


@school_required
@deputy_only
def records(request):
    qs = Attendance.objects.filter(
        school=request.school, approved=True,
    ).select_related("student__school_class")
    klass, status = request.GET.get("class"), request.GET.get("status")
    if not _int_param(klass):
        klass = None
    if klass:
        qs = qs.filter(student__school_class_id=_int_param(klass))
    if status in ("absent", "late"):
        qs = qs.filter(status=status)
    return render(request, "deputy/records.html", {"records": qs[:500], "classes": SchoolClass.objects.filter(school=request.school),
                                                   "klass": klass, "status": status})


# ---------- sms
@school_required
@deputy_only
def sms_panel(request):
    cfg = SMSSettings.get(request.school)
    form = SMSSettingsForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        try:
            form.cleaned_data["absent_template"].format(name="x", klass="x", date="x")
            form.cleaned_data["late_template"].format(name="x", klass="x", date="x")
        except (KeyError, IndexError, ValueError):
            messages.error(request, "در متن فقط از {name} و {klass} و {date} استفاده کنید.")
        else:
            form.save()
            messages.success(request, "تنظیمات پیامک ذخیره شد.")
            return redirect("sms")
    logs = SMSLog.objects.filter(school=request.school).select_related("student")[:300]
    return render(request, "deputy/sms.html", {
        "form": form, "logs": logs, "school": request.school,
        "provider": provider_name(request.school), "provider_label": provider_label(request.school),
    })


@never_cache
@school_required
@deputy_only
def sms_gateway(request):
    cfg = SMSSettings.get(request.school)
    action = request.POST.get("action") if request.method == "POST" else None
    form = SMSGatewayForm(request.POST if action == "save" else None, instance=cfg)
    test_form = SMSTestForm(request.POST if action == "test" else None)
    if action == "save" and form.is_valid():
        saved = form.save(commit=False)
        saved.gateway_updated_at = timezone.now()
        saved.save()
        messages.success(
            request,
            "پنل پیامکی مدرسه فعال شد." if saved.gateway_enabled
            else "پنل پیامکی مدرسه غیرفعال شد؛ تنظیمات پیش‌فرض سرور استفاده می‌شود.",
        )
        return redirect("sms_gateway")
    if action == "test" and test_form.is_valid():
        sms_log = send_sms(
            test_form.cleaned_data["phone"],
            f"پیامک آزمایشی همراه مدرسه — {request.school.name}",
            "test",
            school=request.school,
        )
        if sms_log.status == "sent":
            messages.success(request, "پیامک آزمایشی با موفقیت به درگاه تحویل شد.")
        elif sms_log.status == "simulated":
            messages.warning(request, "پنل پیامکی فعال نیست؛ پیامک آزمایشی فقط شبیه‌سازی شد.")
        else:
            messages.error(request, f"ارسال پیامک آزمایشی ناموفق بود: {sms_log.error}")
        return redirect("sms_gateway")
    return render(request, "deputy/sms_gateway.html", {
        "form": form,
        "test_form": test_form,
        "cfg": cfg,
        "provider": provider_name(request.school),
        "provider_label": provider_label(request.school),
        "test_logs": SMSLog.objects.filter(school=request.school, kind="test")[:5],
    })


@school_required
@deputy_only
def announcements(request):
    school = request.school
    form = AnnouncementForm(request.POST or None, school=school)
    if request.method == "POST" and form.is_valid():
        text, cls = form.cleaned_data["text"], form.cleaned_data["classes"]
        studs = Student.objects.filter(school=school, is_active=True).exclude(parent_mobile="")
        if cls:
            studs = studs.filter(school_class__in=cls)
        ann = Announcement.objects.create(school=school, text=text)
        ann.classes.set(cls)
        phones = {}
        for s in studs:
            phones.setdefault(s.parent_mobile, s)
        sent = simulated = failed = 0
        for phone, s in phones.items():
            sms_log = send_sms(
                phone, text, "announcement", school=school, student=s, announcement=ann,
            )
            if sms_log.status == "sent":
                sent += 1
            elif sms_log.status == "simulated":
                simulated += 1
            else:
                failed += 1
        ann.recipients = len(phones)
        ann.save(update_fields=["recipients"])
        messages.success(
            request,
            f"پیام برای {len(phones)} ولی بررسی شد "
            f"({sent} ارسال‌شده، {simulated} شبیه‌سازی، {failed} ناموفق).",
        )
        return redirect("announcements")
    history = Announcement.objects.filter(school=school).prefetch_related("classes").annotate(
        ok=Count("sms_logs", filter=Q(sms_logs__status__in=["sent", "simulated"])),
        bad=Count("sms_logs", filter=Q(sms_logs__status="failed")))
    return render(request, "deputy/announcements.html", {"form": form, "history": history})


@school_required
@deputy_only
def report_card_issue(request, student_id):
    student = get_object_or_404(
        Student.objects.select_related("school_class"),
        pk=student_id,
        school=request.school,
    )
    period_source = request.POST if request.method == "POST" else request.GET
    period_form = ReportCardPeriodForm(
        period_source if "period" in period_source else None,
        today=timezone.localdate(),
    )
    period, school_year, month = period_form.period_values()
    start, end, period_label = report_period(period, school_year, month)
    subject_grades = _period_grades(student, start, end)
    form = ReportCardIssueForm(
        request.POST if request.method == "POST" else None,
        subject_scores=[(subject, average) for subject, _, average in subject_grades],
    )
    if request.method == "POST" and not subject_grades:
        messages.error(request, "در این بازه برای این دانش‌آموز نمره‌ای ثبت نشده است.")
    elif request.method == "POST" and form.is_valid():
        final_scores = [
            form.cleaned_data[f"score_{index}"]
            for index in range(len(subject_grades))
        ]
        overall_average = (
            sum(final_scores, Decimal("0")) / len(final_scores)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        title = (
            f"کارنامهٔ ماهانهٔ {period_label}" if period == ReportCard.MONTHLY
            else f"کارنامهٔ {period_label}"
        )
        with transaction.atomic():
            report_card = ReportCard.objects.create(
                school=request.school,
                student=student,
                title=title,
                period=period,
                period_label=period_label,
                overall_average=overall_average,
                created_by=request.user,
            )
            ReportCardItem.objects.bulk_create([
                ReportCardItem(
                    report_card=report_card,
                    subject=subject,
                    grades=[score_text(score) for score in scores],
                    calculated_score=calculated,
                    score=form.cleaned_data[f"score_{index}"],
                )
                for index, (subject, scores, calculated) in enumerate(subject_grades)
            ])
        messages.success(request, "کارنامه صادر شد؛ فایل Word آن دانلود می‌شود.")
        return redirect(f"{reverse('report_card_print', args=[report_card.pk])}?download=word")

    cards = ReportCard.objects.filter(
        school=request.school, student=student,
    ).order_by("-created_at")
    return render(request, "deputy/report_card_issue.html", {
        "student": student,
        "period_form": period_form,
        "period_label": period_label,
        "form": form,
        "score_fields": [
            (subject, [score_text(score) for score in scores], average, form[f"score_{index}"])
            for index, (subject, scores, average) in enumerate(subject_grades)
        ],
        "cards": cards,
    })


def _period_grades(student, start, end):
    """[(subject, [scores...], average)] for assessments recorded between start and end."""
    grades = StudentGrade.objects.filter(
        student=student,
        assessment__created_at__date__range=(start, end),
    ).select_related("assessment__assignment__subject").order_by(
        "assessment__assignment__subject__name", "assessment__created_at", "pk",
    )
    by_subject = {}
    for grade in grades:
        by_subject.setdefault(grade.assessment.assignment.subject.name, []).append(grade.score)
    return [
        (
            subject,
            scores,
            (sum(scores, Decimal("0")) / len(scores)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        for subject, scores in by_subject.items()
    ]


@school_required
@deputy_only
def report_card_print(request, report_card_id):
    report_card = get_object_or_404(
        ReportCard.objects.select_related("student", "student__school_class", "school")
        .prefetch_related("items"),
        pk=report_card_id,
        school=request.school,
    )
    grade_columns, rows = report_card.grade_table()
    return render(request, "deputy/report_card_print.html", {
        "report_card": report_card,
        "grade_columns": range(1, grade_columns + 1),
        "rows": rows,
        "auto_download": request.GET.get("download") == "word",
    })


@school_required
@deputy_only
def report_card_docx(request, report_card_id):
    report_card = get_object_or_404(
        ReportCard.objects.select_related("student", "student__school_class", "school")
        .prefetch_related("items"),
        pk=report_card_id,
        school=request.school,
    )
    response = HttpResponse(report_card_docx_bytes(report_card), content_type=DOCX)
    response["Content-Disposition"] = content_disposition_header(
        True, f"کارنامه {report_card.student.full_name}.docx",
    )
    return response


# ---------- backup
@school_required
@deputy_only
def backup(request):
    stamp = jdatetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    return _xlsx(backup_xlsx(request.school), f"backup_{stamp}.xlsx")
