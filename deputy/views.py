import hashlib
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
from zipfile import BadZipFile

import jdatetime
from openpyxl.utils.exceptions import InvalidFileException
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Avg, BigIntegerField, Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .excel import backup_xlsx, import_students, template_xlsx
from .seo import (
    catalog_seo, guide_seo, landing_faqs, landing_seo, online_class_video_paths, registration_seo,
    robots_lines, sitemap_document, support_seo, whats_new_seo,
)
from .templatetags.jalali import jdate, toman
from .forms import (
    AccountCredentialsForm,
    AccountingBulkChargeForm,
    AccountingEntryForm,
    AccountingDebtSMSForm,
    AccountingNoteForm,
    AccountingSMSForm,
    AnnouncementForm,
    ClassForm,
    GradeAssessmentForm,
    GradeScoreEditForm,
    ImportForm,
    PaymentRequestForm,
    ReportCardIssueForm,
    ReportCardPeriodForm,
    ReportCardScoreEditForm,
    EXIT_REASONS,
    SMSChargeForm,
    SMSSettingsForm,
    PrincipalReportForm,
    ProgressSettingsForm,
    SchoolBellForm,
    StudentExitForm,
    StudentNoteForm,
    SchoolSignupForm,
    SupportMessageForm,
    SchoolSubjectForm,
    SchoolAuthenticationForm,
    StudentForm,
    TeacherAccountForm,
    TeacherAnnouncementForm,
    TeacherCredentialUpdateForm,
    TeachingAssignmentForm,
)
from .models import (
    AccessRequest,
    AccountingEntry,
    Announcement,
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    PaymentRequest,
    Plan,
    PlatformSettings,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolBell,
    SchoolClass,
    SchoolSubject,
    SupportThread,
    SMSLog,
    SMSSettings,
    Student,
    StudentExit,
    StudentGrade,
    StudentNote,
    ProgressReport,
    TeachingAssignment,
    TimetableSlot,
    WEEKDAY_CHOICES,
    weekday_index,
)
from .context_processors import parse_month_key, rail_calendar
from .access import ClassAccess, GRANT_LENGTH, LESSON_GRACE, class_access
from .substitutions import effective_teacher_slots
from .substitution_models import TeacherSubstitution
from .feature_access import FEATURE_CHOICES, ROUTE_FEATURES, has_school_feature, is_scoped_deputy, school_route_allowed
from . import progress, releases
from .school_day import default_bell, principal_report_text, school_day, sheet_url, teacher_day, week_grid
from .subject_catalog import SUGGESTED_SUBJECTS
from .sms import (
    alert_platform_admin,
    month_start,
    provider_label,
    provider_name,
    queue_sms,
    send_queued,
    send_queued_logs,
    send_sms,
    sms_parts,
    sms_wallet,
)
from .subject_catalog import subject_sort_key
from .utils import (
    JMONTHS, clean_search, client_ip, current_school_year, fa_number, fill_template, jalali, jalali_display,
    jalali_month_label,
    json_for_script, normalize_mobile, parse_jalali, report_period, score_text,
)
from .word import report_card_docx as report_card_docx_bytes

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class SchoolLoginView(LoginView):
    template_name = "deputy/login.html"
    form_class = SchoolAuthenticationForm

    def get_success_url(self):
        if self.request.user.is_superuser:
            return reverse("school_management")
        next_url = self.get_redirect_url()
        account = getattr(self.request.user, "school_account", None)
        if not next_url and account and account.role == SchoolAccount.MANAGER:
            return reverse("school_manager" if not account.school.is_expired() else "subscription")
        return super().get_success_url()


SIGNUPS_PER_IP_PER_HOUR = 3
SUPPORT_NEW_GUESTS_PER_HOUR = 5
SUPPORT_MESSAGES_PER_HOUR = 40
SUPPORT_SESSION_KEY = "support_thread"


@never_cache
def school_registration(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    site = PlatformSettings.get()
    form = SchoolSignupForm(request.POST or None)
    if request.method == "POST" and site.registration_open and form.is_valid():
        if _over_hourly_limit("signup", request, SIGNUPS_PER_IP_PER_HOUR):
            form.add_error(None, "از این اتصال ثبت‌نام زیادی انجام شده است؛ یک ساعت دیگر دوباره امتحان کنید.")
        else:
            school = form.save()
            alert_platform_admin(f"درخواست ثبت‌نام تازه از «{school.name[:40]}».")
            return redirect("school_registration_done")
    return render(request, "deputy/school_registration.html", {
        "form": form,
        "site": site,
        "plans": Plan.publicly_listed(),
        "seo": registration_seo(request, site),
    })


CATALOG_FEATURES = [
    {
        "title": "حضور و غیاب روزانه",
        "text": "حاضر، غایب و تأخیر هر دانش‌آموز با یک لمس و برای هر زنگ جدا ثبت می‌شود و تاریخ‌ها شمسی است. بعد از تأیید معاون، برای هر غیبت تازه پیامک می‌رود؛ اگر خروج دانش‌آموز ثبت شده باشد، زنگ‌های بعد پیامک ندارند.",
        "image": "images/catalog/attendance.webp",
        "alt": "صفحهٔ ثبت حضور و غیاب روزانهٔ یک کلاس",
    },
    {
        "title": "تأیید برگهٔ دبیر",
        "text": "دبیر برگهٔ کلاس را می‌فرستد و معاون آن را تأیید می‌کند یا برای اصلاح برمی‌گرداند. پیش از تأیید هیچ پیامکی ارسال نمی‌شود.",
        "image": "images/catalog/approvals.webp",
        "alt": "صفحهٔ تأیید برگهٔ حضور و غیاب دبیر توسط معاون",
    },
    {
        "title": "پیامک و اطلاع‌رسانی به اولیا",
        "text": "متن پیامک غیبت را مدرسه تنظیم می‌کند و اطلاعیه را به همهٔ اولیا یا کلاس‌های انتخابی می‌فرستد. اگر دانش‌آموزی وسط روز از مدرسه برود، با ساعت و علت خروج به ولی پیامک می‌رود. گزارش هر ارسال هم ثبت می‌شود.",
        "image": "images/catalog/sms-panel.webp",
        "alt": "پنل پیامک مدرسه با شارژ ماهانه، ثبت خروج از مدرسه و خروج‌های امروز",
    },
    {
        "title": "دانش‌آموزان، نمره و کارنامه",
        "text": "فهرست دانش‌آموزان از فایل Excel وارد می‌شود. دبیر نمره‌های ارزیابی را ثبت می‌کند و معاون کارنامه را صادر و چاپ می‌کند.",
        "image": "images/catalog/students.webp",
        "alt": "فهرست دانش‌آموزان با دکمهٔ صدور کارنامه",
    },
    {
        "title": "دبیران و درس‌ها",
        "text": "برای هر دبیر حساب جدا ساخته می‌شود و کلاس و درس او مشخص است. درس‌ها به تفکیک پایه و رشته مرتب شده‌اند.",
        "image": "images/catalog/teachers.webp",
        "alt": "صفحهٔ ساخت حساب دبیر و تعریف درس",
    },
    {
        "title": "داشبورد و گزارش روزانه",
        "text": "غیبت و تأخیر امروز، روند هفت روز اخیر و غایبان هر کلاس یک‌جا دیده می‌شود. از اطلاعات مدرسه هم می‌شود پشتیبان Excel گرفت.",
        "image": "images/catalog/dashboard.webp",
        "alt": "داشبورد مدرسه با آمار امروز و نمودارها",
    },
    {
        "title": "حسابداری مدرسه",
        "text": "دریافتی و هزینه، شهریه و بدهی دانش‌آموزان، فهرست بدهکاران و پروندهٔ مالی هر دانش‌آموز، بدون هزینهٔ جدا و در همهٔ پلن‌ها.",
        "image": "images/catalog/accounting.webp",
        "alt": "صفحهٔ حسابداری مدرسه با جمع دریافتی و هزینه",
    },
    {
        "title": "روی موبایل هم کار می‌کند",
        "text": "پنل بدون نصب برنامه در مرورگر موبایل باز می‌شود، پس حضور و غیاب را از همان کلاس هم می‌شود ثبت کرد.",
        "image": "images/catalog/mobile-dashboard.webp",
        "alt": "داشبورد همیار مدرسه روی صفحهٔ موبایل",
        "phone": True,
        "width": 390,
        "height": 844,
    },
]


def _site_features():
    return [{"width": 1440, "height": 900, **feature} for feature in CATALOG_FEATURES]


def attendance_guide(request):
    return render(request, "deputy/attendance_guide.html", {
        "site": PlatformSettings.get(),
        "seo": guide_seo(
            request, "attendance_guide", "سامانه حضور و غیاب مدرسه با پیامک به اولیا",
            "حضور، غیبت و تأخیر هر زنگ را ثبت کنید؛ پس از تأیید معاون، پیامک غیبت برای اولیا ارسال می‌شود. مراحل کار و تصویر پنل را ببینید.",
            "images/catalog/attendance.webp",
        ),
    })


def online_class_guide(request):
    return render(request, "deputy/online_class_guide.html", {
        "class_video": online_class_video_paths(),
        "site": PlatformSettings.get(),
        "seo": guide_seo(
            request, "online_class_guide", "کلاس آنلاین مدرسه با لینک اختصاصی دبیر",
            "در همیار مدرسه، دبیر کلاس صوتی و تصویری را با لینک خودش برگزار می‌کند. راهنمای دانش‌آموز، دست‌بالا‌بردن، کنترل میکروفن و پلن مدرسه را ببینید.",
            "videos/classroom/online-class-poster.webp",
        ),
    })


def catalog(request):
    """The brochure page schools receive as a link."""
    site = PlatformSettings.get()
    features = _site_features()
    return render(request, "deputy/catalog.html", {
        "class_video": online_class_video_paths(),
        "site": site,
        "plans": Plan.publicly_listed(),
        "features": features,
        "catalog_files": [feature["image"] for feature in features] + ["images/catalog/video-poster.webp", "videos/hamyar-madrese.mp4"],
        "seo": catalog_seo(request, site),
    })


def whats_new(request):
    """Release notes of every version, newest first, with each version's video when there is one."""
    return render(request, "deputy/whats_new.html", {
        "site": PlatformSettings.get(),
        "releases": releases.releases(),
        "seo": whats_new_seo(request),
    })


def school_registration_done(request):
    return render(request, "deputy/school_registration_done.html", {"site": PlatformSettings.get()})


def _over_hourly_limit(prefix, request, limit):
    """Count one use for this connection; True once it has used up its hourly limit."""
    key = f"{prefix}:" + hashlib.sha256(client_ip(request).encode()).hexdigest()
    used = cache.get(key, 0)
    if used >= limit:
        return True
    cache.set(key, used + 1, 60 * 60)
    return False


def _own_support_thread(request):
    if request.user.is_authenticated:
        return SupportThread.objects.filter(user=request.user).first()
    thread_id = request.session.get(SUPPORT_SESSION_KEY)
    return SupportThread.objects.filter(pk=thread_id, user__isnull=True).first() if thread_id else None


def _start_support_thread(request, form):
    if request.user.is_authenticated:
        account = SchoolAccount.objects.select_related("school").filter(user=request.user).first()
        return SupportThread.objects.create(user=request.user, school=account.school if account else None)
    thread = SupportThread.objects.create(
        guest_name=form.cleaned_data["guest_name"].strip(),
        guest_mobile=form.cleaned_data["guest_mobile"],
    )
    request.session[SUPPORT_SESSION_KEY] = thread.pk
    return thread


def support_messages_json(thread, after):
    messages_after = thread.messages.filter(pk__gt=after) if after else thread.messages.all()
    return JsonResponse({"messages": [
        {"id": message.pk, "text": message.text, "from_staff": message.from_staff, "time": jdate(message.created_at)}
        for message in messages_after
    ]})


@never_cache
def support(request):
    if request.user.is_superuser:
        return redirect("platform_support")
    thread = _own_support_thread(request)
    ask_contact = thread is None and not request.user.is_authenticated
    form = SupportMessageForm(request.POST or None, ask_contact=ask_contact)
    if request.method == "POST" and form.is_valid():
        limit = SUPPORT_NEW_GUESTS_PER_HOUR if ask_contact else SUPPORT_MESSAGES_PER_HOUR
        if _over_hourly_limit("support-new" if ask_contact else "support", request, limit):
            form.add_error(None, "از این اتصال پیام زیادی ارسال شده است؛ کمی بعد دوباره امتحان کنید یا تماس بگیرید.")
        else:
            thread = thread or _start_support_thread(request, form)
            already_waiting = thread.unread_by_staff
            thread.add_message(form.cleaned_data["text"].strip(), False)
            # One text per unanswered conversation, however many messages follow.
            if not already_waiting:
                alert_platform_admin(f"پیام پشتیبانی تازه از «{thread.title[:40]}».")
            return redirect("support")
    if thread and thread.unread_by_user:
        SupportThread.objects.filter(pk=thread.pk).update(unread_by_user=False)
    return render(request, "deputy/support.html", {
        "site": PlatformSettings.get(),
        "thread": thread,
        "chat_messages": thread.messages.all() if thread else [],
        "seo": support_seo(request),
        "form": form,
    })


@never_cache
def support_messages(request):
    thread = _own_support_thread(request)
    if thread is None:
        return JsonResponse({"messages": []})
    SupportThread.objects.filter(pk=thread.pk, unread_by_user=True).update(unread_by_user=False)
    return support_messages_json(thread, _int_param(request.GET.get("after")))


def robots_txt(request):
    return HttpResponse("\n".join(robots_lines(request)) + "\n", content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    return HttpResponse(sitemap_document(request), content_type="application/xml; charset=utf-8")


def allow_expired(view):
    """Mark a school view as usable after the school's subscription has ended."""
    view.allow_expired = True
    return view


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
        view_name = request.resolver_match.view_name if request.resolver_match else ""
        if not school_route_allowed(account, view_name):
            return HttpResponseForbidden("مدیر مدرسه دسترسی به این بخش را برای حساب شما فعال نکرده است.")
        if account.school.is_expired():
            if account.role not in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
                logout(request)
                messages.error(request, "اشتراک مدرسه به پایان رسیده است؛ برای تمدید با معاون مدرسه هماهنگ کنید.")
                return redirect("login")
            if not getattr(view, "allow_expired", False):
                messages.warning(request, "اشتراک مدرسه به پایان رسیده است؛ برای ادامهٔ کار یک پلن را تمدید کنید.")
                return redirect("subscription")
        return view(request, *args, **kwargs)

    return wrapped


def deputy_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.school_account.role not in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
            return HttpResponseForbidden("این بخش فقط برای مدیر یا معاون مدرسه در دسترس است.")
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


def _back(request, fallback, *args):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback, *args)



@school_required
@allow_expired
def account_settings(request):
    form = AccountCredentialsForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, request.user)
        messages.success(request, "نام کاربری و رمز عبور شما به‌روز شد.")
        return redirect("account_settings")
    return render(request, "deputy/account_settings.html", {"form": form})


