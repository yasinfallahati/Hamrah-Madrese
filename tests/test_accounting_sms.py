from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import AccountingEntry, School, SchoolAccount, SchoolClass, SMSLog, SMSSettings, Student
from deputy.utils import jalali

PASSWORD = "SafeSchoolPassword123!"


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class Fixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.deputy = users.create_user(username="deputy", password=PASSWORD)
        self.teacher = users.create_user(username="teacher", password=PASSWORD)
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم")
        self.klass2 = SchoolClass.objects.create(school=self.school, name="هشتم")
        self.arash = self.student("آرش", "رضایی", "09120000001")
        self.nima = self.student("نیما", "رضایی", "09120000001", klass=self.klass2)  # Arash's brother
        self.sara = self.student("سارا", "نیکو", "09120000002")
        self.today = timezone.localdate()
        self.client.force_login(self.deputy)

    def student(self, first, last, mobile, klass=None, school=None):
        return Student.objects.create(
            school=school or self.school, school_class=klass or self.klass, first_name=first, last_name=last,
            parent_mobile=mobile,
        )

    def entry(self, **fields):
        defaults = {"school": self.school, "kind": "income", "amount": 1000, "date": self.today, "title": "ثبت"}
        return AccountingEntry.objects.create(**{**defaults, **fields})

    def pay(self, student, amount="400000", **extra):
        data = {
            "kind": "income", "title": "شهریهٔ آبان", "amount": amount, "date": jalali(self.today),
            "category": "", "student": student.pk if student else "", **extra,
        }
        return self.client.post(reverse("accounting_entry_add"), data, follow=True)


class PaymentReceiptTests(Fixture):
    def test_receipt_tells_the_parent_the_amount_and_what_is_left(self):
        self.entry(kind="charge", amount=1_000_000, student=self.arash)

        response = self.pay(self.arash, send_receipt="on")

        log = SMSLog.objects.get()
        self.assertEqual((log.kind, log.phone, log.student), ("payment", "09120000001", self.arash))
        self.assertEqual(log.accounting_entry, AccountingEntry.objects.get(kind="income"))
        self.assertIn("۴۰۰٬۰۰۰ تومان", log.message)
        self.assertIn("شهریهٔ آبان", log.message)
        self.assertIn("مانده بدهی: ۶۰۰٬۰۰۰ تومان", log.message)
        self.assertContains(response, "شبیه‌سازی")

    def test_paying_ahead_shows_zero_balance(self):
        self.pay(self.arash, send_receipt="on")
        self.assertIn("مانده بدهی: ۰ تومان", SMSLog.objects.get().message)

    def test_no_receipt_unless_asked_or_when_it_does_not_apply(self):
        self.pay(self.arash)
        self.pay(None, send_receipt="on")
        self.pay(self.arash, send_receipt="on", kind="expense")
        self.assertFalse(SMSLog.objects.exists())
        self.assertEqual(AccountingEntry.objects.count(), 3)

    def test_missing_parent_mobile_records_the_payment_and_warns(self):
        Student.objects.filter(pk=self.sara.pk).update(parent_mobile="")
        response = self.pay(self.sara, send_receipt="on")
        self.assertTrue(AccountingEntry.objects.exists())
        self.assertFalse(SMSLog.objects.exists())
        self.assertContains(response, "رسید پیامک نشد")

    def test_receipt_box_follows_the_school_setting(self):
        def ticked():
            form = self.client.get(reverse("accounting")).context["entry_form"]
            return form["send_receipt"].value()

        self.assertTrue(ticked())
        SMSSettings.objects.filter(school=self.school).update(send_on_payment=False)
        self.assertFalse(ticked())


