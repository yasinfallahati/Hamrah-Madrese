import hashlib
import re
from datetime import time as dt_time
from urllib.parse import urlsplit

import jdatetime
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html

from .models import (
    AccountingEntry,
    AccountingNote,
    GradeAssessment,
    Plan,
    PlatformSettings,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolBell,
    SchoolClass,
    SchoolSubject,
    SMSSettings,
    Student,
    StudentGrade,
    StudentNote,
    TeachingAssignment,
)
from .utils import (
    JMONTHS, SCHOOL_MONTHS, client_ip, current_school_year, fa_number, jalali, normalize_mobile, parse_jalali,
    to_en_digits, unknown_placeholders,
)
from .vocational_subjects import TECHNICAL_MAJORS, THEORETICAL_MAJORS


PASSWORD_MAX_LENGTH = 128
IMPORT_MAX_BYTES = 5 * 1024 * 1024


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = ["first_name", "last_name", "school_class", "parent_mobile", "is_active"]

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school
        self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school)
        self.fields["parent_mobile"].max_length = 20

    def clean_parent_mobile(self):
        raw = self.cleaned_data.get("parent_mobile", "")
        if not raw:
            return ""
        m = normalize_mobile(raw)
        if not m:
            raise forms.ValidationError("شماره موبایل معتبر نیست (مثال: 09121234567).")
        return m

    def save(self, commit=True):
        student = super().save(commit=False)
        student.school = self.school
        if commit:
            student.save()
            self.save_m2m()
        return student


class ClassForm(forms.ModelForm):
    class Meta:
        model = SchoolClass
        fields = ["name", "order"]

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school

    def clean_name(self):
        name = self.cleaned_data["name"]
        if SchoolClass.objects.filter(school=self.school, name=name).exists():
            raise forms.ValidationError("این نام کلاس قبلاً در مدرسه ثبت شده است.")
        return name


class ImportForm(forms.Form):
    file = forms.FileField(label="فایل اکسل (.xlsx)")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if not upload.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("فقط فایل اکسل با پسوند .xlsx پذیرفته می‌شود.")
        if upload.size > IMPORT_MAX_BYTES:
            raise forms.ValidationError("حجم فایل باید کمتر از ۵ مگابایت باشد.")
        return upload


ABSENT_PLACEHOLDERS = ("name", "klass", "date", "bell")
EXIT_PLACEHOLDERS = ("name", "klass", "date", "time", "reason")
EXIT_REASONS = ("بیماری", "مراجعه به پزشک", "درخواست ولی", "کار اداری", "اردو یا مسابقه")
EXIT_REASON_MAX_LENGTH = 100


