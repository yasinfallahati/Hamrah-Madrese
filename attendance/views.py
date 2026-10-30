from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.http import require_http_methods

from academics.models import LessonSession, TeachingAssignment
from accounts.permissions import is_teacher, school_for_user
from audit.models import AuditLog
from messaging.services import log_absence_notice
from .forms import LessonSessionForm
from .models import Attendance


@login_required
def attendance_dashboard(request):
    if not is_teacher(request.user):
        return render(request, 'errors/403.html', status=403)
    sessions = LessonSession.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
    ).select_related('subject', 'school_class').order_by('-session_date', 'start_time')
    return render(request, 'attendance/dashboard.html', {'sessions': sessions})


@login_required
@require_http_methods(["GET", "POST"])
def create_lesson_session(request):
    if not is_teacher(request.user):
        return render(request, "errors/403.html", status=403)
    assignments = TeachingAssignment.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
        school_year__is_active=True,
    )
    form = LessonSessionForm(request.POST or None, assignments=assignments)
    if request.method == "POST" and form.is_valid():
        assignment = form.cleaned_data["assignment"]
        session_date = form.cleaned_data["session_date"]
        duplicate = LessonSession.objects.filter(
            teacher=request.user,
            school_class=assignment.school_class,
            subject=assignment.subject,
            session_date=session_date,
            start_time=assignment.start_time,
        ).exists()
        if duplicate:
            form.add_error("session_date", "برای این تخصیص در این تاریخ، جلسه قبلاً ثبت شده است.")
        else:
            session = LessonSession.objects.create(
                school=assignment.school,
                school_class=assignment.school_class,
                subject=assignment.subject,
                teacher=request.user,
                session_date=session_date,
                start_time=assignment.start_time,
                end_time=assignment.end_time,
                created_by=request.user,
            )
            AuditLog.objects.create(
                actor=request.user,
                school=assignment.school,
                action="create",
                model_name="LessonSession",
                record_id=session.pk,
                details="ایجاد جلسه درسی",
            )
            messages.success(request, "جلسه درسی ایجاد شد.")
            return redirect("attendance_dashboard")
    return render(request, "attendance/create_session.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def mark_attendance(request, session_id):
    if not is_teacher(request.user):
        return render(request, 'errors/403.html', status=403)
    session = get_object_or_404(
        LessonSession,
        pk=session_id,
        teacher=request.user,
        school=school_for_user(request.user),
    )
    students = list(
        session.school_class.enrollments.filter(
            school_year__school=session.school,
        ).select_related("student").order_by("student__last_name", "student__first_name")
    )
    existing = {
        record.student_id: record
        for record in Attendance.objects.filter(lesson_session=session, student__in=[e.student_id for e in students])
    }
    if request.method == 'POST':
        allowed_statuses = dict(Attendance.STATUS_CHOICES)
        submitted = {}
        invalid = []
        for enrollment in students:
            student = enrollment.student
            status = request.POST.get(f"status_{student.pk}")
            if status not in allowed_statuses:
                invalid.append(student.get_full_name() or student.username)
            else:
                submitted[student.pk] = (
                    status,
                    request.POST.get(f"notes_{student.pk}", "").strip(),
                )
        if invalid:
            messages.error(request, "وضعیت برای همه دانش‌آموزان باید معتبر باشد: " + "، ".join(invalid))
            return redirect("mark_attendance", session_id=session.pk)
        updated = 0
        absent_records = []
        with transaction.atomic():
            for enrollment in students:
                student = enrollment.student
                status, notes = submitted[student.pk]
                record, created = Attendance.objects.get_or_create(
                    student=student,
                    lesson_session=session,
                    defaults={
                        "status": status,
                        "recorded_by": request.user,
                        "notes": notes,
                    },
                )
                if not created:
                    record.status = status
                    record.recorded_by = request.user
                    record.notes = notes
                    record.save(update_fields=["status", "recorded_by", "notes"])
                if status == Attendance.STATUS_ABSENT:
                    absent_records.append(record)
                AuditLog.objects.create(
                    actor=request.user,
                    school=session.school,
                    action="create" if created else "update",
                    model_name="Attendance",
                    record_id=record.pk,
                    details=f"ثبت وضعیت {record.get_status_display()} برای دانش‌آموز در جلسه {session.pk}",
                )
                updated += 1
        sms_failures = []
        for record in absent_records:
            result = log_absence_notice(record)
            if result and result[1]:
                sms_failures.append(result[1])
        if sms_failures:
            messages.warning(
                request,
                f"حضور و غیاب ذخیره شد، اما ارسال پیامک برای {len(sms_failures)} مورد ناموفق بود. وضعیت و علت در گزارش پیامک ثبت شده است.",
            )
        messages.success(request, f"وضعیت حضور و غیاب {updated} دانش‌آموز ثبت شد.")
        return redirect('attendance_dashboard')
    roster = [
        {"student": enrollment.student, "record": existing.get(enrollment.student_id)}
        for enrollment in students
    ]
    return render(request, 'attendance/mark.html', {'session': session, 'roster': roster})


@login_required
def student_attendance(request):
    if request.user.role != "student" or request.user.account_status != "active" or not request.user.is_active:
        return render(request, "errors/403.html", status=403)
    records = Attendance.objects.filter(
        student=request.user,
        lesson_session__school=school_for_user(request.user),
    ).select_related(
        "lesson_session",
        "lesson_session__school_class",
        "lesson_session__subject",
    ).order_by("-lesson_session__session_date")
    return render(request, "attendance/student_history.html", {"records": records[:100]})
