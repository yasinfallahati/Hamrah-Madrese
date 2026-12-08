from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import PaymentRequest, PlatformSettings, School, SchoolAccount, SMSLog
from deputy.sms import send_sms, sms_wallet

PASSWORD = "Sabz-Kelas-2026"
SIGNUP = {
    "school_name": "مدرسه تازه",
    "username": "fresh-school",
    "contact_mobile": "۰۹۱۲۳۴۵۶۷۸۹",
    "majors": ["حسابداری"],
    "password1": PASSWORD,
    "password2": PASSWORD,
}


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class SchoolApprovalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.admin = get_user_model().objects.create_superuser("platform-admin", "a@example.test", "SafePlatformPassword123!")

    def connect_panel(self):
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "CENTRAL-KEY"
        site.save()

    def signup(self, **changes):
        return self.client.post(reverse("school_registration"), {**SIGNUP, **changes})

    def login(self):
        return self.client.post(reverse("login"), {"username": "fresh-school", "password": PASSWORD})

    def review(self, school, action):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("review_school", args=[school.pk, action]), follow=True)
        self.client.logout()
        return response

    def test_default_trial_is_one_week(self):
        self.assertEqual(PlatformSettings.get().trial_days, 7)

    def test_signup_page_offers_the_free_test_plan(self):
        response = self.client.get(reverse("school_registration"))
        self.assertContains(response, "پلن تست رایگان")
        self.assertContains(response, "۷ روز دسترسی")
        self.assertContains(response, "حسابداری مدرسه، بدون هزینهٔ جدا")
        self.assertNotContains(response, "حسابداری جدا")

    def test_test_plan_cannot_be_bought_again(self):
        school = School.objects.create(name="مدرسه آزمایشی")
        deputy = get_user_model().objects.create_user("trial-deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=deputy, school=school)
        self.client.force_login(deputy)
        self.assertNotContains(self.client.get(reverse("subscription")), "پلن تست رایگان")

    def test_approved_trial_school_has_the_monthly_sms_credit_and_can_recharge(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        with patch("deputy.sms.deliver", return_value=("ref-1", None)):
            self.review(school, "approve")
        school.refresh_from_db()
        self.assertTrue(school.on_trial)
        self.assertTrue(school.uses_platform_sms)
        wallet = sms_wallet(school)
        self.assertEqual((wallet["active"], wallet["included_left"], wallet["balance"]), (True, 50000, 0))

        with patch("deputy.sms.deliver", return_value=("ref-2", None)) as deliver:
            sent = send_sms("09120000001", "پیام", "absent", school=school)
            self.assertEqual(sent.status, "sent")
            school.refresh_from_db()
            self.assertEqual(sms_wallet(school)["included_left"], 50000 - PlatformSettings.get().sms_part_price)
            School.objects.filter(pk=school.pk).update(sms_included_spent=50000)
            school.refresh_from_db()
            blocked = send_sms("09120000001", "پیام", "absent", school=school)
            self.assertEqual(blocked.status, "failed")
            self.assertEqual(deliver.call_count, 1)

        self.assertRedirects(self.login(), reverse("school_manager"))
        self.client.post(reverse("sms_charge"), {"amount": "100000", "reference": "1234"})
        payment = PaymentRequest.objects.get(kind=PaymentRequest.SMS_CHARGE)
        school.refresh_from_db()
        self.assertEqual(school.sms_balance, 0)
        self.client.force_login(self.admin)
        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        school.refresh_from_db()
        self.assertEqual(school.sms_balance, 100000)

    def test_signup_waits_for_approval_without_logging_in(self):
        response = self.signup()
        self.assertRedirects(response, reverse("school_registration_done"))
        school = School.objects.get(name="مدرسه تازه")
        self.assertEqual(school.approval_status, School.PENDING)
        self.assertFalse(school.is_active)
        self.assertEqual(school.contact_mobile, "09123456789")
        self.assertIsNone(school.access_until)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_signup_requires_a_valid_mobile(self):
        response = self.signup(contact_mobile="12345")
        self.assertContains(response, "شمارهٔ موبایل معتبر نیست")
        self.assertFalse(School.objects.filter(name="مدرسه تازه").exists())

    def test_pending_and_rejected_schools_cannot_log_in(self):
        self.signup()
        self.assertContains(self.login(), "در انتظار تأیید")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.review(School.objects.get(), "reject")
        self.assertContains(self.login(), "تأیید نشد")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_wrong_password_does_not_reveal_pending_state(self):
        self.signup()
        response = self.client.post(reverse("login"), {"username": "fresh-school", "password": "wrong-password"})
        self.assertNotContains(response, "در انتظار تأیید")

    def test_approval_starts_trial_from_approval_day_and_allows_login(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        School.objects.filter(pk=school.pk).update(created_at=timezone.now() - timedelta(days=5))
        with patch("deputy.sms.deliver", return_value=("ref-1", None)) as deliver:
            response = self.review(school, "approve")
        school.refresh_from_db()
        self.assertEqual(school.approval_status, School.APPROVED)
        self.assertTrue(school.is_active)
        self.assertTrue(school.on_trial)
        self.assertEqual(school.access_until, self.today + timedelta(days=6))
        self.assertFalse(school.is_expired(self.today + timedelta(days=6)))
        self.assertTrue(school.is_expired(self.today + timedelta(days=7)))
        self.assertContains(response, "پیامک تأیید")
        self.assertRedirects(self.login(), reverse("school_manager"))
        deliver.assert_called_once()

    def test_approval_sms_uses_central_panel_without_charging_the_school(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        self.assertFalse(school.uses_platform_sms)
        with patch("deputy.sms.deliver", return_value=("ref-1", None)) as deliver:
            self.review(school, "approve")
        cfg, phone, text = deliver.call_args.args
        self.assertEqual((cfg.provider, cfg.source), ("kavenegar", "platform"))
        self.assertEqual(phone, "09123456789")
        self.assertIn("مدرسه تازه", text)
        self.assertIn("۷ روز", text)
        self.assertIn("پنل مدیر مدرسه", text)
        self.assertIn("http://testserver/login/", text)
        self.assertNotIn(PASSWORD, text)
        entry = SMSLog.objects.get(school=school)
        self.assertEqual((entry.kind, entry.status, entry.via_platform), ("approval", "sent", True))
        school.refresh_from_db()
        self.assertEqual((school.sms_included_spent, school.sms_balance, entry.cost_included, entry.cost_extra), (0, 0, 0, 0))

    def test_failed_sms_keeps_the_approval_and_warns_admin(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        with patch("deputy.sms.deliver", return_value=("", "خطای درگاه")):
            response = self.review(school, "approve")
        school.refresh_from_db()
        self.assertTrue(school.is_active)
        self.assertContains(response, "ارسال نشد")
        self.assertContains(response, "09123456789")
        self.assertEqual(SMSLog.objects.get(school=school).status, "failed")

    def test_without_a_panel_the_sms_is_not_reported_as_sent(self):
        self.signup()
        school = School.objects.get()
        response = self.review(school, "approve")
        self.assertContains(response, "ارسال نشد")
        self.assertEqual(SMSLog.objects.get(school=school).status, "simulated")

    def test_second_approval_sends_nothing_and_keeps_dates(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        with patch("deputy.sms.deliver", return_value=("ref-1", None)) as deliver:
            self.review(school, "approve")
            School.objects.filter(pk=school.pk).update(access_until=self.today + timedelta(days=99))
            self.review(school, "approve")
            self.review(school, "reject")
        school.refresh_from_db()
        self.assertEqual(deliver.call_count, 1)
        self.assertEqual(school.access_until, self.today + timedelta(days=99))
        self.assertEqual(school.approval_status, School.APPROVED)

    def test_rejected_school_can_still_be_approved(self):
        self.connect_panel()
        self.signup()
        school = School.objects.get()
        with patch("deputy.sms.deliver", return_value=("ref-1", None)) as deliver:
            self.review(school, "reject")
            deliver.assert_not_called()
            school.refresh_from_db()
            self.assertEqual(school.approval_status, School.REJECTED)
            self.review(school, "approve")
        school.refresh_from_db()
        self.assertTrue(school.is_active)

    def test_toggle_cannot_bypass_approval(self):
        self.signup()
        school = School.objects.get()
        self.client.force_login(self.admin)
        self.client.post(reverse("toggle_school", args=[school.pk]))
        school.refresh_from_db()
        self.assertFalse(school.is_active)

    def test_only_platform_admin_can_review(self):
        self.signup()
        school = School.objects.get()
        deputy = get_user_model().objects.create_user("other-deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=deputy, school=School.objects.create(name="مدرسه دیگر"))
        self.client.force_login(deputy)
        self.client.post(reverse("review_school", args=[school.pk, "approve"]))
        school.refresh_from_db()
        self.assertEqual(school.approval_status, School.PENDING)

    def test_review_needs_post_and_a_known_action(self):
        self.signup()
        school = School.objects.get()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("review_school", args=[school.pk, "approve"])).status_code, 405)
        self.assertEqual(self.client.post(reverse("review_school", args=[school.pk, "delete"])).status_code, 403)
        school.refresh_from_db()
        self.assertEqual(school.approval_status, School.PENDING)

    def test_overview_lists_requests_and_counts_only_real_schools(self):
        self.signup()
        school = School.objects.get()
        School.objects.create(name="مدرسه فعال")
        self.client.force_login(self.admin)
        response = self.client.get(reverse("school_management"))
        self.assertContains(response, "مدرسه تازه")
        self.assertContains(response, "09123456789")
        self.assertContains(response, reverse("review_school", args=[school.pk, "approve"]))
        self.assertEqual(response.context["school_total"], 1)
        self.assertEqual(response.context["counts"][School.PENDING], 1)
        self.assertEqual(response.context["panel_sidebar_pending_schools"], 1)

    def test_pending_school_is_not_offered_in_the_sms_school_list(self):
        self.signup()
        School.objects.create(name="مدرسه فعال")
        self.client.force_login(self.admin)
        response = self.client.get(reverse("platform_sms"))
        self.assertContains(response, "مدرسه فعال")
        self.assertNotContains(response, "مدرسه تازه")
