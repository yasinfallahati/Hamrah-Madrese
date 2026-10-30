from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.views.decorators.http import require_POST
from django.views.decorators.http import require_http_methods

from .forms import (
    CustomLoginForm,
    DeputyPasswordLoginForm,
    StudentEditForm,
    StudentExcelImportForm,
    StudentEnrollmentForm,
    StudentInitialPasswordForm,
    StudentRegistrationForm,
    TeacherRegistrationForm,
)
from .models import StudentProfile, TeacherProfile, User
from .permissions import is_deputy, is_student, is_teacher, require_deputy, school_for_user
from academics.models import Enrollment, School, SchoolClass, TeachingAssignment
from audit.models import AuditLog


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("login")


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = CustomLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            user = form.get_user()
            if user.account_status != User.ACCOUNT_ACTIVE:
                form.add_error(None, "حساب شما فعال نیست. لطفاً با مدیر مدرسه تماس بگیرید.")
                messages.error(request, "حساب شما فعال نیست. لطفاً با مدیر مدرسه تماس بگیرید.")
                return render(request, "registration/login.html", {"form": form})
            login(request, user)
            return redirect("dashboard")
    return render(request, "registration/login.html", {"form": form})


@require_http_methods(["POST"])
def deputy_password_login(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = DeputyPasswordLoginForm(request.POST)
    if form.is_valid():
        login(request, form.get_user())
        return redirect("deputy_dashboard")
    return render(request, "registration/login.html", {
        "form": CustomLoginForm(request),
        "deputy_form": form,
    })


@login_required
@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


@login_required
def dashboard(request):
    user = request.user
    if user.role == User.ROLE_ADMIN:
        return redirect("/admin/")
    if user.role == User.ROLE_DEPUTY:
        return redirect("deputy_dashboard")
    if user.role == User.ROLE_TEACHER:
        return redirect("teacher_dashboard")
    if user.role == User.ROLE_STUDENT:
        return redirect("student_dashboard")
    return render(request, "errors/403.html", status=403)


@require_http_methods(["GET", "POST"])
def teacher_register(request):
    form = TeacherRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        TeacherProfile.objects.create(user=user, specialty="", school=user.school)
        messages.success(request, "ثبت‌نام دبیر با موفقیت انجام شد. اکنون می‌توانید وارد شوید.")
        return redirect("login")
    return render(request, "registration/register_teacher.html", {"form": form})


@require_http_methods(["GET", "POST"])
def student_register(request):
    form = StudentRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            school_class = form.cleaned_data["school_class"]
            user = User.objects.create_user(
                username=form.cleaned_data["username"],
                password=form.cleaned_data["password1"],
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"],
                email=form.cleaned_data["email"],
                role=User.ROLE_STUDENT,
                account_status=User.ACCOUNT_ACTIVE,
                is_active=True,
                school=school_class.school,
            )
            StudentProfile.objects.create(
                user=user,
                student_id=form.cleaned_data["student_id"],
                guardian_phone=form.cleaned_data["guardian_phone"],
                school=school_class.school,
                school_class=school_class,
            )
            Enrollment.objects.create(
                student=user,
                school_class=school_class,
                school_year=school_class.school_year,
            )
        messages.success(request, "ثبت‌نام دانش‌آموز با موفقیت انجام شد. اکنون می‌توانید وارد شوید.")
        return redirect("login")
    return render(request, "registration/register_student.html", {"form": form})


@login_required
@require_deputy
def teacher_approval(request):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    pending_teachers = User.objects.filter(
        role=User.ROLE_TEACHER,
        account_status=User.ACCOUNT_PENDING,
        school=school,
    ).select_related("teacher_profile")
    return render(request, "accounts/teacher_approval.html", {"pending_teachers": pending_teachers})


@login_required
@require_deputy
def teacher_list(request):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    teachers = User.objects.filter(
        school=school,
        role=User.ROLE_TEACHER,
    ).order_by("account_status", "last_name", "first_name")
    query = request.GET.get("q", "").strip()
    if query:
        teachers = teachers.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(username__icontains=query)
        )
    page = Paginator(teachers, 25).get_page(request.GET.get("page"))
    return render(request, "accounts/teacher_list.html", {"page_obj": page, "query": query})


