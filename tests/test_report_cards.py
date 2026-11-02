from io import BytesIO

import jdatetime
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from docx import Document

from deputy.models import (
    GradeAssessment,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolSubject,
    Student,
    StudentGrade,
    TeachingAssignment,
)
from deputy.subject_catalog import SUGGESTED_SUBJECTS, subject_sort_key
from deputy.utils import current_school_year, jalali
from deputy.word import report_card_docx


def sort_subjects(names):
    return sorted(names, key=subject_sort_key)


class SubjectOrderTests(TestCase):
    def test_general_subjects_come_before_vocational_ones(self):
        self.assertEqual(
            sort_subjects(["وورد", "ریاضی", "دانش فنی", "زبان", "دینی", "فارسی", "عربی", "شیمی"]),
            ["فارسی", "دینی", "عربی", "زبان", "ریاضی", "شیمی", "دانش فنی", "وورد"],
        )

    def test_arabic_textbook_name_is_not_mistaken_for_language(self):
        self.assertEqual(
            sort_subjects(["زبان انگلیسی ۱", "عربی، زبان قرآن ۱"]),
            ["عربی، زبان قرآن ۱", "زبان انگلیسی ۱"],
        )

    def test_spelling_variants_share_a_position(self):
        self.assertEqual(subject_sort_key("نگارش ۱")[0], subject_sort_key("نگارش")[0])
        self.assertEqual(subject_sort_key("قرآن")[0], subject_sort_key("قران")[0])
        self.assertEqual(subject_sort_key("عربي")[0], subject_sort_key("عربی")[0])

    def test_catalog_general_subjects_keep_their_catalog_order(self):
        names = SUGGESTED_SUBJECTS["10"]["subjects"][:12]
        self.assertEqual(sort_subjects(reversed(names)), names)


class ReportCardFixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.teacher = SchoolAccount.objects.create(
            user=users.create_user(username="teacher", password="SafeSchoolPassword123!"),
            school=self.school, role=SchoolAccount.TEACHER,
        )
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم شبکه")
        self.student = Student.objects.create(school=self.school, school_class=self.klass, first_name="یاسین", last_name="فلاحتی")
        self.other_student = Student.objects.create(school=self.school, school_class=self.klass, first_name="سارا", last_name="نیکو")
        self.url = reverse("report_card_issue", args=[self.student.pk])
        today = timezone.localdate()
        self.period = {
            "period": "monthly",
            "school_year": current_school_year(today),
            "month": jdatetime.date.fromgregorian(date=today).month,
        }
        self.client.force_login(self.deputy)

    def add_grade(self, subject_name, score, student=None):
        assignment = TeachingAssignment.objects.get_or_create(
            school_account=self.teacher, school_class=self.klass,
            subject=SchoolSubject.objects.get_or_create(school=self.school, name=subject_name)[0],
        )[0]
        StudentGrade.objects.create(
            assessment=GradeAssessment.objects.create(assignment=assignment, title="آزمون"),
            student=student or self.student, score=score,
        )

    def make_card(self, **fields):
        card = ReportCard.objects.create(
            school=self.school, student=self.student, title="کارنامهٔ ماهانهٔ آبان 1405",
            period="monthly", period_label="آبان 1405", overall_average="17.53", **fields,
        )
        ReportCardItem.objects.create(report_card=card, subject="وورد", grades=["18.5"], calculated_score="18.5", score="18.5")
        ReportCardItem.objects.create(report_card=card, subject="فارسی", grades=["16"], calculated_score="16", score="16")
        return card