def _pending_request(school, kind):
    return school.payment_requests.filter(status=PaymentRequest.PENDING, kind=kind).first()


@never_cache
@school_required
@deputy_only
@allow_expired
def subscription(request):
    school = request.school
    pending = _pending_request(school, PaymentRequest.PLAN)
    today = timezone.localdate()
    form = PaymentRequestForm(request.POST or None, school=school, today=today)
    available = form.fields["plan"].queryset
    form.initial["plan"] = available.last()
    displayed_plans = list(Plan.publicly_listed(today))
    available_ids = set(available.values_list("pk", flat=True))
    for plan in displayed_plans:
        plan.checkout_enabled = plan.pk in available_ids
    if request.method == "POST":
        if pending:
            messages.error(request, "یک درخواست پرداخت در انتظار تأیید دارید؛ تا بررسی آن صبر کنید.")
            return redirect("subscription")
        if form.is_valid():
            plan = form.cleaned_data["plan"]
            PaymentRequest.objects.create(
                school=school,
                plan=plan,
                plan_name=plan.name,
                duration_days=plan.duration_days,
                period_starts_on=plan.period_starts_on,
                period_ends_on=plan.period_ends_on,
                amount=plan.price,
                reference=form.cleaned_data["reference"],
            )
            alert_platform_admin(f"درخواست پرداخت از «{school.name[:40]}»: {plan.name[:40]}، {toman(plan.price)} تومان.")
            messages.success(request, "درخواست پرداخت ثبت شد؛ پس از تأیید مدیر سامانه، اشتراک مدرسه تمدید می‌شود.")
            return redirect("subscription")
    return render(request, "deputy/subscription.html", {
        "form": form,
        "displayed_plans": displayed_plans,
        "can_purchase": bool(available_ids),
        "site": PlatformSettings.get(),
        "pending": pending,
        "history": school.payment_requests.exclude(status=PaymentRequest.PENDING)[:12],
        "days_left": school.days_left(),
    })


@school_required
@deputy_only
@allow_expired
@require_POST
def cancel_payment_request(request, pk):
    payment = get_object_or_404(
        PaymentRequest, pk=pk, school=request.school, status=PaymentRequest.PENDING,
    )
    payment.delete()
    messages.success(request, "درخواست پرداخت لغو شد.")
    return _back(request, "subscription")


@login_required
def payment_card_image(request):
    if not request.user.is_superuser:
        account = SchoolAccount.objects.filter(
            user=request.user, is_active=True, school__is_active=True,
        ).first()
        if not any(has_school_feature(account, feature) for feature in ("subscription", "online_class")):
            return HttpResponseForbidden("دسترسی پرداخت برای این حساب فعال نیست.")
    site = PlatformSettings.get()
    if not site.card_image:
        raise Http404
    response = HttpResponse(bytes(site.card_image), content_type=site.card_image_type)
    # The URL carries ?v=<version>, so a changed image gets a new URL.
    response["Cache-Control"] = "private, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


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
                pk=_int_param(request.POST.get("teacher_id")),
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
        "school_class", "teacher__user", "approved_by", "bell",
    ).prefetch_related(
        "records__student",
    )
    pending = list(submissions.filter(status=AttendanceSubmission.PENDING))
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
        records = _approve_submission(submission, request.user)

    counts = _send_attendance_sms(_queue_sheet_sms(request.school, submission, records))
    messages.success(
        request,
        f"حضور و غیاب تأیید شد ({counts['sent']} پیامک ارسال‌شده، "
        f"{counts['simulated']} شبیه‌سازی، {counts['failed']} ناموفق{_waiting_note(counts)}).",
    )
    return redirect("attendance_approvals")


@school_required
@deputy_only
@require_POST
def attendance_approve_all(request):
    """Approve every waiting sheet at once; with bells a school can have dozens a day."""
    with transaction.atomic():
        sheets = list(AttendanceSubmission.objects.select_for_update().filter(
            school=request.school, status=AttendanceSubmission.PENDING,
        ))
        approved = [(sheet, _approve_submission(sheet, request.user)) for sheet in sheets]
    if not approved:
        messages.info(request, "برگه‌ای در انتظار تأیید نیست.")
        return redirect("attendance_approvals")
    queued = [pk for sheet, records in approved for pk in _queue_sheet_sms(request.school, sheet, records)]
    counts = _send_attendance_sms(queued)
    messages.success(
        request,
        f"{fa_number(len(approved))} برگه تأیید شد ({counts['sent']} پیامک ارسال‌شده، "
        f"{counts['simulated']} شبیه‌سازی، {counts['failed']} ناموفق{_waiting_note(counts)}).",
    )
    return redirect("attendance_approvals")


def _approve_submission(submission, user):
    """Make a waiting sheet final and return its records; call it inside a transaction."""
    records = list(submission.records.filter(approved=False).select_related("student", "student__school_class"))
    for record in records:
        record.approved = True
    Attendance.objects.bulk_update(records, ["approved"])
    submission.status = AttendanceSubmission.APPROVED
    submission.approved_by = user
    submission.approved_at = timezone.now()
    submission.save(update_fields=["status", "approved_by", "approved_at"])
    return records


def _queue_sheet_sms(school, submission, records):
    """Queue the texts of one approved sheet and return their ids."""
    cfg = SMSSettings.get(school)
    queued = [_queue_attendance_sms(cfg, record, submission.school_class.name, school) for record in records]
    return [pk for pk in queued if pk]


# Parents' texts already on their way or delivered; a failed one is sent again when attendance is saved again.
ATTENDANCE_SMS_STATES = ["sent", "simulated", "queued", "sending"]


