import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils import timezone

from .fields import EncryptedCharField
from .subject_catalog import subject_sort_key
from .vocational_subjects import READY_MAJORS, SUBJECTS
from .utils import fa_number, jalali_month_key

SMS_GATEWAY_CHOICES = [
    ("kavenegar", "کاوه‌نگار"),
    ("smsir", "SMS.ir"),
    ("parsgreen", "پارس‌گرین"),
    ("custom", "سرویس دیگر (نشانی وب‌سرویس)"),
]
SMS_METHOD_CHOICES = [("GET", "GET"), ("POST", "POST (JSON)")]


def school_code():
    return uuid.uuid4().hex[:10].upper()


DEFAULT_SUPPORT_PHONE = "09116721342"
MAX_TOMAN = 1_000_000_000_000
MAX_SMS_TOMAN = 1_000_000_000


class School(models.Model):
    name = models.CharField("نام مدرسه", max_length=150)
    code = models.CharField("شناسه", max_length=10, unique=True, default=school_code, editable=False)
    is_active = models.BooleanField("فعال", default=True)
    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    APPROVAL_CHOICES = [(PENDING, "در انتظار تأیید"), (APPROVED, "تأییدشده"), (REJECTED, "ردشده")]
    # A school stays inactive until the platform admin approves its sign-up.
    approval_status = models.CharField("وضعیت ثبت‌نام", max_length=10, choices=APPROVAL_CHOICES, default=APPROVED)
    contact_mobile = models.CharField("موبایل مسئول ثبت‌نام", max_length=11, blank=True)
    majors = models.JSONField("رشته‌های مدرسه", default=list, blank=True)
    # Last day the school may use the panel; empty means no time limit.
    access_until = models.DateField("پایان اشتراک", null=True, blank=True)
    on_trial = models.BooleanField("دورهٔ رایگان", default=False)
    uses_platform_sms = models.BooleanField("استفاده از پنل پیامکی سامانه", default=False)
    sms_monthly_limit = models.PositiveIntegerField(
        "سقف پیامک ماهانه از پنل سامانه", null=True, blank=True, validators=[MaxValueValidator(1_000_000)],
        help_text="تعداد پیامکی که این مدرسه در هر ماه شمسی می‌تواند از پنل شما بفرستد. خالی یعنی بدون سقف.",
    )
    # Bought credit in toman; it never expires and is used after the monthly share runs out.
    sms_balance = models.PositiveBigIntegerField("شارژ اضافهٔ پیامک (تومان)", default=0)
    sms_included_month = models.CharField(max_length=7, blank=True)
    sms_included_spent = models.PositiveBigIntegerField(default=0)
    # Accounting is now part of every plan. This only keeps the date of past add-on purchases.
    accounting_until = models.DateField("پایان حسابداری", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    DISABLED, UNLIMITED, TRIAL, ACTIVE, EXPIRED = "disabled", "unlimited", "trial", "active", "expired"
    STATE_LABELS = {
        PENDING: "در انتظار تأیید",
        REJECTED: "ردشده",
        DISABLED: "غیرفعال",
        UNLIMITED: "نامحدود",
        TRIAL: "دورهٔ رایگان",
        ACTIVE: "اشتراک فعال",
        EXPIRED: "اشتراک تمام‌شده",
    }

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "مدرسه"
        verbose_name_plural = "مدارس"

    def __str__(self):
        return self.name

    def days_left(self, today=None):
        if self.access_until is None:
            return None
        return (self.access_until - (today or timezone.localdate())).days

    def is_expired(self, today=None):
        left = self.days_left(today)
        return left is not None and left < 0

    @property
    def is_approved(self):
        return self.approval_status == self.APPROVED

    def approve(self, trial_days, today=None):
        """Open the panel and its SMS credit; the free trial starts on the day of approval."""
        self.approval_status = self.APPROVED
        self.is_active = True
        self.on_trial = True
        self.uses_platform_sms = True
        # access_until is inclusive, so the approval day is day one.
        self.access_until = (today or timezone.localdate()) + timedelta(days=max(trial_days - 1, 0))

    @property
    def ready_majors(self):
        return [major for major in self.majors if major in READY_MAJORS]

    @property
    def majors_to_add(self):
        """Majors whose subjects the platform admin still has to enter by hand."""
        return [major for major in self.majors if major not in READY_MAJORS]

    def add_official_subjects(self, majors=READY_MAJORS):
        """Add the official subjects of these majors and return how many are new; nothing is removed."""
        if not majors:
            return 0
        added = 0
        for grade, groups in SUBJECTS.items():
            for group, names in groups.items():
                # A shared group is named after its majors, such as "حسابداری و فتوگرافیک".
                if group and not any(major in group for major in majors):
                    continue
                for order, name in enumerate(names):
                    _, created = self.subjects.update_or_create(
                        name=name, defaults={"grade": grade, "major": group, "order": order},
                    )
                    added += created
        return added

    def state(self, today=None):
        if not self.is_approved:
            return self.approval_status
        if not self.is_active:
            return self.DISABLED
        if self.access_until is None:
            return self.UNLIMITED
        if self.is_expired(today):
            return self.EXPIRED
        return self.TRIAL if self.on_trial else self.ACTIVE

    @property
    def state_label(self):
        return self.STATE_LABELS[self.state()]

    def extend_access(self, days, today=None):
        """Add paid days after the current end date (or from today once it has passed)."""
        if self.access_until is None:
            return
        today = today or timezone.localdate()
        self.access_until = max(self.access_until, today) + timedelta(days=days)
        self.on_trial = False

    def extend_accounting(self, days, today=None):
        today = today or timezone.localdate()
        self.accounting_until = max(self.accounting_until or today, today) + timedelta(days=days)

    @property
    def sms_included_spent_now(self):
        """Monthly share used so far; last month's spending does not count."""
        current = self.sms_included_month == jalali_month_key(timezone.localdate())
        return self.sms_included_spent if current else 0


class SchoolAccount(models.Model):
    MANAGER, DEPUTY, TEACHER = "manager", "deputy", "teacher"
    ROLE_CHOICES = [(MANAGER, "مدیر مدرسه"), (DEPUTY, "معاون"), (TEACHER, "دبیر")]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_account",
    )
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="accounts")
    is_active = models.BooleanField("حساب فعال", default=True)
    role = models.CharField("نقش", max_length=10, choices=ROLE_CHOICES, default=DEPUTY)
    feature_flags = models.JSONField("دسترسی‌های معاون", null=True, blank=True, default=None)
    # A teacher's mobile, for the school's announcements to its teachers.
    mobile = models.CharField("موبایل", max_length=11, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "حساب مدرسه"
        verbose_name_plural = "حساب‌های مدارس"

    def __str__(self):
        return f"{self.user.get_username()} — {self.school.name}"


class PlatformSettings(models.Model):
    """Site-wide settings the platform admin edits from the panel (a single row)."""

    trial_days = models.PositiveSmallIntegerField(
        "روزهای اشتراک رایگان مدرسهٔ تازه", default=7, validators=[MaxValueValidator(365)],
    )
    registration_open = models.BooleanField("ثبت‌نام مدرسهٔ تازه باز است", default=True)
    expiry_warning_days = models.PositiveSmallIntegerField(
        "هشدار به مدرسه چند روز قبل از پایان اشتراک", default=7, validators=[MaxValueValidator(365)],
    )
    card_number = models.CharField("شماره کارت", max_length=16, blank=True)
    card_holder = models.CharField("به نام", max_length=100, blank=True)
    bank_name = models.CharField("بانک", max_length=60, blank=True)
    sheba = models.CharField("شماره شبا", max_length=26, blank=True)
    card_image = models.BinaryField("تصویر کارت", null=True, blank=True, editable=True)
    card_image_type = models.CharField(max_length=30, blank=True)
    card_image_version = models.PositiveIntegerField(default=0)
    payment_note = models.TextField(
        "راهنمای پرداخت برای مدارس", blank=True, max_length=1000,
        default="مبلغ پلن را به کارت زیر واریز کنید و سپس دکمهٔ «واریز کردم» را بزنید. "
                "پس از بررسی و تأیید پرداخت، اشتراک مدرسه فعال می‌شود.",
    )
    support_phone = models.CharField("شماره پشتیبانی", max_length=20, blank=True, default=DEFAULT_SUPPORT_PHONE)
    alert_mobile = models.CharField("موبایل اعلان‌های مدیر سامانه", max_length=11, blank=True, default=DEFAULT_SUPPORT_PHONE)
    # The platform's own SMS panel, used by schools with School.uses_platform_sms.
    sms_gateway = models.CharField("سرویس‌دهنده پیامک", max_length=20, choices=SMS_GATEWAY_CHOICES, default="kavenegar")
    sms_api_key = EncryptedCharField("کلید API / توکن", max_length=600, blank=True)
    sms_line_number = models.CharField("شماره خط ارسال", max_length=30, blank=True)
    sms_api_url = models.CharField("نشانی وب‌سرویس (URL)", max_length=500, blank=True)
    sms_http_method = models.CharField("روش ارسال درخواست", max_length=4, choices=SMS_METHOD_CHOICES, default="GET")
    sms_credit_warning = models.PositiveBigIntegerField(
        "هشدار کم شدن اعتبار پنل", default=100000, validators=[MaxValueValidator(MAX_TOMAN)],
        help_text="وقتی اعتبار پنل از این مقدار کمتر شود، در پیشخوان هشدار می‌بینید. فعلاً فقط برای پارس‌گرین.",
    )
    sms_monthly_included = models.PositiveIntegerField(
        "شارژ پیامک ماهانهٔ همراه اشتراک (تومان)", default=50000, validators=[MaxValueValidator(MAX_SMS_TOMAN)],
        help_text="در هر ماه شمسی به هر مدرسه داده می‌شود و باقی‌ماندهٔ آن به ماه بعد نمی‌رود.",
    )
    sms_part_price = models.PositiveIntegerField(
        "قیمت هر بخش پیامک (تومان)", default=205, validators=[MaxValueValidator(1_000_000)],
        help_text="پیامک فارسی تا ۷۰ نویسه یک بخش است و پیامک بلندتر چند بخش حساب می‌شود.",
    )
    sms_charge_minimum = models.PositiveIntegerField(
        "کمترین مبلغ شارژ پیامک (تومان)", default=50000, validators=[MaxValueValidator(MAX_SMS_TOMAN)],
    )
    release_sms_enabled = models.BooleanField(
        "پیامک خبر نسخهٔ تازه به مدیر مدرسه‌ها", default=True,
        help_text="بعد از به‌روزرسانی سرور، خلاصهٔ تغییرات نسخهٔ تازه یک بار به موبایل مدیر هر مدرسه پیامک می‌شود.",
    )
    # The last version whose news went out, so each version is announced once.
    announced_version = models.CharField(max_length=20, blank=True)
    # Unused since accounting joined every plan; kept so past settings are not lost.
    accounting_price = models.PositiveBigIntegerField("قیمت سالانهٔ حسابداری (تومان)", default=700000)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "تنظیمات سامانه"
        verbose_name_plural = "تنظیمات سامانه"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Plan(models.Model):
    name = models.CharField("نام پلن", max_length=60)
    duration_days = models.PositiveIntegerField("مدت (روز)", validators=[MaxValueValidator(3650)])
    period_starts_on = models.DateField("آغاز بازهٔ ثابت", null=True, blank=True)
    period_ends_on = models.DateField("پایان بازهٔ ثابت", null=True, blank=True)
    price = models.PositiveBigIntegerField("قیمت (تومان)", validators=[MaxValueValidator(MAX_TOMAN)])
    original_price = models.PositiveBigIntegerField(
        "قیمت قبل از تخفیف (تومان)", null=True, blank=True, validators=[MaxValueValidator(MAX_TOMAN)],
        help_text="اگر پر شود، روی کارت پلن خط می‌خورد و درصد تخفیف نمایش داده می‌شود.",
    )
    description = models.CharField("توضیح کوتاه", max_length=200, blank=True)
    is_active = models.BooleanField("نمایش به مدارس", default=True)
    order = models.PositiveSmallIntegerField("ترتیب نمایش", default=0, validators=[MaxValueValidator(9999)])

    class Meta:
        ordering = ["order", "duration_days", "pk"]
        verbose_name = "پلن اشتراک"
        verbose_name_plural = "پلن‌های اشتراک"

    def __str__(self):
        return self.name

    @classmethod
    def publicly_listed(cls, today=None):
        today = today or timezone.localdate()
        return cls.objects.filter(is_active=True).filter(
            models.Q(period_ends_on__isnull=True) | models.Q(period_ends_on__gte=today),
        )

    @classmethod
    def available_for_purchase(cls, school, today=None):
        today = today or timezone.localdate()
        eligible = cls.publicly_listed(today)
        fixed = models.Q(period_starts_on__lte=today)
        if school.access_until is None:
            return eligible.filter(period_starts_on__isnull=True)
        return eligible.filter(
            models.Q(period_starts_on__isnull=True) | (fixed & models.Q(period_ends_on__gt=school.access_until)),
        )

    @property
    def opens_later(self):
        return bool(self.period_starts_on and self.period_starts_on > timezone.localdate())

    @property
    def discount_percent(self):
        if self.original_price and self.original_price > self.price:
            return round((self.original_price - self.price) * 100 / self.original_price)
        return 0


class PaymentRequest(models.Model):
    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    STATUS_CHOICES = [(PENDING, "در انتظار تأیید"), (APPROVED, "تأییدشده"), (REJECTED, "ردشده")]
    PLAN, SMS_CHARGE, ACCOUNTING = "plan", "sms", "accounting"
    KIND_CHOICES = [(PLAN, "اشتراک"), (SMS_CHARGE, "شارژ پیامک"), (ACCOUNTING, "حسابداری")]

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="payment_requests")
    kind = models.CharField("نوع", max_length=10, choices=KIND_CHOICES, default=PLAN)
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.SET_NULL, related_name="payment_requests")
    # Snapshot of the plan at request time, so later price edits don't change history.
    plan_name = models.CharField("پلن", max_length=60)
    duration_days = models.PositiveIntegerField("مدت (روز)")
    period_starts_on = models.DateField("آغاز بازهٔ خریداری‌شده", null=True, blank=True)
    period_ends_on = models.DateField("پایان بازهٔ خریداری‌شده", null=True, blank=True)
    amount = models.PositiveBigIntegerField("مبلغ (تومان)")
    reference = models.CharField("کد پیگیری یا ۴ رقم آخر کارت", max_length=60, blank=True)
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES, default=PENDING)
    review_note = models.CharField("توضیح مدیر سامانه", max_length=200, blank=True)
    access_until = models.DateField("اشتراک تا", null=True, blank=True)
    created_at = models.DateTimeField("زمان درخواست", auto_now_add=True)
    reviewed_at = models.DateTimeField("زمان بررسی", null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="reviewed_payments",
    )

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "درخواست پرداخت"
        verbose_name_plural = "درخواست‌های پرداخت"

    def __str__(self):
        return f"{self.school} — {self.plan_name} — {self.get_status_display()}"

    def apply_to(self, school, today=None):
        """Give the school what this approved payment bought, on a row the caller has locked."""
        if self.kind == self.SMS_CHARGE:
            school.sms_balance += self.amount
            school.save(update_fields=["sms_balance"])
        elif self.kind == self.ACCOUNTING:
            school.extend_accounting(self.duration_days)
            school.save(update_fields=["accounting_until"])
            self.access_until = school.accounting_until
        elif self.period_ends_on:
            today = today or timezone.localdate()
            if not self.period_starts_on or not self.period_starts_on <= today <= self.period_ends_on:
                raise ValidationError("این پرداخت خارج از بازهٔ اشتراک است. پیش از رد درخواست، وضعیت واریز را بررسی کنید.")
            if school.access_until is None or school.access_until >= self.period_ends_on:
                raise ValidationError("اشتراک فعلی مدرسه تا پایان این بازه معتبر است. پیش از رد درخواست، وضعیت واریز را بررسی کنید.")
            school.access_until = self.period_ends_on
            school.on_trial = False
            school.save(update_fields=["access_until", "on_trial"])
            self.access_until = school.access_until
        else:
            school.extend_access(self.duration_days)
            school.save(update_fields=["access_until", "on_trial"])
            self.access_until = school.access_until


