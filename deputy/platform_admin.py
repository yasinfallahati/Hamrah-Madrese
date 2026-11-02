"""Platform admin (superuser) panel: schools, subscriptions, payments, plans and settings.

The platform admin sees each school's students and grades, but not who runs the
school: account usernames, names and passwords stay with the school.
"""
from datetime import timedelta
from decimal import Decimal

import jdatetime
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .excel import backup_xlsx
from .forms import (
    GradeScoreEditForm,
    PlanForm,
    PlatformSettingsForm,
    PlatformSMSForm,
    ReportCardScoreEditForm,
    SchoolAccessForm,
    SMSTestForm,
)
from .models import (
    PaymentRequest,
    Plan,
    PlatformSettings,
    ReportCardItem,
    School,
    SchoolAccount,
    StudentGrade,
)
from .sms import deliver, platform_config
from .utils import jalali, to_en_digits
from .views import XLSX, _int_param, platform_admin_required

MAX_EXTEND_DAYS = 3650


def _state_q(state, today):
    """Database filter matching School.state() for one state."""
    live = Q(is_active=True)
    return {
        School.DISABLED: Q(is_active=False),
        School.UNLIMITED: live & Q(access_until__isnull=True),
        School.EXPIRED: live & Q(access_until__lt=today),
        School.TRIAL: live & Q(access_until__gte=today, on_trial=True),
        School.ACTIVE: live & Q(access_until__gte=today, on_trial=False),
    }[state]


def _back(request, fallback, *args):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback, *args)


@platform_admin_required
def school_management(request):
    today = timezone.localdate()
    site = PlatformSettings.get()
    counts = {state: School.objects.filter(_state_q(state, today)).count() for state in School.STATE_LABELS}
    approved = PaymentRequest.objects.filter(status=PaymentRequest.APPROVED)
    month_start = jdatetime.date.fromgregorian(date=today).replace(day=1).togregorian()
    return render(request, "deputy/platform/overview.html", {
        "counts": counts,
        "states": [(key, label, counts[key]) for key, label in School.STATE_LABELS.items()],
        "school_total": sum(counts.values()),
        "revenue_month": approved.filter(reviewed_at__date__gte=month_start).aggregate(s=Sum("amount"))["s"] or 0,
        "revenue_total": approved.aggregate(s=Sum("amount"))["s"] or 0,
        "pending": PaymentRequest.objects.filter(status=PaymentRequest.PENDING).select_related("school"),
        "expiring": School.objects.filter(
            is_active=True,
            access_until__gte=today,
            access_until__lte=today + timedelta(days=site.expiry_warning_days),
        ).order_by("access_until"),
        "expired": School.objects.filter(_state_q(School.EXPIRED, today)).order_by("-access_until")[:8],
        "site": site,
    })


@platform_admin_required
def platform_schools(request):
    today = timezone.localdate()
    state = request.GET.get("state", "")
    query = request.GET.get("q", "").strip()
    schools = School.objects.annotate(
        student_count=Count("students", distinct=True),
        teacher_count=Count("accounts", filter=Q(accounts__role=SchoolAccount.TEACHER), distinct=True),
    ).order_by("-created_at")
    if query:
        schools = schools.filter(name__icontains=query)
    chips = [("", "همه", School.objects.count())] + [
        (key, label, School.objects.filter(_state_q(key, today)).count())
        for key, label in School.STATE_LABELS.items()
    ]
    if state in School.STATE_LABELS:
        schools = schools.filter(_state_q(state, today))
    return render(request, "deputy/platform/schools.html", {
        "schools": Paginator(schools, 30).get_page(request.GET.get("page")),
        "chips": chips,
        "state": state,
        "query": query,
    })


