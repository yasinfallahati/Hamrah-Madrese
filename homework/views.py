from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.permissions import is_deputy, is_student, is_teacher, school_for_user
from academics.models import TeachingAssignment
from .forms import HomeworkForm, HomeworkSubmissionForm
from .models import Homework, HomeworkSubmission


@login_required
def homework_dashboard(request):
    if is_teacher(request.user):
        homeworks = Homework.objects.filter(
            teacher=request.user,
            school_class__school=school_for_user(request.user),
        )
    elif is_student(request.user):
        homeworks = Homework.objects.filter(
            school_class__enrollments__student=request.user,
            school_class__school=school_for_user(request.user),
        )
    elif is_deputy(request.user):
        homeworks = Homework.objects.filter(school_class__school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    homeworks = list(homeworks.select_related('subject', 'school_class', 'teacher').distinct().order_by("-due_date"))
    if is_student(request.user):
        submissions = {
            submission.homework_id: submission
            for submission in HomeworkSubmission.objects.filter(
                student=request.user,
                homework__in=homeworks,
            )
        }
        for homework in homeworks:
            homework.my_submission = submissions.get(homework.pk)
    return render(request, 'homework/dashboard.html', {'homeworks': homeworks})


@login_required
@require_http_methods(["GET", "POST"])
def create_homework(request):
    if not is_teacher(request.user):
        return render(request, "errors/403.html", status=403)
    assignments = TeachingAssignment.objects.filter(
        teacher=request.user,
        school=school_for_user(request.user),
    )
    form = HomeworkForm(request.POST or None, assignments=assignments)
    if request.method == "POST" and form.is_valid():
        homework = form.save(commit=False)
        homework.teacher = request.user
        homework.save()
        messages.success(request, "تکلیف ثبت شد.")
        return redirect("homework_dashboard")
    return render(request, "homework/create.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def submit_homework(request, homework_id):
    if not is_student(request.user):
        return render(request, "errors/403.html", status=403)
    homework = get_object_or_404(
        Homework,
        pk=homework_id,
        school_class__enrollments__student=request.user,
        school_class__school=school_for_user(request.user),
    )
    submission = HomeworkSubmission.objects.filter(homework=homework, student=request.user).first()
    form = HomeworkSubmissionForm(request.POST or None, instance=submission)
    if request.method == "POST" and form.is_valid():
        submission = form.save(commit=False)
        submission.homework = homework
        submission.student = request.user
        submission.status = "late" if timezone.localdate() > homework.due_date else "submitted"
        submission.save()
        messages.success(request, "تحویل تکلیف ثبت شد.")
        return redirect("homework_dashboard")
    return render(request, "homework/submit.html", {"form": form, "homework": homework})
