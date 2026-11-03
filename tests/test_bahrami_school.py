from importlib import import_module
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from deputy.models import (
    GradeAssessment,
    PlatformSettings,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolSubject,
    Student,
    StudentGrade,
    TeachingAssignment,
)
from deputy.vocational_subjects import ACCOUNTING, NETWORK, PHOTO, SUBJECTS


class BahramiSetupTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه شهید بهرامی")
        self.other = School.objects.create(name="مدرسه دیگر")
        self.other_subject = SchoolSubject.objects.create(school=self.other, name="ورزش")
        user = get_user_model().objects.create_user("teacher-one", password="SafeSchoolPassword123!")
        self.teacher = SchoolAccount.objects.create(user=user, school=self.school, role=SchoolAccount.TEACHER)
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم شبکه")
        self.student = Student.objects.create(school=self.school, school_class=self.klass, first_name="الف", last_name="ب")

    def run_command(self, **options):
        out = StringIO()
        call_command("setup_bahrami_school", stdout=out, **options)
        return out.getvalue()

    def assign(self, subject_name, graded=False):
        subject = SchoolSubject.objects.create(school=self.school, name=subject_name)
        assignment = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass, subject=subject)
        if graded:
            assessment = GradeAssessment.objects.create(assignment=assignment, title="پودمان ۱")
            StudentGrade.objects.create(assessment=assessment, student=self.student, score=18)
        return assignment

    def test_renames_school_and_replaces_all_subjects(self):
        SchoolSubject.objects.create(school=self.school, name="وورد")
        self.run_command()
        self.school.refresh_from_db()
        self.assertEqual(self.school.name, "هنرستان شهید بهرامی")
        self.assertFalse(SchoolSubject.objects.filter(school=self.school, name="وورد").exists())
        expected = {name for majors in SUBJECTS.values() for names in majors.values() for name in names}
        self.assertEqual(set(SchoolSubject.objects.filter(school=self.school).values_list("name", flat=True)), expected)

    def test_every_grade_has_the_three_majors(self):
        self.run_command()
        for grade in ("10", "11", "12"):
            majors = set(SchoolSubject.objects.filter(school=self.school, grade=grade).values_list("major", flat=True))
            self.assertLessEqual({"", NETWORK, PHOTO, ACCOUNTING}, majors)

    def test_subjects_are_filed_under_grade_and_major(self):
        self.run_command()
        subject = SchoolSubject.objects.get(school=self.school, name="حسابداری حقوق و دستمزد")
        self.assertEqual((subject.grade, subject.major), ("10", ACCOUNTING))
        self.assertEqual(subject.group_label, "پایه دهم، حسابداری")
        self.assertEqual(SchoolSubject.objects.get(school=self.school, name="دین و زندگی (۳)").group_label, "پایه دوازدهم، درس‌های عمومی")

    def test_grades_survive_when_the_subject_has_an_official_name(self):
        assignment = self.assign("جغرافیا", graded=True)
        self.run_command()
        assignment.refresh_from_db()
        self.assertEqual(assignment.subject.name, "جغرافیای ایران")
        self.assertEqual(StudentGrade.objects.filter(student=self.student).count(), 1)

    def test_stops_and_changes_nothing_when_grades_have_no_official_subject(self):
        self.assign("درس ناشناس", graded=True)
        with self.assertRaises(CommandError):
            self.run_command()
        self.school.refresh_from_db()
        self.assertEqual(self.school.name, "مدرسه شهید بهرامی")
        self.assertTrue(SchoolSubject.objects.filter(school=self.school, name="درس ناشناس").exists())
        self.assertEqual(StudentGrade.objects.count(), 1)

    def test_assignment_without_grades_is_reported_when_removed(self):
        self.assign("وورد")
        output = self.run_command()
        self.assertIn("وورد", output)
        self.assertFalse(TeachingAssignment.objects.exists())

    def test_other_schools_are_untouched(self):
        self.run_command()
        self.other.refresh_from_db()
        self.assertEqual(self.other.name, "مدرسه دیگر")
        self.assertTrue(SchoolSubject.objects.filter(pk=self.other_subject.pk).exists())

    def test_dry_run_saves_nothing(self):
        SchoolSubject.objects.create(school=self.school, name="وورد")
        self.run_command(dry_run=True)
        self.school.refresh_from_db()
        self.assertEqual(self.school.name, "مدرسه شهید بهرامی")
        self.assertEqual(list(SchoolSubject.objects.filter(school=self.school).values_list("name", flat=True)), ["وورد"])

    def test_can_run_twice(self):
        self.run_command()
        count = SchoolSubject.objects.filter(school=self.school).count()
        self.run_command()
        self.assertEqual(SchoolSubject.objects.filter(school=self.school).count(), count)

    def test_assignment_form_groups_subjects(self):
        self.run_command()
        user = get_user_model().objects.create_user("deputy-one", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=self.school)
        self.client.force_login(user)
        response = self.client.get(reverse("teachers"))
        self.assertContains(response, '<optgroup label="پایه دهم، حسابداری">')
        self.assertContains(response, "پایه یازدهم، فتوگرافیک")
        self.assertContains(response, "حسابداری حقوق و دستمزد")


class ExistingSchoolsMigrationTests(TestCase):
    def test_approved_schools_get_the_panel_and_everyone_the_phone(self):
        migration = import_module("deputy.migrations.0016_support_and_subject_groups")
        approved = School.objects.create(name="قدیمی", uses_platform_sms=False)
        pending = School.objects.create(name="در انتظار", approval_status=School.PENDING, is_active=False)
        site = PlatformSettings.get()
        site.support_phone = ""
        site.save()

        migration.open_sms_and_set_support_phone(apps, None)

        approved.refresh_from_db()
        pending.refresh_from_db()
        site.refresh_from_db()
        self.assertTrue(approved.uses_platform_sms)
        self.assertFalse(pending.uses_platform_sms)
        self.assertEqual(site.support_phone, "09116721342")