def _queue_attendance_sms(cfg, record, class_name, school):
    """Queue the parent's text and return its id, or None when none is due.

    With bells, each new absence is texted: missing bell 1 sends one text, and a child who was in
    bell 1 but missing in bell 2 sends another. Bells missed in a row are one absence and one text.
    Once the deputy records that the child left school, later bells send nothing; the exit text
    already told the parent. Lates, and schools without bells, get one text per child and day.
    """
    wanted = cfg.send_on_absent if record.status == Attendance.ABSENT else cfg.send_on_late
    phone = record.student.parent_mobile
    if not wanted or not phone:
        return None
    if record.status == Attendance.ABSENT and record.bell_id:
        if not _new_absence(record):
            return None
    elif SMSLog.objects.filter(
        student=record.student, kind=record.status, attendance__date=record.date, status__in=ATTENDANCE_SMS_STATES,
    ).exists():
        return None
    template = cfg.absent_template if record.status == Attendance.ABSENT else cfg.late_template
    bell = f"زنگ {fa_number(record.bell.number)}" if record.bell_id else ""
    text = fill_template(template, name=record.student.full_name, klass=class_name, date=jalali(record.date), bell=bell)
    return queue_sms(phone, text, record.status, school=school, student=record.student, attendance=record).pk


def _new_absence(record):
    """Whether a bell absence starts an absence the parent has not been texted about.

    Only approved sheets count. A bell with no sheet (no lesson, or not recorded yet) neither
    breaks nor extends an absence.
    """
    if StudentExit.objects.filter(student=record.student, date=record.date, time__lt=record.bell.end_time).exists():
        return False
    klass_id = record.submission.school_class_id if record.submission_id else record.student.school_class_id
    recorded = set(AttendanceSubmission.objects.filter(
        school_class_id=klass_id, date=record.date, status=AttendanceSubmission.APPROVED, bell__isnull=False,
    ).values_list("bell__number", flat=True))
    recorded.add(record.bell.number)
    absent = set(Attendance.objects.filter(
        student=record.student, date=record.date, status=Attendance.ABSENT, approved=True, bell__isnull=False,
    ).values_list("bell__number", flat=True))
    absent.add(record.bell.number)
    order = sorted(recorded)
    at = order.index(record.bell.number)
    run = {record.bell.number}
    for step in (-1, 1):
        index = at + step
        while 0 <= index < len(order) and order[index] in absent:
            run.add(order[index])
            index += step
    return not SMSLog.objects.filter(
        student=record.student, kind=Attendance.ABSENT, attendance__date=record.date,
        attendance__bell__number__in=run, status__in=ATTENDANCE_SMS_STATES,
    ).exists()


def _send_attendance_sms(ids):
    """Send queued attendance texts for a few seconds and count them by status.

    A slow SMS panel can't hold the request past the server's time limit; what is left in the
    queue goes out with the `send_queued_sms` cron job.
    """
    if ids:
        send_queued_logs(SMSLog.objects.filter(pk__in=ids))
    return Counter(SMSLog.objects.filter(pk__in=ids).values_list("status", flat=True))


def _waiting_note(counts):
    waiting = counts["queued"] + counts["sending"]
    return f"، {waiting} در صف ارسال" if waiting else ""


def _attendance_day(request, today):
    """The day an attendance page works on, and an error when the requested day can't be used.

    A future day is refused: a mistyped date would otherwise text parents that their child "was absent".
    """
    raw = request.POST.get("date") or request.GET.get("date")
    if not raw:
        return today, None
    day = parse_jalali(raw)
    if not day:
        return today, "تاریخ نامعتبر است؛ مثال: 1405/07/28"
    if day > today:
        return today, "حضور و غیاب روزهای آینده را نمی‌توان ثبت کرد."
    return day, None


def _attendance_bell(request, school, day, today):
    """The school's bells and the one this attendance page is about; (no bells, None) without bells."""
    bells = list(school.bells.all())
    if not bells:
        return [], None
    raw = request.POST.get("bell") or request.GET.get("bell")
    if raw:
        bell = next((item for item in bells if item.pk == _int_param(raw)), None)
        if bell is None:
            raise Http404
        return bells, bell
    if day == today:
        return bells, default_bell(bells, timezone.localtime().time())
    return bells, bells[0]


def _bell_tabs(school, klass, day, bells, chosen, base_url):
    """One link per bell of a class's day, marked by the state of its sheet."""
    states = dict(AttendanceSubmission.objects.filter(
        school=school, school_class=klass, date=day, bell__isnull=False,
    ).values_list("bell_id", "status"))
    return [
        {
            "bell": bell, "on": bell == chosen, "state": states.get(bell.pk, ""),
            "url": f"{base_url}?class={klass.pk}&date={jalali(day)}&bell={bell.pk}",
        }
        for bell in bells
    ]


MAX_ID_DIGITS = 18


def _int_param(value):
    """Query-string id as int, or None when missing or not a number."""
    value = (value or "").strip()
    return int(value) if value.isdigit() and len(value) <= MAX_ID_DIGITS else None


def _xlsx(data, name):
    r = HttpResponse(data, content_type=XLSX)
    r["Content-Disposition"] = f'attachment; filename="{name}"'
    return r


def home(request):
    """The domain root: visitors read about the platform, signed-in users go on to their panel."""
    if request.user.is_authenticated:
        return redirect("school_management" if request.user.is_superuser else "dashboard")
    site = PlatformSettings.get()
    plans = Plan.publicly_listed()
    faqs = landing_faqs(site)
    return render(request, "deputy/landing.html", {
        "site": site,
        "plans": plans,
        "faqs": faqs,
        "seo": landing_seo(request, site, plans, faqs),
        "features": _site_features(),
    })


@school_required
def dashboard(request):
    if is_scoped_deputy(request.school_account):
        links = [
            (reverse(ROUTE_FEATURES[key][0]), label)
            for key, label in FEATURE_CHOICES if has_school_feature(request.school_account, key)
        ]
        return render(request, "deputy/scoped_dashboard.html", {"module_links": links})
    today = timezone.localdate()
    day = today
    raw_date = request.GET.get("date")
    if raw_date:
        day = parse_jalali(raw_date) or today
        if parse_jalali(raw_date) is None:
            messages.error(request, "تاریخ نامعتبر است؛ مثال: 1405/07/28")
    now = timezone.localtime().time()
    nav = {
        "day": day,
        "is_today": day == today,
        "day_title": jalali_display(day, include_weekday=True),
        "prev_date": jalali(day - timedelta(days=1)),
        "next_date": jalali(day + timedelta(days=1)),
    }
    if request.school_account.role == SchoolAccount.TEACHER:
        assignments = TeachingAssignment.objects.filter(
            school_account=request.school_account,
        ).select_related("school_class", "subject")
        return render(request, "deputy/teacher_dashboard.html", {
            **nav,
            "assignments": assignments,
            "school": request.school,
            "teacher_day": teacher_day(request.school_account, request.school, day, today, now),
        })

    from online_billing.services import has_online_access, online_access_until

    school = request.school
    data = school_day(school, day, today, now)
    classroom_access_until = online_access_until(school) if has_online_access(school) else None
    top = Student.objects.filter(school=school).annotate(
        n=Count("records", filter=Q(records__approved=True, records__status="absent")),
    ).filter(n__gt=0).order_by("-n")[:6]
    chart = {
        **{key: value for key, value in data["trend"].items() if key != "rings"},
        "today_abs": data["absent"], "today_late": data["late"],
        "board": data["board_chart"],
    }
    return render(request, "deputy/dashboard.html", {
        **nav,
        "sd": data,
        "top_students": top,
        "chart_json": json_for_script(chart),
        "provider": provider_name(school),
        "school": school,
        "classroom_access_until": classroom_access_until,
        "pending_attendance_count": AttendanceSubmission.objects.filter(
            school=school, status=AttendanceSubmission.PENDING,
        ).count(),
    })


@school_required
def calendar_month(request):
    """One month of the side calendar, for its previous and next buttons."""
    today = timezone.localdate()
    year, month = parse_month_key(request.GET.get("month"), today)
    return render(request, "deputy/_rail_calendar.html", {
        "cal": rail_calendar(
            request.school, request.school_account, year, month, today, parse_jalali(request.GET.get("date")),
        ),
    })


# ---------- teachers' access outside their bells
ACCESS_REASON_MAX = 300


@school_required
@teacher_only
@require_POST
def access_request(request):
    account = request.school_account
    klass = get_object_or_404(
        SchoolClass.objects.filter(teaching_assignments__school_account=account).distinct(),
        pk=_int_param(request.POST.get("class")),
    )
    reason = " ".join((request.POST.get("reason") or "").split())[:ACCESS_REASON_MAX]
    if not reason:
        messages.error(request, "علت درخواست را بنویسید.")
    elif AccessRequest.objects.filter(teacher=account, school_class=klass, status=AccessRequest.PENDING).exists():
        messages.info(request, "برای این کلاس یک درخواست منتظر تأیید دارید.")
    else:
        AccessRequest.objects.create(school=request.school, teacher=account, school_class=klass, reason=reason)
        messages.success(request, "درخواست برای معاون فرستاده شد؛ بعد از تأیید یک ساعت دسترسی دارید.")
    return _back(request, "teacher_attendance")


