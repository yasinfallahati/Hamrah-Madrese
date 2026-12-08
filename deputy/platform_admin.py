"""Platform admin (superuser) panel: schools, subscriptions, payments, plans and settings.

The platform admin sees each school's students, but not their grades or who runs
the school: grades belong to the school's deputy, and account usernames, names and
passwords stay with the school.
"""
from datetime import timedelta

import jdatetime
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .excel import backup_xlsx
from .forms import (
    PlanForm,
    PlatformSettingsForm,
    PlatformSMSForm,
    SchoolAccessForm,
    SchoolProfileForm,
    SchoolSubjectsBulkForm,
    SMSTestForm,
    SupportReplyForm,
)
from .models import (
    PaymentRequest,
    Plan,
    PlatformSettings,
    School,
    SchoolAccount,
    SMSLog,
    SupportThread,
)
from .sms import (
    CREDIT_CACHE_KEY,
    deliver,
    month_start,
    platform_config,
    platform_credit,
    platform_credit_is_low,
    send_school_approved_sms,
)
from .utils import clean_search, jalali, to_en_digits
from .vocational_subjects import READY_MAJORS
from .views import XLSX, _back, _int_param, platform_admin_required, support_messages_json

MAX_EXTEND_DAYS = 3650
MAX_SMS_CREDIT_ADD = 1_000_000_000


def _state_q(state, today):
    """Database filter matching School.state() for one state."""
    live = Q(is_active=True)
    return {
        School.PENDING: Q(approval_status=School.PENDING),
        School.REJECTED: Q(approval_status=School.REJECTED),
        School.DISABLED: Q(is_active=False, approval_status=School.APPROVED),
        School.UNLIMITED: live & Q(access_until__isnull=True),
        School.EXPIRED: live & Q(access_until__lt=today),
        School.TRIAL: live & Q(access_until__gte=today, on_trial=True),
        School.ACTIVE: live & Q(access_until__gte=today, on_trial=False),
    }[state]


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
        "school_total": sum(counts.values()) - counts[School.PENDING] - counts[School.REJECTED],
        "school_requests": School.objects.filter(approval_status=School.PENDING).order_by("created_at"),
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
        "sms_credit_low": platform_credit_is_low(),
    })


@platform_admin_required
def platform_schools(request):
    today = timezone.localdate()
    state = request.GET.get("state", "")
    query = clean_search(request.GET.get("q"))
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
    query = clean_search(request.GET.get("q"))
    class_id = _int_param(request.GET.get("class"))
    if query:
        students = students.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query))
    if class_id:
        students = students.filter(school_class_id=class_id)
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
        "profile_form": SchoolProfileForm(instance=school),
        "payments": school.payment_requests.all()[:20],
        "attendance_count": school.attendance_records.count(),
        "subjects": school.subjects.all(),
        "ready_majors": READY_MAJORS,
        "subjects_form": SchoolSubjectsBulkForm(),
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
def platform_school_update(request, pk):
    school = get_object_or_404(School, pk=pk)
    form = SchoolProfileForm(request.POST, instance=school)
    if form.is_valid():
        form.save()
        messages.success(request, f"اطلاعات «{school.name}» ذخیره شد.")
    else:
        messages.error(request, "نام مدرسه الزامی است و سقف پیامک باید عدد باشد.")
    return redirect("platform_school_detail", pk)


@platform_admin_required
@require_POST
def platform_school_subjects(request, pk):
    school = get_object_or_404(School, pk=pk)
    if request.POST.get("action") == "official":
        majors = [major for major in request.POST.getlist("majors") if major in READY_MAJORS]
        if majors:
            messages.success(request, f"{school.add_official_subjects(majors)} درس تازه اضافه شد.")
        else:
            messages.error(request, "دست‌کم یک رشته را انتخاب کنید.")
    else:
        form = SchoolSubjectsBulkForm(request.POST)
        if form.is_valid():
            messages.success(request, f"{form.save(school)} درس تازه اضافه شد؛ درس‌های تکراری نادیده گرفته شدند.")
        else:
            messages.error(request, next(iter(form.errors.values()))[0])
    return redirect("platform_school_detail", pk)