class SchoolClass(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="classes")
    name = models.CharField("نام کلاس", max_length=60)
    order = models.PositiveIntegerField("ترتیب", default=0, validators=[MaxValueValidator(9999)])

    class Meta:
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="uniq_class_name_per_school"),
        ]
        verbose_name = "کلاس"
        verbose_name_plural = "کلاس‌ها"

    def __str__(self):
        return self.name


class SchoolSubject(models.Model):
    GRADE_CHOICES = [("10", "پایه دهم"), ("11", "پایه یازدهم"), ("12", "پایه دوازدهم")]
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="subjects")
    name = models.CharField("نام درس", max_length=100)
    grade = models.CharField("پایه", max_length=2, choices=GRADE_CHOICES, blank=True)
    major = models.CharField("رشته", max_length=60, blank=True, help_text="برای درس عمومی خالی بگذارید.")
    order = models.PositiveSmallIntegerField("ترتیب", default=0)

    class Meta:
        ordering = ["grade", "major", "order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="uniq_subject_name_per_school"),
        ]
        verbose_name = "درس"
        verbose_name_plural = "درس‌ها"

    def __str__(self):
        return self.name

    @property
    def group_label(self):
        if not self.grade:
            return "سایر درس‌ها"
        return f"{self.get_grade_display()}، {self.major or 'درس‌های عمومی'}"