@school_required
@deputy_only
def access_requests(request):
    rows = AccessRequest.objects.filter(school=request.school).select_related("teacher__user", "school_class", "decided_by")
    now = timezone.now()
    return render(request, "deputy/access_requests.html", {
        "pending": rows.filter(status=AccessRequest.PENDING),
        "active": rows.filter(status=AccessRequest.APPROVED, expires_at__gt=now),
        "history": rows.exclude(status=AccessRequest.PENDING).exclude(status=AccessRequest.APPROVED, expires_at__gt=now)[:30],
        "grant_minutes": fa_number(int(GRANT_LENGTH.total_seconds() // 60)),
    })


@school_required
@deputy_only
@require_POST
def access_decide(request, pk, action):
    row = get_object_or_404(AccessRequest, pk=pk, school=request.school)
    now = timezone.now()
    if action == "approve" and row.status == AccessRequest.PENDING:
        row.status, row.expires_at = AccessRequest.APPROVED, now + GRANT_LENGTH
        messages.success(request, f"{row.teacher.user.get_full_name() or row.teacher.user.username} تا یک ساعت به کلاس {row.school_class.name} دسترسی دارد.")
    elif action == "reject" and row.status == AccessRequest.PENDING:
        row.status = AccessRequest.REJECTED
        messages.success(request, "درخواست رد شد.")
    elif action == "revoke" and row.is_active:
        row.expires_at = now
        messages.success(request, "دسترسی همین حالا بسته شد.")
    else:
        messages.error(request, "این درخواست دیگر قابل تغییر نیست.")
        return redirect("access_requests")
    row.decided_by, row.decided_at = request.user, now
    row.save(update_fields=["status", "expires_at", "decided_by", "decided_at"])
    return redirect("access_requests")


# ---------- two-week progress reports
@school_required
@deputy_only
def progress_reports(request, form=None):
    school = request.school
    cfg = SMSSettings.get(school)
    report = progress.due_report(school, timezone.localdate())
    rows, texts = [], []
    if report:
        for row in progress.student_rows(school, report.start_date, report.end_date):
            text = progress.message(cfg.progress_template, row, report.start_date, report.end_date)
            rows.append({**row, "text": text})
            if row["student"].parent_mobile:
                texts.append(text)
    return render(request, "deputy/progress_reports.html", {
        "report": report,
        "rows": rows,
        "sms_count": len(texts),
        "sms_parts": sum(sms_parts(text) for text in texts),
        "no_mobile": sum(1 for row in rows if not row["student"].parent_mobile),
        "history": ProgressReport.objects.filter(school=school).exclude(pk=report.pk if report else None)[:12],
        "form": form or ProgressSettingsForm(instance=cfg),
    })


@school_required
@deputy_only
@require_POST
def progress_settings(request):
    form = ProgressSettingsForm(request.POST, instance=SMSSettings.get(request.school))
    if not form.is_valid():
        return progress_reports(request, form=form)
    form.save()
    messages.success(request, "تنظیم گزارش دوهفته‌ای ذخیره شد.")
    return redirect("progress_reports")


@school_required
@deputy_only
@require_POST
def progress_decide(request, pk, action):
    if action not in {"send", "skip"}:
        return HttpResponseForbidden("عملیات نامعتبر است.")
    school = request.school
    with transaction.atomic():
        report = get_object_or_404(
            ProgressReport.objects.select_for_update(), pk=pk, school=school, status=ProgressReport.PENDING,
        )
        report.decided_by, report.decided_at = request.user, timezone.now()
        if action == "skip":
            report.status = ProgressReport.SKIPPED
            report.save(update_fields=["status", "decided_by", "decided_at"])
            messages.success(request, "گزارش این دو هفته برای والدین فرستاده نمی‌شود.")
            return redirect("progress_reports")
        template = SMSSettings.get(school).progress_template
        ids = [
            queue_sms(
                row["student"].parent_mobile, progress.message(template, row, report.start_date, report.end_date),
                "progress", school=school, student=row["student"], progress_report=report,
            ).pk
            for row in progress.student_rows(school, report.start_date, report.end_date)
            if row["student"].parent_mobile
        ]
        report.status, report.sent_count = ProgressReport.SENT, len(ids)
        report.save(update_fields=["status", "sent_count", "decided_by", "decided_at"])
    counts = _send_attendance_sms(ids)
    messages.success(
        request,
        f"گزارش برای {fa_number(len(ids))} ولی آماده شد ({counts['sent']} ارسال‌شده، {counts['simulated']} شبیه‌سازی، "
        f"{counts['failed']} ناموفق{_waiting_note(counts)}).",
    )
    return redirect("progress_reports")


# ---------- student files
@school_required
@deputy_only
def student_files(request):
    school = request.school
    klass = SchoolClass.objects.filter(school=school, pk=_int_param(request.GET.get("class"))).first()
    query = clean_search(request.GET.get("q"))
    final = Q(records__approved=True)
    students = Student.objects.filter(school=school).select_related("school_class").annotate(
        absent_days=Count("records__date", filter=final & Q(records__status=Attendance.ABSENT), distinct=True),
        late_count=Count("records", filter=final & Q(records__status=Attendance.LATE), distinct=True),
        exit_count=Count("exits", distinct=True),
        note_count=Count("notes", distinct=True),
    ).order_by("school_class__order", "school_class__name", "last_name", "first_name", "pk")
    if klass:
        students = students.filter(school_class=klass)
    if query:
        students = students.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query))
    return render(request, "deputy/student_files.html", {
        "page": Paginator(students, 40).get_page(request.GET.get("page")),
        "classes": SchoolClass.objects.filter(school=school), "klass": klass, "query": query,
        "recent_notes": StudentNote.objects.filter(school=school).select_related("student__school_class")[:6],
    })


FILE_KINDS = {"absent": "غیبت", "late": "تأخیر", "exit": "خروج از مدرسه", "note": "یادداشت انضباطی"}


def _student_timeline(student, kind):
    """Everything archived about a student, newest first: absences by bell, lateness, exits and notes."""
    events = []
    if kind in ("", "absent", "late"):
        records = Attendance.objects.filter(student=student, approved=True)
        if kind:
            records = records.filter(status=kind)
        records = records.select_related("bell", "submission__teacher__user").order_by("-date", "bell__number")
        for group in _record_groups(records):
            for status in ("absent", "late"):
                items = [item for item in group["items"] if item["kind"] == status]
                if items:
                    events.append({"date": group["date"], "kind": status, "items": items, "sort": items[0]["recorded"].time()})
    if kind in ("", "exit"):
        for row in student.exits.select_related("created_by"):
            events.append({"date": row.date, "kind": "exit", "row": row, "sort": row.time})
    if kind in ("", "note"):
        for row in student.notes.select_related("created_by"):
            events.append({"date": row.date, "kind": "note", "row": row, "sort": timezone.localtime(row.created_at).time()})
    events.sort(key=lambda event: (event["date"], event["sort"]), reverse=True)
    for event in events:
        event["month"] = jalali_month_label(event["date"])
        event["weekday"] = jalali(event["date"], "%A")
    return events


@school_required
@deputy_only
def student_file(request, pk):
    school = request.school
    student = get_object_or_404(Student.objects.select_related("school_class"), pk=pk, school=school)
    form = StudentNoteForm(request.POST or None, school=school, today=timezone.localdate(), initial={"student": student.pk})
    if request.method == "POST" and form.is_valid():
        note = form.save(commit=False)
        note.school, note.created_by = school, request.user
        note.save()
        messages.success(request, "یادداشت در پروندهٔ دانش‌آموز ثبت شد.")
        return redirect("student_file", pk=student.pk)
    kind = request.GET.get("kind") if request.GET.get("kind") in FILE_KINDS else ""
    final = Attendance.objects.filter(student=student, approved=True)
    return render(request, "deputy/student_file.html", {
        "student": student, "form": form, "kind": kind, "kinds": FILE_KINDS,
        "events": _student_timeline(student, kind),
        "summary": {
            "absent_days": final.filter(status=Attendance.ABSENT).values("date").distinct().count(),
            "absent_bells": final.filter(status=Attendance.ABSENT).count(),
            "late": final.filter(status=Attendance.LATE).count(),
            "exits": student.exits.count(),
            "notes": student.notes.count(),
        },
    })


@school_required
@deputy_only
@require_POST
def note_delete(request, pk):
    note = get_object_or_404(StudentNote, pk=pk, school=request.school)
    note.delete()
    messages.success(request, "یادداشت حذف شد.")
    return redirect("student_file", pk=note.student_id)


# ---------- bells & weekly timetable
def _timetable_context(school, klass, teacher, bell_form=None, selected=None, clashes=()):
    bells = list(school.bells.all())
    classes = list(SchoolClass.objects.filter(school=school))
    teachers = list(SchoolAccount.objects.filter(school=school, role=SchoolAccount.TEACHER, is_active=True).select_related("user"))
    options, grid = [], []
    if klass and bells:
        options = list(TeachingAssignment.objects.filter(school_class=klass).select_related("subject", "school_account__user"))
        if selected is None:
            selected = {(s.weekday, s.bell_id): s.assignment_id for s in TimetableSlot.objects.filter(school_class=klass)}
        clashes = set(clashes)
        grid = [
            {"weekday": weekday, "label": label, "cells": [
                {"bell": bell, "chosen": selected.get((weekday, bell.pk)), "clash": (weekday, bell.pk) in clashes}
                for bell in bells
            ]}
            for weekday, label in WEEKDAY_CHOICES
        ]
    teacher_week = []
    if teacher and bells:
        slots = TimetableSlot.objects.filter(teacher=teacher).select_related("assignment__subject", "school_class")
        teacher_week = week_grid(slots, bells, lambda slot: f"{slot.school_class.name}، {slot.assignment.subject.name}")
    return {
        "bells": bells,
        "bell_rows": [(bell, SchoolBellForm(instance=bell, school=school, prefix=f"bell{bell.pk}")) for bell in bells],
        "bell_form": bell_form or SchoolBellForm(school=school, initial={"number": len(bells) + 1}),
        "classes": classes, "klass": klass, "teachers": teachers, "teacher": teacher,
        "options": options, "grid": grid, "teacher_week": teacher_week,
    }


@transaction.atomic
def _save_timetable(request, school, klass, bells):
    """Replace a class's week; nothing changes when a teacher would be in two classes at once.

    Returns (selected cells, clashing cells); no clashes means it was saved.
    """
    School.objects.select_for_update().get(pk=school.pk)
    assignments = {
        a.pk: a for a in TeachingAssignment.objects.filter(
            school_class=klass, school_account__school=school,
        ).select_related("school_account__user")
    }
    chosen = {}
    for weekday, _ in WEEKDAY_CHOICES:
        for bell in bells:
            raw = _int_param(request.POST.get(f"slot_{weekday}_{bell.pk}"))
            if raw and raw in assignments:
                chosen[(weekday, bell.pk)] = raw
    busy = TimetableSlot.objects.filter(
        school_class__school=school,
        teacher__in={assignments[pk].school_account_id for pk in chosen.values()},
    ).exclude(school_class=klass).select_related("school_class", "bell", "teacher__user")
    busy_at = {(slot.teacher_id, slot.weekday, slot.bell_id): slot for slot in busy}
    clashes = []
    days = dict(WEEKDAY_CHOICES)
    for (weekday, bell_id), pk in chosen.items():
        slot = busy_at.get((assignments[pk].school_account_id, weekday, bell_id))
        if slot:
            clashes.append((weekday, bell_id))
            name = slot.teacher.user.get_full_name() or slot.teacher.user.username
            messages.error(request, f"{name} در {days[weekday]}، {slot.bell} در کلاس {slot.school_class.name} درس دارد.")
    existing = {
        (slot.weekday, slot.bell_id): slot
        for slot in TimetableSlot.objects.filter(school_class=klass).select_for_update(of=("self",))
    }
    future = TeacherSubstitution.objects.filter(
        slot__school_class__school=school, date__gte=timezone.localdate(),
    ).select_related("slot", "bell")
    bells_by_id = {bell.pk: bell for bell in bells}
    for change in future:
        original_key = (change.slot.weekday, change.slot.bell_id)
        if change.slot.school_class_id == klass.pk and chosen.get(original_key) != change.slot.assignment_id:
            clashes.append(original_key)
            messages.error(request, "برای این زنگ دبیر جایگزین ثبت است؛ ابتدا جایگزینی را بررسی کنید.")
        for (weekday, bell_id), assignment_id in chosen.items():
            bell = bells_by_id[bell_id]
            if ((weekday, bell_id) in existing and existing[(weekday, bell_id)].assignment_id == assignment_id):
                continue
            if (weekday == weekday_index(change.date)
                and assignments[assignment_id].school_account_id == change.substitute_id
                and bell.start_time < change.bell.end_time and bell.end_time > change.bell.start_time):
                clashes.append((weekday, bell_id))
                messages.error(request, "دبیر انتخاب‌شده برای یکی از این زنگ‌ها جایگزین ثبت شده است.")
    if clashes:
        return chosen, clashes
    changed = [slot.pk for key, slot in existing.items() if chosen.get(key) != slot.assignment_id]
    TimetableSlot.objects.filter(pk__in=changed).delete()
    TimetableSlot.objects.bulk_create([
        TimetableSlot(
            assignment_id=pk, weekday=weekday, bell_id=bell_id,
            school_class=klass, teacher_id=assignments[pk].school_account_id,
        )
        for (weekday, bell_id), pk in chosen.items()
        if (weekday, bell_id) not in existing or existing[(weekday, bell_id)].assignment_id != pk
    ])
    return chosen, []


