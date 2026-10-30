from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import render
from django.db.models import Count, Q
from django.utils.dateparse import parse_date

from accounts.permissions import is_deputy, school_for_user
from academics.models import SchoolClass, Subject, TeachingAssignment
from attendance.models import Attendance
from gradebook.models import Grade


def filtered_attendance(request, school):
    records = Attendance.objects.filter(
        lesson_session__school=school,
    ).select_related(
        "student",
        "lesson_session",
        "lesson_session__subject",
        "lesson_session__school_class",
        "lesson_session__teacher",
    ).order_by("-lesson_session__session_date", "student__last_name")

    class_id = request.GET.get("class", "").strip()
    if class_id.isdigit():
        records = records.filter(lesson_session__school_class_id=class_id)
    subject_id = request.GET.get("subject", "").strip()
    if subject_id.isdigit():
        records = records.filter(lesson_session__subject_id=subject_id)
    teacher_id = request.GET.get("teacher", "").strip()
    if teacher_id.isdigit():
        records = records.filter(lesson_session__teacher_id=teacher_id)
    query = request.GET.get("q", "").strip()
    if query:
        records = records.filter(
            Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__username__icontains=query)
        )
    status = request.GET.get("status", "").strip()
    if status in dict(Attendance.STATUS_CHOICES):
        records = records.filter(status=status)
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))
    if date_from:
        records = records.filter(lesson_session__session_date__gte=date_from)
    if date_to:
        records = records.filter(lesson_session__session_date__lte=date_to)
    return records


def filtered_grades(request, school):
    grades = Grade.objects.filter(
        assessment__school_class__school=school,
    ).select_related(
        "student",
        "assessment",
        "assessment__subject",
        "assessment__school_class",
    ).order_by(
        "-assessment__assessment_date",
        "assessment__school_class__name",
        "student__last_name",
    )
    class_id = request.GET.get("class", "").strip()
    if class_id.isdigit():
        grades = grades.filter(assessment__school_class_id=class_id)
    subject_id = request.GET.get("subject", "").strip()
    if subject_id.isdigit():
        grades = grades.filter(assessment__subject_id=subject_id)
    query = request.GET.get("q", "").strip()
    if query:
        grades = grades.filter(
            Q(student__first_name__icontains=query)
            | Q(student__last_name__icontains=query)
            | Q(student__username__icontains=query)
        )
    date_from = parse_date(request.GET.get("from", ""))
    date_to = parse_date(request.GET.get("to", ""))
    if date_from:
        grades = grades.filter(assessment__assessment_date__gte=date_from)
    if date_to:
        grades = grades.filter(assessment__assessment_date__lte=date_to)
    return grades


@login_required
def reports_dashboard(request):
    school = school_for_user(request.user)
    if not is_deputy(request.user) or school is None:
        return render(request, "errors/403.html", status=403)
    report_type = request.GET.get("type", "attendance")
    if report_type == "grades":
        records = filtered_grades(request, school)
    elif report_type == "classes":
        records = SchoolClass.objects.filter(school=school).select_related("school_year").annotate(
            student_count=Count("enrollments__student", distinct=True)
        ).order_by("name")
    elif report_type == "assignments":
        records = TeachingAssignment.objects.filter(school=school).select_related(
            "teacher", "subject", "school_class", "school_year"
        ).order_by("day_of_week", "start_time")
        class_id = request.GET.get("class", "").strip()
        teacher_id = request.GET.get("teacher", "").strip()
        subject_id = request.GET.get("subject", "").strip()
        if class_id.isdigit():
            records = records.filter(school_class_id=class_id)
        if teacher_id.isdigit():
            records = records.filter(teacher_id=teacher_id)
        if subject_id.isdigit():
            records = records.filter(subject_id=subject_id)
    else:
        report_type = "attendance"
        records = filtered_attendance(request, school)
    page = Paginator(records, 25).get_page(request.GET.get("page"))
    classes = SchoolClass.objects.filter(school=school).order_by("name")
    teachers = school.users.filter(role="teacher", account_status="active").order_by("last_name", "first_name")
    subjects = Subject.objects.filter(school=school).order_by("name")
    return render(request, "reports/dashboard.html", {
        "page_obj": page,
        "report_type": report_type,
        "classes": classes,
        "teachers": teachers,
        "subjects": subjects,
        "selected_class": request.GET.get("class", ""),
        "selected_status": request.GET.get("status", ""),
        "date_from": request.GET.get("from", ""),
        "date_to": request.GET.get("to", ""),
        "selected_teacher": request.GET.get("teacher", ""),
        "selected_subject": request.GET.get("subject", ""),
        "query": request.GET.get("q", ""),
    })


