from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from deputy.models import PlatformSettings, School, SchoolAccount

from .models import OnlineEntitlement, OnlinePaymentRequest
from .services import has_online_access, online_access_until, plan_terms, review_payment, submit_payment


@override_settings(
    STORAGES={**settings.STORAGES, "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
    LIVEKIT_URL="wss://rtc.example.test", LIVEKIT_API_KEY="test-key", LIVEKIT_API_SECRET="test-secret",
    ONLINE_CLASS_PAYMENTS_ENABLED=True,
)
class OnlineBillingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.school = School.objects.create(name="مدرسه سبز")
        cls.other_school = School.objects.create(name="مدرسه آبی")
        cls.deputy = users.create_user("green-deputy")
        cls.other_deputy = users.create_user("blue-deputy")
        cls.teacher = users.create_user("green-teacher")
        cls.staff = users.create_user("staff", is_staff=True)
        cls.superuser = users.create_superuser("root", email="root@example.test")
        SchoolAccount.objects.create(user=cls.deputy, school=cls.school)
        SchoolAccount.objects.create(user=cls.other_deputy, school=cls.other_school)
        SchoolAccount.objects.create(user=cls.teacher, school=cls.school, role=SchoolAccount.TEACHER)
        PlatformSettings.objects.update_or_create(pk=1, defaults={"card_number": "6037998888777766"})

    def submit(self, *, plan="daily", days=3, reference="AB1234"):
        return submit_payment(self.school, self.deputy, plan=plan, days=days, reference=reference)

    def test_fixed_plan_terms(self):
        self.assertEqual(plan_terms("daily", 1), (1, 200_000))
        self.assertEqual(plan_terms("daily", 365), (365, 73_000_000))
        self.assertEqual(plan_terms("monthly", 1), (30, 1_500_000))
        for days in (0, 366, "2", None, True):
            with self.subTest(days=days), self.assertRaises(ValidationError):
                plan_terms("daily", days)
        with self.assertRaises(ValidationError):
            plan_terms("yearly", 1)

    def test_approval_extends_active_period_only_once_and_does_not_touch_base_or_sms(self):
        first = self.submit()
        self.assertFalse(has_online_access(self.school))
        self.assertIsNone(online_access_until(self.school))
        now = timezone.now()
        with patch("online_billing.services.timezone.now", return_value=now):
            first, changed = review_payment(first, self.superuser, action="approve", verified=True)
            self.assertTrue(changed)
            self.assertEqual(first.granted_until, now + timedelta(days=3))
            self.assertTrue(has_online_access(self.school))
            self.assertFalse(has_online_access(self.other_school))
            second = self.submit(plan="monthly", reference="AB5678")
            second, changed = review_payment(second, self.superuser, action="approve", verified=True)
            self.assertTrue(changed)
            self.assertEqual(second.granted_until, now + timedelta(days=33))
            _, changed = review_payment(second, self.superuser, action="approve", verified=True)
            self.assertFalse(changed)
            self.assertEqual(online_access_until(self.school), now + timedelta(days=33))
        self.school.refresh_from_db()
        self.assertIsNone(self.school.access_until)
        self.assertFalse(self.school.uses_platform_sms)
        self.assertEqual(self.school.sms_balance, 0)

    def test_expired_entitlement_starts_from_approval_and_cutoff_is_exclusive(self):
        now = timezone.now()
        OnlineEntitlement.objects.create(school=self.school, access_until=now)
        with patch("online_billing.services.timezone.now", return_value=now):
            self.assertFalse(has_online_access(self.school))
        p = self.submit(days=2)
        approval_time = now + timedelta(days=10)
        with patch("online_billing.services.timezone.now", return_value=approval_time):
            review_payment(p, self.superuser, action="approve", verified=True)
            self.assertEqual(online_access_until(self.school), approval_time + timedelta(days=2))
            self.assertTrue(has_online_access(self.school))
            School.objects.filter(pk=self.school.pk).update(access_until=timezone.localdate() - timedelta(days=1))
            self.assertFalse(has_online_access(self.school))

    def test_rejection_does_not_unlock_and_review_requires_true_superuser_and_verification(self):
        p = self.submit()
        with self.assertRaises(PermissionDenied):
            review_payment(p, self.staff, action="approve", verified=True)
        with self.assertRaises(ValidationError):
            review_payment(p, self.superuser, action="approve")
        p, changed = review_payment(p, self.superuser, action="reject", note="رسید پیدا نشد.")
        self.assertTrue(changed)
        self.assertEqual(p.status, OnlinePaymentRequest.Status.REJECTED)
        self.assertFalse(has_online_access(self.school))
        _, changed = review_payment(p, self.superuser, action="approve", verified=True)
        self.assertFalse(changed)

    def test_deputy_views_isolate_school_and_ignore_forged_amount_school_and_status(self):
        plans = reverse("online_billing:plans")
        self.client.force_login(self.deputy)
        self.assertContains(self.client.get(plans), "۲۰۰٬۰۰۰")
        response = self.client.post(plans, {
            "plan": "daily", "days": "۳", "reference": "ab-۱۲۳۴", "amount_toman": "1",
            "status": "approved", "school": str(self.other_school.pk),
        })
        self.assertRedirects(response, plans)
        p = OnlinePaymentRequest.objects.get()
        self.assertEqual((p.school, p.plan, p.reference, p.duration_days, p.amount_toman),
                         (self.school, "daily", "AB1234", 3, 600_000))
        self.assertEqual(p.status, OnlinePaymentRequest.Status.PENDING)
        self.assertContains(self.client.get(plans), "AB1234")
        self.client.force_login(self.other_deputy)
        self.assertNotContains(self.client.get(plans), "AB1234")
        response = self.client.post(plans, {"plan": "monthly", "reference": "AB ١٢٣٤"})
        self.assertContains(response, "امکان ثبت این کد وجود ندارد")
        self.assertEqual(OnlinePaymentRequest.objects.count(), 1)

    def test_roles_and_post_only_review(self):
        p = self.submit()
        plans = reverse("online_billing:plans")
        reviews = reverse("online_billing:review_list")
        approve = reverse("online_billing:review", args=[p.pk, "approve"])
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(plans).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reviews).status_code, 403)
        self.assertEqual(self.client.post(approve, {"verified": "on"}).status_code, 403)
        self.client.force_login(self.superuser)
        self.assertContains(self.client.get(reviews), "AB1234")
        self.assertEqual(self.client.get(approve).status_code, 405)
        self.assertRedirects(self.client.post(approve), reviews)
        p.refresh_from_db()
        self.assertEqual(p.status, OnlinePaymentRequest.Status.PENDING)
        self.assertRedirects(self.client.post(approve, {"verified": "on"}), reviews)
        self.assertTrue(has_online_access(self.school))

    def test_checkout_reuses_subscription_card_and_requires_admin_approval(self):
        PlatformSettings.objects.filter(pk=1).update(
            card_holder="دارندهٔ آزمایشی", bank_name="بانک آزمایشی",
            payment_note="توضیح آزمایشی واریز",
        )
        self.client.force_login(self.deputy)
        url = reverse("online_billing:plans")
        page = self.client.get(url)
        self.assertTemplateUsed(page, "deputy/_payment_card.html")
        self.assertContains(page, 'data-copy="6037998888777766"')
        self.assertContains(page, "دارندهٔ آزمایشی")
        self.assertContains(page, "توضیح آزمایشی واریز")
        self.assertContains(page, "واریز کردم")
        self.assertContains(page, "data-copy-online-amount")
        response = self.client.post(url, {"plan": "monthly", "reference": "TEST2026"}, follow=True)
        self.assertContains(response, "اگر واریز را ثبت کرده‌اید، دوباره واریز نکنید.")
        self.assertFalse(has_online_access(self.school))
        self.assertContains(response, "قفل")
        self.client.force_login(self.superuser)
        p = OnlinePaymentRequest.objects.get()
        self.assertContains(self.client.get(reverse("online_billing:review_list")), p.reference)
        self.client.post(reverse("online_billing:review", args=[p.pk, "approve"]), {"verified": "on"})
        self.client.force_login(self.deputy)
        self.assertTrue(has_online_access(self.school))
        self.assertContains(self.client.get(url), '<span class="badge present">فعال</span>', html=True)

    @override_settings(DEBUG=False, LIVEKIT_URL="ws://rtc.example.test")
    def test_payment_reporting_works_independently_of_insecure_media_endpoint(self):
        self.client.force_login(self.deputy)
        url = reverse("online_billing:plans")
        page = self.client.get(url)
        self.assertContains(page, "سرویس صوت و تصویر هنوز آماده نیست")
        self.assertContains(page, 'data-copy="6037998888777766"')
        self.assertRedirects(self.client.post(url, {
            "plan": "monthly", "reference": "TEST2026",
        }), url)
        self.assertEqual(OnlinePaymentRequest.objects.get().status, OnlinePaymentRequest.Status.PENDING)
        self.assertFalse(has_online_access(self.school))

    def test_accepts_no_reports_without_bank_details(self):
        PlatformSettings.objects.filter(pk=1).update(card_number="", sheba="")
        self.client.force_login(self.deputy)
        response = self.client.post(reverse("online_billing:plans"), {
            "plan": "monthly", "reference": "AB1234",
        })
        self.assertContains(response, "اطلاعات واریز هنوز تنظیم نشده")
        self.assertFalse(OnlinePaymentRequest.objects.exists())

    def test_expired_school_can_purchase_online_classes(self):
        self.school.access_until = timezone.localdate() - timedelta(days=1)
        self.school.save(update_fields=["access_until"])
        self.client.force_login(self.deputy)
        url = reverse("online_billing:plans")
        self.assertContains(self.client.get(url), "واریز کردم")
        self.assertRedirects(self.client.post(url, {
            "plan": "monthly", "reference": "EXPIRED2026",
        }), url)
        self.assertEqual(OnlinePaymentRequest.objects.get().status, OnlinePaymentRequest.Status.PENDING)

    @override_settings(ONLINE_CLASS_PAYMENTS_ENABLED=False)
    def test_disabled_hides_bank_and_prevents_submission_but_keeps_history(self):
        self.submit(reference="PREVIOUS0001")
        self.client.force_login(self.deputy)
        plans = reverse("online_billing:plans")
        for response in (self.client.get(plans), self.client.post(plans, {
            "plan": "monthly", "reference": "AB1234",
        })):
            self.assertContains(response, "خرید اشتراک کلاس آنلاین فعلاً فعال نیست")
            self.assertContains(response, "۲۰۰٬۰۰۰")
            self.assertContains(response, "PREVIOUS0001")
            self.assertNotContains(response, "6037998888777766")
            self.assertNotContains(response, "data-online-payment")
        self.assertEqual(OnlinePaymentRequest.objects.count(), 1)

    @override_settings(LIVEKIT_URL="", LIVEKIT_API_KEY="", LIVEKIT_API_SECRET="")
    def test_missing_rtc_accepts_report_and_reuses_uploaded_card_image(self):
        image = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0yQAAAAASUVORK5CYII=")
        PlatformSettings.objects.filter(pk=1).update(
            card_number="", card_image=image, card_image_type="image/png", card_image_version=2,
        )
        self.client.force_login(self.deputy)
        url = reverse("online_billing:plans")
        photo_url = reverse("payment_card_image") + "?v=2"
        self.assertContains(self.client.get(url), f'src="{photo_url}"')
        self.assertEqual(self.client.get(photo_url).content, image)
        self.assertRedirects(self.client.post(url, {
            "plan": "monthly", "reference": "AB1234",
        }), url)
        payment = OnlinePaymentRequest.objects.get()
        self.assertEqual((payment.status, payment.duration_days, payment.amount_toman),
                         (OnlinePaymentRequest.Status.PENDING, 30, 1_500_000))
        self.assertFalse(has_online_access(self.school))
        self.client.force_login(self.superuser)
        queue = self.client.get(reverse("online_billing:review_list"))
        self.assertContains(queue, payment.reference)
        self.assertContains(queue, "تنظیمات صوت و تصویر هنوز کامل نیست")

    def test_selected_amount_is_visible_even_without_javascript_on_invalid_report(self):
        self.client.force_login(self.deputy)
        url = reverse("online_billing:plans")
        for plan, days, amount in (("daily", "۳", "۶۰۰٬۰۰۰"), ("monthly", "", "۱٬۵۰۰٬۰۰۰")):
            with self.subTest(plan=plan):
                response = self.client.post(url, {"plan": plan, "days": days, "reference": ""})
                self.assertContains(response, f'aria-live="polite">{amount} تومان</output>')
        self.assertFalse(OnlinePaymentRequest.objects.exists())


class ConcurrentBillingTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_parallel_decisions_serialize_and_duplicate_is_a_noop(self):
        users = get_user_model().objects
        school = School.objects.create(name="Parallel school")
        deputy = users.create_user("deputy")
        admin = users.create_superuser("admin", email="admin@example.test")
        SchoolAccount.objects.create(user=deputy, school=school)
        first, second = (
            submit_payment(school, deputy, plan="daily", days=days, reference=reference)
            for days, reference in [(2, "TEST0001"), (5, "TEST0002")]
        )
        now = timezone.now()
        barrier = Barrier(3)

        def approve(pk):
            close_old_connections()
            try:
                reviewer = get_user_model().objects.get(pk=admin.pk)
                payment = OnlinePaymentRequest.objects.get(pk=pk)
                barrier.wait(timeout=10)
                return review_payment(payment, reviewer, action="approve", verified=True)[1]
            finally:
                connections.close_all()

        with patch("online_billing.services.timezone.now", return_value=now):
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(approve, [first.pk, second.pk, first.pk]))
        self.assertEqual(sorted(results), [False, True, True])
        self.assertEqual(online_access_until(school), now + timedelta(days=7))
