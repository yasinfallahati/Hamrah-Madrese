from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_admin, is_deputy, is_student, is_teacher, require_deputy, school_for_user
from audit.models import AuditLog
from .forms import SchoolClassForm, SchoolYearForm, SubjectForm, TeachingAssignmentForm
from .models import School, SchoolClass, SchoolYear, Subject, TeachingAssignment


@login_required
def school_dashboard(request):
    if not (is_deputy(request.user) or is_admin(request.user)):
        return render(request, "errors/403.html", status=403)
    school = school_for_user(request.user)
    assignments = TeachingAssignment.objects.select_related('subject', 'school_class', 'teacher', 'school_year')
    if school:
        assignments = assignments.filter(school=school)
    else:
        assignments = assignments.none()
    return render(request, 'academics/dashboard.html', {'school': school, 'assignments': assignments})


@login_required
def timetable_view(request):
    school = school_for_user(request.user) if is_deputy(request.user) else None
    assignment_form = None
    if is_deputy(request.user):
        assignment_form = TeachingAssignmentForm(
            request.POST if request.method == "POST" else None,
            school=school,
        )
        if request.method == "POST":
            if assignment_form.is_valid():
                assignment = assignment_form.save(commit=False)
                assignment.school = school
                assignment.save()
                AuditLog.objects.create(
                    actor=request.user,
                    school=school,
                    action="create",
                    model_name="TeachingAssignment",
                    record_id=assignment.pk,
                    details="ایجاد برنامه هفتگی از صفحه برنامه‌ها",
                )
                messages.success(request, "برنامه هفتگی با موفقیت ثبت شد.")
                return redirect("timetable_view")
    assignments = TeachingAssignment.objects.select_related('subject', 'school_class', 'teacher')
    if is_deputy(request.user):
        assignments = assignments.filter(school=school_for_user(request.user))
    elif is_teacher(request.user):
        assignments = assignments.filter(teacher=request.user)
    elif is_student(request.user):
        assignments = assignments.filter(school_class__enrollments__student=request.user)
    elif is_admin(request.user):
        pass
    else:
        return render(request, "errors/403.html", status=403)
    day = request.GET.get("day", "")
    valid_days = {key for key, _label in TeachingAssignment.DAY_CHOICES}
    if day in valid_days:
        assignments = assignments.filter(day_of_week=day)
    school_class_id = request.GET.get("class", "")
    if school_class_id.isdigit():
        assignments = assignments.filter(school_class_id=school_class_id)
    assignments = assignments.order_by("day_of_week", "start_time")
    page = Paginator(assignments, 30).get_page(request.GET.get("page"))
    classes = SchoolClass.objects.filter(
        pk__in=assignments.values("school_class_id")
    ).distinct().order_by("name")
    return render(request, 'academics/timetable.html', {
        'assignments': page,
        'page_obj': page,
        'classes': classes,
        'selected_day': day,
        'selected_class': school_class_id,
        'day_choices': TeachingAssignment.DAY_CHOICES,
        'assignment_form': assignment_form,
    })


@login_required
@require_deputy
def manage_academics(request):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    class_form = SchoolClassForm(
        request.POST if request.POST.get("form_type") == "class" else None,
        school=school,
    )
    year_form = SchoolYearForm(request.POST if request.POST.get("form_type") == "year" else None)
    subject_form = SubjectForm(request.POST if request.POST.get("form_type") == "subject" else None)
    assignment_form = TeachingAssignmentForm(
        request.POST if request.POST.get("form_type") == "assignment" else None,
        school=school,
    )
    if request.method == "POST":
        form_type = request.POST.get("form_type")
        form = {"year": year_form, "class": class_form, "subject": subject_form, "assignment": assignment_form}.get(form_type)
        if form and form.is_valid():
            obj = form.save(commit=False)
            if form_type in {"year", "class", "subject"}:
                obj.school = school
            else:
                obj.school = school
            obj.save()
            AuditLog.objects.create(
                actor=request.user,
                school=school,
                action="create",
                model_name=obj.__class__.__name__,
                record_id=obj.pk,
                details="ایجاد از پنل مدیریت آموزشی",
            )
            messages.success(request, "اطلاعات با موفقیت ثبت شد.")
            return redirect("manage_academics")
        elif form is None:
            messages.error(request, "نوع فرم نامعتبر است.")
    classes = SchoolClass.objects.filter(school=school).select_related("school_year").annotate(
        student_count=Count("students")
    ).order_by("-school_year__start_date", "name")
    school_years = SchoolYear.objects.filter(school=school).order_by("-start_date")
    subjects = Subject.objects.filter(school=school)
    assignments = TeachingAssignment.objects.filter(school=school).select_related(
        "teacher", "subject", "school_class", "school_year"
    )
    return render(request, "academics/manage.html", {
        "class_form": class_form,
        "year_form": year_form,
        "subject_form": subject_form,
        "assignment_form": assignment_form,
        "classes": classes,
        "school_years": school_years,
        "subjects": subjects,
        "assignments": assignments,
    })


@login_required
@require_deputy
@require_POST
def delete_assignment(request, assignment_id):
    assignment = get_object_or_404(
        TeachingAssignment,
        pk=assignment_id,
        school=school_for_user(request.user),
    )
    AuditLog.objects.create(
        actor=request.user,
        school=assignment.school,
        action="delete",
        model_name="TeachingAssignment",
        record_id=assignment.pk,
        details="حذف تخصیص تدریس",
    )
    assignment.delete()
    messages.success(request, "تخصیص حذف شد.")
    return redirect("manage_academics")