@school_required
@deputy_only
def timetable(request):
    school = request.school
    classes = SchoolClass.objects.filter(school=school)
    klass = classes.filter(pk=_int_param(request.POST.get("class") or request.GET.get("class"))).first() or classes.first()
    teacher = SchoolAccount.objects.filter(
        school=school, role=SchoolAccount.TEACHER, pk=_int_param(request.GET.get("teacher")),
    ).first()
    here = f"{reverse('timetable')}?class={klass.pk}" if klass else reverse("timetable")
    bell_form, selected, clashes = None, None, ()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_bell":
            bell_form = SchoolBellForm(request.POST, school=school)
            if bell_form.is_valid():
                bell = bell_form.save()
                messages.success(request, f"{bell} ثبت شد.")
                return redirect(here)
        elif action in ("update_bell", "delete_bell"):
            bell = get_object_or_404(SchoolBell, pk=_int_param(request.POST.get("bell")), school=school)
            if action == "delete_bell":
                if bell.records.exists() or bell.attendance_submissions.exists():
                    messages.error(request, f"{bell} سابقهٔ حضور و غیاب دارد و حذف نمی‌شود؛ ساعتش را ویرایش کنید.")
                else:
                    bell.delete()
                    messages.success(request, "زنگ حذف شد.")
                return redirect(here)
            form = SchoolBellForm(request.POST, instance=bell, school=school, prefix=f"bell{bell.pk}")
            if form.is_valid():
                form.save()
                messages.success(request, f"{bell} به‌روز شد.")
            else:
                for errors in form.errors.values():
                    messages.error(request, errors[0])
            return redirect(here)
        elif action == "save_grid" and klass:
            selected, clashes = _save_timetable(request, school, klass, list(school.bells.all()))
            if not clashes:
                messages.success(request, f"برنامهٔ کلاس {klass.name} ذخیره شد.")
                return redirect(here)
        else:
            messages.error(request, "درخواست نامعتبر است.")
    return render(request, "deputy/timetable.html", _timetable_context(school, klass, teacher, bell_form, selected, clashes))


# ---------- students & classes
@school_required
@deputy_only
def students(request):
    klass = request.GET.get("class")
    if not _int_param(klass):
        klass = None
    q = clean_search(request.GET.get("q"))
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
        messages.error(request, form.errors["file"][0])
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
@transaction.atomic
def teacher_attendance(request):
    if request.method == "POST":
        School.objects.select_for_update().get(pk=request.school.pk)
    assignments = TeachingAssignment.objects.filter(
        school_account=request.school_account,
    ).select_related("school_class")
    today = timezone.localdate()
    day, date_error = _attendance_day(request, today)
    if date_error:
        messages.error(request, date_error)
        if request.method == "POST":
            return redirect(request.path)

    bells, bell = _attendance_bell(request, request.school, day, today)
    if request.method == "POST" and bells and not request.POST.get("bell"):
        messages.error(request, "زنگ برگه مشخص نیست؛ زنگ را انتخاب کنید.")
        return redirect(request.path)
    effective = effective_teacher_slots(request.school_account, day)
    slots_this_bell = effective.filter(bell=bell) if bell else effective.none()
    classes = SchoolClass.objects.filter(school=request.school).filter(
        Q(teaching_assignments__in=assignments) | Q(pk__in=slots_this_bell.values("school_class_id"))
    ).distinct()
    class_id = request.POST.get("class") or request.GET.get("class")
    if class_id:
        klass = get_object_or_404(classes, pk=_int_param(class_id))
    else:
        slot = slots_this_bell.select_related("school_class").first()
        klass = slot.school_class if slot else classes.first()
    if not klass:
        return render(request, "deputy/teacher_attendance.html", {
            "classes": classes, "klass": None, "rows": [], "date_j": jalali(day),
        })
    here = f"{request.path}?class={klass.pk}&date={jalali(day)}" + (f"&bell={bell.pk}" if bell else "")
    access = class_access(request.school_account, klass, day)
    if bell:
        # A temporary assignment is attendance-only and valid for this exact
        # date and bell; it never grants access to the permanent grade roster.
        replacement = TeacherSubstitution.objects.filter(
            slot__school_class=klass, slot__weekday=weekday_index(day),
            slot__bell=bell, bell=bell, date=day,
            substitute__school=request.school, substitute__is_active=True,
            substitute__user__is_active=True, substitute__role=SchoolAccount.TEACHER,
        ).select_related("slot").first()
        if replacement and replacement.slot.teacher_id == request.school_account.pk:
            access = ClassAccess(klass, False)
        elif replacement and replacement.substitute_id == request.school_account.pk:
            now = timezone.localtime()
            start = timezone.make_aware(datetime.combine(day, bell.start_time))
            until = timezone.make_aware(datetime.combine(day, bell.end_time)) + LESSON_GRACE
            allowed = day == today and start <= now <= until
            access = ClassAccess(klass, allowed, "lesson" if allowed else "", until if allowed else None)
    if not access.allowed:
        if request.method == "POST":
            messages.error(request, "الان زنگ شما با این کلاس نیست؛ برای تغییر از معاون اجازه بگیرید.")
            return redirect(here)
        return render(request, "deputy/teacher_attendance.html", {
            "access": access, "classes": classes, "klass": klass, "rows": [], "date_j": jalali(day), "bell": bell,
            "bell_tabs": _bell_tabs(request.school, klass, day, bells, bell, request.path) if bells else [],
            "lessons": teacher_day(request.school_account, request.school, day, today, timezone.localtime().time())["lessons"],
        })

    submission = AttendanceSubmission.objects.filter(
        school=request.school, school_class=klass, date=day, bell=bell,
    ).first()
    if submission and submission.status == AttendanceSubmission.PENDING:
        if submission.teacher_id != request.school_account.pk and request.method == "POST":
            messages.error(request, "این حضور و غیاب را دبیر دیگری ثبت کرده است.")
            return redirect(here)
    if submission and submission.status == AttendanceSubmission.APPROVED and request.method == "POST":
        messages.error(request, "حضور و غیاب این کلاس قبلاً تأیید شده است.")
        return redirect(here)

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
            return redirect(here)
        prior_approved = Attendance.objects.filter(
            school=request.school,
            student__school_class=klass,
            date=day,
            bell=bell,
            approved=True,
        ).exists()
        if prior_approved:
            messages.error(request, "برای این کلاس و تاریخ، حضور و غیاب تأییدشده وجود دارد.")
            return redirect(here)

        with transaction.atomic():
            if submission is None:
                submission = AttendanceSubmission.objects.create(
                    school=request.school,
                    school_class=klass,
                    teacher=request.school_account,
                    date=day,
                    bell=bell,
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
                        bell=bell,
                        status=value,
                        approved=False,
                    )
        messages.success(request, "حضور و غیاب برای تأیید معاون ارسال شد؛ پیامک پس از تأیید می‌رود.")
        return redirect(here)

    status_by_student = {
        student.pk: record.status
        for student in students
        if (record := submitted_records.get(student.pk))
    }
    rows = [(student, status_by_student.get(student.pk, "present")) for student in students]
    return render(request, "deputy/teacher_attendance.html", {
        "bell": bell,
        "bell_tabs": _bell_tabs(request.school, klass, day, bells, bell, request.path) if bells else [],
        "lessons": teacher_day(request.school_account, request.school, day, today, timezone.localtime().time())["lessons"],
        "classes": classes,
        "klass": klass,
        "rows": rows,
        "date_j": jalali(day),
        "submission": submission,
        "access": access,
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
    access = class_access(request.school_account, assignment.school_class)
    if not access.allowed:
        if request.method == "POST":
            messages.error(request, "الان زنگ شما با این کلاس نیست؛ برای ثبت نمره از معاون اجازه بگیرید.")
            return redirect("teacher_grades", assignment_id=assignment.pk)
        return render(request, "deputy/teacher_grades.html", {"assignment": assignment, "access": access})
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
        "access": access,
        "form": form,
        "rows": grade_form_rows,
        "grade_history": rows,
    })


# ---------- attendance
def _deputy_sheet(request, klass, day, bell):
    """The final sheet of a bell the deputy records directly, so the board shows the bell as done."""
    sheet, created = AttendanceSubmission.objects.get_or_create(
        school=request.school, school_class=klass, date=day, bell=bell,
        defaults={
            "teacher": request.school_account, "status": AttendanceSubmission.APPROVED,
            "approved_by": request.user, "approved_at": timezone.now(),
        },
    )
    if not created and sheet.status != AttendanceSubmission.APPROVED:
        sheet.status = AttendanceSubmission.APPROVED
        sheet.approved_by = request.user
        sheet.approved_at = timezone.now()
        sheet.save(update_fields=["status", "approved_by", "approved_at"])
    return sheet


