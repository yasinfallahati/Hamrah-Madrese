from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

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


class GradeAccessFixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.platform_admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.teacher = users.create_user(username="teacher", password="SafeSchoolPassword123!")
        self.other_deputy = users.create_user(username="other-deputy", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        SchoolAccount.objects.create(user=self.other_deputy, school=self.other_school)
        teacher_account = SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        self.klass = SchoolClass.objects.create(school=self.school, name="هفتم الف")
        self.second_class = SchoolClass.objects.create(school=self.school, name="هشتم ب")
        self.student = Student.objects.create(school=self.school, school_class=self.klass, first_name="آرمان", last_name="یکتا")
        self.second_student = Student.objects.create(school=self.school, school_class=self.second_class, first_name="سارا", last_name="نیکو")
        assignment = TeachingAssignment.objects.create(
            school_account=teacher_account, school_class=self.klass,
            subject=SchoolSubject.objects.create(school=self.school, name="ریاضی"),
        )
        second_assignment = TeachingAssignment.objects.create(
            school_account=teacher_account, school_class=self.second_class,
            subject=SchoolSubject.objects.create(school=self.school, name="علوم"),
        )
        self.grade = StudentGrade.objects.create(
            assessment=GradeAssessment.objects.create(assignment=assignment, title="آزمون میان‌ترم"),
            student=self.student, score=14,
        )
        StudentGrade.objects.create(
            assessment=GradeAssessment.objects.create(assignment=second_assignment, title="پرسش کلاسی"),
            student=self.second_student, score=16,
        )
        self.report_card = ReportCard.objects.create(
            school=self.school, student=self.student, title="کارنامهٔ پایانی", overall_average=16, created_by=self.deputy,
        )
        self.item = ReportCardItem.objects.create(report_card=self.report_card, subject="ریاضی", calculated_score=15, score=15)
        ReportCardItem.objects.create(report_card=self.report_card, subject="علوم", calculated_score=17, score=17)

        other_class = SchoolClass.objects.create(school=self.other_school, name="هفتم الف")
        self.other_student = Student.objects.create(school=self.other_school, school_class=other_class, first_name="بهار", last_name="دوستی")
        other_teacher = SchoolAccount.objects.create(
            user=users.create_user(username="other-teacher", password="SafeSchoolPassword123!"),
            school=self.other_school, role=SchoolAccount.TEACHER,
        )
        other_assignment = TeachingAssignment.objects.create(
            school_account=other_teacher, school_class=other_class,
            subject=SchoolSubject.objects.create(school=self.other_school, name="ریاضی"),
        )
        self.other_grade = StudentGrade.objects.create(
            assessment=GradeAssessment.objects.create(assignment=other_assignment, title="آزمون مدرسه دو"),
            student=self.other_student, score=11,
        )
        other_card = ReportCard.objects.create(
            school=self.other_school, student=self.other_student, title="کارنامهٔ مدرسه دو", overall_average=11, created_by=self.other_deputy,
        )
        self.other_item = ReportCardItem.objects.create(report_card=other_card, subject="ریاضی", calculated_score=11, score=11)


class PlatformAdminHasNoGradeAccessTests(GradeAccessFixture):
    def test_school_detail_shows_no_grades(self):
        self.client.force_login(self.platform_admin)

        page = self.client.get(reverse("platform_school_detail", args=[self.school.pk]))

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.student.full_name)
        self.assertNotContains(page, "آزمون میان‌ترم")
        self.assertNotContains(page, "کارنامهٔ پایانی")
        self.assertNotContains(page, "نمره")

    def test_old_edit_addresses_are_gone(self):
        self.client.force_login(self.platform_admin)
        for name in ("platform_grade_edit", "platform_report_card_score_edit"):
            with self.assertRaises(NoReverseMatch):
                reverse(name, args=[1])

        self.assertEqual(self.client.post(f"/management/grades/{self.grade.pk}/edit/", {"score": "1"}).status_code, 404)
        self.assertEqual(self.client.post(f"/management/report-card-items/{self.item.pk}/edit/", {"score": "1"}).status_code, 404)
        self.grade.refresh_from_db()
        self.assertEqual(self.grade.score, 14)

    def test_school_grade_pages_refuse_platform_admin(self):
        self.client.force_login(self.platform_admin)

        self.assertRedirects(self.client.get(reverse("school_grades")), reverse("school_management"))
        self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "1"})
        self.client.post(reverse("report_item_edit", args=[self.item.pk]), {"score": "1"})

        self.grade.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual((self.grade.score, self.item.score), (14, 15))

    def test_report_item_text_hides_score_on_django_admin_delete_pages(self):
        self.assertEqual(str(self.item), "ریاضی")

    def test_django_admin_does_not_expose_grades(self):
        self.client.force_login(self.platform_admin)
        for model in ("gradeassessment", "studentgrade", "reportcard", "reportcarditem"):
            self.assertEqual(self.client.get(f"/admin/deputy/{model}/").status_code, 404, model)