class TeachingAssignment(models.Model):
    school_account = models.ForeignKey(
        SchoolAccount, on_delete=models.CASCADE, related_name="teaching_assignments",
    )
    school_class = models.ForeignKey(
        SchoolClass, on_delete=models.CASCADE, related_name="teaching_assignments",
    )
    subject = models.ForeignKey(
        SchoolSubject, on_delete=models.CASCADE, related_name="teaching_assignments",
        verbose_name="درس",
    )

    class Meta:
        ordering = ["school_class__order", "school_class__name", "subject"]
        constraints = [
            models.UniqueConstraint(
                fields=["school_account", "school_class", "subject"],
                name="uniq_teacher_class_subject",
            ),
        ]
        verbose_name = "تخصیص درس"
        verbose_name_plural = "تخصیص درس‌ها"

    def clean(self):
        if self.school_account_id and self.school_class_id:
            account = self.school_account
            if account.school_id != self.school_class.school_id:
                raise ValidationError("دبیر و کلاس باید متعلق به یک مدرسه باشند.")
            if account.role != SchoolAccount.TEACHER:
                raise ValidationError({"school_account": "تخصیص درس فقط برای حساب دبیر مجاز است."})
            if account.school_id != self.subject.school_id:
                raise ValidationError({"subject": "درس باید متعلق به همین مدرسه باشد."})

    def __str__(self):
        return f"{self.school_class} — {self.subject} — {self.school_account.user}"


