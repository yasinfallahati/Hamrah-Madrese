from datetime import date, datetime, time, timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import (
    AccessRequest,
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    School,
    SchoolAccount,
    SchoolBell,
    SchoolClass,
    SchoolSubject,
    SMSLog,
    SMSSettings,
    Student,
    StudentExit,
    StudentNote,
    TeachingAssignment,
    TimetableSlot,
    weekday_index,
)
from deputy.school_day import principal_report_text
from deputy.utils import jalali

PASSWORD = "SafeSchoolPassword123!"
SUNDAY = date(2026, 11, 8)


def at(day, hour, minute=0):
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute))


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class Fixture(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        self.deputy = self.account("deputy", self.school, SchoolAccount.DEPUTY)
        self.teacher = self.account("bazyar", self.school, SchoolAccount.TEACHER, "مریم", "بازیار")
        self.klass = SchoolClass.objects.create(school=self.school, name="هفتم الف")
        self.klass2 = SchoolClass.objects.create(school=self.school, name="هفتم ب")
        subject = SchoolSubject.objects.create(school=self.school, name="فارسی")
        self.assignment = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass, subject=subject)
        self.assignment2 = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass2, subject=subject)
        self.bell1 = SchoolBell.objects.create(school=self.school, number=1, start_time=time(8), end_time=time(9, 15))
        self.bell2 = SchoolBell.objects.create(school=self.school, number=2, start_time=time(9, 30), end_time=time(10, 45))
        # Sundays: bell 1 with class A, bell 2 with class B.
        TimetableSlot.objects.create(assignment=self.assignment, bell=self.bell1, weekday=weekday_index(SUNDAY))
        TimetableSlot.objects.create(assignment=self.assignment2, bell=self.bell2, weekday=weekday_index(SUNDAY))
        self.arash = Student.objects.create(school=self.school, school_class=self.klass, first_name="آرش", last_name="رضایی", parent_mobile="09120000001")

    def account(self, username, school, role, first="", last=""):
        user = get_user_model().objects.create_user(username=username, password=PASSWORD, first_name=first, last_name=last)
        return SchoolAccount.objects.create(user=user, school=school, role=role)

    def clock(self, moment):
        return mock.patch("django.utils.timezone.now", return_value=moment)

    def send_sheet(self, klass=None, day=SUNDAY, bell=None):
        return self.client.post(reverse("teacher_attendance"), {
            "class": (klass or self.klass).pk, "date": jalali(day), "bell": (bell or self.bell1).pk, f"s{self.arash.pk}": "absent",
        })


class TeacherAccessTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.teacher.user)

    def test_teacher_works_with_the_class_during_their_bell(self):
        with self.clock(at(SUNDAY, 8, 30)):
            self.send_sheet()
            page = self.client.get(reverse("teacher_attendance"), {"class": self.klass.pk, "date": jalali(SUNDAY), "bell": self.bell1.pk})
        self.assertEqual(AttendanceSubmission.objects.count(), 1)
        self.assertContains(page, "زنگ شما با این کلاس است")

    def test_a_few_minutes_after_the_bell_still_count(self):
        with self.clock(at(SUNDAY, 9, 20)):
            self.send_sheet()
        self.assertEqual(AttendanceSubmission.objects.count(), 1)

    def test_other_times_classes_and_days_are_closed(self):
        cases = [
            (at(SUNDAY, 11), self.klass, SUNDAY),  # after the bell
            (at(SUNDAY, 8, 30), self.klass2, SUNDAY),  # class B is in bell 2
            (at(SUNDAY, 8, 30), self.klass, SUNDAY - timedelta(days=7)),  # another day
        ]
        for moment, klass, day in cases:
            with self.subTest(klass=klass.name, day=day), self.clock(moment):
                self.send_sheet(klass=klass, day=day)
                page = self.client.get(reverse("teacher_attendance"), {"class": klass.pk, "date": jalali(day), "bell": self.bell1.pk})
                self.assertContains(page, "درخواست اجازه از معاون")
                self.assertNotContains(page, "ارسال برای تأیید معاون")
        self.assertFalse(AttendanceSubmission.objects.exists())

    def test_grades_follow_the_same_rule(self):
        url = reverse("teacher_grades", args=[self.assignment.pk])
        data = {"title": "پرسش", f"score_{self.arash.pk}": "18"}
        with self.clock(at(SUNDAY, 12)):
            self.assertContains(self.client.get(url), "درخواست اجازه از معاون")
            self.client.post(url, data)
        self.assertFalse(GradeAssessment.objects.exists())
        with self.clock(at(SUNDAY, 8, 30)):
            self.client.post(url, data)
        self.assertTrue(GradeAssessment.objects.exists())

    def test_request_grant_and_expiry(self):
        with self.clock(at(SUNDAY, 12)):
            self.client.post(reverse("access_request"), {"class": self.klass.pk, "reason": "اصلاح نمره"})
            self.client.post(reverse("access_request"), {"class": self.klass.pk, "reason": "دوباره"})
        self.assertEqual(AccessRequest.objects.count(), 1)
        request_row = AccessRequest.objects.get()
        self.client.force_login(self.deputy.user)
        with self.clock(at(SUNDAY, 12, 5)):
            self.client.post(reverse("access_decide", args=[request_row.pk, "approve"]))
        request_row.refresh_from_db()
        self.assertEqual(request_row.expires_at, at(SUNDAY, 13, 5))

        self.client.force_login(self.teacher.user)
        with self.clock(at(SUNDAY, 12, 30)):
            self.send_sheet(day=SUNDAY - timedelta(days=7))  # any day of that class while granted
        self.assertEqual(AttendanceSubmission.objects.count(), 1)
        with self.clock(at(SUNDAY, 13, 10)):
            self.send_sheet(day=SUNDAY - timedelta(days=14))
        self.assertEqual(AttendanceSubmission.objects.count(), 1)

    def test_request_needs_a_reason_and_an_own_class(self):
        stranger = SchoolClass.objects.create(school=self.school, name="نهم")
        self.client.post(reverse("access_request"), {"class": self.klass.pk, "reason": "   "})
        self.assertEqual(self.client.post(reverse("access_request"), {"class": stranger.pk, "reason": "x"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("access_request")).status_code, 405)
        self.assertFalse(AccessRequest.objects.exists())

    def test_school_without_a_timetable_stays_open(self):
        TimetableSlot.objects.all().delete()
        with self.clock(at(SUNDAY, 15)):
            self.send_sheet()
        self.assertEqual(AttendanceSubmission.objects.count(), 1)


class DeputyAccessPageTests(Fixture):
    def setUp(self):
        super().setUp()
        self.row = AccessRequest.objects.create(school=self.school, teacher=self.teacher, school_class=self.klass, reason="اصلاح نمره")
        self.client.force_login(self.deputy.user)

    def test_page_lists_and_badge_counts(self):
        page = self.client.get(reverse("access_requests"))
        self.assertContains(page, "اصلاح نمره")
        self.assertContains(page, "تأیید برای یک ساعت")
        self.assertContains(self.client.get(reverse("dashboard")), "درخواست اجازهٔ دبیر")

    def test_reject_and_revoke(self):
        self.client.post(reverse("access_decide", args=[self.row.pk, "reject"]))
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, "rejected")
        other = AccessRequest.objects.create(school=self.school, teacher=self.teacher, school_class=self.klass2, reason="x")
        self.client.post(reverse("access_decide", args=[other.pk, "approve"]))
        self.client.post(reverse("access_decide", args=[other.pk, "revoke"]))
        other.refresh_from_db()
        self.assertFalse(other.is_active)

    def test_only_the_schools_deputy_decides(self):
        self.client.force_login(self.teacher.user)
        self.assertEqual(self.client.post(reverse("access_decide", args=[self.row.pk, "approve"])).status_code, 403)
        outsider = self.account("other", self.other_school, SchoolAccount.DEPUTY)
        self.client.force_login(outsider.user)
        self.assertEqual(self.client.post(reverse("access_decide", args=[self.row.pk, "approve"])).status_code, 404)
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, "pending")


