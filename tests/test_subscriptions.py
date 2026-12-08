from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from deputy.models import PaymentRequest, Plan, PlatformSettings, School, SchoolAccount, SchoolClass, Student

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class SubscriptionTests(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.admin = users.create_superuser("platform-admin", "a@example.test", "SafePlatformPassword123!")
        self.today = timezone.localdate()
        self.school = School.objects.create(name="مدرسه نمونه", access_until=self.today + timedelta(days=10), on_trial=True)
        self.deputy = users.create_user("deputy-one", password="SafeSchoolPassword123!", first_name="مینا", last_name="رازی")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.teacher = users.create_user("teacher-one", password="SafeTeacherPassword123!")
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        klass = SchoolClass.objects.create(school=self.school, name="هفتم الف")
        Student.objects.create(school=self.school, school_class=klass, first_name="آرش", last_name="کمانگیر")
        self.monthly = Plan.objects.get(duration_days=30)
        self.yearly = Plan.objects.get(duration_days=365)

    def expire(self):
        self.school.access_until = self.today - timedelta(days=1)
        self.school.save()

    def test_default_plans_and_yearly_discount(self):
        self.assertEqual(self.monthly.price, 1_000_000)
        self.assertEqual((self.yearly.price, self.yearly.original_price), (10_000_000, 12_000_000))
        self.assertEqual(self.yearly.discount_percent, 17)

    def test_signup_creates_manager_waiting_for_approval(self):
        response = self.client.post(reverse("school_registration"), {
            "school_name": "مدرسه تازه",
            "contact_mobile": "09123456789", "majors": ["حسابداری"],
            "username": "fresh-school",
            "password1": "Sabz-Kelas-2026",
            "password2": "Sabz-Kelas-2026",
        })
        self.assertRedirects(response, reverse("school_registration_done"))
        account = SchoolAccount.objects.select_related("school").get(user__username="fresh-school")
        self.assertEqual(account.role, SchoolAccount.MANAGER)
        self.assertEqual(account.school.approval_status, School.PENDING)

    def test_signup_validates_username_and_password(self):
        response = self.client.post(reverse("school_registration"), {
            "school_name": "مدرسه تکراری",
            "contact_mobile": "09123456789", "majors": ["حسابداری"],
            "username": "deputy-one",
            "password1": "short",
            "password2": "other",
        })
        self.assertContains(response, "قبلاً استفاده شده است")
        self.assertContains(response, "تکرار رمز عبور")
        self.assertFalse(School.objects.filter(name="مدرسه تکراری").exists())

    def test_signup_respects_closed_registration_and_trial_days_setting(self):
        site = PlatformSettings.get()
        site.registration_open = False
        site.save()
        data = {
            "school_name": "بسته", "contact_mobile": "09123456789", "majors": ["حسابداری"], "username": "closed",
            "password1": "Closed-School-2026", "password2": "Closed-School-2026",
        }
        self.client.post(reverse("school_registration"), data)
        self.assertFalse(School.objects.filter(name="بسته").exists())

        site.registration_open, site.trial_days = True, 14
        site.save()
        self.client.post(reverse("school_registration"), data)
        school = School.objects.get(name="بسته")
        self.client.force_login(self.admin)
        self.client.post(reverse("review_school", args=[school.pk, "approve"]))
        school.refresh_from_db()
        self.assertEqual(school.access_until, self.today + timedelta(days=13))
        self.assertTrue(school.is_expired(self.today + timedelta(days=14)))

    def test_expired_deputy_is_sent_to_subscription_and_teacher_is_blocked(self):
        self.expire()
        self.client.force_login(self.deputy)
        self.assertRedirects(self.client.get(reverse("students")), reverse("subscription"))
        response = self.client.get(reverse("subscription"))
        self.assertContains(response, "تمام شده است")
        self.assertContains(response, "واریز کردم")

        self.client.logout()
        response = self.client.post(reverse("login"), {"username": "teacher-one", "password": "SafeTeacherPassword123!"})
        self.assertContains(response, "اشتراک مدرسه به پایان رسیده است")
        response = self.client.post(reverse("login"), {"username": "deputy-one", "password": "SafeSchoolPassword123!"})
        self.assertEqual(response.status_code, 302)

    def test_school_without_end_date_is_never_blocked(self):
        self.school.access_until = None
        self.school.save()
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_payment_request_approval_extends_from_current_end(self):
        self.client.force_login(self.deputy)
        response = self.client.post(reverse("subscription"), {"plan": self.yearly.pk, "reference": "۱۲۳۴"})
        self.assertRedirects(response, reverse("subscription"))
        payment = PaymentRequest.objects.get()
        self.assertEqual((payment.amount, payment.duration_days, payment.reference), (10_000_000, 365, "1234"))

        # A second request waits for the first one.
        self.client.post(reverse("subscription"), {"plan": self.monthly.pk})
        self.assertEqual(PaymentRequest.objects.count(), 1)

        # Later price changes do not touch the request.
        self.yearly.price = 9_000_000
        self.yearly.save()

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("school_management")), "مدرسه نمونه")
        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        payment.refresh_from_db()
        self.school.refresh_from_db()
        self.assertEqual(payment.status, PaymentRequest.APPROVED)
        self.assertEqual(payment.amount, 10_000_000)
        self.assertEqual(self.school.access_until, self.today + timedelta(days=10 + 365))
        self.assertFalse(self.school.on_trial)

        # Approving twice does nothing.
        self.assertEqual(self.client.post(reverse("review_payment", args=[payment.pk, "approve"])).status_code, 404)

    def test_approval_after_expiry_counts_from_today_and_reject_keeps_access(self):
        self.expire()
        payment = PaymentRequest.objects.create(school=self.school, plan=self.monthly, plan_name="ماهانه", duration_days=30, amount=1)
        rejected = PaymentRequest.objects.create(school=self.school, plan=self.monthly, plan_name="ماهانه", duration_days=30, amount=1)
        self.client.force_login(self.admin)
        self.client.post(reverse("review_payment", args=[rejected.pk, "reject"]), {"note": "واریزی پیدا نشد"})
        self.school.refresh_from_db()
        self.assertTrue(self.school.is_expired())
        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        self.school.refresh_from_db()
        self.assertEqual(self.school.access_until, self.today + timedelta(days=30))

        self.client.force_login(self.deputy)
        response = self.client.get(reverse("subscription"))
        self.assertContains(response, "واریزی پیدا نشد")

    def test_deputy_cannot_cancel_other_schools_request_or_review(self):
        other = School.objects.create(name="دیگری")
        payment = PaymentRequest.objects.create(school=other, plan_name="ماهانه", duration_days=30, amount=1)
        self.client.force_login(self.deputy)
        self.assertEqual(self.client.post(reverse("cancel_payment_request", args=[payment.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("review_payment", args=[payment.pk, "approve"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("platform_plans")).status_code, 403)

    def test_admin_edits_prices_and_rejects_bad_discount(self):
        self.client.force_login(self.admin)
        prefix = f"plan{self.yearly.pk}"
        data = {
            "plan_id": self.yearly.pk, f"{prefix}-name": "سالانه", f"{prefix}-duration_days": 365,
            f"{prefix}-price": 11_000_000, f"{prefix}-original_price": 13_000_000,
            f"{prefix}-description": "", f"{prefix}-order": 2, f"{prefix}-is_active": "on",
        }
        self.assertRedirects(self.client.post(reverse("platform_plans"), data), reverse("platform_plans"))
        self.yearly.refresh_from_db()
        self.assertEqual((self.yearly.price, self.yearly.original_price), (11_000_000, 13_000_000))

        data[f"{prefix}-original_price"] = 5_000_000
        response = self.client.post(reverse("platform_plans"), data)
        self.assertContains(response, "قیمت قبل از تخفیف باید از قیمت پلن بیشتر باشد")

        self.client.force_login(self.deputy)
        response = self.client.get(reverse("subscription"))
        self.assertContains(response, "۱۱٬۰۰۰٬۰۰۰")
        self.assertContains(response, "۱۳٬۰۰۰٬۰۰۰")

    def test_admin_uploads_card_image_and_number_shown_to_school(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("platform_settings"), {
            "card_number": "۶۰۳۷-۹۹۷۰ ۰۰۰۰ ۱۲۳۴", "card_holder": "همیار مدرسه", "bank_name": "ملی",
            "sheba": "", "payment_note": "پس از واریز اعلام کنید.", "support_phone": "",
            "trial_days": 30, "expiry_warning_days": 7, "registration_open": "on",
            "sms_monthly_included": 50000, "sms_part_price": 205, "sms_charge_minimum": 50000, "accounting_price": 700000,
            "card_image_file": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
        })
        self.assertRedirects(response, reverse("platform_settings"))
        site = PlatformSettings.get()
        self.assertEqual(site.card_number, "6037997000001234")
        self.assertEqual(site.card_image_type, "image/png")

        self.client.force_login(self.deputy)
        response = self.client.get(reverse("subscription"))
        self.assertContains(response, 'data-copy="6037997000001234"')
        self.assertContains(response, "6037 9970 0000 1234")
        image = self.client.get(reverse("payment_card_image"))
        self.assertEqual((image.status_code, image["Content-Type"], image.content), (200, "image/png", PNG))

    def test_settings_reject_non_image_upload(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("platform_settings"), {
            "trial_days": 30, "expiry_warning_days": 7,
            "card_image_file": SimpleUploadedFile("card.png", b"<script>", content_type="image/png"),
        })
        self.assertContains(response, "تصویر PNG، JPG، WEBP یا GIF نیست")
        self.assertFalse(PlatformSettings.get().card_image)

    def test_admin_panel_hides_school_account_details(self):
        self.client.force_login(self.admin)
        for url in (reverse("school_management"), reverse("platform_schools"),
                    reverse("platform_school_detail", args=[self.school.pk])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            for secret in ("deputy-one", "teacher-one", "مینا"):
                self.assertNotContains(response, secret)
        self.assertContains(self.client.get(reverse("platform_school_detail", args=[self.school.pk])), "آرش کمانگیر")

    def test_admin_toggles_and_sets_access(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("toggle_school", args=[self.school.pk]))
        self.school.refresh_from_db()
        self.assertFalse(self.school.is_active)
        self.assertTrue(Student.objects.filter(school=self.school).exists())

        self.client.post(reverse("platform_school_access", args=[self.school.pk]), {"action": "set", "access_until": "۱۴۱۰/۰۱/۰۱"})
        self.school.refresh_from_db()
        self.assertEqual(self.school.access_until.year, 2031)
        self.client.post(reverse("platform_school_access", args=[self.school.pk]), {"action": "unlimited"})
        self.school.refresh_from_db()
        self.assertIsNone(self.school.access_until)
        self.client.post(reverse("platform_school_access", args=[self.school.pk]), {"action": "extend", "days": "30"})
        self.school.refresh_from_db()
        self.assertEqual(self.school.access_until, self.today + timedelta(days=30))

    def test_trial_banner_shows_days_left(self):
        self.client.force_login(self.deputy)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "دورهٔ رایگان: ۱۰ روز باقی مانده")