class DebtReminderTests(Fixture):
    def remind(self, *classes):
        return self.client.post(reverse("accounting_debt_sms"), {"classes": [k.pk for k in classes]}, follow=True)

    def test_class_reminder_reaches_each_debtor_family_with_the_amount(self):
        self.entry(kind="charge", amount=2_000_000, student=self.sara)
        self.entry(kind="income", amount=500_000, student=self.sara)

        response = self.remind(self.klass)

        log = SMSLog.objects.get()
        self.assertEqual((log.kind, log.phone, log.student), ("debt", "09120000002", self.sara))
        self.assertIn("سارا نیکو", log.message)
        self.assertIn("۱٬۵۰۰٬۰۰۰ تومان", log.message)
        self.assertContains(response, "۱ خانواده")

    def test_other_classes_are_left_alone(self):
        self.entry(kind="charge", amount=1000, student=self.sara)  # class دهم
        self.remind(self.klass2)  # class هشتم has no debtor
        self.assertFalse(SMSLog.objects.exists())

    def test_family_text_covers_children_in_other_classes_and_goes_once_a_day(self):
        self.entry(kind="charge", amount=1_000_000, student=self.arash)  # دهم
        self.entry(kind="charge", amount=700_000, student=self.nima)  # هشتم, same parent
        self.entry(kind="charge", amount=300_000, student=self.sara)  # دهم

        self.remind(self.klass)

        self.assertEqual(SMSLog.objects.filter(kind="debt").count(), 2)
        family = SMSLog.objects.get(phone="09120000001")
        self.assertIn("آرش رضایی و نیما رضایی", family.message)
        self.assertIn("دهم، هشتم", family.message)
        self.assertIn("۱٬۷۰۰٬۰۰۰ تومان", family.message)

        # Nima's class later the same day: his family already has the total.
        response = self.remind(self.klass2)
        self.assertEqual(SMSLog.objects.filter(kind="debt").count(), 2)
        self.assertContains(response, "امروز یادآوری رفته")

    def test_families_without_a_mobile_or_debt_are_skipped(self):
        Student.objects.filter(pk=self.sara.pk).update(parent_mobile="")
        self.entry(kind="charge", amount=1000, student=self.sara)
        self.entry(kind="charge", amount=1000, student=self.arash)
        self.entry(kind="income", amount=1000, student=self.arash)  # paid up
        self.remind(self.klass, self.klass2)
        self.assertFalse(SMSLog.objects.exists())

    def test_choosing_no_class_sends_nothing(self):
        self.entry(kind="charge", amount=1000, student=self.sara)
        response = self.client.post(reverse("accounting_debt_sms"), follow=True)
        self.assertContains(response, "دست‌کم یک کلاس")
        self.assertFalse(SMSLog.objects.exists())

    def test_slow_panel_leaves_reminders_for_the_cron_job(self):
        self.entry(kind="charge", amount=1000, student=self.sara)
        with mock.patch("deputy.views.send_queued_logs"):
            response = self.remind(self.klass)
        self.assertEqual(SMSLog.objects.get().status, "queued")
        self.assertContains(response, "در صف ارسال")

    def test_access_is_limited(self):
        other_class = SchoolClass.objects.create(school=self.other_school, name="x")
        stranger = self.student("بهار", "دوستی", "09120000009", klass=other_class, school=self.other_school)
        AccountingEntry.objects.create(
            school=self.other_school, kind="charge", amount=1000, date=self.today, title="x", student=stranger,
        )
        self.remind(other_class)  # another school's class is not a valid choice
        self.assertEqual(self.client.get(reverse("accounting_debt_sms")).status_code, 405)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(reverse("accounting_debt_sms"), {"classes": [self.klass.pk]}).status_code, 403)
        self.assertFalse(SMSLog.objects.exists())

    def test_page_offers_classes_with_debtors_not_single_students(self):
        self.entry(kind="charge", amount=1000, student=self.sara)
        page = self.client.get(reverse("accounting"))
        self.assertEqual([(k.pk, n) for k, n in page.context["debtor_classes"]], [(self.klass.pk, 1)])
        html = page.content.decode()
        debt_form = html[html.index('class="acc-debt-sms"'):]
        debt_form = debt_form[:debt_form.index("</form>")]
        self.assertIn(f'name="classes" value="{self.klass.pk}"', debt_form)
        self.assertNotIn(f'name="classes" value="{self.klass2.pk}"', debt_form)
        self.assertNotContains(page, "پیامک بدهی</button>")

    def test_student_page_lists_money_texts(self):
        self.entry(kind="charge", amount=1000, student=self.sara)
        self.remind(self.klass)
        page = self.client.get(reverse("accounting_student", args=[self.sara.pk]))
        self.assertContains(page, "یادآوری بدهی")
        self.assertNotContains(page, reverse("accounting_debt_sms"))