@platform_admin_required
def platform_school_detail(request, pk):
    school = get_object_or_404(School, pk=pk)
    classes = school.classes.annotate(student_count=Count("students")).order_by("order", "name")
    students = school.students.select_related("school_class").order_by(
        "school_class__order", "school_class__name", "last_name", "first_name",
    )
    query = request.GET.get("q", "").strip()
    class_id = _int_param(request.GET.get("class"))
    if query:
        students = students.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query))
    if class_id:
        students = students.filter(school_class_id=class_id)
    grades = StudentGrade.objects.filter(assessment__assignment__school_account__school=school)
    roles = dict(school.accounts.values_list("role").annotate(n=Count("pk")))
    return render(request, "deputy/platform/school_detail.html", {
        "school": school,
        "classes": classes,
        "students": Paginator(students, 50).get_page(request.GET.get("page")),
        "query": query,
        "class_id": class_id,
        "total_students": school.students.count(),
        "deputy_count": roles.get(SchoolAccount.DEPUTY, 0),
        "teacher_count": roles.get(SchoolAccount.TEACHER, 0),
        "access_form": SchoolAccessForm(initial={"access_until": jalali(school.access_until)}),
        "payments": school.payment_requests.all()[:20],
        "grades": grades.select_related(
            "student", "student__school_class", "assessment",
            "assessment__assignment__subject",
        )[:100],
        "total_grades": grades.count(),
        "report_items": ReportCardItem.objects.filter(report_card__school=school).select_related(
            "report_card", "report_card__student",
        )[:100],
        "attendance_count": school.attendance_records.count(),
    })


@platform_admin_required
@require_POST
def platform_school_access(request, pk):
    school = get_object_or_404(School, pk=pk)
    action = request.POST.get("action")
    if action == "extend":
        days = _int_param(to_en_digits(request.POST.get("days")))
        if not days or not 0 < days <= MAX_EXTEND_DAYS:
            messages.error(request, "تعداد روز تمدید معتبر نیست.")
            return redirect("platform_school_detail", pk)
        today = timezone.localdate()
        school.access_until = max(school.access_until or today, today) + timedelta(days=days)
        messages.success(request, f"دسترسی «{school.name}» تا {jalali(school.access_until)} تمدید شد.")
    elif action == "unlimited":
        school.access_until = None
        messages.success(request, f"محدودیت زمانی «{school.name}» برداشته شد.")
    else:
        form = SchoolAccessForm(request.POST)
        if not form.is_valid():
            messages.error(request, form.errors["access_until"][0])
            return redirect("platform_school_detail", pk)
        school.access_until = form.cleaned_data["access_until"]
        if school.access_until:
            messages.success(request, f"پایان اشتراک «{school.name}» روی {jalali(school.access_until)} تنظیم شد.")
        else:
            messages.success(request, f"محدودیت زمانی «{school.name}» برداشته شد.")
    school.save(update_fields=["access_until"])
    return redirect("platform_school_detail", pk)


@platform_admin_required
@require_POST
def toggle_school(request, pk):
    school = get_object_or_404(School, pk=pk)
    school.is_active = not school.is_active
    school.save(update_fields=["is_active"])
    messages.success(request, f"مدرسه «{school.name}» {'فعال' if school.is_active else 'غیرفعال'} شد.")
    return _back(request, "platform_school_detail", pk)


@platform_admin_required
def platform_school_export(request, pk):
    school = get_object_or_404(School, pk=pk)
    response = HttpResponse(backup_xlsx(school), content_type=XLSX)
    response["Content-Disposition"] = content_disposition_header(True, f"{school.name}.xlsx")
    return response


@platform_admin_required
def platform_payments(request):
    status = request.GET.get("status", PaymentRequest.PENDING)
    payments = PaymentRequest.objects.select_related("school")
    statuses = dict(PaymentRequest.STATUS_CHOICES)
    if status in statuses:
        payments = payments.filter(status=status)
    chips = [(key, label, PaymentRequest.objects.filter(status=key).count()) for key, label in statuses.items()]
    chips.append(("all", "همه", PaymentRequest.objects.count()))
    return render(request, "deputy/platform/payments.html", {
        "payments": Paginator(payments, 30).get_page(request.GET.get("page")),
        "chips": chips,
        "status": status,
    })