class SchoolBell(models.Model):
    """One period of the school day, such as bell 2 from 09:30 to 10:45."""

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="bells")
    number = models.PositiveSmallIntegerField(
        "شمارهٔ زنگ", validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    start_time = models.TimeField("شروع")
    end_time = models.TimeField("پایان")

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["school", "number"], name="uniq_bell_number_per_school")]
        verbose_name = "زنگ"
        verbose_name_plural = "زنگ‌ها"

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "پایان زنگ باید بعد از شروع آن باشد."})

    def __str__(self):
        return f"زنگ {fa_number(self.number)}"

    @property
    def time_range(self):
        return fa_number(f"{self.start_time:%H:%M} تا {self.end_time:%H:%M}")


# The Iranian week; Friday has no lessons.
WEEKDAY_CHOICES = [(0, "شنبه"), (1, "یکشنبه"), (2, "دوشنبه"), (3, "سه‌شنبه"), (4, "چهارشنبه"), (5, "پنجشنبه")]


def weekday_index(day):
    """A date's place in the Iranian week: Saturday is 0 and Friday is 6."""
    return (day.weekday() + 2) % 7


class TimetableSlot(models.Model):
    """A lesson in the weekly timetable: which assignment a class has in a bell on a weekday."""

    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.CASCADE, related_name="slots")
    bell = models.ForeignKey(SchoolBell, on_delete=models.CASCADE, related_name="slots")
    weekday = models.PositiveSmallIntegerField("روز هفته", choices=WEEKDAY_CHOICES)
    # Copied from the assignment so the database itself refuses double bookings.
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="timetable_slots")
    teacher = models.ForeignKey(SchoolAccount, on_delete=models.CASCADE, related_name="timetable_slots")

    class Meta:
        ordering = ["weekday", "bell__number"]
        constraints = [
            models.UniqueConstraint(fields=["school_class", "weekday", "bell"], name="uniq_class_weekday_bell"),
            models.UniqueConstraint(fields=["teacher", "weekday", "bell"], name="uniq_teacher_weekday_bell"),
        ]
        verbose_name = "زنگ برنامهٔ هفتگی"
        verbose_name_plural = "برنامهٔ هفتگی"

    def save(self, *args, **kwargs):
        self.school_class_id = self.assignment.school_class_id
        self.teacher_id = self.assignment.school_account_id
        super().save(*args, **kwargs)