class ReportCardOrderTests(ReportCardFixture):
    def test_issue_page_lists_subjects_in_curriculum_order(self):
        for name in ("وورد", "ریاضی", "فارسی"):
            self.add_grade(name, 15)

        html = self.client.get(self.url, self.period).content.decode()

        self.assertLess(html.index("<td>فارسی</td>"), html.index("<td>ریاضی</td>"))
        self.assertLess(html.index("<td>ریاضی</td>"), html.index("<td>وورد</td>"))

    def test_final_scores_stay_with_their_subjects(self):
        self.add_grade("وورد", 20)
        self.add_grade("فارسی", 12)

        self.client.post(self.url, {**self.period, "score_0": "12", "score_1": "20"})

        items = {item.subject: item.score for item in ReportCard.objects.get().items.all()}
        self.assertEqual((items["فارسی"], items["وورد"]), (12, 20))

    def test_print_page_and_word_file_use_curriculum_order(self):
        card = self.make_card()

        html = self.client.get(reverse("report_card_print", args=[card.pk])).content.decode()
        self.assertLess(html.index("<td>فارسی</td>"), html.index("<td>وورد</td>"))

        table = Document(BytesIO(report_card_docx(card))).tables[1]
        self.assertEqual([row.cells[0].text for row in table.rows[1:3]], ["فارسی", "وورد"])


class ReportCardPrintTests(ReportCardFixture):
    def page(self):
        return self.client.get(reverse("report_card_print", args=[self.make_card().pk]))

    def test_tables_are_not_height_limited(self):
        self.add_grade("فارسی", 15)
        self.assertContains(self.client.get(self.url, self.period), 'class="tbl full"')
        self.assertContains(self.page(), 'class="tbl full"')

    def test_print_page_matches_word_signatures(self):
        page = self.page()
        self.assertContains(page, "مهر و امضای مدیر مدرسه")
        self.assertContains(page, "امضای ولی دانش‌آموز")

    def test_print_page_uses_persian_digits(self):
        page = self.page()
        self.assertContains(page, "۱۷٫۵۳")
        self.assertContains(page, "۱۸٫۵")
        self.assertContains(page, "آبان ۱۴۰۵")
        self.assertContains(page, "نمرهٔ ۱")
        self.assertNotContains(page, "17.53")

    def test_print_page_shows_issue_date_without_time(self):
        card = self.make_card()
        page = self.client.get(reverse("report_card_print", args=[card.pk]))
        issued = timezone.localtime(card.created_at)
        persian_date = jalali(issued.date()).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        self.assertContains(page, f"تاریخ صدور: {persian_date}<")


class DuplicateReportCardTests(ReportCardFixture):
    def setUp(self):
        super().setUp()
        self.add_grade("فارسی", 15)
        self.data = {**self.period, "score_0": "15"}

    def issue(self, **extra):
        return self.client.post(self.url, {**self.data, **extra})

    def test_first_card_needs_no_confirmation(self):
        self.assertNotContains(self.client.get(self.url, self.period), "confirm_duplicate")
        self.assertEqual(self.issue().status_code, 302)
        self.assertEqual(ReportCard.objects.count(), 1)

    def test_same_period_warns_and_links_existing_card(self):
        self.issue()
        card = ReportCard.objects.get()

        page = self.client.get(self.url, self.period)

        self.assertContains(page, "قبلاً کارنامه صادر شده است")
        self.assertContains(page, 'name="confirm_duplicate"')
        self.assertContains(page, reverse("report_card_print", args=[card.pk]))

    def test_second_card_is_not_created_without_confirmation(self):
        self.issue()

        response = self.issue()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ReportCard.objects.count(), 1)
        self.assertContains(response, "تأیید کنید")

    def test_confirmed_second_card_is_created_and_keeps_the_first(self):
        self.issue()

        self.assertEqual(self.issue(confirm_duplicate="1").status_code, 302)

        self.assertEqual(ReportCard.objects.count(), 2)

    def test_other_period_does_not_warn(self):
        self.issue()
        other_month = 7 if self.period["month"] != 7 else 8

        page = self.client.get(self.url, {**self.period, "month": other_month})

        self.assertNotContains(page, "قبلاً کارنامه صادر شده است")

    def test_other_student_does_not_warn(self):
        self.issue()
        self.add_grade("فارسی", 18, student=self.other_student)

        page = self.client.get(reverse("report_card_issue", args=[self.other_student.pk]), self.period)

        self.assertNotContains(page, "قبلاً کارنامه صادر شده است")