@school_required
def attendance(request):
    if request.school_account.role not in (SchoolAccount.DEPUTY, SchoolAccount.MANAGER):
        return HttpResponseForbidden("ثبت حضور و غیاب مستقیم فقط برای مدیر یا معاون مجاز است.")
    school = request.school
    classes = SchoolClass.objects.filter(school=school)
    today = timezone.localdate()
    day, date_error = _attendance_day(request, today)
    if date_error:
        messages.error(request, date_error)
        if request.method == "POST":
            return redirect(request.path)
    bells, bell = _attendance_bell(request, school, day, today)
    if request.method == "POST" and bells and not request.POST.get("bell"):
        messages.error(request, "زنگ برگه مشخص نیست؛ زنگ را انتخاب کنید.")
        return redirect(request.path)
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
        bell=bell,
        status=AttendanceSubmission.PENDING,
    ).first() if klass else None
    if pending_submission and (request.method == "POST" or not bell):
        messages.info(request, "برای این کلاس حضور و غیاب در انتظار تأیید است.")
        return redirect("attendance_approvals")
    existing = {
        a.student_id: a for a in Attendance.objects.filter(school=school, date=day, bell=bell, student__in=studs)
    }

    if request.method == "POST" and klass:
        cfg = SMSSettings.get(school)
        changed = 0
        queued = []
        sheet = _deputy_sheet(request, klass, day, bell) if bell else None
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
                rec = Attendance.objects.create(
                    school=school, student=s, date=day, status=val, bell=bell, submission=sheet,
                )
            changed += 1
            queued.append(_queue_attendance_sms(cfg, rec, klass.name, school))
        counts = _send_attendance_sms([pk for pk in queued if pk])
        when = f"{jalali(day)}، {bell}" if bell else jalali(day)
        messages.success(
            request,
            f"حضور و غیاب کلاس {klass.name} در {when} ثبت شد "
            f"({changed} تغییر، {counts['sent']} ارسال‌شده، {counts['simulated']} شبیه‌سازی، "
            f"{counts['failed']} ناموفق{_waiting_note(counts)}).",
        )
        return redirect(sheet_url(klass.pk, day, bell))

    rows = [(s, existing[s.pk].status if s.pk in existing else "present") for s in studs]
    return render(request, "deputy/attendance.html", {
        "bell": bell,
        "pending_sheet": pending_submission,
        "bell_tabs": _bell_tabs(school, klass, day, bells, bell, request.path) if klass and bells else [],
        "classes": classes, "klass": klass, "rows": rows, "date_j": jalali(day), "weekday": jalali(day, "%A"),
        "prev": jalali(day - timedelta(days=1)),
        "next": jalali(day + timedelta(days=1)) if day < today else None,
        "today": jalali(today)})


def _record_groups(rows):
    """Records as one row per student and day, each listing its bells with who recorded them and when."""
    groups = {}
    for record in rows:
        group = groups.setdefault((record.date, record.student_id), {
            "date": record.date, "weekday": jalali(record.date, "%A"), "student": record.student, "items": [],
        })
        recorded = timezone.localtime(record.created_at)
        teacher = record.submission.teacher.user if record.submission_id else None
        group["items"].append({
            "bell": record.bell,
            "kind": record.status,
            "status": record.get_status_display(),
            "recorded": recorded,
            "recorded_other_day": jalali(recorded.date()) if recorded.date() != record.date else "",
            "by": (teacher.get_full_name() or teacher.username) if teacher else "معاون",
            "waiting": not record.approved,
        })
    return list(groups.values())


def _records_page(request, rows, classes, extra=None):
    klass, status = _int_param(request.GET.get("class")), request.GET.get("status")
    date_text = clean_search(request.GET.get("date"), 20)
    if klass and any(c.pk == klass for c in classes):
        rows = rows.filter(student__school_class_id=klass)
    else:
        klass = None
    if status in ("absent", "late"):
        rows = rows.filter(status=status)
    if date_text:
        day = parse_jalali(date_text)
        if day:
            rows = rows.filter(date=day)
        else:
            messages.error(request, "تاریخ نامعتبر است؛ مثال: 1405/07/28")
    rows = rows.select_related("student__school_class", "bell", "submission__teacher__user").order_by(
        "-date", "student__school_class__order", "student__last_name", "student_id", "bell__number",
    )
    return render(request, "deputy/records.html", {
        "groups": _record_groups(rows[:RECORDS_PAGE_LIMIT]), "classes": classes,
        "klass": str(klass) if klass else None, "status": status, "date_text": date_text, **(extra or {}),
    })


RECORDS_PAGE_LIMIT = 500


@school_required
@deputy_only
def records(request):
    rows = Attendance.objects.filter(school=request.school, approved=True)
    return _records_page(request, rows, list(SchoolClass.objects.filter(school=request.school)))


@school_required
@teacher_only
def teacher_records(request):
    """A teacher's classes: final records, plus the teacher's own sheets still waiting for approval."""
    account = request.school_account
    classes = list(SchoolClass.objects.filter(teaching_assignments__school_account=account).distinct())
    rows = Attendance.objects.filter(school=request.school, student__school_class__in=classes).filter(
        Q(approved=True) | Q(submission__teacher=account),
    )
    return _records_page(request, rows, classes, {"teacher_view": True})


# ---------- sms
def _sms_page(request, form=None, exit_form=None, report_form=None, teacher_form=None):
    school = request.school
    teacher_history = list(_announcement_history(school, Announcement.TEACHERS).prefetch_related("teachers__user")[:20])
    form = form or SMSSettingsForm(instance=SMSSettings.get(school))
    exit_form = exit_form or StudentExitForm(school=school, initial={
        "time": timezone.localtime().strftime("%H:%M"),
        "student": _int_param(request.GET.get("student")),
    })
    today_exits = StudentExit.objects.filter(
        school=school, date=timezone.localdate(),
    ).select_related("student__school_class").prefetch_related("sms_logs")
    logs = SMSLog.objects.filter(school=school).select_related("student")[:300]
    cfg = SMSSettings.get(school)
    return render(request, "deputy/sms.html", {
        "report_form": report_form or PrincipalReportForm(instance=cfg),
        "report_preview": principal_report_text(school, timezone.localdate(), timezone.localtime().time()),
        "form": form, "exit_form": exit_form, "exit_students": exit_form.fields["student"].queryset,
        "exit_reasons": EXIT_REASONS, "today_exits": today_exits, "logs": logs, "school": school,
        "provider": provider_name(school), "provider_label": provider_label(school),
        "wallet": sms_wallet(school),
        "teachers": _school_teachers(school),
        "teacher_form": teacher_form or TeacherAnnouncementForm(school=school),
        "teacher_history": teacher_history,
        "unfinished": next((a for a in teacher_history if a.pending), None),
        "send_now": _int_param(request.GET.get("send")),
    })


def _school_teachers(school):
    return SchoolAccount.objects.filter(school=school, role=SchoolAccount.TEACHER).select_related("user").order_by(
        "-is_active", "user__last_name", "user__first_name",
    )


@school_required
@deputy_only
@require_POST
def sms_teacher_mobiles(request):
    """Save the teachers' mobiles typed in the SMS panel; a wrong number keeps the old one."""
    saved, wrong = 0, []
    for account in _school_teachers(request.school):
        field = f"mobile_{account.pk}"
        if field not in request.POST:
            continue
        raw = request.POST[field][:30].strip()
        mobile = normalize_mobile(raw) if raw else ""
        if raw and not mobile:
            wrong.append(account.user.get_full_name() or account.user.username)
            continue
        if mobile != account.mobile:
            account.mobile = mobile
            account.save(update_fields=["mobile"])
            saved += 1
    if wrong:
        messages.error(request, "شمارهٔ این دبیران معتبر نیست و ذخیره نشد: " + "، ".join(wrong))
    messages.success(request, f"شمارهٔ {fa_number(saved)} دبیر ذخیره شد." if saved else "شماره‌ای تغییر نکرد.")
    return redirect(f"{reverse('sms')}#teachers")


@school_required
@deputy_only
@require_POST
def sms_teacher_announcement(request):
    school = request.school
    form = TeacherAnnouncementForm(request.POST, school=school)
    if not form.is_valid():
        return _sms_page(request, teacher_form=form)
    chosen = form.fields["teachers"].queryset if form.cleaned_data["send_to_all"] else form.cleaned_data["teachers"]
    text = form.cleaned_data["text"]
    announcement = Announcement.objects.create(school=school, audience=Announcement.TEACHERS, text=text)
    if not form.cleaned_data["send_to_all"]:
        announcement.teachers.set(chosen)
    phones = {}
    for account in chosen:
        phones.setdefault(account.mobile, account)  # one text per number, even if two accounts share it
    for phone, account in phones.items():
        queue_sms(phone, text, "teacher_announcement", school=school, school_account=account, announcement=announcement)
    announcement.recipients = len(phones)
    announcement.save(update_fields=["recipients"])
    return redirect(f"{reverse('sms')}?send={announcement.pk}#teachers")


@school_required
@deputy_only
def sms_panel(request):
    cfg = SMSSettings.get(request.school)
    form = SMSSettingsForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تنظیمات پیامک ذخیره شد.")
        return redirect("sms")
    return _sms_page(request, form=form)


@school_required
@deputy_only
@require_POST
def sms_principal_report(request):
    """Save the principal's daily report settings, and send one now when asked."""
    school = request.school
    form = PrincipalReportForm(request.POST, instance=SMSSettings.get(school))
    if not form.is_valid():
        return _sms_page(request, report_form=form)
    cfg = form.save()
    if "send_now" in request.POST:
        if not cfg.principal_mobile:
            messages.error(request, "اول شمارهٔ مدیر را وارد کنید.")
        else:
            now = timezone.localtime()
            sms_log = send_sms(cfg.principal_mobile, principal_report_text(school, now.date(), now.time()), "principal_report", school=school)
            _report_sms(request, sms_log, "گزارش امروز برای مدیر پیامک شد.")
    else:
        messages.success(request, "تنظیم گزارش مدیر ذخیره شد." + (" هر روز ساعت ۱۳ فرستاده می‌شود." if cfg.send_principal_report else ""))
    return redirect(f"{reverse('sms')}#principal-report")