class Student(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="students")
    first_name = models.CharField("نام", max_length=80)
    last_name = models.CharField("نام خانوادگی", max_length=80)
    school_class = models.ForeignKey(SchoolClass, verbose_name="کلاس", on_delete=models.PROTECT, related_name="students")
    parent_mobile = models.CharField("موبایل ولی", max_length=11, blank=True)
    is_active = models.BooleanField("فعال", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.school_class_id and self.school_id and self.school_class.school_id != self.school_id:
            raise ValidationError({"school_class": "کلاس باید متعلق به همین مدرسه باشد."})

    class Meta:
        ordering = ["school_class__order", "school_class__name", "last_name", "first_name"]
        verbose_name = "دانش‌آموز"
        verbose_name_plural = "دانش‌آموزان"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return self.full_name


class AttendanceSubmission(models.Model):
    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    STATUS_CHOICES = [
        (PENDING, "در انتظار تأیید"),
        (APPROVED, "تأییدشده"),
        (REJECTED, "نیازمند اصلاح"),
    ]
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="attendance_submissions")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="attendance_submissions")
    teacher = models.ForeignKey(SchoolAccount, on_delete=models.PROTECT, related_name="attendance_submissions")
    date = models.DateField("تاریخ")
    # Empty for a school that has not defined bells: one sheet per class and day.
    bell = models.ForeignKey(
        SchoolBell, verbose_name="زنگ", on_delete=models.PROTECT, null=True, blank=True,
        related_name="attendance_submissions",
    )
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES, default=PENDING)
    submitted_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="approved_attendance_submissions",
    )

    class Meta:
        ordering = ["-date", "-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["school", "school_class", "date"],
                condition=models.Q(bell__isnull=True),
                name="uniq_attendance_submission_per_class_day",
            ),
            models.UniqueConstraint(
                fields=["school", "school_class", "date", "bell"],
                condition=models.Q(bell__isnull=False),
                name="uniq_attendance_submission_per_class_bell",
            ),
        ]
        verbose_name = "برگه حضور و غیاب"
        verbose_name_plural = "برگه‌های حضور و غیاب"

    def clean(self):
        if self.school_class_id and self.school_id != self.school_class.school_id:
            raise ValidationError({"school_class": "کلاس باید متعلق به همین مدرسه باشد."})
        if self.teacher_id and self.school_id != self.teacher.school_id:
            raise ValidationError({"teacher": "دبیر باید متعلق به همین مدرسه باشد."})
        if self.bell_id and self.school_id != self.bell.school_id:
            raise ValidationError({"bell": "زنگ باید متعلق به همین مدرسه باشد."})
        # A deputy's own sheet for a bell is stored approved; only teachers wait for approval.
        if self.teacher_id and self.teacher.role != SchoolAccount.TEACHER and self.status != self.APPROVED:
            raise ValidationError({"teacher": "ثبت‌کننده باید حساب دبیر باشد."})


class Attendance(models.Model):
    ABSENT, LATE = "absent", "late"
    STATUS_CHOICES = [(ABSENT, "غایب"), (LATE, "تأخیر")]
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="attendance_records")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="records")
    submission = models.ForeignKey(
        AttendanceSubmission, on_delete=models.SET_NULL, null=True, blank=True, related_name="records",
    )
    approved = models.BooleanField("تأییدشده", default=True)
    date = models.DateField("تاریخ")
    bell = models.ForeignKey(
        SchoolBell, verbose_name="زنگ", on_delete=models.PROTECT, null=True, blank=True, related_name="records",
    )
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES)
    note = models.CharField("توضیح", max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "bell__number", "student"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "date"], condition=models.Q(bell__isnull=True), name="uniq_student_date",
            ),
            models.UniqueConstraint(
                fields=["student", "date", "bell"], condition=models.Q(bell__isnull=False), name="uniq_student_date_bell",
            ),
        ]
        verbose_name = "غیبت/تأخیر"
        verbose_name_plural = "غیبت‌ها و تأخیرها"

    def clean(self):
        if self.student_id and self.school_id and self.student.school_id != self.school_id:
            raise ValidationError({"student": "دانش‌آموز باید متعلق به همین مدرسه باشد."})
        if self.submission_id and (
            self.submission.school_id != self.school_id
            or self.submission.school_class_id != self.student.school_class_id
        ):
            raise ValidationError({"submission": "برگه حضور و غیاب باید متعلق به همین کلاس و مدرسه باشد."})


class StudentExit(models.Model):
    """A student leaving school before the day ends, such as at 11 for a doctor's visit."""

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="student_exits")
    student = models.ForeignKey(Student, verbose_name="دانش‌آموز", on_delete=models.CASCADE, related_name="exits")
    date = models.DateField("تاریخ")
    time = models.TimeField("ساعت خروج")
    reason = models.CharField("علت خروج", max_length=100)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-time", "-pk"]
        # A double-clicked form must not text the parent twice.
        constraints = [models.UniqueConstraint(fields=["student", "date", "time"], name="uniq_student_exit_time")]
        verbose_name = "خروج از مدرسه"
        verbose_name_plural = "خروج‌ها از مدرسه"

    def clean(self):
        if self.student_id and self.school_id and self.student.school_id != self.school_id:
            raise ValidationError({"student": "دانش‌آموز باید متعلق به همین مدرسه باشد."})