@platform_admin_required
@require_POST
def platform_school_addons(request, pk):
    action = request.POST.get("action")
    with transaction.atomic():
        school = get_object_or_404(School.objects.select_for_update(), pk=pk)
        if action == "sms_add":
            amount = _int_param(to_en_digits(request.POST.get("amount")))
            if not amount or amount > MAX_SMS_CREDIT_ADD:
                messages.error(request, "مبلغ شارژ معتبر نیست.")
            else:
                school.sms_balance += amount
                school.save(update_fields=["sms_balance"])
                messages.success(request, f"شارژ پیامک «{school.name}» افزایش یافت.")
    return redirect("platform_school_detail", pk)


@platform_admin_required
@require_POST
def review_school(request, pk, action):
    if action not in {"approve", "reject"}:
        return HttpResponseForbidden("عملیات نامعتبر است.")
    site = PlatformSettings.get()
    with transaction.atomic():
        school = get_object_or_404(School.objects.select_for_update(), pk=pk)
        if school.is_approved:
            messages.info(request, f"«{school.name}» قبلاً تأیید شده است.")
            return _back(request, "school_management")
        if action == "reject":
            school.approval_status = School.REJECTED
            school.save(update_fields=["approval_status"])
            messages.success(request, f"درخواست «{school.name}» رد شد.")
            return _back(request, "school_management")
        school.approve(site.trial_days)
        school.save(update_fields=["approval_status", "is_active", "on_trial", "uses_platform_sms", "access_until"])
        added = school.add_official_subjects(school.ready_majors)
    # Sent after the commit: a slow or failed SMS must not undo the approval.
    has_manager = school.accounts.filter(role=SchoolAccount.MANAGER, is_active=True).exists()
    entry = send_school_approved_sms(
        school, request.build_absolute_uri(reverse("login")), site.trial_days, manager=has_manager,
    )
    if entry.status == "sent":
        messages.success(request, f"«{school.name}» تأیید شد و پیامک تأیید به {school.contact_mobile} ارسال شد.")
    else:
        messages.warning(
            request,
            f"«{school.name}» تأیید شد، ولی پیامک ارسال نشد. پنل پیامکی را بررسی کنید و با {school.contact_mobile} تماس بگیرید.",
        )
    if has_manager:
        messages.info(request, "حساب مدیر مدرسه فعال شد؛ مدیر با رمز انتخابی هنگام ثبت‌نام وارد می‌شود.")
    if added:
        messages.success(request, f"{added} درس رشته‌های آماده برای «{school.name}» اضافه شد.")
    if school.majors_to_add:
        majors = "، ".join(school.majors_to_add)
        messages.warning(request, f"درس‌های «{majors}» آماده نیست؛ از صفحهٔ مدرسه آن‌ها را اضافه کنید.")
    return _back(request, "school_management")


@platform_admin_required
@require_POST
def toggle_school(request, pk):
    school = get_object_or_404(School, pk=pk)
    if not school.is_approved:
        messages.error(request, f"«{school.name}» هنوز تأیید نشده است؛ اول درخواست ثبت‌نام را بررسی کنید.")
        return _back(request, "platform_school_detail", pk)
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
            try:
                payment.apply_to(school)
            except ValidationError as error:
                messages.error(request, error.messages[0])
                return _back(request, "platform_payments")
            payment.status = PaymentRequest.APPROVED
        else:
            payment.status = PaymentRequest.REJECTED
            payment.review_note = clean_search(request.POST.get("note"), limit=200)
        payment.reviewed_at = timezone.now()
        payment.reviewed_by = request.user
        payment.save()
    if action == "reject":
        messages.success(request, f"پرداخت «{school.name}» رد شد.")
    elif payment.kind != PaymentRequest.PLAN:
        messages.success(request, f"پرداخت تأیید شد؛ «{payment.plan_name}» برای «{school.name}» اعمال شد.")
    elif school.access_until:
        messages.success(request, f"پرداخت تأیید شد؛ اشتراک «{school.name}» تا {jalali(school.access_until)} فعال است.")
    else:
        messages.success(request, f"پرداخت تأیید شد؛ «{school.name}» محدودیت زمانی ندارد.")
    return _back(request, "platform_payments")