@login_required
@require_deputy
@require_POST
def set_teacher_status(request, teacher_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    teacher = get_object_or_404(
        User,
        pk=teacher_id,
        role=User.ROLE_TEACHER,
        school=school,
    )
    target_status = request.POST.get("status")
    if target_status not in {User.ACCOUNT_ACTIVE, User.ACCOUNT_INACTIVE}:
        messages.error(request, "وضعیت انتخاب‌شده معتبر نیست.")
        return redirect("teacher_list")
    if teacher.account_status not in {User.ACCOUNT_ACTIVE, User.ACCOUNT_INACTIVE}:
        messages.error(request, "برای تغییر وضعیت این دبیر، ابتدا درخواست را تأیید کنید.")
        return redirect("teacher_list")
    teacher.account_status = target_status
    teacher.is_active = target_status == User.ACCOUNT_ACTIVE
    teacher.save(update_fields=["account_status", "is_active"])
    AuditLog.objects.create(
        actor=request.user,
        school=school,
        action="update",
        model_name="User",
        record_id=teacher.pk,
        details="فعال‌سازی دبیر" if teacher.is_active else "غیرفعال‌سازی دبیر",
    )
    messages.success(request, "وضعیت حساب دبیر به‌روزرسانی شد.")
    return redirect("teacher_list")


@login_required
@require_deputy
@require_POST
def approve_teacher(request, teacher_id):
    teacher = get_object_or_404(
        User,
        pk=teacher_id,
        role=User.ROLE_TEACHER,
        account_status=User.ACCOUNT_PENDING,
        school=school_for_user(request.user),
    )
    teacher.account_status = User.ACCOUNT_ACTIVE
    teacher.is_active = True
    teacher.save(update_fields=["account_status", "is_active"])
    if hasattr(teacher, "teacher_profile"):
        teacher.teacher_profile.approved_by = request.user
        teacher.teacher_profile.school = school_for_user(request.user)
        teacher.teacher_profile.save(update_fields=["approved_by", "school"])
    AuditLog.objects.create(actor=request.user, school=school_for_user(request.user), action="update", model_name="User", record_id=teacher.pk, details="تأیید درخواست دبیر")
    messages.success(request, "حساب دبیر با موفقیت فعال شد.")
    return redirect("teacher_approval")


@login_required
@require_deputy
@require_POST
def reject_teacher(request, teacher_id):
    teacher = get_object_or_404(
        User,
        pk=teacher_id,
        role=User.ROLE_TEACHER,
        account_status=User.ACCOUNT_PENDING,
        school=school_for_user(request.user),
    )
    teacher.account_status = User.ACCOUNT_REJECTED
    teacher.is_active = False
    teacher.save(update_fields=["account_status", "is_active"])
    AuditLog.objects.create(actor=request.user, school=school_for_user(request.user), action="update", model_name="User", record_id=teacher.pk, details="رد درخواست دبیر")
    messages.success(request, "درخواست دبیر رد شد.")
    return redirect("teacher_approval")


@login_required
def teacher_dashboard(request):
    if not is_teacher(request.user):
        return render(request, "errors/403.html", status=403)
    teacher = request.user
    assignments = TeachingAssignment.objects.filter(
        teacher=teacher,
        school=school_for_user(teacher),
    ).select_related("subject", "school_class", "school_year")
    from academics.models import LessonSession
    from attendance.models import Attendance
    from gradebook.models import GradeAssessment
    from homework.models import Homework
    return render(request, "teachers/dashboard.html", {
        "teacher": teacher,
        "assignments": assignments,
        "session_count": LessonSession.objects.filter(teacher=teacher, school=school_for_user(teacher)).count(),
        "absence_count": Attendance.objects.filter(
            lesson_session__teacher=teacher,
            status=Attendance.STATUS_ABSENT,
        ).count(),
        "assessment_count": GradeAssessment.objects.filter(created_by=teacher).count(),
        "homework_count": Homework.objects.filter(teacher=teacher).count(),
    })


@login_required
def student_dashboard(request):
    if not is_student(request.user):
        return render(request, "errors/403.html", status=403)
    student_profile = getattr(request.user, "student_profile", None)
    classes = SchoolClass.objects.filter(enrollments__student=request.user).distinct() if student_profile else SchoolClass.objects.none()
    from attendance.models import Attendance
    from gradebook.models import Grade
    grades = Grade.objects.filter(student=request.user).count()
    attendance_count = Attendance.objects.filter(student=request.user).count()
    absences = Attendance.objects.filter(student=request.user, status=Attendance.STATUS_ABSENT).count()
    from homework.models import Homework
    homework_count = Homework.objects.filter(
        school_class__enrollments__student=request.user,
        school_class__school=school_for_user(request.user),
    ).distinct().count()
    return render(request, "students/dashboard.html", {
        "user": request.user,
        "classes": classes,
        "grade_count": grades,
        "attendance_count": attendance_count,
        "absence_count": absences,
        "homework_count": homework_count,
        "attendance_rate": round(100 * (attendance_count - absences) / attendance_count) if attendance_count else 0,
    })


@login_required
@require_deputy
def deputy_dashboard(request):
    school = school_for_user(request.user)
    schools = School.objects.filter(pk=school.pk) if school else School.objects.none()
    total_students = User.objects.filter(role=User.ROLE_STUDENT, account_status=User.ACCOUNT_ACTIVE, school=school).count()
    total_teachers = User.objects.filter(role=User.ROLE_TEACHER, account_status=User.ACCOUNT_ACTIVE, school=school).count()
    total_classes = SchoolClass.objects.filter(school=school).count()
    from attendance.models import Attendance
    today_absences = Attendance.objects.filter(
        lesson_session__school=school,
        lesson_session__session_date=timezone.localdate(),
        status=Attendance.STATUS_ABSENT,
    ).count()
    return render(request, "dashboard/deputy_dashboard.html", {
        "schools": schools,
        "total_students": total_students,
        "total_teachers": total_teachers,
        "total_classes": total_classes,
        "today_absences": today_absences,
    })


@login_required
@require_deputy
def student_list(request):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    students = StudentProfile.objects.filter(school=school).select_related("user", "school_class")
    query = request.GET.get("q", "").strip()
    if query:
        students = students.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(student_id__icontains=query)
        )
    page = Paginator(students.order_by("user__last_name", "user__first_name"), 25).get_page(
        request.GET.get("page")
    )
    return render(request, "students/list.html", {"page_obj": page, "query": query})