class AccessRequest(models.Model):
    """A teacher asking the deputy to open a class outside the teacher's own bells, for one hour."""

    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    STATUS_CHOICES = [(PENDING, "منتظر تأیید"), (APPROVED, "تأییدشده"), (REJECTED, "ردشده")]

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="access_requests")
    teacher = models.ForeignKey(SchoolAccount, on_delete=models.CASCADE, related_name="access_requests")
    school_class = models.ForeignKey(SchoolClass, verbose_name="کلاس", on_delete=models.CASCADE, related_name="access_requests")
    reason = models.CharField("علت", max_length=300)
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "درخواست اجازهٔ دبیر"
        verbose_name_plural = "درخواست‌های اجازهٔ دبیران"

    def clean(self):
        if self.teacher_id and self.school_id and self.teacher.school_id != self.school_id:
            raise ValidationError({"teacher": "دبیر باید متعلق به همین مدرسه باشد."})

    @property
    def is_active(self):
        return self.status == self.APPROVED and self.expires_at and self.expires_at > timezone.now()


class StudentNote(models.Model):
    """The deputy's private note about a student, such as breaking a school rule. Parents are not told."""

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="student_notes")
    student = models.ForeignKey(Student, verbose_name="دانش‌آموز", on_delete=models.CASCADE, related_name="notes")
    date = models.DateField("تاریخ")
    text = models.TextField("یادداشت", max_length=1000)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "یادداشت دانش‌آموز"
        verbose_name_plural = "یادداشت‌های دانش‌آموزان"

    def clean(self):
        if self.student_id and self.school_id and self.student.school_id != self.school_id:
            raise ValidationError({"student": "دانش‌آموز باید متعلق به همین مدرسه باشد."})


class ProgressReport(models.Model):
    """A two-week summary for every student's parent, texted only after the deputy approves it."""

    PENDING, SENT, SKIPPED = "pending", "sent", "skipped"
    STATUS_CHOICES = [(PENDING, "منتظر تأیید"), (SENT, "ارسال‌شده"), (SKIPPED, "ارسال‌نشده")]

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="progress_reports")
    start_date = models.DateField("از تاریخ")
    end_date = models.DateField("تا تاریخ")
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-start_date"]
        constraints = [models.UniqueConstraint(fields=["school", "start_date"], name="uniq_progress_report_period")]
        verbose_name = "گزارش دوهفته‌ای"
        verbose_name_plural = "گزارش‌های دوهفته‌ای"


class GradeAssessment(models.Model):
    assignment = models.ForeignKey(
        TeachingAssignment, on_delete=models.CASCADE, related_name="assessments",
    )
    title = models.CharField("عنوان ارزیابی", max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "title"]
        verbose_name = "ارزیابی"
        verbose_name_plural = "ارزیابی‌ها"


class StudentGrade(models.Model):
    assessment = models.ForeignKey(
        GradeAssessment, on_delete=models.CASCADE, related_name="grades",
    )
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="grades")
    score = models.DecimalField(
        "نمره از ۲۰", max_digits=5, decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(20)],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["student__last_name", "student__first_name"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "student"], name="uniq_student_grade_per_assessment"),
        ]
        verbose_name = "نمره"
        verbose_name_plural = "نمره‌ها"

    def clean(self):
        if self.assessment_id and self.student_id:
            assignment = self.assessment.assignment
            if (
                assignment.school_class_id != self.student.school_class_id
                or assignment.school_account.school_id != self.student.school_id
            ):
                raise ValidationError({"student": "دانش‌آموز باید متعلق به کلاس همین درس باشد."})


class ReportCard(models.Model):
    MONTHLY, TERM1, TERM2 = "monthly", "term1", "term2"
    PERIOD_CHOICES = [(MONTHLY, "ماهانه"), (TERM1, "نوبت اول"), (TERM2, "نوبت دوم")]
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="report_cards")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="report_cards")
    title = models.CharField("عنوان کارنامه", max_length=120)
    period = models.CharField("نوع کارنامه", max_length=10, choices=PERIOD_CHOICES, blank=True)
    period_label = models.CharField("ماه یا نوبت", max_length=60, blank=True)
    overall_average = models.DecimalField("میانگین کل", max_digits=5, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="created_report_cards",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "student__last_name"]
        verbose_name = "کارنامه"
        verbose_name_plural = "کارنامه‌ها"

    def clean(self):
        if self.student_id and self.school_id != self.student.school_id:
            raise ValidationError({"student": "دانش‌آموز باید متعلق به همین مدرسه باشد."})

    @property
    def issued_on(self):
        return timezone.localtime(self.created_at).date()

    def grade_table(self):
        """(number of grade columns, [(item, grades padded to that width)]) for printing."""
        items = sorted(self.items.all(), key=lambda item: subject_sort_key(item.subject))
        width = max((len(item.grades) for item in items), default=0)
        return width, [(item, item.grades + [""] * (width - len(item.grades))) for item in items]


class ReportCardItem(models.Model):
    report_card = models.ForeignKey(ReportCard, on_delete=models.CASCADE, related_name="items")
    subject = models.CharField("درس", max_length=100)
    # Snapshot of the individual grades (as text) the average was computed from.
    grades = models.JSONField("نمره‌ها", default=list, blank=True)
    calculated_score = models.DecimalField("میانگین دبیران", max_digits=5, decimal_places=2)
    score = models.DecimalField(
        "نمره کارنامه", max_digits=5, decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(20)],
    )

    class Meta:
        ordering = ["subject"]
        constraints = [
            models.UniqueConstraint(fields=["report_card", "subject"], name="uniq_report_card_subject"),
        ]

    def __str__(self):
        # No score here: Django admin's delete pages list related objects by this text.
        return self.subject


