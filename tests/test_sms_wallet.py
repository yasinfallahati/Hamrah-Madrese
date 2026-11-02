from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from deputy.models import PaymentRequest, Plan, PlatformSettings, School, SchoolAccount
from deputy.sms import send_sms, sms_parts, sms_wallet

OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')
SHORT = "پیام کوتاه"


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class Fixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک", uses_platform_sms=True)
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "KEY"
        site.sms_monthly_included, site.sms_part_price = 1000, 400
        site.save()

    def send(self, text=SHORT):
        with mock.patch("deputy.sms._open", return_value=OK) as opened:
            entry = send_sms("09120000000", text, "absent", school=self.school)
        self.school.refresh_from_db()
        return entry, opened


class PartCountTests(TestCase):
    def test_persian_message_parts(self):
        self.assertEqual(sms_parts("س" * 70), 1)
        self.assertEqual(sms_parts("س" * 71), 2)
        self.assertEqual(sms_parts("س" * 134), 2)
        self.assertEqual(sms_parts("س" * 135), 3)

    def test_latin_message_parts(self):
        self.assertEqual(sms_parts("a" * 160), 1)
        self.assertEqual(sms_parts("a" * 161), 2)

    def test_real_absence_message_is_two_parts(self):
        text = "ولی گرامی، یاسین فلاحتی دانش‌آموز کلاس دهم شبکه در تاریخ 1405/08/11 غایب بود.\nمعاونت مدرسه"
        self.assertEqual(sms_parts(text), 2)


class WalletTests(Fixture):
    def test_default_monthly_share_is_fifty_thousand_toman(self):
        self.assertEqual(PlatformSettings._meta.get_field("sms_monthly_included").default, 50000)

    def test_message_spends_monthly_share_by_parts(self):
        entry, _ = self.send("س" * 71)

        self.assertEqual((entry.status, entry.cost_included, entry.cost_extra), ("sent", 800, 0))
        self.assertEqual(sms_wallet(self.school)["included_left"], 200)

    def test_share_runs_out_then_extra_balance_is_used(self):
        School.objects.filter(pk=self.school.pk).update(sms_balance=500)
        self.school.refresh_from_db()
        self.send()
        self.send()

        entry, _ = self.send()

        self.assertEqual((entry.status, entry.cost_included, entry.cost_extra), ("sent", 200, 200))
        self.assertEqual(self.school.sms_balance, 300)

    def test_no_credit_blocks_sending_and_tells_school_to_recharge(self):
        self.send()
        self.send()

        entry, opened = self.send()

        opened.assert_not_called()
        self.assertEqual(entry.status, "failed")
        self.assertIn("شارژ", entry.error)
        self.assertEqual((entry.cost_included, entry.cost_extra), (0, 0))

    def test_failed_delivery_is_refunded(self):
        School.objects.filter(pk=self.school.pk).update(sms_balance=500, sms_included_spent=1000)
        self.school.refresh_from_db()
        with mock.patch("deputy.sms._open", side_effect=OSError("down")):
            School.objects.filter(pk=self.school.pk).update(sms_included_month=sms_wallet(self.school)["month"])
            self.school.refresh_from_db()
            entry = send_sms("09120000000", SHORT, "absent", school=self.school)

        self.school.refresh_from_db()
        self.assertEqual(entry.status, "failed")
        self.assertEqual((entry.cost_included, entry.cost_extra), (0, 0))
        self.assertEqual((self.school.sms_balance, sms_wallet(self.school)["included_left"]), (500, 0))

    def test_new_month_restores_share_and_keeps_extra_balance(self):
        School.objects.filter(pk=self.school.pk).update(sms_included_month="1300-01", sms_included_spent=1000, sms_balance=70)
        self.school.refresh_from_db()

        wallet = sms_wallet(self.school)
        self.assertEqual((wallet["included_left"], wallet["balance"]), (1000, 70))

        entry, _ = self.send()
        self.assertEqual(entry.cost_included, 400)

    def test_server_panel_and_switched_off_school_cost_nothing(self):
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.school.refresh_from_db()

        entry, _ = self.send()

        self.assertEqual((entry.status, entry.cost_included, entry.cost_extra), ("simulated", 0, 0))

    def test_admin_test_message_costs_the_school_nothing(self):
        self.client.force_login(self.admin)
        with mock.patch("deputy.sms._open", return_value=OK):
            self.client.post(reverse("platform_sms"), {"action": "test", "phone": "09120000000"})
        self.school.refresh_from_db()
        self.assertEqual(sms_wallet(self.school)["included_left"], 1000)


class RechargeRequestTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)
        self.url = reverse("sms_charge")

    def request_charge(self, amount="100000"):
        return self.client.post(self.url, {"amount": amount, "reference": "1234"})

    def test_deputy_requests_recharge_and_balance_waits_for_approval(self):
        response = self.request_charge("۱۰۰۰۰۰")

        self.assertRedirects(response, self.url)
        payment = PaymentRequest.objects.get()
        self.assertEqual((payment.kind, payment.amount, payment.status), ("sms", 100000, "pending"))
        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 0)

    def test_amount_below_minimum_is_rejected(self):
        self.assertEqual(self.request_charge("1000").status_code, 200)
        self.assertFalse(PaymentRequest.objects.exists())

    def test_only_one_pending_recharge(self):
        self.request_charge()
        self.request_charge()
        self.assertEqual(PaymentRequest.objects.count(), 1)

    def test_pending_recharge_does_not_block_subscription_payment(self):
        plan = Plan.objects.create(name="سالانه", duration_days=365, price=100)
        self.request_charge()

        self.client.post(reverse("subscription"), {"plan": plan.pk, "reference": "1"})

        self.assertEqual(PaymentRequest.objects.filter(kind="plan").count(), 1)

    def test_approval_adds_to_balance_without_touching_subscription(self):
        School.objects.filter(pk=self.school.pk).update(sms_balance=10)
        self.request_charge()
        payment = PaymentRequest.objects.get()
        before = School.objects.get(pk=self.school.pk).access_until
        self.client.force_login(self.admin)

        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))

        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 100010)
        self.assertEqual(self.school.access_until, before)

    def test_approving_twice_adds_once(self):
        self.request_charge()
        payment = PaymentRequest.objects.get()
        self.client.force_login(self.admin)

        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))
        self.client.post(reverse("review_payment", args=[payment.pk, "approve"]))

        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 100000)

    def test_rejection_adds_nothing(self):
        self.request_charge()
        self.client.force_login(self.admin)

        self.client.post(reverse("review_payment", args=[PaymentRequest.objects.get().pk, "reject"]), {"note": "واریز نشد"})

        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 0)

    def test_sms_page_shows_wallet_and_recharge_link(self):
        page = self.client.get(reverse("sms"))
        self.assertContains(page, "شارژ ماهانه")
        self.assertContains(page, self.url)

    def test_recharge_page_does_not_promise_a_subscription(self):
        PlatformSettings.objects.update(payment_note="پس از تأیید، اشتراک مدرسه فعال می‌شود.")
        self.assertNotContains(self.client.get(self.url), "اشتراک مدرسه فعال می‌شود")

    def test_teacher_cannot_request_recharge(self):
        teacher = get_user_model().objects.create_user(username="teacher", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=teacher, school=self.school, role=SchoolAccount.TEACHER)
        self.client.force_login(teacher)
        self.assertEqual(self.request_charge().status_code, 403)


class PlatformControlTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_admin_adds_credit_from_school_page(self):
        self.client.post(reverse("platform_school_addons", args=[self.school.pk]), {"action": "sms_add", "amount": "۲۵۰۰۰"})
        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 25000)

    def test_sms_page_lists_remaining_credit_per_school(self):
        School.objects.filter(pk=self.school.pk).update(sms_balance=25000)
        self.assertContains(self.client.get(reverse("platform_sms")), "۲۵٬۰۰۰")

    def test_settings_page_edits_prices(self):
        site = PlatformSettings.get()
        response = self.client.post(reverse("platform_settings"), {
            "trial_days": site.trial_days, "expiry_warning_days": site.expiry_warning_days,
            "payment_note": site.payment_note, "sms_monthly_included": "60000", "sms_part_price": "250",
            "sms_charge_minimum": "30000", "accounting_price": "800000",
        })
        self.assertRedirects(response, reverse("platform_settings"))
        site.refresh_from_db()
        self.assertEqual(
            (site.sms_monthly_included, site.sms_part_price, site.sms_charge_minimum, site.accounting_price),
            (60000, 250, 30000, 800000),
        )

    def test_migration_rewords_only_untouched_default_plans(self):
        default = Plan.objects.create(name="الف", duration_days=30, price=1, description="دسترسی کامل به همهٔ امکانات سامانه")
        edited = Plan.objects.create(name="ب", duration_days=30, price=1, description="متن خود مدیر")

        import_module("deputy.migrations.0014_accounting_and_sms_credit").reword_default_plans(apps, None)

        default.refresh_from_db()
        edited.refresh_from_db()
        self.assertEqual(default.description, "دسترسی کامل به امکانات اصلی سامانه")
        self.assertEqual(edited.description, "متن خود مدیر")

    def test_plan_cards_state_the_monthly_sms_share(self):
        Plan.objects.create(name="ماهانه", duration_days=30, price=100)
        self.client.force_login(self.deputy)
        self.assertContains(self.client.get(reverse("subscription")), "۱٬۰۰۰ تومان شارژ پیامک در ماه")