@school_required
@deputy_only
@require_POST
def sms_exit(request):
    """Record that a student left school early and text the parent."""
    school = request.school
    form = StudentExitForm(request.POST, school=school)
    if not form.is_valid():
        return _sms_page(request, exit_form=form)
    student, left_at, reason = (form.cleaned_data[key] for key in ("student", "time", "reason"))
    today = timezone.localdate()
    hour = fa_number(left_at.strftime("%H:%M"))
    back = f"{reverse('sms')}#exit"
    try:
        with transaction.atomic():
            record = StudentExit.objects.create(
                school=school, student=student, date=today, time=left_at, reason=reason, created_by=request.user,
            )
    except IntegrityError:
        messages.info(request, f"خروج {student.full_name} در ساعت {hour} امروز قبلاً ثبت شده است.")
        return redirect(back)
    if not student.parent_mobile:
        messages.warning(request, f"خروج {student.full_name} ثبت شد، ولی شمارهٔ ولی ثبت نشده و پیامکی نرفت.")
        return redirect(back)
    text = fill_template(
        SMSSettings.get(school).exit_template,
        name=student.full_name, klass=student.school_class.name, date=jalali(today), time=hour, reason=reason,
    )
    sms_log = send_sms(student.parent_mobile, text, "exit", school=school, student=student, student_exit=record)
    if sms_log.status == "sent":
        messages.success(request, f"خروج {student.full_name} ثبت شد و پیامک برای ولی فرستاده شد.")
    elif sms_log.status == "simulated":
        messages.warning(request, f"خروج {student.full_name} ثبت شد؛ پیامک این مدرسه خاموش است و پیامک فقط شبیه‌سازی شد.")
    else:
        messages.error(request, f"خروج {student.full_name} ثبت شد، ولی پیامک ارسال نشد: {sms_log.error}")
    return redirect(back)


@school_required
@deputy_only
def sms_charge(request):
    school = request.school
    site = PlatformSettings.get()
    pending = _pending_request(school, PaymentRequest.SMS_CHARGE)
    form = SMSChargeForm(request.POST or None, minimum=site.sms_charge_minimum)
    if request.method == "POST":
        if pending:
            messages.error(request, "یک درخواست شارژ در انتظار تأیید دارید.")
            return redirect("sms_charge")
        if form.is_valid():
            PaymentRequest.objects.create(
                school=school,
                kind=PaymentRequest.SMS_CHARGE,
                plan_name="شارژ پیامک",
                duration_days=0,
                amount=form.cleaned_data["amount"],
                reference=form.cleaned_data["reference"],
            )
            amount = toman(form.cleaned_data["amount"])
            alert_platform_admin(f"درخواست شارژ پیامک از «{school.name[:40]}»: {amount} تومان.")
            messages.success(request, "درخواست شارژ ثبت شد؛ پس از تأیید مدیر سامانه به اعتبار مدرسه اضافه می‌شود.")
            return redirect("sms_charge")
    return render(request, "deputy/sms_charge.html", {
        "form": form, "site": site, "pending": pending, "wallet": sms_wallet(school),
    })


@school_required
@deputy_only
def announcements(request):
    school = request.school
    form = AnnouncementForm(request.POST or None, school=school)
    if request.method == "POST" and form.is_valid():
        text, cls = form.cleaned_data["text"], form.cleaned_data["classes"]
        send_to_all = form.cleaned_data["send_to_all"]
        studs = Student.objects.filter(school=school, is_active=True).exclude(parent_mobile="")
        if not send_to_all:
            studs = studs.filter(school_class__in=cls)
        phones = {}
        for s in studs:
            phones.setdefault(s.parent_mobile, s)
        if not phones:
            messages.error(request, "برای این گیرندگان شماره موبایلی ثبت نشده است.")
            return redirect("announcements")
        ann = Announcement.objects.create(school=school, text=text)
        if not send_to_all:
            ann.classes.set(cls)
        for phone, s in phones.items():
            queue_sms(phone, text, "announcement", school=school, student=s, announcement=ann)
        ann.recipients = len(phones)
        ann.save(update_fields=["recipients"])
        return redirect(f"{reverse('announcements')}?send={ann.pk}")
    history = _announcement_history(school, Announcement.PARENTS).prefetch_related("classes")
    return render(request, "deputy/announcements.html", {
        "form": form,
        "history": list(history),
        "unfinished": next((a for a in history if a.pending), None),
        "send_now": _int_param(request.GET.get("send")),
        "wallet": sms_wallet(school),
    })


def _announcement_history(school, audience):
    return Announcement.objects.filter(school=school, audience=audience).annotate(
        ok=Count("sms_logs", filter=Q(sms_logs__status__in=["sent", "simulated"])),
        bad=Count("sms_logs", filter=Q(sms_logs__status="failed")),
        pending=Count("sms_logs", filter=Q(sms_logs__status__in=["queued", "sending"])),
    )


@school_required
@deputy_only
@require_POST
def announcement_send(request, pk):
    """Send the next batch; the page calls this repeatedly until the announcement is finished."""
    announcement = get_object_or_404(Announcement.objects.select_related("school"), pk=pk, school=request.school)
    return JsonResponse(send_queued(announcement))


ACCOUNTING_PERIODS = {"month": "این ماه", "year": "سال تحصیلی", "all": "همهٔ زمان‌ها"}
CHART_MONTHS = 12
CHART_CATEGORIES = 6


def _period_start(period, today):
    if period == "month":
        return month_start(today)
    if period == "year":
        return jdatetime.date(current_school_year(today), 7, 1).togregorian()
    return None


def _month_label(year, month):
    return f"{JMONTHS[month - 1]} {fa_number(str(year)[-2:])}"


def _accounting_chart(school, entries, today):
    """Income and expense of the last 12 Jalali months, and the period's expenses by category."""
    now = jdatetime.date.fromgregorian(date=today)
    months, year, month = [], now.year, now.month
    for _ in range(CHART_MONTHS):
        months.append((year, month))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    months.reverse()
    sums = {key: {AccountingEntry.INCOME: 0, AccountingEntry.EXPENSE: 0} for key in months}
    rows = school.accounting_entries.filter(
        date__gte=jdatetime.date(*months[0], 1).togregorian(),
        kind__in=[AccountingEntry.INCOME, AccountingEntry.EXPENSE],
    ).values_list("date", "kind", "amount")
    for day, kind, amount in rows:
        jday = jdatetime.date.fromgregorian(date=day)
        if (jday.year, jday.month) in sums:
            sums[(jday.year, jday.month)][kind] += amount

    categories = list(
        entries.filter(kind=AccountingEntry.EXPENSE).order_by().values("category")
        .annotate(total=Sum("amount")).order_by("-total")
    )
    top, rest = categories[:CHART_CATEGORIES], categories[CHART_CATEGORIES:]
    category_labels = [row["category"] or "بدون دسته" for row in top]
    category_totals = [row["total"] for row in top]
    if rest:
        category_labels.append("سایر")
        category_totals.append(sum(row["total"] for row in rest))
    income = [sums[key][AccountingEntry.INCOME] for key in months]
    expense = [sums[key][AccountingEntry.EXPENSE] for key in months]
    return {
        "months": [_month_label(*key) for key in months],
        "income": income,
        "expense": expense,
        "net": [i - e for i, e in zip(income, expense)],
        "categories": category_labels,
        "category_totals": category_totals,
        "has_months": any(income) or any(expense),
    }


def _accounting_page(request, entry_form=None, bulk_form=None, sms_form=None):
    school = request.school
    today = timezone.localdate()
    period = request.GET.get("period")
    if period not in ACCOUNTING_PERIODS:
        period = "month"
    kind = request.GET.get("kind")
    if kind not in dict(AccountingEntry.KIND_CHOICES):
        kind = ""
    entries = school.accounting_entries.select_related("student")
    start = _period_start(period, today)
    if start:
        entries = entries.filter(date__gte=start)
    totals = {
        row["kind"]: row["total"]
        for row in entries.order_by().values("kind").annotate(total=Sum("amount"))
    }
    income, expense = totals.get(AccountingEntry.INCOME, 0), totals.get(AccountingEntry.EXPENSE, 0)
    debtors = _debtors(school)
    families = {student.parent_mobile for student in debtors if student.parent_mobile}
    # Classes that have someone to remind, in the school's class order, with their debtor count.
    per_class = Counter(student.school_class_id for student in debtors if student.parent_mobile)
    debtor_classes = [
        (klass, per_class[klass.pk]) for klass in SchoolClass.objects.filter(school=school, pk__in=per_class)
    ]
    # Collection: what families paid against what they were charged, over all time.
    collected = school.accounting_entries.order_by().aggregate(
        charged=Coalesce(Sum("amount", filter=Q(kind=AccountingEntry.CHARGE)), Value(0), output_field=BigIntegerField()),
        paid=Coalesce(
            Sum("amount", filter=Q(kind=AccountingEntry.INCOME, student__isnull=False)), Value(0),
            output_field=BigIntegerField(),
        ),
    )
    rate = min(round(collected["paid"] * 100 / collected["charged"]), 100) if collected["charged"] else None
    chart = _accounting_chart(school, entries, today)
    listed = entries.filter(kind=kind) if kind else entries
    return render(request, "deputy/accounting.html", {
        "period": period,
        "period_label": ACCOUNTING_PERIODS[period],
        "periods": ACCOUNTING_PERIODS,
        "kind": kind,
        "kinds": AccountingEntry.KIND_CHOICES,
        "page": Paginator(listed, 50).get_page(request.GET.get("page")),
        "income": income,
        "expense": expense,
        "net": income - expense,
        "debtors": debtors,
        "debtor_families": len(families),
        "debtor_classes": debtor_classes,
        "total_debt": sum(student.debt for student in debtors),
        "collected": collected,
        "collection_rate": rate,
        "chart": chart,
        "chart_json": json_for_script(chart),
        "entry_form": entry_form or AccountingEntryForm(school=school, today=today),
        "bulk_form": bulk_form or AccountingBulkChargeForm(school=school, today=today),
        "sms_form": sms_form or AccountingSMSForm(instance=SMSSettings.get(school)),
        "wallet": sms_wallet(school),
        "site": PlatformSettings.get(),
    })


def _debtors(school):
    def total(kind):
        return Coalesce(
            Sum("accounting_entries__amount", filter=Q(accounting_entries__kind=kind)),
            Value(0),
            output_field=BigIntegerField(),
        )

    return list(
        Student.objects.filter(school=school).select_related("school_class").annotate(
            charged=total(AccountingEntry.CHARGE), paid=total(AccountingEntry.INCOME),
        ).annotate(debt=F("charged") - F("paid")).filter(debt__gt=0).order_by("-debt", "pk")
    )


@school_required
@deputy_only
def accounting(request):
    return _accounting_page(request)