@login_required
@require_deputy
def class_students(request, class_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    school_class = get_object_or_404(
        SchoolClass.objects.select_related("school_year"),
        pk=class_id,
        school=school,
    )
    students = StudentProfile.objects.filter(
        school=school,
        school_class=school_class,
    ).select_related("user").order_by("user__last_name", "user__first_name", "student_id")
    return render(request, "academics/class_students.html", {
        "school_class": school_class,
        "students": students,
        "import_form": StudentExcelImportForm(),
    })


@login_required
@require_deputy
@require_POST
def import_class_students(request, class_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    school_class = get_object_or_404(SchoolClass, pk=class_id, school=school)
    form = StudentExcelImportForm(request.POST, request.FILES)
    students = StudentProfile.objects.filter(
        school=school,
        school_class=school_class,
    ).select_related("user").order_by("user__last_name", "user__first_name", "student_id")

    if form.is_valid():
        try:
            imported_students = form.read_students()
        except ValidationError as error:
            for message in error.messages:
                form.add_error("file", message)
        else:
            student_ids = [student["student_id"] for student in imported_students]
            existing_ids = set(
                StudentProfile.objects.filter(student_id__in=student_ids)
                .values_list("student_id", flat=True)
            )
            duplicate_rows = [
                f"ردیف {student['row_number']}: شناسه دانش‌آموزی {student['student_id']} قبلاً در سامانه ثبت شده است."
                for student in imported_students
                if student["student_id"] in existing_ids
            ]
            if duplicate_rows:
                for message in duplicate_rows:
                    form.add_error("file", message)
            else:
                with transaction.atomic():
                    for student_data in imported_students:
                        username = f"student_{get_random_string(12)}"
                        while User.objects.filter(username=username).exists():
                            username = f"student_{get_random_string(12)}"
                        user = User.objects.create_user(
                            username=username,
                            password=None,
                            first_name=student_data["first_name"],
                            last_name=student_data["last_name"],
                            role=User.ROLE_STUDENT,
                            account_status=User.ACCOUNT_ACTIVE,
                            is_active=True,
                            school=school,
                        )
                        StudentProfile.objects.create(
                            user=user,
                            student_id=student_data["student_id"],
                            school=school,
                            school_class=school_class,
                        )
                        Enrollment.objects.create(
                            student=user,
                            school_class=school_class,
                            school_year=school_class.school_year,
                        )
                    AuditLog.objects.create(
                        actor=request.user,
                        school=school,
                        action="create",
                        model_name="SchoolClass",
                        record_id=school_class.pk,
                        details=f"واردکردن {len(imported_students)} دانش‌آموز از فایل اکسل",
                    )
                messages.success(request, f"{len(imported_students)} دانش‌آموز به کلاس اضافه شد.")
                return redirect("class_students", class_id=school_class.pk)

    return render(request, "academics/class_students.html", {
        "school_class": school_class,
        "students": students,
        "import_form": form,
    })


@login_required
@require_deputy
def set_student_initial_password(request, student_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    profile = get_object_or_404(
        StudentProfile.objects.select_related("user", "school_class"),
        pk=student_id,
        school=school,
        school_class__isnull=False,
    )
    form = StudentInitialPasswordForm(
        request.POST or None,
        student=profile.user,
    )
    if request.method == "POST" and form.is_valid():
        profile.user.set_password(form.cleaned_data["password1"])
        profile.user.save(update_fields=["password"])
        AuditLog.objects.create(
            actor=request.user,
            school=school,
            action="update",
            model_name="StudentProfile",
            record_id=profile.pk,
            details="تنظیم رمز اولیه دانش‌آموز توسط معاون",
        )
        messages.success(request, "رمز اولیه دانش‌آموز تنظیم شد.")
        return redirect("class_students", class_id=profile.school_class_id)
    return render(request, "students/set_initial_password.html", {
        "form": form,
        "profile": profile,
    })


@login_required
@require_deputy
def student_import_template(request):
    if school_for_user(request.user) is None:
        return render(request, "errors/403.html", status=403)
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "دانش‌آموزان"
    worksheet.append(["نام", "نام خانوادگی", "شناسه دانش‌آموزی"])
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="student_import_template.xlsx"'
    workbook.save(response)
    return response


@login_required
@require_deputy
def create_student(request):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    form = StudentEnrollmentForm(request.POST or None, school=school)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            student_class = form.cleaned_data["school_class"]
            user = User.objects.create_user(
                username=form.cleaned_data["username"],
                password=form.cleaned_data["password"],
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"],
                email=form.cleaned_data["email"],
                role=User.ROLE_STUDENT,
                account_status=User.ACCOUNT_ACTIVE,
                is_active=True,
                school=school,
            )
            StudentProfile.objects.create(
                user=user,
                student_id=form.cleaned_data["student_id"],
                guardian_phone=form.cleaned_data["guardian_phone"],
                school=school,
                school_class=student_class,
            )
            Enrollment.objects.create(
                student=user,
                school_class=student_class,
                school_year=student_class.school_year,
            )
            AuditLog.objects.create(
                actor=request.user,
                school=school,
                action="create",
                model_name="StudentProfile",
                record_id=user.student_profile.pk,
                details="ایجاد حساب و ثبت‌نام دانش‌آموز",
            )
        messages.success(request, "حساب دانش‌آموز و ثبت‌نام کلاسی ایجاد شد.")
        return redirect("student_list")
    return render(request, "students/create.html", {"form": form})


@login_required
@require_deputy
def edit_student(request, student_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    profile = get_object_or_404(
        StudentProfile.objects.select_related("user", "school_class"),
        pk=student_id,
        school=school,
    )
    initial = {
        "first_name": profile.user.first_name,
        "last_name": profile.user.last_name,
        "email": profile.user.email,
        "phone_number": profile.user.phone_number,
        "guardian_phone": profile.guardian_phone,
        "school_class": profile.school_class,
    }
    form = StudentEditForm(request.POST or None, school=school, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            student = profile.user
            student.first_name = form.cleaned_data["first_name"]
            student.last_name = form.cleaned_data["last_name"]
            student.email = form.cleaned_data["email"]
            student.phone_number = form.cleaned_data["phone_number"]
            student.save(update_fields=["first_name", "last_name", "email", "phone_number"])
            profile.guardian_phone = form.cleaned_data["guardian_phone"]
            selected_class = form.cleaned_data["school_class"]
            profile.school_class = selected_class
            profile.save(update_fields=["guardian_phone", "school_class"])
            active_years = school.school_years.filter(is_active=True)
            if selected_class:
                Enrollment.objects.update_or_create(
                    student=student,
                    school_year=selected_class.school_year,
                    defaults={"school_class": selected_class},
                )
            else:
                Enrollment.objects.filter(student=student, school_year__in=active_years).delete()
            AuditLog.objects.create(
                actor=request.user,
                school=school,
                action="update",
                model_name="StudentProfile",
                record_id=profile.pk,
                details="به‌روزرسانی اطلاعات و کلاس دانش‌آموز",
            )
        messages.success(request, "اطلاعات دانش‌آموز ذخیره شد.")
        return redirect("student_list")
    return render(request, "students/edit.html", {"form": form, "profile": profile})


@login_required
@require_deputy
@require_POST
def set_student_status(request, student_id):
    school = school_for_user(request.user)
    if school is None:
        return render(request, "errors/403.html", status=403)
    profile = get_object_or_404(StudentProfile, pk=student_id, school=school)
    student = profile.user
    if student.account_status not in {User.ACCOUNT_ACTIVE, User.ACCOUNT_INACTIVE}:
        messages.error(request, "وضعیت حساب دانش‌آموز معتبر نیست.")
        return redirect("student_list")
    student.account_status = (
        User.ACCOUNT_INACTIVE
        if student.account_status == User.ACCOUNT_ACTIVE
        else User.ACCOUNT_ACTIVE
    )
    student.is_active = student.account_status == User.ACCOUNT_ACTIVE
    student.save(update_fields=["account_status", "is_active"])
    AuditLog.objects.create(
        actor=request.user,
        school=school,
        action="update",
        model_name="StudentProfile",
        record_id=profile.pk,
        details="فعال‌سازی دانش‌آموز" if student.is_active else "غیرفعال‌سازی دانش‌آموز",
    )
    messages.success(request, "وضعیت حساب دانش‌آموز تغییر کرد.")
    return redirect("student_list")