class Announcement(models.Model):
    PARENTS, TEACHERS = "parents", "teachers"
    AUDIENCE_CHOICES = [(PARENTS, "والدین"), (TEACHERS, "دبیران")]

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="announcements")
    audience = models.CharField("گیرندگان", max_length=10, choices=AUDIENCE_CHOICES, default=PARENTS)
    text = models.TextField("متن پیام", max_length=1000)
    classes = models.ManyToManyField(SchoolClass, blank=True, verbose_name="کلاس‌ها")
    # Chosen teachers; empty with the teachers audience means all of them.
    teachers = models.ManyToManyField(
        SchoolAccount, blank=True, verbose_name="دبیران", related_name="announcements_received",
    )
    recipients = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.pk and self.classes.exclude(school_id=self.school_id).exists():
            raise ValidationError({"classes": "کلاس‌ها باید متعلق به همین مدرسه باشند."})
        if self.pk and self.teachers.exclude(school_id=self.school_id).exists():
            raise ValidationError({"teachers": "دبیران باید متعلق به همین مدرسه باشند."})


class SMSLog(models.Model):
    KIND_CHOICES = [
        ("absent", "غیبت"),
        ("late", "تأخیر"),
        ("announcement", "اطلاع‌رسانی"),
        ("test", "آزمایشی"),
        ("approval", "تأیید ثبت‌نام"),
        ("platform_alert", "اعلان مدیر سامانه"),
        ("exit", "خروج از مدرسه"),
        ("debt", "یادآوری بدهی"),
        ("payment", "رسید پرداخت"),
        ("principal_report", "گزارش روزانهٔ مدیر"),
        ("progress", "گزارش دوهفته‌ای"),
        ("release", "خبر نسخهٔ تازه"),
        ("teacher_announcement", "اطلاع‌رسانی دبیران"),
    ]
    STATUS_CHOICES = [
        ("simulated", "شبیه‌سازی"),
        ("sent", "تحویل سرویس پیامک شد"),
        ("failed", "ناموفق"),
        ("queued", "در صف ارسال"),
        ("sending", "در حال ارسال"),
    ]
    # Empty only for alerts to the platform admin, which belong to no school.
    school = models.ForeignKey(School, null=True, blank=True, on_delete=models.CASCADE, related_name="sms_logs")
    phone = models.CharField(max_length=11)
    message = models.TextField()
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    provider = models.CharField(max_length=20, blank=True)
    provider_ref = models.CharField(max_length=100, blank=True)
    error = models.TextField(blank=True)
    via_platform = models.BooleanField(default=False)
    # Toman charged to the school's monthly share and to its bought credit.
    cost_included = models.PositiveIntegerField(default=0)
    cost_extra = models.PositiveIntegerField(default=0)
    # The provider's own message for the platform admin; schools only see `error`.
    internal_error = models.TextField(blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    student = models.ForeignKey(Student, null=True, blank=True, on_delete=models.SET_NULL)
    # The teacher a teacher announcement went to.
    school_account = models.ForeignKey(
        SchoolAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs",
    )
    attendance = models.ForeignKey(Attendance, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs")
    announcement = models.ForeignKey(Announcement, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs")
    student_exit = models.ForeignKey(StudentExit, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs")
    accounting_entry = models.ForeignKey(
        "AccountingEntry", null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs",
    )
    progress_report = models.ForeignKey(
        ProgressReport, null=True, blank=True, on_delete=models.SET_NULL, related_name="sms_logs",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        for field in ("student", "school_account", "attendance", "announcement", "student_exit", "accounting_entry", "progress_report"):
            related = getattr(self, field, None)
            if related and related.school_id != self.school_id:
                raise ValidationError({field: "رکورد باید متعلق به همین مدرسه باشد."})


class AccountingEntry(models.Model):
    """One line of a school's books. A charge is what a student owes; income with a student pays it off."""

    INCOME, EXPENSE, CHARGE = "income", "expense", "charge"
    KIND_CHOICES = [(INCOME, "دریافتی"), (EXPENSE, "هزینه"), (CHARGE, "بدهی دانش‌آموز")]

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="accounting_entries")
    kind = models.CharField("نوع", max_length=10, choices=KIND_CHOICES)
    title = models.CharField("عنوان", max_length=150)
    amount = models.PositiveBigIntegerField("مبلغ (تومان)")
    date = models.DateField("تاریخ")
    category = models.CharField("دسته", max_length=60, blank=True)
    student = models.ForeignKey(
        Student, verbose_name="دانش‌آموز", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="accounting_entries",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "ثبت حسابداری"
        verbose_name_plural = "ثبت‌های حسابداری"

    def clean(self):
        if self.student_id and self.student.school_id != self.school_id:
            raise ValidationError({"student": "دانش‌آموز باید متعلق به همین مدرسه باشد."})


class AccountingNote(models.Model):
    """A follow-up with a student's family, such as a call about unpaid fees."""

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="accounting_notes")
    text = models.CharField("یادداشت پیگیری", max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "یادداشت پیگیری"
        verbose_name_plural = "یادداشت‌های پیگیری"


class SMSSettings(models.Model):
    school = models.OneToOneField(School, on_delete=models.CASCADE, related_name="sms_settings")
    absent_template = models.TextField(
        "متن پیامک غیبت", max_length=500,
        default="ولی گرامی، {name} دانش‌آموز کلاس {klass} در تاریخ {date} غایب بود.\nمعاونت مدرسه",
    )
    late_template = models.TextField(
        "متن پیامک تأخیر", max_length=500,
        default="ولی گرامی، {name} دانش‌آموز کلاس {klass} در تاریخ {date} با تأخیر به مدرسه آمد.\nمعاونت مدرسه",
    )
    exit_template = models.TextField(
        "متن پیامک خروج از مدرسه", max_length=500,
        default="ولی گرامی، {name} دانش‌آموز کلاس {klass} امروز ساعت {time} به علت {reason} از مدرسه خارج شد.\nمعاونت مدرسه",
    )
    debt_template = models.TextField(
        "متن پیامک یادآوری بدهی", max_length=500,
        default="ولی گرامی، بدهی {name} ({klass}) به مدرسه {amount} تومان است. لطفاً برای پرداخت اقدام کنید.\nمعاونت مدرسه",
    )
    payment_template = models.TextField(
        "متن پیامک رسید پرداخت", max_length=500,
        default="ولی گرامی، مبلغ {amount} تومان بابت «{title}» برای {name} دریافت شد. مانده بدهی: {balance} تومان.\nمعاونت مدرسه",
    )
    send_on_payment = models.BooleanField("پیامک رسید هنگام ثبت پرداخت دانش‌آموز", default=True)
    progress_template = models.TextField(
        "متن پیامک گزارش دوهفته‌ای", max_length=500,
        default="گزارش دو هفتهٔ {name} ({start} تا {end}):\n{summary}\nمعاونت مدرسه",
    )
    send_progress_report = models.BooleanField("آماده‌سازی گزارش دوهفته‌ای برای والدین", default=True)
    send_principal_report = models.BooleanField("ارسال گزارش روزانه برای مدیر", default=False)
    principal_mobile = models.CharField("موبایل مدیر مدرسه", max_length=11, blank=True)
    send_on_absent = models.BooleanField("ارسال پیامک برای غیبت", default=True)
    send_on_late = models.BooleanField("ارسال پیامک برای تأخیر", default=False)

    # Per-school SMS gateway. When disabled, the server-wide .env settings are used.
    KAVENEGAR, SMSIR, PARSGREEN, CUSTOM = "kavenegar", "smsir", "parsgreen", "custom"
    GATEWAY_CHOICES = SMS_GATEWAY_CHOICES
    METHOD_CHOICES = SMS_METHOD_CHOICES
    gateway_enabled = models.BooleanField("فعال‌سازی پنل پیامکی مدرسه", default=False)
    gateway = models.CharField("سرویس‌دهنده پیامک", max_length=20, choices=GATEWAY_CHOICES, default=KAVENEGAR)
    api_key = EncryptedCharField("کلید API / توکن", max_length=600, blank=True)
    line_number = models.CharField("شماره خط ارسال", max_length=30, blank=True)
    api_url = models.CharField("نشانی وب‌سرویس (URL)", max_length=500, blank=True)
    http_method = models.CharField("روش ارسال درخواست", max_length=4, choices=METHOD_CHOICES, default="GET")
    gateway_updated_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def get(cls, school):
        obj, _ = cls.objects.get_or_create(school=school)
        return obj


class SupportThread(models.Model):
    """One support conversation: a signed-in school user's, or a visitor's kept in their session."""

    OPEN, CLOSED = "open", "closed"
    STATUS_CHOICES = [(OPEN, "باز"), (CLOSED, "بسته")]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="support_threads",
    )
    school = models.ForeignKey(School, null=True, blank=True, on_delete=models.CASCADE, related_name="support_threads")
    guest_name = models.CharField("نام", max_length=80, blank=True)
    guest_mobile = models.CharField("موبایل", max_length=11, blank=True)
    status = models.CharField("وضعیت", max_length=10, choices=STATUS_CHOICES, default=OPEN)
    unread_by_staff = models.BooleanField(default=False)
    unread_by_user = models.BooleanField(default=False)
    last_message_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-last_message_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=models.Q(user__isnull=False), name="uniq_support_thread_per_user",
            ),
        ]
        verbose_name = "گفت‌وگوی پشتیبانی"
        verbose_name_plural = "گفت‌وگوهای پشتیبانی"

    def __str__(self):
        return self.title

    @property
    def title(self):
        if self.school_id:
            return self.school.name
        return self.guest_name or "بازدیدکننده"

    @property
    def sender_label(self):
        """Who is writing, without naming the school's account (see platform_admin)."""
        if self.user_id is None:
            return "بازدیدکنندهٔ سایت"
        account = SchoolAccount.objects.filter(user_id=self.user_id).first()
        return account.get_role_display() if account else "کاربر"

    def add_message(self, text, from_staff):
        message = self.messages.create(text=text, from_staff=from_staff)
        self.status = self.OPEN
        self.last_message_at = message.created_at
        self.unread_by_staff = not from_staff
        self.unread_by_user = from_staff
        self.save(update_fields=["status", "last_message_at", "unread_by_staff", "unread_by_user"])
        return message


class SupportMessage(models.Model):
    thread = models.ForeignKey(SupportThread, on_delete=models.CASCADE, related_name="messages")
    text = models.TextField("متن پیام", max_length=2000)
    from_staff = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = "پیام پشتیبانی"
        verbose_name_plural = "پیام‌های پشتیبانی"



# Django discovers the model as part of this app; the workflow stays in its own module.
from .substitution_models import TeacherSubstitution  # noqa: E402,F401