class PrincipalReportTests(Fixture):
    def setUp(self):
        super().setUp()
        SMSSettings.objects.update_or_create(school=self.school, defaults={"send_principal_report": True, "principal_mobile": "09129990000"})

    def run_command(self, moment):
        with self.clock(moment):
            call_command("send_principal_reports", stdout=StringIO())

    def test_text_sums_up_the_day(self):
        sheet = AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=SUNDAY, bell=self.bell1, status="approved")
        Attendance.objects.create(school=self.school, student=self.arash, date=SUNDAY, bell=self.bell1, status="absent", submission=sheet)
        StudentNote.objects.create(school=self.school, student=self.arash, date=SUNDAY, text="x")
        text = principal_report_text(self.school, SUNDAY, time(13))
        self.assertIn("مدرسه یک", text)
        self.assertIn("غایب ۱", text)
        self.assertIn("یادداشت انضباطی ۱", text)
        self.assertIn("بیشترین غیبت: هفتم الف", text)

    def test_sent_once_after_one_oclock(self):
        self.run_command(at(SUNDAY, 12, 50))
        self.assertFalse(SMSLog.objects.exists())
        self.run_command(at(SUNDAY, 13, 0))
        self.run_command(at(SUNDAY, 13, 10))
        log = SMSLog.objects.get()
        self.assertEqual((log.kind, log.phone), ("principal_report", "09129990000"))

    def test_not_on_friday_and_not_when_off(self):
        self.run_command(at(date(2026, 11, 13), 14))  # a Friday
        SMSSettings.objects.filter(school=self.school).update(send_principal_report=False)
        self.run_command(at(SUNDAY, 14))
        self.assertFalse(SMSLog.objects.exists())

    def test_settings_form_and_send_now(self):
        self.client.force_login(self.deputy.user)
        url = reverse("sms_principal_report")
        self.client.post(url, {"send_principal_report": "on", "principal_mobile": "۰۹۱۲۳۴۵۶۷۸۹"})
        self.assertEqual(SMSSettings.get(self.school).principal_mobile, "09123456789")
        self.assertEqual(self.client.post(url, {"send_principal_report": "on", "principal_mobile": ""}).status_code, 200)
        self.assertEqual(self.client.post(url, {"principal_mobile": "123"}).status_code, 200)
        self.client.post(url, {"send_principal_report": "on", "principal_mobile": "09123456789", "send_now": "1"})
        self.assertEqual(SMSLog.objects.filter(kind="principal_report").count(), 1)
        self.assertContains(self.client.get(reverse("sms")), "گزارش روزانه برای مدیر")


class StudentFileTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy.user)
        sheet = AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=SUNDAY, bell=self.bell1, status="approved")
        Attendance.objects.create(school=self.school, student=self.arash, date=SUNDAY, bell=self.bell1, status="absent", submission=sheet)
        Attendance.objects.create(school=self.school, student=self.arash, date=SUNDAY - timedelta(days=1), status="late")
        StudentExit.objects.create(school=self.school, student=self.arash, date=SUNDAY, time=time(10, 50), reason="مراجعه به پزشک")
        self.url = reverse("student_file", args=[self.arash.pk])

    def test_file_archives_everything(self):
        self.client.post(self.url, {"student": self.arash.pk, "date": jalali(timezone.localdate()), "text": "پنجرهٔ کلاس را شکست."})
        page = self.client.get(self.url)
        kinds = [event["kind"] for event in page.context["events"]]
        self.assertEqual(sorted(kinds), ["absent", "exit", "late", "note"])
        self.assertEqual(page.context["summary"]["absent_days"], 1)
        self.assertContains(page, "مراجعه به پزشک")
        self.assertContains(page, "پنجرهٔ کلاس را شکست.")
        self.assertContains(page, "مریم بازیار")
        self.assertFalse(SMSLog.objects.exists())

    def test_filter_by_kind_and_list_counts(self):
        page = self.client.get(self.url, {"kind": "exit"})
        self.assertEqual([e["kind"] for e in page.context["events"]], ["exit"])
        listing = self.client.get(reverse("student_files"))
        row = listing.context["page"].object_list[0]
        self.assertEqual((row.absent_days, row.late_count, row.exit_count), (1, 1, 1))

    def test_bad_notes_are_refused_and_delete_works(self):
        future = jalali(timezone.localdate() + timedelta(days=1))
        for fields in ({"text": "  "}, {"text": "ا" * 1001}, {"date": future}):
            data = {"student": self.arash.pk, "date": jalali(timezone.localdate()), "text": "x", **fields}
            self.assertEqual(self.client.post(self.url, data).status_code, 200)
        self.assertFalse(StudentNote.objects.exists())
        note = StudentNote.objects.create(school=self.school, student=self.arash, date=SUNDAY, text="y")
        self.assertRedirects(self.client.post(reverse("note_delete", args=[note.pk])), self.url)

    def test_private_to_the_deputy_of_the_school(self):
        note = StudentNote.objects.create(school=self.school, student=self.arash, date=SUNDAY, text="محرمانه")
        self.client.force_login(self.teacher.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        outsider = self.account("other", self.other_school, SchoolAccount.DEPUTY)
        self.client.force_login(outsider.user)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(reverse("note_delete", args=[note.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("student_files")), "آرش")

    def test_old_notes_address_and_student_list_link(self):
        self.assertRedirects(self.client.get("/notes/"), reverse("student_files"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("students")), self.url)
