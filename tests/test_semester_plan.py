from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from deputy.forms import PlanForm
from deputy.models import PaymentRequest, Plan, School, SchoolAccount


class SemesterPlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser("semester-admin", "test@example.test", "OnlyForTests2026!")
        cls.deputy = User.objects.create_user("semester-deputy", password="OnlyForTests2026!")
        cls.plan = Plan.objects.get(name="اشتراک نیم‌سال دوم")
        cls.school = School.objects.create(name="مدرسه نمونه", access_until=date(2026, 12, 20), on_trial=True)
        SchoolAccount.objects.create(user=cls.deputy, school=cls.school)

    def test_seed_public_card_and_checkout_before_dey(self):
        self.assertEqual(self.plan.period_starts_on, date(2026, 12, 22))
        self.assertEqual(self.plan.period_ends_on, date(2027, 9, 22))
        self.assertEqual((self.plan.price, self.plan.original_price, self.plan.discount_percent),
                         (6_000_000, 8_000_000, 25))
        with patch("django.utils.timezone.localdate", return_value=self.plan.period_starts_on - timedelta(days=1)):
            public = self.client.get(reverse("home"))
            self.assertContains(public, self.plan.name)
            self.assertContains(public, "۲۵٪ تخفیف")
            self.assertContains(public, "خرید از")
            self.client.force_login(self.deputy)
            checkout = self.client.get(reverse("subscription"))
            self.assertContains(checkout, self.plan.name)
            self.assertNotContains(checkout, f'name="plan" value="{self.plan.pk}"')
            self.client.post(reverse("subscription"), {"plan": self.plan.pk})
        self.assertFalse(PaymentRequest.objects.exists())

    def test_request_snapshots_price_and_dates_and_approval_uses_fixed_end(self):
        with patch("django.utils.timezone.localdate", return_value=date(2027, 2, 1)):
            self.client.force_login(self.deputy)
            self.assertContains(self.client.get(reverse("subscription")), f'name="plan" value="{self.plan.pk}"')
            with patch("deputy.views.alert_platform_admin"):
                self.assertRedirects(self.client.post(reverse("subscription"), {"plan": self.plan.pk, "reference": "۱۲۳۴"}),
                                     reverse("subscription"))
            payment = PaymentRequest.objects.get()
            self.assertEqual((payment.amount, payment.reference, payment.period_ends_on), (6_000_000, "1234", date(2027, 9, 22)))
            self.assertEqual(payment.status, PaymentRequest.PENDING)
            self.school.refresh_from_db()
            self.assertEqual(self.school.access_until, date(2026, 12, 20))
            self.plan.price += 1_000_000
            self.plan.period_ends_on += timedelta(days=7)
            self.plan.save()
            review = reverse("review_payment", args=[payment.pk, "approve"])
            self.assertEqual(self.client.post(review).status_code, 403)
            self.client.force_login(self.admin)
            self.assertRedirects(self.client.post(review), reverse("platform_payments"))
        payment.refresh_from_db()
        self.school.refresh_from_db()
        self.assertEqual(payment.status, PaymentRequest.APPROVED)
        self.assertEqual(self.school.access_until, date(2027, 9, 22))
        self.assertEqual(payment.access_until, self.school.access_until)
        self.assertFalse(self.school.on_trial)
        self.assertFalse(self.school.is_expired(date(2027, 9, 22)))
        self.assertTrue(self.school.is_expired(date(2027, 9, 23)))

    def test_checkout_and_approval_never_shorten_existing_subscription(self):
        end = self.plan.period_ends_on
        self.school.access_until = end + timedelta(days=99)
        self.school.save(update_fields=["access_until"])
        with patch("django.utils.timezone.localdate", return_value=date(2027, 2, 1)):
            self.client.force_login(self.deputy)
            self.assertNotContains(self.client.get(reverse("subscription")), f'name="plan" value="{self.plan.pk}"')
            self.client.post(reverse("subscription"), {"plan": self.plan.pk})
            self.assertFalse(PaymentRequest.objects.exists())
            payment = PaymentRequest.objects.create(
                school=self.school, plan=self.plan, plan_name=self.plan.name, amount=self.plan.price,
                duration_days=self.plan.duration_days, period_starts_on=self.plan.period_starts_on, period_ends_on=end,
            )
            self.client.force_login(self.admin)
            self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        payment.refresh_from_db()
        self.school.refresh_from_db()
        self.assertEqual(payment.status, PaymentRequest.PENDING)
        self.assertEqual(self.school.access_until, end + timedelta(days=99))

    def test_after_shahrivar_plan_is_hidden_and_pending_payment_does_not_activate(self):
        end = self.plan.period_ends_on
        payment = PaymentRequest.objects.create(
            school=self.school, plan=self.plan, plan_name=self.plan.name, amount=self.plan.price,
            duration_days=self.plan.duration_days, period_starts_on=self.plan.period_starts_on, period_ends_on=end,
        )
        with patch("django.utils.timezone.localdate", return_value=end + timedelta(days=1)):
            self.assertNotContains(self.client.get(reverse("home")), self.plan.name)
            self.client.force_login(self.admin)
            self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, PaymentRequest.PENDING)

    def test_admin_can_enter_jalali_dates_and_keeps_days_in_sync(self):
        data = {"name": "بازه آزمایشی", "period_starts_on": "۱۴۰۵/۱۰/۰۱", "period_ends_on": "۱۴۰۶/۰۶/۳۱",
                "price": "6000000", "original_price": "8000000", "order": 1, "is_active": True}
        form = PlanForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        plan = form.save()
        self.assertEqual(plan.duration_days, 275)
        self.assertEqual(PlanForm(instance=plan).initial["period_starts_on"], "1405/10/01")
        invalid = PlanForm({**data, "period_starts_on": "۱۴۰۶/۰۶/۳۱", "period_ends_on": "۱۴۰۵/۱۰/۰۱"})
        self.assertFalse(invalid.is_valid())