class DeputyGradeTests(GradeAccessFixture):
    def page(self, **params):
        self.client.force_login(self.deputy)
        return self.client.get(reverse("school_grades"), params)

    def test_deputy_sees_only_own_school_grades(self):
        page = self.page()

        self.assertContains(page, "آزمون میان‌ترم")
        self.assertNotContains(page, "آزمون مدرسه دو")

    def test_deputy_sees_only_own_school_report_cards(self):
        page = self.page(tab="report")

        self.assertContains(page, "کارنامهٔ پایانی")
        self.assertNotContains(page, "کارنامهٔ مدرسه دو")

    def test_filters_narrow_grades_by_class_and_name(self):
        by_class = self.page(**{"class": self.second_class.pk})
        self.assertContains(by_class, "پرسش کلاسی")
        self.assertNotContains(by_class, "آزمون میان‌ترم")

        by_name = self.page(q="یکتا")
        self.assertContains(by_name, "آزمون میان‌ترم")
        self.assertNotContains(by_name, "پرسش کلاسی")

    def test_deputy_edits_grade(self):
        self.client.force_login(self.deputy)

        response = self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "18.5"})

        self.assertRedirects(response, reverse("school_grades"))
        self.grade.refresh_from_db()
        self.assertEqual(self.grade.score, Decimal("18.5"))

    def test_out_of_range_grade_is_rejected(self):
        self.client.force_login(self.deputy)

        self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "21"})

        self.grade.refresh_from_db()
        self.assertEqual(self.grade.score, 14)

    def test_report_score_edit_recalculates_average(self):
        self.client.force_login(self.deputy)

        response = self.client.post(reverse("report_item_edit", args=[self.item.pk]), {"score": "19"})

        self.assertRedirects(response, f"{reverse('school_grades')}?tab=report")
        self.item.refresh_from_db()
        self.report_card.refresh_from_db()
        self.assertEqual(self.item.score, 19)
        self.assertEqual(self.report_card.overall_average, 18)

    def test_edit_returns_to_filtered_page_but_not_to_other_sites(self):
        self.client.force_login(self.deputy)
        back = f"{reverse('school_grades')}?q=x"

        response = self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "15", "next": back})
        self.assertRedirects(response, back)

        response = self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "15", "next": "https://evil.example/"})
        self.assertRedirects(response, reverse("school_grades"))

    def test_other_school_grades_cannot_be_edited(self):
        self.client.force_login(self.deputy)

        self.assertEqual(self.client.post(reverse("grade_edit", args=[self.other_grade.pk]), {"score": "1"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("report_item_edit", args=[self.other_item.pk]), {"score": "1"}).status_code, 404)

        self.other_grade.refresh_from_db()
        self.other_item.refresh_from_db()
        self.assertEqual((self.other_grade.score, self.other_item.score), (11, 11))

    def test_teacher_cannot_use_deputy_grade_pages(self):
        self.client.force_login(self.teacher)

        self.assertEqual(self.client.get(reverse("school_grades")).status_code, 403)
        self.assertEqual(self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "1"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("report_item_edit", args=[self.item.pk]), {"score": "1"}).status_code, 403)

    def test_edit_requires_post(self):
        self.client.force_login(self.deputy)

        self.assertEqual(self.client.get(reverse("grade_edit", args=[self.grade.pk])).status_code, 405)

    def test_expired_school_cannot_edit(self):
        School.objects.filter(pk=self.school.pk).update(access_until=timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.deputy)

        response = self.client.post(reverse("grade_edit", args=[self.grade.pk]), {"score": "1"})

        self.assertRedirects(response, reverse("subscription"))
        self.grade.refresh_from_db()
        self.assertEqual(self.grade.score, 14)

    def test_sidebar_links_to_grades_for_deputy_only(self):
        link = reverse("school_grades")
        self.client.force_login(self.deputy)
        self.assertContains(self.client.get(reverse("students")), f'href="{link}"')
        self.client.force_login(self.platform_admin)
        self.assertNotContains(self.client.get(reverse("school_management")), f'href="{link}"')
