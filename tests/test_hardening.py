"""Fixes from the site review: visitor address behind Nginx, future dates, safe SMS texts,
error logging and the absence SMS queue."""
import logging
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import (
    Attendance,
    AttendanceSubmission,
    PlatformSettings,
    School,
    SchoolAccount,
    SchoolClass,
    SMSLog,
    SMSSettings,
    Student,
)
from deputy.utils import client_ip, jalali

KAVENEGAR_OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')
PASSWORD = "SafeSchoolPassword123!"


class Fixture(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.deputy = users.create_user(username="deputy", password=PASSWORD)
        self.teacher = users.create_user(username="teacher", password=PASSWORD)
        self.school = School.objects.create(name="مدرسه یک", uses_platform_sms=True)
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.teacher_account = SchoolAccount.objects.create(
            user=self.teacher, school=self.school, role=SchoolAccount.TEACHER,
        )
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم شبکه")
        self.students = [
            Student.objects.create(
                school=self.school, school_class=self.klass, first_name=f"نام{i}", last_name="خانوادگی",
                parent_mobile=f"0912000000{i}",
            )
            for i in range(3)
        ]

    def use_platform_panel(self):
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "PLATFORM-KEY"
        site.save()


class VisitorAddressTests(Fixture):
    def login(self, real_ip, peer="127.0.0.1", password="wrong-guess"):
        extra = {"REMOTE_ADDR": peer}
        if real_ip:
            extra["HTTP_X_REAL_IP"] = real_ip
        return self.client.post(reverse("login"), {"username": "deputy", "password": password}, **extra)

    def test_address_comes_from_nginx_only_through_loopback(self):
        factory = RequestFactory()
        behind_nginx = factory.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="5.6.7.8")
        direct = factory.get("/", REMOTE_ADDR="203.0.113.9", HTTP_X_REAL_IP="5.6.7.8")
        garbage = factory.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="not-an-ip")
        self.assertEqual(client_ip(behind_nginx), "5.6.7.8")
        self.assertEqual(client_ip(direct), "203.0.113.9")
        self.assertEqual(client_ip(garbage), "127.0.0.1")
        with self.settings(TRUST_X_REAL_IP=False):
            self.assertEqual(client_ip(behind_nginx), "127.0.0.1")

    def test_a_stranger_cannot_lock_the_deputy_out(self):
        for _ in range(5):
            self.login("5.6.7.8")
        self.assertContains(self.login("5.6.7.8", password=PASSWORD), "تلاش ناموفق بیش از حد")

        response = self.login("9.9.9.9", password=PASSWORD)

        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)

    def test_a_direct_client_cannot_dodge_the_lock_with_a_fake_header(self):
        for index in range(5):
            self.login(f"5.6.7.{index}", peer="203.0.113.9")
        self.assertContains(self.login("9.9.9.9", peer="203.0.113.9", password=PASSWORD), "تلاش ناموفق بیش از حد")

    def test_signup_limit_is_per_visitor(self):
        from deputy.views import SIGNUPS_PER_IP_PER_HOUR, _over_hourly_limit

        factory = RequestFactory()
        first = factory.post("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="5.6.7.8")
        second = factory.post("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="9.9.9.9")
        for _ in range(SIGNUPS_PER_IP_PER_HOUR):
            self.assertFalse(_over_hourly_limit("signup", first, SIGNUPS_PER_IP_PER_HOUR))
        self.assertTrue(_over_hourly_limit("signup", first, SIGNUPS_PER_IP_PER_HOUR))
        self.assertFalse(_over_hourly_limit("signup", second, SIGNUPS_PER_IP_PER_HOUR))


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class FutureDateTests(Fixture):
    def test_deputy_cannot_record_absence_for_a_future_day(self):
        self.client.force_login(self.deputy)
        future = jalali(timezone.localdate() + timedelta(days=200))
        student = self.students[0]

        response = self.client.post(reverse("attendance"), {
            "class": self.klass.pk, "date": future, f"s{student.pk}": "absent",
        })

        self.assertRedirects(response, reverse("attendance"), fetch_redirect_response=False)
        self.assertFalse(Attendance.objects.exists())
        self.assertFalse(SMSLog.objects.exists())

    def test_bad_date_on_save_does_not_fall_back_to_today(self):
        self.client.force_login(self.deputy)
        self.client.post(reverse("attendance"), {
            "class": self.klass.pk, "date": "1405/13/40", f"s{self.students[0].pk}": "absent",
        })
        self.assertFalse(Attendance.objects.exists())

    def test_teacher_cannot_submit_a_future_day(self):
        self.client.force_login(self.teacher)
        future = jalali(timezone.localdate() + timedelta(days=1))
        self.client.post(reverse("teacher_attendance"), {"class": self.klass.pk, "date": future})
        self.assertFalse(AttendanceSubmission.objects.exists())

    def test_today_has_no_next_day_link(self):
        self.client.force_login(self.deputy)
        page = self.client.get(reverse("attendance"), {"class": self.klass.pk})
        self.assertContains(page, 'aria-disabled="true"')
        past = jalali(timezone.localdate() - timedelta(days=3))
        page = self.client.get(reverse("attendance"), {"class": self.klass.pk, "date": past})
        self.assertNotContains(page, 'aria-disabled="true"')


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class AbsenceTextTests(Fixture):
    def save_text(self, text):
        return self.client.post(reverse("sms"), {
            "absent_template": text, "exit_template": SMSSettings.get(self.school).exit_template,
        })

    def test_dangerous_placeholders_are_refused_without_a_server_error(self):
        self.client.force_login(self.deputy)
        before = SMSSettings.get(self.school).absent_template
        for text in ("{name.__foo}", "{name:>999999999}", "{name!r}", "{0}", "غیبت {name"):
            with self.subTest(text=text):
                self.assertEqual(self.save_text(text).status_code, 200)
                self.assertEqual(SMSSettings.get(self.school).absent_template, before)

    def test_saved_text_is_filled_in(self):
        self.client.force_login(self.deputy)
        self.save_text("غیبت {name} کلاس {klass}")
        student = self.students[0]
        self.client.post(reverse("attendance"), {"class": self.klass.pk, f"s{student.pk}": "absent"})
        self.assertEqual(SMSLog.objects.get().message, f"غیبت {student.full_name} کلاس {self.klass.name}")


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class AbsenceQueueTests(Fixture):
    def setUp(self):
        super().setUp()
        self.use_platform_panel()
        self.client.force_login(self.deputy)

    def mark_all_absent(self):
        data = {"class": self.klass.pk}
        data.update({f"s{s.pk}": "absent" for s in self.students})
        return self.client.post(reverse("attendance"), data, follow=True)

    def test_slow_panel_leaves_texts_in_the_queue_for_the_cron_job(self):
        # The request's time budget runs out before anything is sent.
        with mock.patch("deputy.views.send_queued_logs"):
            response = self.mark_all_absent()

        self.assertContains(response, "3 در صف ارسال")
        self.assertEqual(SMSLog.objects.filter(status="queued").count(), 3)

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            call_command("send_queued_sms", stdout=StringIO())

        self.assertEqual(mocked_open.call_count, 3)
        self.assertEqual(SMSLog.objects.filter(status="sent").count(), 3)

    def test_fast_panel_sends_within_the_request(self):
        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            response = self.mark_all_absent()
        self.assertNotContains(response, "در صف ارسال")
        self.assertEqual(SMSLog.objects.filter(status="sent").count(), 3)

    def test_saving_again_does_not_queue_a_second_text(self):
        with mock.patch("deputy.views.send_queued_logs"):
            self.mark_all_absent()
            student = self.students[0]
            self.client.post(reverse("attendance"), {"class": self.klass.pk, f"s{student.pk}": "late"})
            self.client.post(reverse("attendance"), {"class": self.klass.pk, f"s{student.pk}": "absent"})
        self.assertEqual(SMSLog.objects.filter(student=self.students[0], kind="absent").count(), 1)

    def test_approval_queues_and_cron_finishes(self):
        submission = AttendanceSubmission.objects.create(
            school=self.school, school_class=self.klass, teacher=self.teacher_account, date=timezone.localdate(),
        )
        for student in self.students:
            Attendance.objects.create(
                school=self.school, student=student, submission=submission, approved=False,
                date=submission.date, status=Attendance.ABSENT,
            )
        with mock.patch("deputy.views.send_queued_logs"):
            response = self.client.post(
                reverse("attendance_approval_action", args=[submission.pk, "approve"]), follow=True,
            )
        self.assertContains(response, "در صف ارسال")

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            call_command("send_queued_sms", stdout=StringIO())
        self.assertEqual(SMSLog.objects.filter(kind="absent", status="sent").count(), 3)

    def test_cron_job_does_nothing_with_an_empty_queue(self):
        with mock.patch("deputy.sms._open") as mocked_open:
            call_command("send_queued_sms", stdout=StringIO())
        mocked_open.assert_not_called()


class ErrorLoggingTests(TestCase):
    def test_django_errors_reach_stderr_even_without_debug(self):
        handlers = logging.getLogger("django").handlers
        self.assertTrue(any(isinstance(h, logging.StreamHandler) and not h.filters for h in handlers))