class AccountingTextsTests(Fixture):
    def save(self, **data):
        cfg = SMSSettings.get(self.school)
        payload = {"debt_template": cfg.debt_template, "payment_template": cfg.payment_template, "send_on_payment": "on"}
        return self.client.post(reverse("accounting_sms_settings"), {**payload, **data})

    def test_texts_are_saved_and_used(self):
        response = self.save(debt_template="بدهی {name}: {amount}")
        self.assertRedirects(response, f"{reverse('accounting')}#accounting-sms", fetch_redirect_response=False)
        self.entry(kind="charge", amount=1000, student=self.sara)
        self.client.post(reverse("accounting_debt_sms"), {"classes": [self.klass.pk]})
        self.assertEqual(SMSLog.objects.get().message, "بدهی سارا نیکو: ۱٬۰۰۰")

    def test_unknown_placeholders_are_refused(self):
        before = SMSSettings.get(self.school).debt_template
        for bad in ("{name.__class__}", "{balance}", "{amount:>99999999}"):
            with self.subTest(bad=bad):
                self.assertEqual(self.save(debt_template=bad).status_code, 200)
                self.assertEqual(SMSSettings.get(self.school).debt_template, before)
        self.assertEqual(self.save(payment_template="{x}").status_code, 200)


class ChartAndReportTests(Fixture):
    def page(self, **params):
        return self.client.get(reverse("accounting"), params)

    def test_chart_covers_twelve_months_with_this_month_last(self):
        self.entry(kind="income", amount=900)
        self.entry(kind="expense", amount=300, category="حقوق")
        self.entry(kind="income", amount=50, date=self.today - timedelta(days=500))  # outside the chart

        chart = self.page().context["chart"]

        self.assertEqual(len(chart["months"]), 12)
        self.assertEqual((chart["income"][-1], chart["expense"][-1], chart["net"][-1]), (900, 300, 600))
        self.assertEqual(sum(chart["income"]), 900)

    def test_expense_categories_group_the_tail_as_other(self):
        for index in range(8):
            self.entry(kind="expense", amount=100 + index, category=f"دسته {index}")
        self.entry(kind="expense", amount=5, category="")

        chart = self.page(period="all").context["chart"]

        self.assertEqual(len(chart["categories"]), 7)
        self.assertEqual(chart["categories"][-1], "سایر")
        self.assertEqual(sum(chart["category_totals"]), sum(100 + i for i in range(8)) + 5)

    def test_collection_rate(self):
        self.entry(kind="charge", amount=1000, student=self.arash)
        self.entry(kind="income", amount=250, student=self.arash)
        self.entry(kind="income", amount=9999)  # not a family payment
        self.assertEqual(self.page().context["collection_rate"], 25)

    def test_school_year_period_and_kind_filter(self):
        self.entry(kind="income", amount=100, title="درآمد امسال")
        self.entry(kind="expense", amount=40, title="هزینهٔ امسال")
        page = self.page(period="year", kind="expense")
        self.assertEqual(page.context["income"], 100)
        self.assertContains(page, "هزینهٔ امسال")
        self.assertNotContains(page, "درآمد امسال")

    def test_bad_query_values_fall_back(self):
        page = self.page(period="<script>", kind="'; drop")
        self.assertEqual((page.context["period"], page.context["kind"]), ("month", ""))

    def test_chart_data_cannot_break_out_of_the_script(self):
        self.entry(kind="expense", amount=10, category="</script><script>alert(1)</script>")
        self.assertNotContains(self.page(), "</script><script>alert(1)")