@never_cache
@platform_admin_required
@require_POST
def review_payment(request, pk, action):
    if action not in {"approve", "reject"}:
        return HttpResponseForbidden("عملیات نامعتبر است.")
    with transaction.atomic():
        payment = get_object_or_404(
            PaymentRequest.objects.select_for_update(), pk=pk, status=PaymentRequest.PENDING,
        )
        school = School.objects.select_for_update().get(pk=payment.school_id)
        if action == "approve":
            school.extend_access(payment.duration_days)
            school.save(update_fields=["access_until", "on_trial"])
            payment.status = PaymentRequest.APPROVED
            payment.access_until = school.access_until
        else:
            payment.status = PaymentRequest.REJECTED
            payment.review_note = request.POST.get("note", "").strip()[:200]
        payment.reviewed_at = timezone.now()
        payment.reviewed_by = request.user
        payment.save()
    if action == "reject":
        messages.success(request, f"پرداخت «{school.name}» رد شد.")
    elif school.access_until:
        messages.success(request, f"پرداخت تأیید شد؛ اشتراک «{school.name}» تا {jalali(school.access_until)} فعال است.")
    else:
        messages.success(request, f"پرداخت تأیید شد؛ «{school.name}» محدودیت زمانی ندارد.")
    return _back(request, "platform_payments")


@platform_admin_required
def platform_plans(request):
    bound = None
    if request.method == "POST":
        plan = get_object_or_404(Plan, pk=request.POST["plan_id"]) if request.POST.get("plan_id") else None
        bound = PlanForm(request.POST, instance=plan, prefix=f"plan{plan.pk}" if plan else "new")
        if bound.is_valid():
            saved = bound.save()
            messages.success(request, f"پلن «{saved.name}» ذخیره شد.")
            return redirect("platform_plans")
        messages.error(request, "اطلاعات پلن را بررسی کنید.")
    forms = []
    for plan in Plan.objects.all():
        prefix = f"plan{plan.pk}"
        forms.append((plan, bound if bound is not None and bound.prefix == prefix else PlanForm(instance=plan, prefix=prefix)))
    new_form = bound if bound is not None and bound.prefix == "new" else PlanForm(prefix="new")
    return render(request, "deputy/platform/plans.html", {
        "plan_forms": forms,
        "new_form": new_form,
        "preview_plans": Plan.objects.filter(is_active=True),
    })


@platform_admin_required
def platform_settings(request):
    site = PlatformSettings.get()
    form = PlatformSettingsForm(request.POST or None, request.FILES or None, instance=site)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "تنظیمات ذخیره شد.")
            return redirect("platform_settings")
        messages.error(request, "برخی فیلدها نیاز به اصلاح دارند.")
    return render(request, "deputy/platform/settings.html", {"form": form, "site": site})


@never_cache
@platform_admin_required
def platform_sms(request):
    site = PlatformSettings.get()
    action = request.POST.get("action") if request.method == "POST" else None
    form = PlatformSMSForm(request.POST if action == "save" else None, instance=site)
    test_form = SMSTestForm(request.POST if action == "test" else None)
    if action == "save":
        if form.is_valid():
            form.save()
            messages.success(request, "پنل پیامکی و فهرست مدارس ذخیره شد.")
            return redirect("platform_sms")
        messages.error(request, "برخی فیلدها نیاز به اصلاح دارند.")
    if action == "test" and test_form.is_valid():
        cfg = platform_config()
        if cfg is None:
            messages.error(request, "ابتدا اطلاعات پنل پیامکی را ذخیره کنید.")
        else:
            _, error = deliver(cfg, test_form.cleaned_data["phone"], "پیامک آزمایشی پنل پیامکی همراه مدرسه")
            if error is None:
                messages.success(request, "پیامک آزمایشی با موفقیت به درگاه تحویل شد.")
            else:
                messages.error(request, f"ارسال پیامک آزمایشی ناموفق بود: {error}")
        return redirect("platform_sms")
    return render(request, "deputy/platform/sms.html", {
        "form": form,
        "test_form": test_form,
        "panel_ready": platform_config() is not None,
        "selected_count": School.objects.filter(uses_platform_sms=True).count(),
    })


@platform_admin_required
@require_POST
def platform_grade_edit(request, pk):
    grade = get_object_or_404(StudentGrade.objects.select_related("student"), pk=pk)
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
    item = get_object_or_404(ReportCardItem.objects.select_related("report_card"), pk=pk)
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
    return redirect("platform_school_detail", pk=item.report_card.school_id)