@login_required
def export_excel(request):
    school = school_for_user(request.user)
    if not is_deputy(request.user) or school is None:
        return HttpResponse("Forbidden", status=403)
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    report_type = request.GET.get("type", "attendance")
    if report_type == "grades":
        worksheet.title = "grades"
        worksheet.append(["دانش‌آموز", "شناسه", "کلاس", "درس", "ارزیابی", "نمره", "حداکثر", "تاریخ"])
        for row in filtered_grades(request, school).iterator():
            student_profile = getattr(row.student, "student_profile", None)
            values = [
                row.student.get_full_name() or row.student.username,
                student_profile.student_id if student_profile else "",
                row.assessment.school_class.name,
                row.assessment.subject.name,
                row.assessment.title,
                row.score,
                row.assessment.max_score,
                row.assessment.assessment_date.isoformat(),
            ]
            worksheet.append([
                f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") else value
                for value in values
            ])
        filename = "grades.xlsx"
    elif report_type == "classes":
        worksheet.title = "classes"
        worksheet.append(["کلاس", "سال تحصیلی", "تعداد دانش‌آموز"])
        classes = SchoolClass.objects.filter(school=school).select_related("school_year").annotate(
            student_count=Count("enrollments__student", distinct=True)
        ).order_by("name")
        class_id = request.GET.get("class", "").strip()
        if class_id.isdigit():
            classes = classes.filter(pk=class_id)
        for row in classes.iterator():
            worksheet.append([row.name, row.school_year.name, row.student_count])
        filename = "classes.xlsx"
    elif report_type == "assignments":
        worksheet.title = "assignments"
        worksheet.append(["دبیر", "درس", "کلاس", "سال تحصیلی", "روز", "شروع", "پایان"])
        assignments = TeachingAssignment.objects.filter(school=school).select_related(
            "teacher", "subject", "school_class", "school_year"
        )
        for key, field in (
            ("class", "school_class_id"),
            ("teacher", "teacher_id"),
            ("subject", "subject_id"),
        ):
            value = request.GET.get(key, "").strip()
            if value.isdigit():
                assignments = assignments.filter(**{field: value})
        for row in assignments.order_by("day_of_week", "start_time").iterator():
            values = [
                row.teacher.get_full_name() or row.teacher.username,
                row.subject.name,
                row.school_class.name,
                row.school_year.name,
                row.get_day_of_week_display(),
                row.start_time.strftime("%H:%M"),
                row.end_time.strftime("%H:%M"),
            ]
            worksheet.append([
                f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") else value
                for value in values
            ])
        filename = "assignments.xlsx"
    else:
        worksheet.title = "attendance"
        worksheet.append(["دانش‌آموز", "کلاس", "درس", "دبیر", "تاریخ", "وضعیت"])
        for row in filtered_attendance(request, school).iterator():
            values = [
                row.student.get_full_name() or row.student.username,
                row.lesson_session.school_class.name,
                row.lesson_session.subject.name,
                row.lesson_session.teacher.get_full_name() or row.lesson_session.teacher.username,
                row.lesson_session.session_date.isoformat(),
                row.get_status_display(),
            ]
            worksheet.append([
                f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") else value
                for value in values
            ])
        filename = "attendance.xlsx"
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    workbook.save(response)
    return response