class SMSSettingsForm(forms.ModelForm):
    class Meta:
        model = SMSSettings
        fields = ["absent_template", "exit_template"]
        widgets = {
            "absent_template": forms.Textarea(attrs={"rows": 3}),
            "exit_template": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_absent_template(self):
        template = self.cleaned_data["absent_template"]
        if unknown_placeholders(template, ABSENT_PLACEHOLDERS):
            raise forms.ValidationError("در متن غیبت فقط از {name}، {klass}، {date} و {bell} استفاده کنید.")
        return template

    def clean_exit_template(self):
        template = self.cleaned_data["exit_template"]
        if unknown_placeholders(template, EXIT_PLACEHOLDERS):
            raise forms.ValidationError("در متن خروج فقط از {name}، {klass}، {date}، {time} و {reason} استفاده کنید.")
        return template


class StudentExitForm(forms.Form):
    """Records that a student left school early, so the parent can be texted."""

    student = forms.ModelChoiceField(label="دانش‌آموز", queryset=Student.objects.none(), empty_label="انتخاب دانش‌آموز")
    time = forms.CharField(label="ساعت خروج", max_length=5)
    reason = forms.CharField(label="علت خروج", max_length=EXIT_REASON_MAX_LENGTH)

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = Student.objects.filter(
            school=school, is_active=True,
        ).select_related("school_class")

    def clean_time(self):
        raw = to_en_digits(self.cleaned_data["time"]).strip()
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
        if not match or int(match.group(1)) > 23 or int(match.group(2)) > 59:
            raise forms.ValidationError("ساعت را به شکل ۱۱:۰۰ وارد کنید.")
        return dt_time(int(match.group(1)), int(match.group(2)))

    def clean_reason(self):
        reason = " ".join(self.cleaned_data["reason"].split())
        if not reason:
            raise forms.ValidationError("علت خروج را بنویسید.")
        return reason


def gateway_errors(gateway, api_key, line, url, method):
    """Problems in an SMS panel's settings, as {setting name: message}."""
    errors = {}
    if gateway in (SMSSettings.KAVENEGAR, SMSSettings.SMSIR, SMSSettings.PARSGREEN) and not api_key:
        errors["api_key"] = "کلید API پنل پیامکی را وارد کنید."
    if gateway == SMSSettings.SMSIR and not line.isdigit():
        errors["line_number"] = "برای SMS.ir شماره خط عددی الزامی است."
    if gateway == SMSSettings.CUSTOM:
        if not url:
            errors["api_url"] = "نشانی وب‌سرویس پنل پیامکی را وارد کنید."
            return errors
        sample = url
        for key in ("to", "message", "sender", "api_key"):
            sample = sample.replace("{" + key + "}", "x")
        parts = urlsplit(sample)
        if parts.scheme != "https" or not parts.hostname:
            errors["api_url"] = "نشانی باید کامل باشد و با https:// شروع شود."
        elif "{" in sample or "}" in sample:
            errors["api_url"] = "فقط متغیرهای {to}، {message}، {sender} و {api_key} مجاز هستند."
        elif method == "GET" and ("{to}" not in url or "{message}" not in url):
            errors["api_url"] = "در روش GET، نشانی باید {to} و {message} را داشته باشد."
    return errors


class PlatformSMSForm(forms.ModelForm):
    """The platform's own SMS panel and the schools that use it. A blank API key keeps the stored one."""

    schools = forms.ModelMultipleChoiceField(
        label="مدارسی که از این پنل استفاده می‌کنند", queryset=School.objects.filter(approval_status=School.APPROVED), required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = PlatformSettings
        fields = ["sms_gateway", "sms_api_key", "sms_line_number", "sms_api_url", "sms_http_method", "sms_credit_warning"]
        widgets = {
            # new-password stops browsers filling in the admin's login password here.
            "sms_api_key": forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password", "dir": "ltr"}),
            "sms_credit_warning": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
            "sms_line_number": forms.TextInput(attrs={"dir": "ltr", "placeholder": "مثلاً 3000xxxx"}),
            "sms_api_url": forms.TextInput(attrs={
                "dir": "ltr",
                "placeholder": "https://example.com/send?apikey={api_key}&to={to}&text={message}&from={sender}",
            }),
        }
        help_texts = {
            "sms_line_number": "شماره خطی که از پنل پیامکی گرفته‌اید. برای SMS.ir الزامی است.",
            "sms_api_url": (
                "فقط برای «سرویس دیگر». در نشانی می‌توانید از {to} شماره گیرنده، {message} متن پیامک، "
                "{sender} شماره خط و {api_key} کلید استفاده کنید."
            ),
            "sms_http_method": "در حالت POST، بدنهٔ JSON شامل to و message و sender ارسال می‌شود.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stored_key = self.instance.sms_api_key
        self.fields["sms_api_key"].required = False
        self.initial["schools"] = list(School.objects.filter(uses_platform_sms=True).values_list("pk", flat=True))
        if self._stored_key:
            self.fields["sms_api_key"].help_text = format_html(
                'کلید ذخیره‌شده: <bdi dir="ltr">••••{}</bdi> — برای حفظ همین کلید، خالی بگذارید.',
                self._stored_key[-4:],
            )

    def clean_sms_api_key(self):
        return (self.cleaned_data.get("sms_api_key") or "").strip() or self._stored_key

    def clean_sms_line_number(self):
        return to_en_digits(self.cleaned_data.get("sms_line_number")).strip()

    def clean_sms_api_url(self):
        return (self.cleaned_data.get("sms_api_url") or "").strip()

    def clean(self):
        cleaned = super().clean()
        api_key, url = cleaned.get("sms_api_key"), cleaned.get("sms_api_url", "")
        # An empty panel is fine as long as no school depends on it.
        if api_key or url or cleaned.get("schools"):
            errors = gateway_errors(
                cleaned.get("sms_gateway"), api_key, cleaned.get("sms_line_number", ""), url,
                cleaned.get("sms_http_method"),
            )
            for field, message in errors.items():
                self.add_error(f"sms_{field}", message)
        return cleaned

    def save(self, commit=True):
        selected = [school.pk for school in self.cleaned_data["schools"]]
        with transaction.atomic():
            site = super().save(commit)
            School.objects.filter(pk__in=selected).update(uses_platform_sms=True)
            School.objects.exclude(pk__in=selected).update(uses_platform_sms=False)
        return site


class SMSTestForm(forms.Form):
    phone = forms.CharField(
        label="شماره موبایل برای پیامک آزمایشی",
        max_length=20,
        widget=forms.TextInput(attrs={"dir": "ltr", "placeholder": "09121234567"}),
    )

    def clean_phone(self):
        phone = normalize_mobile(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError("شماره موبایل معتبر نیست (مثال: 09121234567).")
        return phone


class AnnouncementForm(forms.Form):
    text = forms.CharField(label="متن پیام", max_length=1000, widget=forms.Textarea(attrs={"rows": 4, "placeholder": "مثلاً: کارنامه‌ها امروز تحویل داده شد."}))
    send_to_all = forms.BooleanField(label="ارسال برای همه", required=False)
    classes = forms.ModelMultipleChoiceField(label="یا فقط این کلاس‌ها", queryset=SchoolClass.objects.none(),
                                             required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["classes"].queryset = SchoolClass.objects.filter(school=school)
        numbers = Student.objects.filter(school=school, is_active=True).exclude(parent_mobile="")
        count = numbers.values("parent_mobile").distinct().count()
        self.fields["send_to_all"].label = f"ارسال برای همه ({fa_number(count)} شماره ثبت‌شده)"

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("send_to_all") and not cleaned.get("classes"):
            self.add_error("classes", "گزینهٔ «ارسال برای همه» را بزنید یا دست‌کم یک کلاس انتخاب کنید.")
        return cleaned


class TeacherChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, account):
        return account.user.get_full_name() or account.user.username


class TeacherAnnouncementForm(forms.Form):
    text = forms.CharField(
        label="متن پیام", max_length=1000,
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "مثلاً: جلسهٔ شورای دبیران پنجشنبه ساعت ۱۰ برگزار می‌شود."}),
    )
    send_to_all = forms.BooleanField(label="ارسال برای همهٔ دبیران", required=False)
    teachers = TeacherChoiceField(
        label="یا فقط این دبیران", queryset=SchoolAccount.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        reachable = SchoolAccount.objects.filter(
            school=school, role=SchoolAccount.TEACHER, is_active=True,
        ).exclude(mobile="").select_related("user").order_by("user__last_name", "user__first_name")
        self.fields["teachers"].queryset = reachable
        self.fields["send_to_all"].label = f"ارسال برای همهٔ دبیران ({fa_number(reachable.count())} شماره ثبت‌شده)"

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("send_to_all") and not cleaned.get("teachers"):
            self.add_error("teachers", "گزینهٔ «ارسال برای همهٔ دبیران» را بزنید یا دست‌کم یک دبیر انتخاب کنید.")
        return cleaned


class SchoolAuthenticationForm(AuthenticationForm):
    """Login form that also locks a username+IP pair after repeated wrong passwords."""

    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_SECONDS = 15 * 60

    def _throttle_key(self):
        username = (self.data.get("username") or "").strip().lower()
        ip = client_ip(self.request) if self.request else ""
        digest = hashlib.sha256(f"{username}|{ip}".encode()).hexdigest()
        return f"login-fail:{digest}"

    def clean(self):
        key = self._throttle_key()
        if cache.get(key, 0) >= self.MAX_FAILED_ATTEMPTS:
            raise ValidationError("تلاش ناموفق بیش از حد مجاز بود؛ ۱۵ دقیقه دیگر دوباره امتحان کنید.")
        # Hashing a huge password is slow, so it is refused before the check.
        if len(self.data.get("password") or "") > PASSWORD_MAX_LENGTH:
            raise self.get_invalid_login_error()
        try:
            cleaned = super().clean()
        except ValidationError:
            if self.user_cache is None:
                cache.add(key, 0, self.LOCKOUT_SECONDS)
                try:
                    cache.incr(key)
                except ValueError:
                    cache.set(key, 1, self.LOCKOUT_SECONDS)
            raise
        cache.delete(key)
        return cleaned

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.is_superuser:
            return
        approval = SchoolAccount.objects.filter(user=user).values_list("school__approval_status", flat=True).first()
        if approval == School.PENDING:
            raise ValidationError("درخواست ثبت‌نام مدرسه در انتظار تأیید است؛ پس از تأیید، پیامک می‌گیرید.")
        if approval == School.REJECTED:
            raise ValidationError("درخواست ثبت‌نام این مدرسه تأیید نشد؛ برای پیگیری با پشتیبانی تماس بگیرید.")
        account = SchoolAccount.objects.select_related("school").filter(
            user=user, is_active=True, school__is_active=True,
        ).first()
        if account is None:
            raise ValidationError("حساب مدرسه شما فعال نیست یا هنوز به مدرسه‌ای اختصاص داده نشده است.")
        # Deputies of an expired school may still sign in to renew; teachers wait for renewal.
        if account.role == SchoolAccount.TEACHER and account.school.is_expired():
            raise ValidationError("اشتراک مدرسه به پایان رسیده است؛ برای تمدید با معاون مدرسه هماهنگ کنید.")


class SchoolSubjectsBulkForm(forms.Form):
    """Several subjects of one grade and major at once, as the platform admin enters a new major."""

    names = forms.CharField(
        label="نام درس‌ها (هر درس در یک خط)", max_length=5000, widget=forms.Textarea(attrs={"rows": 5}),
    )
    grade = forms.ChoiceField(label="پایه", choices=[("", "بدون پایه"), *SchoolSubject.GRADE_CHOICES], required=False)
    major = forms.CharField(label="رشته", max_length=60, required=False)

    def clean_names(self):
        names = [line.strip() for line in self.cleaned_data["names"].splitlines() if line.strip()]
        if any(len(name) > SchoolSubject._meta.get_field("name").max_length for name in names):
            raise forms.ValidationError("نام درس بیش از حد طولانی است.")
        if not names:
            raise forms.ValidationError("دست‌کم یک درس بنویسید.")
        return names

    def save(self, school):
        data = self.cleaned_data
        return sum(
            SchoolSubject.objects.get_or_create(
                school=school, name=name, defaults={"grade": data["grade"], "major": data["major"].strip(), "order": order},
            )[1]
            for order, name in enumerate(data["names"])
        )


class SupportMessageForm(forms.Form):
    """A support message; a visitor starting a conversation also says how to reach them."""

    guest_name = forms.CharField(label="نام شما یا مدرسه", max_length=80)
    guest_mobile = forms.CharField(
        label="شمارهٔ موبایل",
        max_length=20,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric", "autocomplete": "tel"}),
    )
    text = forms.CharField(label="پیام شما", max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, ask_contact=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not ask_contact:
            del self.fields["guest_name"]
            del self.fields["guest_mobile"]

    def clean_guest_mobile(self):
        mobile = normalize_mobile(self.cleaned_data["guest_mobile"])
        if not mobile:
            raise forms.ValidationError("شمارهٔ موبایل معتبر نیست؛ نمونهٔ درست: 09123456789")
        return mobile


class SupportReplyForm(forms.Form):
    text = forms.CharField(label="پاسخ شما", max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))


class SchoolSignupForm(forms.Form):
    """Sign-up request: creates the school and its deputy account, closed until the platform admin approves."""

    school_name = forms.CharField(label="نام مدرسه", max_length=150)
    contact_mobile = forms.CharField(
        label="شمارهٔ موبایل مسئول ثبت‌نام",
        max_length=20,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric", "autocomplete": "tel"}),
        help_text="پیامک تأیید ثبت‌نام به همین شماره ارسال می‌شود.",
    )
    majors = forms.MultipleChoiceField(
        label="رشته‌های مدرسه",
        choices=[
            ("فنی و حرفه‌ای", [(major, major) for major in TECHNICAL_MAJORS]),
            ("نظری", [(major, major) for major in THEORETICAL_MAJORS]),
        ],
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="درس‌های رشته‌های مدرسه را ما برایتان اضافه می‌کنیم.",
    )
    other_majors = forms.CharField(label="رشته‌ها یا پایه‌های دیگر", max_length=200, required=False)
    username = forms.CharField(
        label="نام کاربری مدیر مدرسه",
        max_length=150,
        validators=[get_user_model().username_validator],
        widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "username"}),
        help_text="پس از تأیید، مدیر مدرسه با همین حساب وارد می‌شود. حروف انگلیسی، عدد و . _ - مجاز است.",
    )
    password1 = forms.CharField(
        label="رمز عبور", strip=False, max_length=PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="دست‌کم ۸ نویسه.",
    )
    password2 = forms.CharField(
        label="تکرار رمز عبور", strip=False, max_length=PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_school_name(self):
        name = self.cleaned_data["school_name"].strip()
        if not name:
            raise forms.ValidationError("نام مدرسه الزامی است.")
        return name

    def clean_contact_mobile(self):
        mobile = normalize_mobile(self.cleaned_data["contact_mobile"])
        if not mobile:
            raise forms.ValidationError("شمارهٔ موبایل معتبر نیست؛ نمونهٔ درست: 09123456789")
        return mobile

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("این نام کاربری قبلاً استفاده شده است.")
        return username

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("majors") and not cleaned.get("other_majors", "").strip() and not self.has_error("majors"):
            self.add_error("majors", "دست‌کم یک رشته را انتخاب کنید یا در کادر پایین بنویسید.")
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "تکرار رمز عبور با رمز عبور یکسان نیست.")
        elif password1:
            try:
                validate_password(password1, get_user_model()(username=cleaned.get("username", "")))
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        school = School.objects.create(
            name=data["school_name"],
            contact_mobile=data["contact_mobile"],
            majors=[*data["majors"], *filter(None, [data["other_majors"].strip()])],
            approval_status=School.PENDING,
            is_active=False,
        )
        user = get_user_model().objects.create_user(username=data["username"], password=data["password1"])
        SchoolAccount.objects.create(user=user, school=school, role=SchoolAccount.MANAGER)
        return school


class PaymentRequestForm(forms.Form):
    plan = forms.ModelChoiceField(
        label="پلن", queryset=Plan.objects.filter(is_active=True), widget=forms.RadioSelect,
        empty_label=None, error_messages={"required": "یک پلن انتخاب کنید."},
    )
    reference = forms.CharField(
        label="کد پیگیری یا ۴ رقم آخر کارت واریزکننده (اختیاری)", max_length=60, required=False,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"}),
    )

    def __init__(self, *args, school, today=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plan"].queryset = Plan.available_for_purchase(school, today)

    def clean_reference(self):
        return to_en_digits(self.cleaned_data.get("reference")).strip()


class AddonPurchaseForm(forms.Form):
    reference = forms.CharField(
        label="کد پیگیری یا ۴ رقم آخر کارت واریزکننده (اختیاری)", max_length=60, required=False,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"}),
    )

    def clean_reference(self):
        return to_en_digits(self.cleaned_data.get("reference")).strip()


class SMSChargeForm(AddonPurchaseForm):
    amount = forms.IntegerField(
        label="مبلغ شارژ (تومان)", max_value=1_000_000_000,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"}),
    )
    field_order = ["amount", "reference"]

    def __init__(self, *args, minimum, **kwargs):
        super().__init__(*args, **kwargs)
        self.minimum = minimum

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount < self.minimum:
            raise forms.ValidationError(f"کمترین مبلغ شارژ {fa_number(self.minimum)} تومان است.")
        return amount


class _JalaliDateMixin:
    def clean_date(self):
        date = parse_jalali(self.cleaned_data.get("date"))
        if date is None:
            raise forms.ValidationError("تاریخ را به شکل ۱۴۰۵/۰۸/۱۱ وارد کنید.")
        return date


def _money_field():
    return forms.IntegerField(
        label="مبلغ (تومان)", min_value=1, max_value=1_000_000_000_000,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"}),
    )


def _date_field(today):
    return forms.CharField(
        label="تاریخ (شمسی)", max_length=20, initial=jalali(today), widget=forms.TextInput(attrs={"dir": "ltr"}),
    )


class _StudentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.full_name} — {obj.school_class.name}"


class ProgressSettingsForm(forms.ModelForm):
    class Meta:
        model = SMSSettings
        fields = ["send_progress_report", "progress_template"]
        widgets = {"progress_template": forms.Textarea(attrs={"rows": 4})}
        help_texts = {
            "progress_template": "متغیرها: {name} نام دانش‌آموز، {klass} کلاس، {start} و {end} اول و آخر دو هفته، "
                                 "{summary} خلاصهٔ غیبت، تأخیر، خروج، تذکر انضباطی و نمره.",
            "send_progress_report": "هر دو هفته گزارش آماده می‌شود و فقط بعد از تأیید شما برای والدین می‌رود.",
        }

    def clean_progress_template(self):
        from .progress import PROGRESS_PLACEHOLDERS

        template = self.cleaned_data["progress_template"]
        if unknown_placeholders(template, PROGRESS_PLACEHOLDERS):
            raise forms.ValidationError("در متن گزارش فقط از {name}، {klass}، {start}، {end} و {summary} استفاده کنید.")
        if "{summary}" not in template:
            raise forms.ValidationError("متن گزارش باید {summary} را داشته باشد؛ خلاصهٔ کارنامه همان است.")
        return template


class PrincipalReportForm(forms.ModelForm):
    class Meta:
        model = SMSSettings
        fields = ["send_principal_report", "principal_mobile"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["principal_mobile"].max_length = 20
        self.fields["principal_mobile"].widget.attrs.update({"dir": "ltr", "maxlength": 20, "placeholder": "09121234567"})

    def clean_principal_mobile(self):
        raw = self.cleaned_data.get("principal_mobile", "")
        if not raw:
            return ""
        mobile = normalize_mobile(raw)
        if not mobile:
            raise forms.ValidationError("شماره موبایل معتبر نیست (مثال: 09121234567).")
        return mobile

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("send_principal_report") and not cleaned.get("principal_mobile"):
            self.add_error("principal_mobile", "برای ارسال گزارش، شمارهٔ مدیر را وارد کنید.")
        return cleaned


class StudentNoteForm(_JalaliDateMixin, forms.ModelForm):
    class Meta:
        model = StudentNote
        fields = ["student", "date", "text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3, "placeholder": "مثلاً: در زنگ تفریح با هم‌کلاسی درگیر شد."})}

    def __init__(self, *args, school, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = today
        self.fields["date"] = _date_field(today)
        self.fields["student"] = _StudentChoiceField(
            label="دانش‌آموز", empty_label="انتخاب دانش‌آموز",
            queryset=Student.objects.filter(school=school, is_active=True).select_related("school_class"),
        )

    def clean_date(self):
        day = super().clean_date()
        if day > self.today:
            raise forms.ValidationError("برای روزهای آینده نمی‌توان یادداشت ثبت کرد.")
        return day

    def clean_text(self):
        text = self.cleaned_data["text"].strip()
        if not text:
            raise forms.ValidationError("متن یادداشت را بنویسید.")
        return text


class AccountingEntryForm(_JalaliDateMixin, forms.ModelForm):
    send_receipt = forms.BooleanField(
        label="ارسال پیامک رسید به ولی", required=False,
        help_text="فقط برای «دریافتی» که دانش‌آموز دارد؛ مبلغ و ماندهٔ بدهی برای ولی پیامک می‌شود.",
    )

    class Meta:
        model = AccountingEntry
        fields = ["kind", "title", "amount", "date", "category", "student"]

    def __init__(self, *args, school, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.school = school
        self.fields["amount"] = _money_field()
        self.fields["date"] = _date_field(today)
        self.fields["student"] = _StudentChoiceField(
            label="دانش‌آموز (برای شهریه و بدهی)", required=False, empty_label="بدون دانش‌آموز",
            queryset=Student.objects.filter(school=school).select_related("school_class"),
        )
        self.fields["send_receipt"].initial = SMSSettings.get(school).send_on_payment
        # No empty "---------" choice: most entries are income, so it is the starting value.
        self.fields["kind"].choices = AccountingEntry.KIND_CHOICES
        self.fields["kind"].initial = self.initial.get("kind", AccountingEntry.INCOME)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == AccountingEntry.CHARGE and not cleaned.get("student"):
            self.add_error("student", "برای ثبت بدهی، دانش‌آموز را انتخاب کنید.")
        return cleaned


class AccountingBulkChargeForm(_JalaliDateMixin, forms.Form):
    title = forms.CharField(label="عنوان", max_length=150, widget=forms.TextInput(attrs={"placeholder": "مثلاً: شهریهٔ مهر"}))
    classes = forms.ModelMultipleChoiceField(
        label="کلاس‌ها", queryset=SchoolClass.objects.none(), widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, school, today, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"] = _money_field()
        self.fields["date"] = _date_field(today)
        self.fields["classes"].queryset = SchoolClass.objects.filter(school=school)
        self.order_fields(["title", "amount", "date", "classes"])


class AccountingDebtSMSForm(forms.Form):
    """Classes whose debtors' families get a debt reminder."""

    classes = forms.ModelMultipleChoiceField(
        label="کلاس‌ها", queryset=SchoolClass.objects.none(), widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["classes"].queryset = SchoolClass.objects.filter(school=school)


DEBT_PLACEHOLDERS = ("name", "klass", "amount")
PAYMENT_PLACEHOLDERS = ("name", "klass", "amount", "title", "balance", "date")


class AccountingSMSForm(forms.ModelForm):
    """Texts the accounting page sends to families: debt reminders and payment receipts."""

    class Meta:
        model = SMSSettings
        fields = ["debt_template", "payment_template", "send_on_payment"]
        widgets = {
            "debt_template": forms.Textarea(attrs={"rows": 3}),
            "payment_template": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "debt_template": "متغیرها: {name} نام دانش‌آموز، {klass} کلاس، {amount} مبلغ بدهی.",
            "payment_template": "متغیرها: {name}، {klass}، {amount} مبلغ پرداخت، {title} عنوان، {balance} ماندهٔ بدهی، {date} تاریخ.",
            "send_on_payment": "گزینهٔ «ارسال پیامک رسید به ولی» در فرم ثبت، از قبل تیک‌خورده باشد.",
        }

    def clean_debt_template(self):
        template = self.cleaned_data["debt_template"]
        if unknown_placeholders(template, DEBT_PLACEHOLDERS):
            raise forms.ValidationError("در متن بدهی فقط از {name}، {klass} و {amount} استفاده کنید.")
        return template

    def clean_payment_template(self):
        template = self.cleaned_data["payment_template"]
        if unknown_placeholders(template, PAYMENT_PLACEHOLDERS):
            raise forms.ValidationError("در متن رسید فقط از {name}، {klass}، {amount}، {title}، {balance} و {date} استفاده کنید.")
        return template


class AccountingNoteForm(forms.ModelForm):
    class Meta:
        model = AccountingNote
        fields = ["text"]
        widgets = {"text": forms.TextInput(attrs={"placeholder": "مثلاً: با ولی تماس گرفته شد و تا پایان ماه پرداخت می‌کند."})}


class SchoolAccessForm(forms.Form):
    """Platform admin sets a school's last day of access (Jalali), or removes the limit."""

    access_until = forms.CharField(
        label="پایان اشتراک (شمسی)", max_length=20, required=False,
        widget=forms.TextInput(attrs={"dir": "ltr", "placeholder": "1405/09/30"}),
        help_text="خالی بگذارید تا مدرسه بدون محدودیت زمانی کار کند.",
    )

    def clean_access_until(self):
        text = (self.cleaned_data.get("access_until") or "").strip()
        if not text:
            return None
        value = parse_jalali(text)
        if value is None:
            raise forms.ValidationError("تاریخ را به شکل ۱۴۰۵/۰۹/۳۰ وارد کنید.")
        return value


class PlanForm(forms.ModelForm):
    period_starts_on = forms.CharField(label="آغاز بازه (شمسی)", max_length=20, required=False)
    period_ends_on = forms.CharField(
        label="پایان بازه (شمسی)", max_length=20, required=False,
        help_text="هر دو تاریخ را برای پلن با بازهٔ ثابت پر کنید، یا هر دو را خالی بگذارید.",
    )

    class Meta:
        model = Plan
        fields = ["name", "duration_days", "period_starts_on", "period_ends_on",
                  "price", "original_price", "description", "order", "is_active"]
        widgets = {
            "price": forms.NumberInput(attrs={"dir": "ltr", "min": "0", "step": "1000"}),
            "original_price": forms.NumberInput(attrs={"dir": "ltr", "min": "0", "step": "1000"}),
            "duration_days": forms.NumberInput(attrs={"dir": "ltr", "min": "1"}),
            "order": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["duration_days"].required = False
        for key in ("period_starts_on", "period_ends_on"):
            self.fields[key].widget.attrs.update({"dir": "ltr", "placeholder": "1405/10/01"})
            if self.initial.get(key):
                self.initial[key] = jalali(self.initial[key])

    def clean(self):
        cleaned = super().clean()
        start_key, end_key = "period_starts_on", "period_ends_on"
        if start_key in cleaned and end_key in cleaned:
            raw_start, raw_end = cleaned[start_key].strip(), cleaned[end_key].strip()
            start = parse_jalali(raw_start) if raw_start else None
            end = parse_jalali(raw_end) if raw_end else None
            cleaned[start_key], cleaned[end_key] = start, end
            if (raw_start or raw_end) and (not start or not end):
                self.add_error(None, "برای بازهٔ ثابت هر دو تاریخ را به‌شکل ۱۴۰۵/۱۰/۰۱ وارد کنید.")
            elif start and end:
                days = (end - start).days + 1
                if not 1 <= days <= 3650:
                    self.add_error(end_key, "پایان بازه باید پس از آغاز یا همان روز باشد و بازه حداکثر ۳۶۵۰ روز باشد.")
                else:
                    cleaned["duration_days"] = days
            elif "duration_days" in cleaned and not cleaned["duration_days"]:
                self.add_error("duration_days", "مدت پلن باید دست‌کم یک روز باشد.")
        price, original = cleaned.get("price"), cleaned.get("original_price")
        if original is not None and price is not None and original <= price:
            self.add_error("original_price", "قیمت قبل از تخفیف باید از قیمت پلن بیشتر باشد؛ یا خالی بگذارید.")
        return cleaned


class SchoolProfileForm(forms.ModelForm):
    """What the platform admin controls for one school, including when its SMS messages go out."""

    send_on_absent = forms.BooleanField(label="ارسال پیامک برای غیبت", required=False)
    send_on_late = forms.BooleanField(label="ارسال پیامک برای تأخیر", required=False)

    class Meta:
        model = School
        fields = ["name", "uses_platform_sms", "sms_monthly_limit"]
        widgets = {"sms_monthly_limit": forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        rules = SMSSettings.get(self.instance)
        self.fields["send_on_absent"].initial = rules.send_on_absent
        self.fields["send_on_late"].initial = rules.send_on_late

    def save(self, commit=True):
        with transaction.atomic():
            school = super().save(commit)
            SMSSettings.objects.filter(school=school).update(
                send_on_absent=self.cleaned_data["send_on_absent"],
                send_on_late=self.cleaned_data["send_on_late"],
            )
        return school


class PlatformSettingsForm(forms.ModelForm):
    CARD_IMAGE_MAX_BYTES = 3 * 1024 * 1024
    # Magic bytes of the image formats browsers display everywhere.
    IMAGE_SIGNATURES = (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF8", "image/gif"),
    )

    card_image_file = forms.FileField(
        label="تصویر کارت بانکی", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/png,image/jpeg,image/webp,image/gif"}),
        help_text="PNG، JPG یا WEBP تا ۳ مگابایت. برای تغییر، تصویر تازه را انتخاب کنید.",
    )
    remove_card_image = forms.BooleanField(label="حذف تصویر فعلی", required=False)
    # Declared here (not from the model) so spaces and dashes pass before being stripped.
    card_number = forms.CharField(
        label="شماره کارت", max_length=30, required=False,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric", "placeholder": "6037 9900 0000 0000"}),
    )
    sheba = forms.CharField(
        label="شماره شبا (اختیاری)", max_length=40, required=False,
        widget=forms.TextInput(attrs={"dir": "ltr", "placeholder": "IR000000000000000000000000"}),
    )

    class Meta:
        model = PlatformSettings
        fields = [
            "card_number", "card_holder", "bank_name", "sheba", "payment_note", "support_phone",
            "trial_days", "expiry_warning_days", "registration_open", "alert_mobile",
            "sms_monthly_included", "sms_part_price", "sms_charge_minimum", "release_sms_enabled",
        ]
        widgets = {
            "sms_monthly_included": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
            "sms_part_price": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
            "sms_charge_minimum": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
            "support_phone": forms.TextInput(attrs={"dir": "ltr", "placeholder": "09121234567"}),
            "payment_note": forms.Textarea(attrs={"rows": 3}),
            "trial_days": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
            "expiry_warning_days": forms.NumberInput(attrs={"dir": "ltr", "min": "0"}),
        }
        help_texts = {
            "trial_days": "مدرسهٔ تازه از روز تأیید ثبت‌نام، این تعداد روز رایگان از سامانه استفاده می‌کند.",
            "alert_mobile": "اعلان‌های پنل مدیر سامانه به این شماره پیامک می‌شود. خالی یعنی خاموش.",
            "registration_open": "اگر خاموش باشد، فرم ثبت‌نام مدرسهٔ تازه بسته می‌شود.",
        }

    def clean_card_number(self):
        digits = re.sub(r"\D", "", to_en_digits(self.cleaned_data.get("card_number")))
        if digits and len(digits) != 16:
            raise forms.ValidationError("شماره کارت باید ۱۶ رقم باشد.")
        return digits

    def clean_sheba(self):
        value = re.sub(r"[\s-]", "", to_en_digits(self.cleaned_data.get("sheba"))).upper()
        if not value:
            return ""
        if not value.startswith("IR"):
            value = "IR" + value
        if not re.fullmatch(r"IR\d{24}", value):
            raise forms.ValidationError("شماره شبا باید IR و ۲۴ رقم باشد.")
        return value

    def clean_alert_mobile(self):
        raw = self.cleaned_data.get("alert_mobile")
        if not raw:
            return ""
        mobile = normalize_mobile(raw)
        if not mobile:
            raise forms.ValidationError("شمارهٔ موبایل معتبر نیست؛ نمونهٔ درست: 09123456789")
        return mobile

    def clean_support_phone(self):
        return to_en_digits(self.cleaned_data.get("support_phone")).strip()

    def clean_card_image_file(self):
        upload = self.cleaned_data.get("card_image_file")
        if not upload:
            return None
        if upload.size > self.CARD_IMAGE_MAX_BYTES:
            raise forms.ValidationError("حجم تصویر باید کمتر از ۳ مگابایت باشد.")
        data = upload.read()
        for signature, content_type in self.IMAGE_SIGNATURES:
            if data.startswith(signature):
                return data, content_type
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return data, "image/webp"
        raise forms.ValidationError("فایل انتخاب‌شده تصویر PNG، JPG، WEBP یا GIF نیست.")

    def save(self, commit=True):
        settings_obj = super().save(commit=False)
        image = self.cleaned_data.get("card_image_file")
        if image:
            settings_obj.card_image, settings_obj.card_image_type = image
            settings_obj.card_image_version += 1
        elif self.cleaned_data.get("remove_card_image"):
            settings_obj.card_image, settings_obj.card_image_type = None, ""
            settings_obj.card_image_version += 1
        if commit:
            settings_obj.save()
        return settings_obj


class GradeScoreEditForm(forms.ModelForm):
    class Meta:
        model = StudentGrade
        fields = ["score"]
        widgets = {"score": forms.NumberInput(attrs={"min": "0", "max": "20", "step": "0.25"})}


class ReportCardScoreEditForm(forms.ModelForm):
    class Meta:
        model = ReportCardItem
        fields = ["score"]
        widgets = {"score": forms.NumberInput(attrs={"min": "0", "max": "20", "step": "0.25"})}


class TeacherAccountForm(forms.Form):
    username = forms.CharField(label="نام کاربری", max_length=150)
    first_name = forms.CharField(label="نام", max_length=150)
    last_name = forms.CharField(label="نام خانوادگی", max_length=150)
    password1 = forms.CharField(
        label="رمز عبور",
        min_length=4,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        error_messages={"min_length": "رمز عبور باید حداقل ۴ نویسه باشد."},
        widget=forms.PasswordInput,
    )
    password2 = forms.CharField(
        label="تکرار رمز عبور",
        min_length=4,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        error_messages={"min_length": "رمز عبور باید حداقل ۴ نویسه باشد."},
        widget=forms.PasswordInput,
    )

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("این نام کاربری قبلاً استفاده شده است.")
        return username

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "تکرار رمز عبور با رمز عبور یکسان نیست.")
        return cleaned

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        user = get_user_model().objects.create_user(
            username=data["username"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            password=data["password1"],
        )
        return SchoolAccount.objects.create(
            user=user, school=self.school, role=SchoolAccount.TEACHER,
        )


class AccountCredentialsForm(forms.Form):
    current_password = forms.CharField(
        label="رمز عبور فعلی",
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput,
    )
    username = forms.CharField(
        label="نام کاربری جدید",
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "dir": "ltr"}),
        help_text="برای حفظ نام کاربری فعلی خالی بگذارید. نام کاربری فعلی برای حفظ امنیت نمایش داده نمی‌شود.",
    )
    password1 = forms.CharField(
        label="رمز عبور جدید",
        required=False,
        min_length=4,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        error_messages={"min_length": "رمز عبور باید حداقل ۴ نویسه باشد."},
        widget=forms.PasswordInput,
        help_text="اگر فقط نام کاربری را عوض می‌کنید، این دو فیلد را خالی بگذارید.",
    )
    password2 = forms.CharField(
        label="تکرار رمز عبور جدید",
        required=False,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput,
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_current_password(self):
        password = self.cleaned_data["current_password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("رمز عبور فعلی درست نیست.")
        return password

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        if not username:
            return self.user.get_username()
        if get_user_model().objects.filter(username__iexact=username).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("این نام کاربری قبلاً استفاده شده است.")
        return username

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 or password2:
            if password1 != password2:
                self.add_error("password2", "تکرار رمز عبور با رمز عبور یکسان نیست.")
            elif not password1 or len(password1) < 4:
                self.add_error("password1", "رمز عبور باید حداقل ۴ نویسه باشد.")
        return cleaned

    def save(self):
        self.user.username = self.cleaned_data["username"]
        password = self.cleaned_data.get("password1")
        if password:
            self.user.set_password(password)
        self.user.save()
        return self.user


class TeacherCredentialUpdateForm(forms.Form):
    username = forms.CharField(label="نام کاربری", max_length=150)
    password1 = forms.CharField(
        label="رمز عبور جدید",
        required=False,
        min_length=4,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        error_messages={"min_length": "رمز عبور باید حداقل ۴ نویسه باشد."},
        widget=forms.PasswordInput,
        help_text="برای نگه داشتن رمز فعلی خالی بگذارید.",
    )
    password2 = forms.CharField(
        label="تکرار رمز عبور جدید",
        required=False,
        strip=False, max_length=PASSWORD_MAX_LENGTH,
        widget=forms.PasswordInput,
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["username"].initial = user.get_username()

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=username).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("این نام کاربری قبلاً استفاده شده است.")
        return username

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 or password2:
            if password1 != password2:
                self.add_error("password2", "تکرار رمز عبور با رمز عبور یکسان نیست.")
            elif not password1 or len(password1) < 4:
                self.add_error("password1", "رمز عبور باید حداقل ۴ نویسه باشد.")
        return cleaned

    def save(self):
        self.user.username = self.cleaned_data["username"]
        password = self.cleaned_data.get("password1")
        if password:
            self.user.set_password(password)
        self.user.save()
        return self.user


class TeachingAssignmentForm(forms.ModelForm):
    class Meta:
        model = TeachingAssignment
        fields = ["school_account", "school_class", "subject"]
        labels = {
            "school_account": "دبیر",
            "school_class": "کلاس",
            "subject": "درس",
        }

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["school_account"].queryset = SchoolAccount.objects.filter(
            school=school, role=SchoolAccount.TEACHER, is_active=True, user__is_active=True,
        ).select_related("user")
        self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school)
        subjects = SchoolSubject.objects.filter(school=school)
        self.fields["subject"].queryset = subjects
        groups = {}
        for subject in subjects:
            groups.setdefault(subject.group_label, []).append((subject.pk, subject.name))
        self.fields["subject"].choices = [("", "---------"), *groups.items()]


class SchoolBellForm(forms.ModelForm):
    class Meta:
        model = SchoolBell
        fields = ["number", "start_time", "end_time"]
        widgets = {
            "number": forms.NumberInput(attrs={"min": 1, "max": 12, "dir": "ltr"}),
            "start_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "end_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
        }

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school
        self.instance.school = school

    def clean(self):
        cleaned = super().clean()
        others = SchoolBell.objects.filter(school=self.school).exclude(pk=self.instance.pk)
        number, start, end = cleaned.get("number"), cleaned.get("start_time"), cleaned.get("end_time")
        if number and others.filter(number=number).exists():
            self.add_error("number", "این شمارهٔ زنگ قبلاً ثبت شده است.")
        if start and end and start < end:
            clash = others.filter(start_time__lt=end, end_time__gt=start).first()
            if clash:
                self.add_error(None, f"این ساعت با {clash} ({clash.time_range}) تداخل دارد.")
        return cleaned


class SchoolSubjectForm(forms.ModelForm):
    class Meta:
        model = SchoolSubject
        fields = ["name", "grade", "major"]

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if SchoolSubject.objects.filter(school=self.school, name__iexact=name).exists():
            raise forms.ValidationError("این درس قبلاً در مدرسه ثبت شده است.")
        return name

    def save(self, commit=True):
        subject = super().save(commit=False)
        subject.school = self.school
        if commit:
            subject.save()
        return subject


class GradeAssessmentForm(forms.Form):
    title = forms.CharField(label="عنوان ارزیابی", max_length=120)

    def __init__(self, *args, students, **kwargs):
        super().__init__(*args, **kwargs)
        self.students = students
        for student in students:
            self.fields[f"score_{student.pk}"] = forms.DecimalField(
                label=student.full_name,
                min_value=0,
                max_value=20,
                max_digits=5,
                decimal_places=2,
                required=False,
                widget=forms.NumberInput(attrs={"min": "0", "max": "20", "step": "0.25"}),
            )

    def clean(self):
        cleaned = super().clean()
        score_fields = [f"score_{student.pk}" for student in self.students]
        if any(name in self.errors for name in score_fields):
            return cleaned
        if not any(cleaned.get(name) is not None for name in score_fields):
            raise forms.ValidationError("برای دست‌کم یک دانش‌آموز نمره وارد کنید.")
        return cleaned


class ReportCardPeriodForm(forms.Form):
    period = forms.ChoiceField(label="نوع کارنامه", choices=ReportCard.PERIOD_CHOICES)
    school_year = forms.TypedChoiceField(label="سال تحصیلی", coerce=int)
    month = forms.TypedChoiceField(
        label="ماه (برای کارنامهٔ ماهانه)", coerce=int,
        choices=[(m, JMONTHS[m - 1]) for m in SCHOOL_MONTHS],
    )

    def __init__(self, *args, today, **kwargs):
        super().__init__(*args, **kwargs)
        year = current_school_year(today)
        self.fields["school_year"].choices = [(y, f"{y}-{y + 1}") for y in range(year, year - 4, -1)]
        self.fields["period"].initial = ReportCard.MONTHLY
        self.fields["school_year"].initial = year
        self.fields["month"].initial = jdatetime.date.fromgregorian(date=today).month

    def period_values(self):
        """(period, school_year, month) from valid data, else the defaults (this month)."""
        if self.is_bound and self.is_valid():
            data = self.cleaned_data
        else:
            data = {name: field.initial for name, field in self.fields.items()}
        return data["period"], int(data["school_year"]), int(data["month"])


class ReportCardIssueForm(forms.Form):
    def __init__(self, *args, subject_scores, **kwargs):
        super().__init__(*args, **kwargs)
        self.subject_scores = subject_scores
        for index, (subject, score) in enumerate(subject_scores):
            self.fields[f"score_{index}"] = forms.DecimalField(
                label=f"{subject} (میانگین دبیران: {score})",
                min_value=0,
                max_value=20,
                max_digits=5,
                decimal_places=2,
                initial=score,
                widget=forms.NumberInput(attrs={"min": "0", "max": "20", "step": "0.25"}),
            )

    def clean(self):
        cleaned = super().clean()
        if self.is_bound and any(
            cleaned.get(f"score_{index}") is None
            for index in range(len(self.subject_scores))
        ):
            raise forms.ValidationError("برای هر درس نمرهٔ کارنامه را وارد کنید.")
        return cleaned
