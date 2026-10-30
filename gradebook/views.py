from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.http import require_http_methods

from accounts.permissions import is_student, is_teacher, school_for_user
from academics.models import TeachingAssignment
from audit.models import AuditLog
from .forms import GradeAssessmentForm
from .models import Grade, GradeAssessment


@login_required
def grade_dashboard(request):
    if not is_teacher(request.user):
        return render(request, 'errors/403.html', status=403)
    assignments = TeachingAssignment.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
    )
    assessments = GradeAssessment.objects.filter(
        created_by=request.user,
    ).filter(
        Exists(assignments.filter(
            school_class_id=OuterRef("school_class_id"),
            subject_id=OuterRef("subject_id"),
        ))
    ).select_related('subject', 'school_class').order_by("-assessment_date")
    return render(request, 'gradebook/dashboard.html', {'assessments': assessments})


@login_required
@require_http_methods(["GET", "POST"])
def create_assessment(request):
    if not is_teacher(request.user):
        return render(request, 'errors/403.html', status=403)
    assignments = TeachingAssignment.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
    )
    form = GradeAssessmentForm(
        request.POST or None,
        assignments=assignments,
    )
    if request.method == "POST" and form.is_valid():
        assessment = form.save(commit=False)
        assessment.created_by = request.user
        assessment.save()
        AuditLog.objects.create(
            actor=request.user,
            school=school_for_user(request.user),
            action="create",
            model_name="GradeAssessment",
            record_id=assessment.pk,
            details="ایجاد ارزیابی",
        )
        messages.success(request, "ارزیابی با موفقیت ایجاد شد.")
        return redirect("grade_dashboard")
    return render(request, "gradebook/create_assessment.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def create_grade(request, assessment_id):
    if not is_teacher(request.user):
        return render(request, 'errors/403.html', status=403)
    assessment = get_object_or_404(
        GradeAssessment,
        pk=assessment_id,
        created_by=request.user,
        school_class__school=school_for_user(request.user),
    )
    if not TeachingAssignment.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
        school_class=assessment.school_class,
        subject=assessment.subject,
    ).exists():
        return render(request, "errors/403.html", status=403)
    roster = list(
        assessment.school_class.enrollments.filter(
            school_year=assessment.school_class.school_year,
        ).select_related("student").order_by("student__last_name", "student__first_name")
    )
    existing = {
        grade.student_id: grade
        for grade in Grade.objects.filter(assessment=assessment, student__in=[enrollment.student_id for enrollment in roster])
    }
    errors = []
    if request.method == 'POST':
        pending_grades = []
        for enrollment in roster:
            student = enrollment.student
            raw_score = request.POST.get(f"score_{student.pk}", "").strip()
            if not raw_score:
                continue
            try:
                score = Decimal(raw_score)
                grade = existing.get(student.pk) or Grade(student=student, assessment=assessment)
                grade.score = score
                grade.full_clean()
                pending_grades.append((grade, grade.pk is None))
            except (InvalidOperation, ValidationError) as exc:
                detail = exc.messages if isinstance(exc, ValidationError) else ["نمره باید عددی باشد."]
                errors.append(f"{student.get_full_name() or student.username}: {'، '.join(detail)}")
        updated = 0
        if not errors:
            with transaction.atomic():
                for grade, created in pending_grades:
                    grade.save()
                    AuditLog.objects.create(
                        actor=request.user,
                        school=school_for_user(request.user),
                        action="create" if created else "update",
                        model_name="Grade",
                        record_id=grade.pk,
                        details=f"ثبت نمره برای ارزیابی {assessment.pk}",
                    )
                    updated += 1
        if errors:
            messages.error(request, "برخی نمره‌ها ثبت نشدند: " + " | ".join(errors))
        elif updated:
            messages.success(request, f"نمره‌های {updated} دانش‌آموز ثبت شد.")
            return redirect("grade_dashboard")
        else:
            messages.info(request, "نمره‌ای برای ثبت وارد نشده است.")
    rows = [
        {"student": enrollment.student, "grade": existing.get(enrollment.student_id)}
        for enrollment in roster
    ]
    return render(request, "gradebook/create_grade.html", {"assessment": assessment, "rows": rows, "errors": errors})


@login_required
def student_grades(request):
    if not is_student(request.user):
        return render(request, "errors/403.html", status=403)
    grades = Grade.objects.filter(
        student=request.user,
        assessment__school_class__enrollments__student=request.user,
    ).select_related("assessment", "assessment__subject", "assessment__school_class").order_by(
        "-assessment__assessment_date"
    )
    return render(request, "gradebook/student_grades.html", {"grades": grades})