@platform_admin_required
def platform_support(request):
    status = request.GET.get("status", SupportThread.OPEN)
    threads = SupportThread.objects.select_related("school").annotate(
        message_count=Count("messages"),
    ).order_by("-last_message_at", "-pk")
    statuses = dict(SupportThread.STATUS_CHOICES)
    if status in statuses:
        threads = threads.filter(status=status)
    return render(request, "deputy/platform/support.html", {
        "threads": Paginator(threads, 30).get_page(request.GET.get("page")),
        "chips": [(key, label, SupportThread.objects.filter(status=key).count()) for key, label in statuses.items()],
        "status": status,
    })


@never_cache
@platform_admin_required
def platform_support_thread(request, pk):
    thread = get_object_or_404(SupportThread.objects.select_related("school"), pk=pk)
    form = SupportReplyForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action in {SupportThread.OPEN, SupportThread.CLOSED}:
            thread.status = action
            thread.save(update_fields=["status"])
            messages.success(request, "وضعیت گفت‌وگو تغییر کرد.")
            return redirect("platform_support_thread", pk)
        form = SupportReplyForm(request.POST)
        if form.is_valid():
            thread.add_message(form.cleaned_data["text"].strip(), True)
            return redirect("platform_support_thread", pk)
    if thread.unread_by_staff:
        SupportThread.objects.filter(pk=pk).update(unread_by_staff=False)
    return render(request, "deputy/platform/support_thread.html", {
        "thread": thread,
        "chat_messages": thread.messages.all(),
        "form": form,
    })


@never_cache
@platform_admin_required
def platform_support_messages(request, pk):
    thread = get_object_or_404(SupportThread, pk=pk)
    SupportThread.objects.filter(pk=pk, unread_by_staff=True).update(unread_by_staff=False)
    return support_messages_json(thread, _int_param(request.GET.get("after")))


@platform_admin_required
def platform_plans(request):
    bound = None
    if request.method == "POST":
        plan = get_object_or_404(Plan, pk=_int_param(request.POST["plan_id"])) if request.POST.get("plan_id") else None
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
        "preview_plans": Plan.publicly_listed(),
        "site": PlatformSettings.get(),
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
            cache.delete(CREDIT_CACHE_KEY)
            messages.success(request, "پنل پیامکی و فهرست مدارس ذخیره شد.")
            return redirect("platform_sms")
        messages.error(request, "برخی فیلدها نیاز به اصلاح دارند.")
    if action == "test" and test_form.is_valid():
        cfg = platform_config()
        if cfg is None:
            messages.error(request, "ابتدا اطلاعات پنل پیامکی را ذخیره کنید.")
        else:
            _, error = deliver(cfg, test_form.cleaned_data["phone"], "پیامک آزمایشی پنل پیامکی همیار مدرسه")
            if error is None:
                messages.success(request, "پیامک آزمایشی با موفقیت به درگاه تحویل شد.")
            else:
                messages.error(request, f"ارسال پیامک آزمایشی ناموفق بود: {error}")
        return redirect("platform_sms")
    cfg = platform_config()
    this_month = Q(
        sms_logs__via_platform=True, sms_logs__created_at__date__gte=month_start(),
    )
    return render(request, "deputy/platform/sms.html", {
        "form": form,
        "test_form": test_form,
        "panel_ready": cfg is not None,
        "selected_count": School.objects.filter(uses_platform_sms=True).count(),
        "credit_supported": cfg is not None and cfg.provider == "parsgreen",
        "credit": platform_credit(),
        "credit_low": platform_credit_is_low(),
        "usage": School.objects.filter(uses_platform_sms=True).annotate(
            month_sent=Count("sms_logs", filter=this_month & Q(sms_logs__status="sent")),
            month_failed=Count("sms_logs", filter=this_month & Q(sms_logs__status="failed")),
        ),
        "last_failure": SMSLog.objects.filter(via_platform=True, status="failed").exclude(
            internal_error="",
        ).select_related("school").order_by("-created_at", "-pk").first(),
    })
