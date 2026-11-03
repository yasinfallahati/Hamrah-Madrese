from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from deputy.models import (
    AccountingEntry,
    AccountingNote,
    PaymentRequest,
    School,
    SchoolAccount,
    SchoolClass,
    Student,
)
from deputy.utils import jalali


class Fixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.teacher = users.create_user(username="teacher", password="SafeSchoolPassword123!")
        self.other_deputy = users.create_user(username="other", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        SchoolAccount.objects.create(user=self.other_deputy, school=self.other_school)
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم")
        self.student = Student.objects.create(school=self.school, school_class=self.klass, first_name="یاسین", last_name="فلاحتی", parent_mobile="09120000001")
        self.student2 = Student.objects.create(school=self.school, school_class=self.klass, first_name="سارا", last_name="نیکو", parent_mobile="09120000002")
        other_class = SchoolClass.objects.create(school=self.other_school, name="دهم")
        self.other_student = Student.objects.create(school=self.other_school, school_class=other_class, first_name="بهار", last_name="دوستی")
        self.today = timezone.localdate()
        self.url = reverse("accounting")

    def entry(self, **fields):
        defaults = {"school": self.school, "kind": "income", "amount": 1000, "date": self.today, "title": "ثبت"}
        return AccountingEntry.objects.create(**{**defaults, **fields})


class AccessTests(Fixture):
    def test_menu_shows_accounting_without_a_lock(self):
        self.client.force_login(self.deputy)
        page = self.client.get(reverse("students"))
        self.assertContains(page, self.url)

    def test_accounting_is_open_without_any_purchase(self):
        self.client.force_login(self.deputy)

        page = self.client.get(self.url)

        self.assertContains(page, 'name="title"')
        self.assertNotContains(page, 'name="reference"')
        self.assertNotContains(page, "تمدید سالانه")

    def test_trial_school_can_use_the_tools(self):
        School.objects.filter(pk=self.school.pk).update(on_trial=True, access_until=self.today + timedelta(days=30))
        self.client.force_login(self.deputy)

        self.client.post(reverse("accounting_entry_add"), {"kind": "income", "title": "x", "amount": "1", "date": jalali(self.today)})

        self.assertTrue(AccountingEntry.objects.exists())

    def test_old_expired_addon_date_does_not_lock_anything(self):
        School.objects.filter(pk=self.school.pk).update(accounting_until=self.today - timedelta(days=1))
        self.entry(title="ثبت قدیمی")
        self.client.force_login(self.deputy)

        self.assertContains(self.client.get(self.url), "ثبت قدیمی")

    def test_expired_subscription_still_closes_accounting(self):
        School.objects.filter(pk=self.school.pk).update(access_until=self.today - timedelta(days=1))
        self.client.force_login(self.deputy)

        self.assertRedirects(self.client.get(self.url), reverse("subscription"))

    def test_teacher_cannot_open_accounting(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_old_pending_purchase_can_still_be_reviewed(self):
        payment = PaymentRequest.objects.create(
            school=self.school, kind=PaymentRequest.ACCOUNTING, plan_name="حسابداری سالانه", duration_days=365, amount=700000,
        )
        self.client.force_login(self.admin)

        self.client.post(reverse("review_payment", args=[payment.pk, "reject"]))

        payment.refresh_from_db()
        self.assertEqual(payment.status, PaymentRequest.REJECTED)

    def test_platform_admin_cannot_read_school_books(self):
        self.entry(title="رقم محرمانه")
        self.client.force_login(self.admin)

        self.assertRedirects(self.client.get(self.url), reverse("school_management"))
        self.assertNotContains(self.client.get(reverse("platform_school_detail", args=[self.school.pk])), "رقم محرمانه")
        self.assertEqual(self.client.get("/admin/deputy/accountingentry/").status_code, 404)


class BooksTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)

    def add(self, **data):
        payload = {"kind": "income", "title": "شهریه", "amount": "۱۰۰۰۰۰", "date": jalali(self.today), "category": "", "student": ""}
        return self.client.post(reverse("accounting_entry_add"), {**payload, **data})

    def test_add_income_with_persian_digits(self):
        self.assertRedirects(self.add(), self.url)
        self.assertEqual(AccountingEntry.objects.get().amount, 100000)

    def test_summary_totals(self):
        self.entry(kind="income", amount=900)
        self.entry(kind="expense", amount=300)
        self.entry(kind="charge", amount=500, student=self.student)

        page = self.client.get(self.url)

        self.assertEqual((page.context["income"], page.context["expense"], page.context["net"]), (900, 300, 600))
        self.assertEqual(page.context["total_debt"], 500)

    def test_negative_net_shows_the_real_difference(self):
        self.entry(kind="income", amount=100)
        self.entry(kind="expense", amount=700)

        page = self.client.get(self.url)

        self.assertEqual(page.context["net"], -600)
        self.assertContains(page, "-۶۰۰")

    def test_summary_can_limit_to_this_month(self):
        old = self.today - timedelta(days=70)
        self.entry(kind="income", amount=900, date=old)
        self.entry(kind="income", amount=100)

        self.assertEqual(self.client.get(self.url).context["income"], 100)
        self.assertEqual(self.client.get(self.url, {"period": "all"}).context["income"], 1000)

    def test_student_debt_is_charges_minus_payments(self):
        self.entry(kind="charge", amount=1000, student=self.student)
        self.entry(kind="income", amount=400, student=self.student)
        self.entry(kind="income", amount=5000)

        debtors = self.client.get(self.url).context["debtors"]

        self.assertEqual([(s.pk, s.debt) for s in debtors], [(self.student.pk, 600)])

    def test_fully_paid_student_is_not_a_debtor(self):
        self.entry(kind="charge", amount=1000, student=self.student)
        self.entry(kind="income", amount=1000, student=self.student)
        self.assertEqual(list(self.client.get(self.url).context["debtors"]), [])

    def test_charge_requires_a_student(self):
        self.assertEqual(self.add(kind="charge").status_code, 200)
        self.assertFalse(AccountingEntry.objects.exists())

    def test_invalid_values_are_rejected(self):
        self.assertEqual(self.add(amount="0").status_code, 200)
        self.assertEqual(self.add(date="نامعتبر").status_code, 200)
        self.assertFalse(AccountingEntry.objects.exists())

    def test_other_school_student_is_rejected(self):
        self.assertEqual(self.add(student=self.other_student.pk).status_code, 200)
        self.assertFalse(AccountingEntry.objects.exists())

    def test_bulk_charge_for_a_class(self):
        response = self.client.post(reverse("accounting_bulk_charge"), {
            "title": "شهریه مهر", "amount": "2000000", "date": jalali(self.today), "classes": [self.klass.pk],
        })

        self.assertRedirects(response, self.url)
        rows = AccountingEntry.objects.filter(kind="charge", title="شهریه مهر")
        self.assertEqual(sorted(rows.values_list("student_id", flat=True)), sorted([self.student.pk, self.student2.pk]))
        self.assertEqual({row.amount for row in rows}, {2000000})

    def test_inactive_student_is_skipped_in_bulk_charge(self):
        Student.objects.filter(pk=self.student2.pk).update(is_active=False)
        self.client.post(reverse("accounting_bulk_charge"), {
            "title": "x", "amount": "1", "date": jalali(self.today), "classes": [self.klass.pk],
        })
        self.assertEqual(AccountingEntry.objects.count(), 1)

    def test_delete_entry(self):
        entry = self.entry()
        self.assertRedirects(self.client.post(reverse("accounting_entry_delete", args=[entry.pk])), self.url)
        self.assertFalse(AccountingEntry.objects.exists())

    def test_other_school_data_is_invisible_and_untouchable(self):
        theirs = self.entry(school=self.other_school, title="مال مدرسه دو", student=self.other_student)

        self.assertNotContains(self.client.get(self.url, {"period": "all"}), "مال مدرسه دو")
        self.assertEqual(self.client.post(reverse("accounting_entry_delete", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("accounting_student", args=[self.other_student.pk])).status_code, 404)
        self.assertTrue(AccountingEntry.objects.filter(pk=theirs.pk).exists())

    def test_student_page_shows_contact_history_and_notes(self):
        self.entry(kind="charge", amount=1000, student=self.student, title="شهریه آبان")
        url = reverse("accounting_student", args=[self.student.pk])

        self.assertRedirects(self.client.post(url, {"text": "با ولی تماس گرفته شد"}), url)

        page = self.client.get(url)
        self.assertContains(page, "09120000001")
        self.assertContains(page, "شهریه آبان")
        self.assertContains(page, "با ولی تماس گرفته شد")
        self.assertEqual(AccountingNote.objects.get().student, self.student)
