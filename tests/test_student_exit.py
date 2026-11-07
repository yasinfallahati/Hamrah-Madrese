from datetime import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from deputy.models import PlatformSettings, School, SchoolAccount, SchoolClass, SMSLog, SMSSettings, Student, StudentExit
from deputy.utils import fill_template, unknown_placeholders

KAVENEGAR_OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')
PASSWORD = "SafeSchoolPassword123!"


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class StudentExitTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.deputy = users.create_user(username="deputy", password=PASSWORD)
        self.teacher = users.create_user(username="teacher", password=PASSWORD)
        self.school = School.objects.create(name="مدرسه یک", uses_platform_sms=True)
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم شبکه")
        self.student = Student.objects.create(
            school=self.school, school_class=self.klass, first_name="آرش", last_name="رضایی",
            parent_mobile="09120000001",
        )
        self.client.force_login(self.deputy)

    def use_platform_panel(self):
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "PLATFORM-KEY"
        site.save()

    def leave(self, **fields):
        data = {"student": self.student.pk, "time": "11:00", "reason": "مراجعه به پزشک", **fields}
        return self.client.post(reverse("sms_exit"), data)

    def test_exit_texts_the_parent_with_time_and_reason(self):
        self.use_platform_panel()
        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            response = self.leave()

        self.assertRedirects(response, f"{reverse('sms')}#exit")
        mocked_open.assert_called_once()
        record = StudentExit.objects.get()
        self.assertEqual((record.student, record.time, record.reason), (self.student, time(11, 0), "مراجعه به پزشک"))
        self.assertEqual(record.created_by, self.deputy)
        log = SMSLog.objects.get()
        self.assertEqual((log.kind, log.status, log.phone), ("exit", "sent", "09120000001"))
        self.assertEqual(log.student_exit, record)
        self.assertIn("آرش رضایی", log.message)
        self.assertIn("دهم شبکه", log.message)
        self.assertIn("ساعت ۱۱:۰۰", log.message)
        self.assertIn("به علت مراجعه به پزشک", log.message)

    def test_persian_digits_in_the_time_are_accepted(self):
        self.leave(time="۱۱:۳۰")
        self.assertEqual(StudentExit.objects.get().time, time(11, 30))

    def test_school_with_sms_off_only_simulates(self):
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.use_platform_panel()
        with mock.patch("deputy.sms._open") as mocked_open:
            self.leave()

        mocked_open.assert_not_called()
        self.assertEqual(SMSLog.objects.get().status, "simulated")

    def test_double_submit_records_and_texts_once(self):
        self.leave()
        response = self.leave()

        self.assertEqual(StudentExit.objects.count(), 1)
        self.assertEqual(SMSLog.objects.count(), 1)
        self.assertContains(self.client.get(response.url), "قبلاً ثبت شده")

    def test_student_without_parent_mobile_is_recorded_without_sms(self):
        Student.objects.filter(pk=self.student.pk).update(parent_mobile="")

        self.leave()

        self.assertEqual(StudentExit.objects.count(), 1)
        self.assertFalse(SMSLog.objects.exists())

    def test_deputy_edits_the_exit_text(self):
        response = self.client.post(reverse("sms"), {
            "absent_template": SMSSettings.get(self.school).absent_template,
            "exit_template": "{name} ساعت {time} رفت. علت: {reason}",
        })
        self.assertRedirects(response, reverse("sms"))

        self.leave()

        self.assertEqual(SMSLog.objects.get().message, "آرش رضایی ساعت ۱۱:۰۰ رفت. علت: مراجعه به پزشک")

    def test_unknown_placeholder_in_exit_text_is_rejected(self):
        before = SMSSettings.get(self.school).exit_template
        for bad in ("{name.__class__}", "{student}", "علت {reason"):
            self.client.post(reverse("sms"), {
                "absent_template": SMSSettings.get(self.school).absent_template, "exit_template": bad,
            })
            self.assertEqual(SMSSettings.get(self.school).exit_template, before)

    def test_bad_input_is_refused(self):
        other_school = School.objects.create(name="مدرسه دو")
        other_class = SchoolClass.objects.create(school=other_school, name="الف")
        stranger = Student.objects.create(school=other_school, school_class=other_class, first_name="الف", last_name="ب")
        inactive = Student.objects.create(
            school=self.school, school_class=self.klass, first_name="ج", last_name="د", is_active=False,
        )
        cases = [
            {"student": stranger.pk},
            {"student": inactive.pk},
            {"student": "1 OR 1=1"},
            {"time": "25:00"},
            {"time": "11"},
            {"reason": "   "},
            {"reason": "ا" * 101},
        ]
        for fields in cases:
            with self.subTest(fields=fields):
                response = self.leave(**fields)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(StudentExit.objects.exists())
        self.assertFalse(SMSLog.objects.exists())

    def test_only_deputy_can_record_exits_and_only_by_post(self):
        self.assertEqual(self.client.get(reverse("sms_exit")).status_code, 405)
        self.client.force_login(self.teacher)
        self.leave()
        self.assertFalse(StudentExit.objects.exists())

    def test_panel_lists_todays_exits_and_preselects_student(self):
        self.leave()
        page = self.client.get(reverse("sms"), {"student": self.student.pk})

        self.assertContains(page, "خروج‌های امروز")
        self.assertContains(page, "مراجعه به پزشک")
        self.assertContains(page, f'<option value="{self.student.pk}" selected>')

    def test_students_list_links_to_exit_form(self):
        page = self.client.get(reverse("students"))
        self.assertContains(page, f"{reverse('sms')}?student={self.student.pk}#exit")


class TemplateHelperTests(TestCase):
    def test_fill_template_reads_no_attributes(self):
        self.assertEqual(fill_template("{name} {name.__class__} {other}", name="آرش"), "آرش {name.__class__} {other}")

    def test_unknown_placeholders(self):
        allowed = ("name", "time")
        self.assertEqual(unknown_placeholders("{name} {time}", allowed), set())
        self.assertEqual(unknown_placeholders("{name} {x}", allowed), {"x"})
        self.assertTrue(unknown_placeholders("{name.__class__}", allowed))
        self.assertTrue(unknown_placeholders("{name", allowed))