@school_required
@deputy_only
@require_POST
def accounting_entry_add(request):
    form = AccountingEntryForm(request.POST, school=request.school, today=timezone.localdate())
    if form.is_valid():
        entry = form.save()
        messages.success(request, "ثبت شد.")
        if entry.kind == AccountingEntry.INCOME and entry.student_id and form.cleaned_data["send_receipt"]:
            _send_payment_receipt(request, entry)
        return _back(request, "accounting")
    return _accounting_page(request, entry_form=form)


def _student_balance(student):
    """What the student still owes: charges minus payments (negative when they paid ahead)."""
    amounts = {
        row["kind"]: row["total"]
        for row in student.accounting_entries.order_by().values("kind").annotate(total=Sum("amount"))
    }
    return amounts.get(AccountingEntry.CHARGE, 0) - amounts.get(AccountingEntry.INCOME, 0)


def _report_sms(request, sms_log, done):
    if sms_log.status == "sent":
        messages.success(request, done)
    elif sms_log.status == "simulated":
        messages.warning(request, "پیامک این مدرسه خاموش است و پیامک فقط شبیه‌سازی شد.")
    else:
        messages.error(request, f"پیامک ارسال نشد: {sms_log.error}")


def _send_payment_receipt(request, entry):
    student = entry.student
    if not student.parent_mobile:
        messages.warning(request, f"شمارهٔ ولی {student.full_name} ثبت نشده و رسید پیامک نشد.")
        return
    text = fill_template(
        SMSSettings.get(request.school).payment_template,
        name=student.full_name, klass=student.school_class.name, amount=toman(entry.amount), title=entry.title,
        balance=toman(max(_student_balance(student), 0)), date=fa_number(jalali(entry.date)),
    )
    sms_log = send_sms(
        student.parent_mobile, text, "payment", school=request.school, student=student, accounting_entry=entry,
    )
    _report_sms(request, sms_log, "رسید پرداخت برای ولی پیامک شد.")


def _debt_text(school, students, amount):
    return fill_template(
        SMSSettings.get(school).debt_template,
        name=" و ".join(student.full_name for student in students),
        klass="، ".join(dict.fromkeys(student.school_class.name for student in students)),
        amount=toman(amount),
    )


def _debt_families(debtors):
    """Debtors grouped by parent mobile, so brothers and sisters get one text with their total."""
    families = {}
    for student in debtors:
        if student.parent_mobile:
            families.setdefault(student.parent_mobile, []).append(student)
    return [(phone, students, sum(s.debt for s in students)) for phone, students in families.items()]


def _reminded_today(school, phone):
    return SMSLog.objects.filter(
        school=school, kind="debt", phone=phone, created_at__date=timezone.localdate(),
        status__in=ATTENDANCE_SMS_STATES,
    ).exists()


@school_required
@deputy_only
@require_POST
def accounting_debt_sms(request):
    """Remind the families of the chosen classes' debtors; one text per parent mobile, at most once a day.

    A family is reached when any of its children owes in a chosen class, and its text holds the debt of
    all its children, so brothers and sisters in other classes are covered by the same text.
    """
    school = request.school
    form = AccountingDebtSMSForm(request.POST, school=school)
    if not form.is_valid():
        messages.error(request, "دست‌کم یک کلاس را برای پیامک بدهی انتخاب کنید.")
        return redirect(f"{reverse('accounting')}#debtors")
    chosen = {klass.pk for klass in form.cleaned_data["classes"]}
    queued, skipped = [], 0
    for phone, students, amount in _debt_families(_debtors(school)):
        if not any(student.school_class_id in chosen for student in students):
            continue
        if _reminded_today(school, phone):
            skipped += 1
            continue
        queued.append(queue_sms(phone, _debt_text(school, students, amount), "debt", school=school, student=students[0]).pk)
    if not queued:
        messages.info(
            request,
            "خانواده‌ای برای یادآوری نماند؛ در این کلاس‌ها بدهکاری با شمارهٔ ولی نیست یا امروز یادآوری رفته است.",
        )
        return redirect(f"{reverse('accounting')}#debtors")
    counts = _send_attendance_sms(queued)
    note = f"، {fa_number(skipped)} خانواده امروز قبلاً یادآوری گرفته بود" if skipped else ""
    messages.success(
        request,
        f"یادآوری بدهی برای {fa_number(len(queued))} خانواده ({counts['sent']} ارسال‌شده، "
        f"{counts['simulated']} شبیه‌سازی، {counts['failed']} ناموفق{_waiting_note(counts)}){note}.",
    )
    return redirect(f"{reverse('accounting')}#debtors")


@school_required
@deputy_only
@require_POST
def accounting_sms_settings(request):
    form = AccountingSMSForm(request.POST, instance=SMSSettings.get(request.school))
    if not form.is_valid():
        return _accounting_page(request, sms_form=form)
    form.save()
    messages.success(request, "متن پیامک‌های حسابداری ذخیره شد.")
    return redirect(f"{reverse('accounting')}#accounting-sms")


@school_required
@deputy_only
@require_POST
def accounting_bulk_charge(request):
    form = AccountingBulkChargeForm(request.POST, school=request.school, today=timezone.localdate())
    if not form.is_valid():
        return _accounting_page(request, bulk_form=form)
    data = form.cleaned_data
    students = Student.objects.filter(school=request.school, is_active=True, school_class__in=data["classes"])
    created = AccountingEntry.objects.bulk_create([
        AccountingEntry(
            school=request.school, kind=AccountingEntry.CHARGE, student=student,
            title=data["title"], amount=data["amount"], date=data["date"],
        )
        for student in students
    ])
    messages.success(request, f"بدهی برای {fa_number(len(created))} دانش‌آموز ثبت شد.")
    return redirect("accounting")


@school_required
@deputy_only
@require_POST
def accounting_entry_delete(request, pk):
    get_object_or_404(AccountingEntry, pk=pk, school=request.school).delete()
    messages.success(request, "ثبت حذف شد.")
    return _back(request, "accounting")


@school_required
@deputy_only
def accounting_student(request, pk):
    student = get_object_or_404(Student.objects.select_related("school_class"), pk=pk, school=request.school)
    form = AccountingNoteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        note = form.save(commit=False)
        note.student = student
        note.save()
        messages.success(request, "یادداشت ثبت شد.")
        return redirect("accounting_student", pk)
    entries = student.accounting_entries.all()
    amounts = {row["kind"]: row["total"] for row in entries.order_by().values("kind").annotate(total=Sum("amount"))}
    return render(request, "deputy/accounting_student.html", {
        "student": student,
        "entries": entries,
        "notes": student.accounting_notes.all(),
        "note_form": form,
        "debt": amounts.get(AccountingEntry.CHARGE, 0) - amounts.get(AccountingEntry.INCOME, 0),
        "charged": amounts.get(AccountingEntry.CHARGE, 0),
        "paid": amounts.get(AccountingEntry.INCOME, 0),
        "money_sms": SMSLog.objects.filter(school=request.school, student=student, kind__in=["debt", "payment"])[:20],
        "entry_form": AccountingEntryForm(
            school=request.school, today=timezone.localdate(), initial={"student": student.pk, "kind": AccountingEntry.INCOME},
        ),
    })


@school_required
@deputy_only
def school_grades(request):
    grades = StudentGrade.objects.filter(student__school=request.school).select_related(
        "student", "student__school_class", "assessment", "assessment__assignment__subject",
    ).order_by(
        "student__school_class__order", "student__school_class__name",
        "student__last_name", "student__first_name", "-assessment__created_at", "pk",
    )
    report_items = ReportCardItem.objects.filter(report_card__school=request.school).select_related(
        "report_card", "report_card__student", "report_card__student__school_class",
    ).order_by("-report_card__created_at", "report_card_id", "subject")
    query = clean_search(request.GET.get("q"))
    class_id = _int_param(request.GET.get("class"))
    if query:
        grades = grades.filter(Q(student__first_name__icontains=query) | Q(student__last_name__icontains=query))
        report_items = report_items.filter(
            Q(report_card__student__first_name__icontains=query) | Q(report_card__student__last_name__icontains=query),
        )
    if class_id:
        grades = grades.filter(student__school_class_id=class_id)
        report_items = report_items.filter(report_card__student__school_class_id=class_id)
    tab = "report" if request.GET.get("tab") == "report" else "teacher"
    return render(request, "deputy/grades.html", {
        "tab": tab,
        "page": Paginator(report_items if tab == "report" else grades, 50).get_page(request.GET.get("page")),
        "grade_count": grades.count(),
        "report_count": report_items.count(),
        "classes": SchoolClass.objects.filter(school=request.school),
        "class_id": class_id,
        "query": query,
    })


@school_required
@deputy_only
@require_POST
def grade_edit(request, pk):
    grade = get_object_or_404(StudentGrade, pk=pk, student__school=request.school)
    form = GradeScoreEditForm(request.POST, instance=grade)
    if form.is_valid():
        form.save()
        messages.success(request, "نمرهٔ دانش‌آموز به‌روزرسانی شد.")
    else:
        messages.error(request, "نمره باید عددی بین صفر تا ۲۰ باشد.")
    return _back(request, "school_grades")


@school_required
@deputy_only
@require_POST
def report_item_edit(request, pk):
    item = get_object_or_404(
        ReportCardItem.objects.select_related("report_card"), pk=pk, report_card__school=request.school,
    )
    form = ReportCardScoreEditForm(request.POST, instance=item)
    if form.is_valid():
        with transaction.atomic():
            form.save()
            report_card = item.report_card
            average = report_card.items.aggregate(value=Avg("score"))["value"]
            report_card.overall_average = Decimal(average).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            report_card.save(update_fields=["overall_average"])
        messages.success(request, "نمرهٔ کارنامه و میانگین کل به‌روزرسانی شد.")
    else:
        messages.error(request, "نمرهٔ کارنامه باید عددی بین صفر تا ۲۰ باشد.")
    return _back(request, f"{reverse('school_grades')}?tab=report")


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
    # A second card for the same period is allowed (to correct one) but must be confirmed.
    duplicate = ReportCard.objects.filter(
        school=request.school, student=student, period=period, period_label=period_label,
    ).first()
    if request.method == "POST" and not subject_grades:
        messages.error(request, "در این بازه برای این دانش‌آموز نمره‌ای ثبت نشده است.")
    elif request.method == "POST" and duplicate and "confirm_duplicate" not in request.POST:
        messages.error(request, "برای این بازه قبلاً کارنامه صادر شده است؛ برای صدور دوباره، آن را تأیید کنید.")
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
        "duplicate": duplicate,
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
        for subject, scores in sorted(by_subject.items(), key=lambda entry: subject_sort_key(entry[0]))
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
