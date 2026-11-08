from datetime import date, time, timedelta
from io import StringIO
from unittest import mock

import jdatetime
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.context_processors import parse_month_key, rail_calendar
from deputy.models import (
    Attendance,
    AttendanceSubmission,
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
from deputy.school_day import default_bell, school_day, teachers_now
from deputy.utils import fa_number, jalali

PASSWORD = "SafeSchoolPassword123!"


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class Fixture(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        self.deputy = self.account("deputy", self.school, SchoolAccount.DEPUTY)
        self.teacher = self.account("bazyar", self.school, SchoolAccount.TEACHER, "مریم", "بازیار")
        self.teacher2 = self.account("ahmadi", self.school, SchoolAccount.TEACHER, "رضا", "احمدی")
        self.klass = SchoolClass.objects.create(school=self.school, name="هفتم الف", order=1)
        self.klass2 = SchoolClass.objects.create(school=self.school, name="هفتم ب", order=2)
        self.persian = SchoolSubject.objects.create(school=self.school, name="فارسی")
        self.arabic = SchoolSubject.objects.create(school=self.school, name="عربی")
        self.a_persian = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass, subject=self.persian)
        self.a_arabic = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass2, subject=self.arabic)
        self.a_arabic_1 = TeachingAssignment.objects.create(school_account=self.teacher, school_class=self.klass, subject=self.arabic)
        self.bell1 = SchoolBell.objects.create(school=self.school, number=1, start_time=time(8), end_time=time(9, 15))
        self.bell2 = SchoolBell.objects.create(school=self.school, number=2, start_time=time(9, 30), end_time=time(10, 45))
        self.arash = Student.objects.create(school=self.school, school_class=self.klass, first_name="آرش", last_name="رضایی", parent_mobile="09120000001")
        self.nima = Student.objects.create(school=self.school, school_class=self.klass, first_name="نیما", last_name="کاظمی", parent_mobile="09120000002")
        self.today = timezone.localdate()
        self.jtoday = jalali(self.today)

    def account(self, username, school, role, first="", last=""):
        user = get_user_model().objects.create_user(username=username, password=PASSWORD, first_name=first, last_name=last)
        return SchoolAccount.objects.create(user=user, school=school, role=role)

    def as_deputy(self):
        self.client.force_login(self.deputy.user)

    def as_teacher(self):
        self.client.force_login(self.teacher.user)

    def teacher_sends(self, bell, **marks):
        return self.client.post(reverse("teacher_attendance"), {"class": self.klass.pk, "date": self.jtoday, "bell": bell.pk, **marks})


class BellSetupTests(Fixture):
    def setUp(self):
        super().setUp()
        self.as_deputy()
        self.url = reverse("timetable")

    def add(self, number, start, end):
        return self.client.post(self.url, {"action": "add_bell", "number": number, "start_time": start, "end_time": end})

    def test_add_bell(self):
        self.assertEqual(self.add(3, "11:00", "12:15").status_code, 302)
        self.assertEqual(self.school.bells.get(number=3).end_time, time(12, 15))

    def test_bad_bells_are_refused(self):
        for number, start, end in ((1, "11:00", "12:00"), (3, "12:00", "11:00"), (3, "09:00", "09:45"), (13, "13:00", "14:00")):
            with self.subTest(number=number, start=start):
                self.assertEqual(self.add(number, start, end).status_code, 200)
        self.assertEqual(self.school.bells.count(), 2)

    def test_bell_with_records_cannot_be_deleted(self):
        Attendance.objects.create(school=self.school, student=self.arash, date=self.today, status="absent", bell=self.bell1)
        self.client.post(self.url, {"action": "delete_bell", "bell": self.bell1.pk})
        self.client.post(self.url, {"action": "delete_bell", "bell": self.bell2.pk})
        self.assertEqual(list(self.school.bells.all()), [self.bell1])

    def test_other_schools_bell_is_out_of_reach(self):
        theirs = SchoolBell.objects.create(school=self.other_school, number=1, start_time=time(8), end_time=time(9))
        self.assertEqual(self.client.post(self.url, {"action": "delete_bell", "bell": theirs.pk}).status_code, 404)

    def test_teacher_cannot_open_timetable(self):
        self.as_teacher()
        self.assertEqual(self.client.get(self.url).status_code, 403)


class TimetableTests(Fixture):
    def setUp(self):
        super().setUp()
        self.as_deputy()

    def save(self, klass, **cells):
        return self.client.post(reverse("timetable"), {"action": "save_grid", "class": klass.pk, **cells})

    def cell(self, weekday, bell):
        return f"slot_{weekday}_{bell.pk}"

    def test_grid_is_saved_and_replaced(self):
        self.save(self.klass, **{self.cell(0, self.bell1): self.a_persian.pk, self.cell(0, self.bell2): self.a_arabic_1.pk})
        self.assertEqual(TimetableSlot.objects.filter(school_class=self.klass, teacher=self.teacher).count(), 2)
        self.save(self.klass, **{self.cell(1, self.bell1): self.a_persian.pk})
        self.assertEqual(list(TimetableSlot.objects.values_list("weekday", "bell")), [(1, self.bell1.pk)])

    def test_teacher_cannot_be_in_two_classes_in_one_bell(self):
        self.save(self.klass, **{self.cell(0, self.bell1): self.a_persian.pk})

        response = self.save(self.klass2, **{self.cell(0, self.bell1): self.a_arabic.pk})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is-clash")
        self.assertContains(response, "در کلاس هفتم الف درس دارد")
        self.assertFalse(TimetableSlot.objects.filter(school_class=self.klass2).exists())

    def test_assignment_of_another_class_is_ignored(self):
        self.save(self.klass2, **{self.cell(0, self.bell1): self.a_persian.pk})
        self.assertFalse(TimetableSlot.objects.exists())

    def test_database_refuses_double_booking(self):
        TimetableSlot.objects.create(assignment=self.a_persian, bell=self.bell1, weekday=0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TimetableSlot.objects.create(assignment=self.a_arabic, bell=self.bell1, weekday=0)

    def test_teacher_week_is_shown(self):
        TimetableSlot.objects.create(assignment=self.a_persian, bell=self.bell1, weekday=0)
        page = self.client.get(reverse("timetable"), {"teacher": self.teacher.pk})
        self.assertContains(page, "هفتم الف، فارسی")


class BellSmsTests(Fixture):
    def approve(self, sheet):
        self.as_deputy()
        return self.client.post(reverse("attendance_approval_action", args=[sheet.pk, "approve"]))

    def test_one_plain_text_per_student_and_day_after_approval_only(self):
        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent"})
        self.teacher_sends(self.bell2, **{f"s{self.arash.pk}": "absent", f"s{self.nima.pk}": "absent"})
        sheets = AttendanceSubmission.objects.order_by("bell__number")
        self.assertEqual([s.bell for s in sheets], [self.bell1, self.bell2])
        self.assertFalse(SMSLog.objects.exists())  # nothing before the deputy approves

        self.approve(sheets[0])
        first = SMSLog.objects.get()
        self.assertIn("آرش رضایی", first.message)
        self.assertIn("غایب بود", first.message)
        self.assertNotIn("زنگ", first.message)

        self.approve(sheets[1])
        # Arash already has today's text; Nima's first absence of the day is in bell 2.
        self.assertEqual(SMSLog.objects.filter(student=self.arash).count(), 1)
        self.assertEqual(SMSLog.objects.filter(student=self.nima).count(), 1)
        self.assertEqual(Attendance.objects.filter(approved=True, bell=self.bell2).count(), 2)

    def test_a_new_day_gets_a_new_text(self):
        self.as_deputy()
        yesterday = jalali(self.today - timedelta(days=1))
        for day in (yesterday, self.jtoday):
            self.client.post(reverse("attendance"), {"class": self.klass.pk, "date": day, "bell": self.bell1.pk, f"s{self.arash.pk}": "absent"})
        self.assertEqual(SMSLog.objects.count(), 2)

    def test_teacher_cannot_change_a_sheet_after_approval(self):
        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent"})
        sheet = AttendanceSubmission.objects.get()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "late"})  # still editable while waiting
        self.assertEqual(Attendance.objects.get().status, "late")
        self.approve(sheet)

        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent", f"s{self.nima.pk}": "absent"})

        self.assertEqual(list(Attendance.objects.values_list("student", "status")), [(self.arash.pk, "late")])
        page = self.client.get(reverse("teacher_attendance"), {"class": self.klass.pk, "date": self.jtoday, "bell": self.bell1.pk})
        self.assertContains(page, "دیگر قابل تغییر نیست")
        self.assertContains(page, "disabled")
        self.assertNotContains(page, "ارسال برای تأیید معاون")

    def test_approve_all(self):
        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent"})
        self.teacher_sends(self.bell2, **{f"s{self.nima.pk}": "absent"})
        self.as_deputy()

        self.client.post(reverse("attendance_approve_all"))

        self.assertFalse(AttendanceSubmission.objects.filter(status="pending").exists())
        self.assertFalse(Attendance.objects.filter(approved=False).exists())
        self.assertEqual(SMSLog.objects.count(), 2)

    def test_approve_all_only_touches_own_school_and_is_post_only(self):
        other_teacher = self.account("x", self.other_school, SchoolAccount.TEACHER)
        other_class = SchoolClass.objects.create(school=self.other_school, name="الف")
        theirs = AttendanceSubmission.objects.create(school=self.other_school, school_class=other_class, teacher=other_teacher, date=self.today)
        self.as_deputy()
        self.assertEqual(self.client.get(reverse("attendance_approve_all")).status_code, 405)
        self.client.post(reverse("attendance_approve_all"))
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, "pending")

    def test_deputy_records_a_bell_directly(self):
        self.as_deputy()
        url = reverse("attendance")
        self.client.post(url, {"class": self.klass.pk, "date": self.jtoday, "bell": self.bell2.pk, f"s{self.arash.pk}": "absent"})
        record = Attendance.objects.get()
        self.assertEqual((record.bell, record.approved), (self.bell2, True))
        self.assertEqual(record.submission.status, "approved")
        self.assertEqual(SMSLog.objects.count(), 1)

        self.client.post(url, {"class": self.klass.pk, "date": self.jtoday, "bell": self.bell1.pk, f"s{self.arash.pk}": "absent"})
        self.assertEqual(SMSLog.objects.count(), 1)  # one text a day
        self.assertEqual(Attendance.objects.count(), 2)

    def test_same_student_can_be_absent_in_two_bells_but_not_twice_in_one(self):
        Attendance.objects.create(school=self.school, student=self.arash, date=self.today, status="absent", bell=self.bell1)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.today, status="absent", bell=self.bell2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Attendance.objects.create(school=self.school, student=self.arash, date=self.today, status="late", bell=self.bell1)

    def test_day_records_stay_unique_without_a_bell(self):
        Attendance.objects.create(school=self.school, student=self.nima, date=self.today, status="absent")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Attendance.objects.create(school=self.school, student=self.nima, date=self.today, status="late")

    def test_saving_needs_a_bell_and_a_real_one(self):
        self.as_deputy()
        url = reverse("attendance")
        self.client.post(url, {"class": self.klass.pk, "date": self.jtoday, f"s{self.arash.pk}": "absent"})
        self.assertFalse(Attendance.objects.exists())
        theirs = SchoolBell.objects.create(school=self.other_school, number=1, start_time=time(8), end_time=time(9))
        response = self.client.post(url, {"class": self.klass.pk, "date": self.jtoday, "bell": theirs.pk, f"s{self.arash.pk}": "absent"})
        self.assertEqual(response.status_code, 404)

    def test_waiting_sheet_does_not_hide_other_bells(self):
        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent"})
        self.as_deputy()
        url = reverse("attendance")
        waiting = self.client.get(url, {"class": self.klass.pk, "date": self.jtoday, "bell": self.bell1.pk})
        self.assertContains(waiting, "منتظر تأیید شماست")
        self.assertContains(waiting, "bell-tab")
        other = self.client.get(url, {"class": self.klass.pk, "date": self.jtoday, "bell": self.bell2.pk})
        self.assertContains(other, 'id="attForm"')

    def test_teacher_lands_on_the_class_of_this_bell(self):
        TimetableSlot.objects.create(assignment=self.a_arabic, bell=self.bell1, weekday=weekday_index(self.today))
        self.as_teacher()
        page = self.client.get(reverse("teacher_attendance"), {"bell": self.bell1.pk, "date": self.jtoday})
        self.assertEqual(page.context["klass"], self.klass2)


class SchoolDayTests(Fixture):
    def setUp(self):
        super().setUp()
        self.day = date(2026, 11, 8)  # a Sunday
        self.slot = TimetableSlot.objects.create(assignment=self.a_persian, bell=self.bell1, weekday=weekday_index(self.day))
        self.slot2 = TimetableSlot.objects.create(assignment=self.a_arabic_1, bell=self.bell2, weekday=weekday_index(self.day))

    def data(self, at=time(12, 0), today=None):
        return school_day(self.school, self.day, today or self.day, at)

    def cell(self, data, row=0, column=0):
        return data["board"]["rows"][row]["cells"][column]

    def sheet(self, bell, status="approved"):
        return AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=self.day, bell=bell, status=status)

    def test_default_bell_follows_the_clock(self):
        bells = [self.bell1, self.bell2]
        self.assertEqual(default_bell(bells, time(7)), self.bell1)
        self.assertEqual(default_bell(bells, time(9, 20)), self.bell2)
        self.assertEqual(default_bell(bells, time(15)), self.bell2)

    def test_cell_states_follow_sheet_and_clock(self):
        self.assertEqual(self.cell(self.data(at=time(8, 30)))["state"], "now")
        self.assertEqual(self.cell(self.data(at=time(7)))["state"], "upcoming")
        self.assertEqual(self.cell(self.data(at=time(12)))["state"], "missing")
        self.assertEqual(self.cell(self.data(), row=1)["state"], "free")
        self.sheet(self.bell1, "pending")
        self.assertEqual(self.cell(self.data())["state"], "pending")

    def test_rate_counts_final_sheets_and_students_once(self):
        sheet = self.sheet(self.bell1)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell1, status="absent", submission=sheet)
        sheet2 = self.sheet(self.bell2)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell2, status="absent", submission=sheet2)
        data = self.data()
        self.assertEqual((data["absent"], data["absent_total"], data["rate"]), (1, 2, 50))
        self.assertEqual(self.cell(data)["absent"], 1)
        # Absent from the first bell on is not a mid-day disappearance.
        self.assertEqual(data["midday_students"], 0)

    def test_student_who_left_after_the_first_bell_is_flagged(self):
        self.sheet(self.bell1)
        sheet2 = self.sheet(self.bell2)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell2, status="absent", submission=sheet2)
        data = self.data()
        self.assertEqual(data["midday_students"], 1)
        self.assertIn("آرش رضایی بعد از زنگ اول نبوده", [item["title"] for item in data["attention"]])

    def test_recorded_exit_explains_a_later_absence(self):
        self.sheet(self.bell1)
        sheet2 = self.sheet(self.bell2)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell2, status="absent", submission=sheet2)
        StudentExit.objects.create(school=self.school, student=self.arash, date=self.day, time=time(9), reason="پزشک")
        self.assertEqual(self.data()["midday_students"], 0)

    def test_later_absence_is_not_flagged_before_the_first_bell_is_final(self):
        sheet2 = self.sheet(self.bell2)
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell2, status="absent", submission=sheet2)
        self.assertEqual(self.data()["midday_students"], 0)

    def test_waiting_records_do_not_count_as_final(self):
        sheet = self.sheet(self.bell1, "pending")
        Attendance.objects.create(school=self.school, student=self.arash, date=self.day, bell=self.bell1, status="absent", submission=sheet, approved=False)
        data = self.data()
        self.assertEqual(data["absent"], 0)
        self.assertEqual(self.cell(data)["absent"], 1)
        self.assertEqual(data["pending_sheets"], 1)

    def test_missing_sheets_are_listed_for_follow_up(self):
        titles = [item["title"] for item in self.data()["attention"]]
        self.assertTrue(any("هفتم الف ثبت نشده" in title for title in titles))

    def test_verdicts(self):
        self.assertEqual(self.data(today=self.day - timedelta(days=1))["verdict"]["title"], "این روز هنوز نرسیده است.")
        self.assertEqual(self.data(at=time(7))["verdict"]["tone"], "idle")
        sheet = self.sheet(self.bell1)
        self.sheet(self.bell2)
        for student in (self.arash, self.nima):
            Attendance.objects.create(school=self.school, student=student, date=self.day, bell=self.bell1, status="absent", submission=sheet)
        self.assertEqual(self.data()["verdict"]["tone"], "alert")

    def test_dashboard_opens_any_day(self):
        self.as_deputy()
        url = reverse("dashboard")
        day = jalali(self.today - timedelta(days=3))
        page = self.client.get(url, {"date": day})
        self.assertEqual(page.context["day"], self.today - timedelta(days=3))
        self.assertContains(page, "برگشت به امروز")
        self.assertEqual(self.client.get(url, {"date": "نامعتبر"}).context["day"], self.today)
        self.assertEqual(self.client.get(url, {"date": jalali(self.today + timedelta(days=5))}).status_code, 200)

    def test_school_without_bells_still_gets_a_board(self):
        self.as_deputy()
        school = School.objects.create(name="بدون زنگ")
        account = self.account("nobell", school, SchoolAccount.DEPUTY)
        SchoolClass.objects.create(school=school, name="الف")
        self.client.force_login(account.user)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, reverse("timetable"))

    def test_teacher_sees_their_day(self):
        self.as_teacher()
        page = self.client.get(reverse("dashboard"), {"date": jalali(self.today)})
        self.assertEqual(page.status_code, 200)
        self.assertIn("lessons", page.context["teacher_day"])


class RecordsTests(Fixture):
    def setUp(self):
        super().setUp()
        self.as_teacher()
        self.teacher_sends(self.bell1, **{f"s{self.arash.pk}": "absent"})
        self.teacher_sends(self.bell2, **{f"s{self.arash.pk}": "absent"})
        self.as_deputy()
        self.client.post(reverse("attendance_approve_all"))

    def test_deputy_sees_bells_teacher_and_time_for_the_day(self):
        group = self.client.get(reverse("records")).context["groups"][0]
        self.assertEqual((group["student"], group["date"]), (self.arash, self.today))
        self.assertEqual([i["bell"] for i in group["items"]], [self.bell1, self.bell2])
        self.assertEqual(group["items"][0]["by"], "مریم بازیار")
        page = self.client.get(reverse("records"))
        self.assertContains(page, "مریم بازیار")
        recorded = timezone.localtime(Attendance.objects.first().created_at)
        self.assertContains(page, fa_number(recorded.strftime("%H:%M")))

    def test_filter_by_date_and_bad_values(self):
        other = jalali(self.today - timedelta(days=2))
        self.assertEqual(self.client.get(reverse("records"), {"date": other}).context["groups"], [])
        self.assertEqual(len(self.client.get(reverse("records"), {"date": self.jtoday}).context["groups"]), 1)
        self.assertEqual(self.client.get(reverse("records"), {"date": "bad", "class": "x"}).status_code, 200)

    def test_teacher_sees_their_classes_only(self):
        other_class_student = Student.objects.create(school=self.school, school_class=SchoolClass.objects.create(school=self.school, name="نهم"), first_name="غریبه", last_name="کلاس")
        Attendance.objects.create(school=self.school, student=other_class_student, date=self.today, status="absent")
        self.as_teacher()
        page = self.client.get(reverse("teacher_records"))
        self.assertContains(page, "آرش رضایی")
        self.assertNotContains(page, "غریبه")

    def test_teacher_sees_own_waiting_sheet_but_not_someone_elses(self):
        self.as_teacher()
        third = SchoolBell.objects.create(school=self.school, number=3, start_time=time(11), end_time=time(12))
        self.teacher_sends(third, **{f"s{self.nima.pk}": "absent"})
        self.assertContains(self.client.get(reverse("teacher_records")), "منتظر تأیید")
        TeachingAssignment.objects.create(school_account=self.teacher2, school_class=self.klass, subject=self.persian)
        self.client.force_login(self.teacher2.user)
        self.assertNotContains(self.client.get(reverse("teacher_records")), "منتظر تأیید")

    def test_records_are_role_limited(self):
        self.as_teacher()
        self.assertEqual(self.client.get(reverse("records")).status_code, 403)
        self.as_deputy()
        self.assertEqual(self.client.get(reverse("teacher_records")).status_code, 403)


class BoardChartTests(Fixture):
    def test_columns_split_by_bell_and_open_the_sheet(self):
        for bell, student in ((self.bell1, self.arash), (self.bell2, self.nima)):
            sheet = AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=self.today, bell=bell, status="approved")
            Attendance.objects.create(school=self.school, student=student, date=self.today, bell=bell, status="absent", submission=sheet)
        chart = school_day(self.school, self.today, self.today, time(12))["board_chart"]
        self.assertEqual(chart["labels"], ["هفتم الف", "هفتم ب"])
        self.assertEqual(chart["totals"], [2, None])
        self.assertEqual([s["data"] for s in chart["series"]], [[1, 0], [1, 0]])
        self.assertIn(f"bell={self.bell2.pk}", chart["series"][1]["urls"][0])

    def test_waiting_sheets_are_not_counted(self):
        sheet = AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=self.today, bell=self.bell1, status="pending")
        Attendance.objects.create(school=self.school, student=self.arash, date=self.today, bell=self.bell1, status="absent", submission=sheet, approved=False)
        chart = school_day(self.school, self.today, self.today, time(12))["board_chart"]
        self.assertFalse(chart["has_absences"])

    def test_colours_never_repeat_with_many_bells(self):
        for number in range(3, 10):
            SchoolBell.objects.create(school=self.school, number=number, start_time=time(11 + number), end_time=time(11 + number, 30))
        series = school_day(self.school, self.today, self.today, time(12))["board_chart"]["series"]
        self.assertEqual(len({s["color"] for s in series}), len(series))
        self.assertEqual(series[-1]["label"], "زنگ‌های بعدی")

    def test_a_bell_keeps_its_colour_when_an_earlier_bell_has_no_absence(self):
        sheet = AttendanceSubmission.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, date=self.today, bell=self.bell2, status="approved")
        Attendance.objects.create(school=self.school, student=self.arash, date=self.today, bell=self.bell2, status="absent", submission=sheet)
        data = school_day(self.school, self.today, self.today, time(12))
        self.assertEqual(data["trend"]["bell_share"]["slices"][0]["color"], data["board_chart"]["series"][1]["color"])


class TeachersNowTests(Fixture):
    def setUp(self):
        super().setUp()
        self.day = date(2026, 11, 8)
        weekday = weekday_index(self.day)
        TimetableSlot.objects.create(assignment=self.a_persian, bell=self.bell1, weekday=weekday)
        TimetableSlot.objects.create(assignment=self.a_arabic, bell=self.bell2, weekday=weekday)

    def table(self, at):
        return teachers_now(self.school, self.day, at)

    def test_shows_the_class_of_the_bell_in_progress_and_the_next(self):
        table = self.table(time(8, 30))
        self.assertEqual(table["shown_bell"], self.bell1)
        row = table["rows"][0]
        self.assertEqual((row["name"], row["shown"].school_class, row["next"].school_class), ("مریم بازیار", self.klass, self.klass2))

    def test_between_bells_it_shows_the_coming_bell(self):
        table = self.table(time(9, 20))
        self.assertEqual(table["shown_bell"], self.bell2)
        self.assertIn("شروع می‌شود", table["caption"])

    def test_after_the_last_bell_it_says_so(self):
        table = self.table(time(15))
        self.assertEqual(table["shown_bell"], self.bell2)
        self.assertIn("تمام شده", table["caption"])

    def test_teacher_free_this_bell_is_listed_after_busy_ones(self):
        TimetableSlot.objects.create(assignment=TeachingAssignment.objects.create(school_account=self.teacher2, school_class=self.klass, subject=self.persian), bell=self.bell2, weekday=weekday_index(self.day))
        rows = self.table(time(8, 30))["rows"]
        self.assertEqual([r["name"] for r in rows], ["مریم بازیار", "رضا احمدی"])
        self.assertIsNone(rows[1]["shown"])

    def test_no_timetable_means_no_table(self):
        self.assertIsNone(teachers_now(self.other_school, self.day, time(8, 30)))

    def test_only_todays_dashboard_has_the_table(self):
        TimetableSlot.objects.all().delete()
        TimetableSlot.objects.create(assignment=self.a_persian, bell=self.bell1, weekday=weekday_index(self.today))
        self.as_deputy()
        self.assertContains(self.client.get(reverse("dashboard")), "دبیرها الان کجا هستند")
        other = jalali(self.today - timedelta(days=1))
        self.assertNotContains(self.client.get(reverse("dashboard"), {"date": other}), "دبیرها الان کجا هستند")


class StudentNoteTests(Fixture):
    def setUp(self):
        super().setUp()
        self.as_deputy()
        self.url = reverse("notes")

    def add(self, **fields):
        data = {"student": self.arash.pk, "date": self.jtoday, "text": "پنجرهٔ کلاس را شکست.", **fields}
        return self.client.post(self.url, data)

    def test_note_is_saved_without_texting_anyone(self):
        self.add()
        note = StudentNote.objects.get()
        self.assertEqual((note.student, note.date, note.created_by), (self.arash, self.today, self.deputy.user))
        self.assertFalse(SMSLog.objects.exists())
        self.assertContains(self.client.get(self.url), "پنجرهٔ کلاس را شکست.")

    def test_bad_notes_are_refused(self):
        stranger_class = SchoolClass.objects.create(school=self.other_school, name="الف")
        stranger = Student.objects.create(school=self.other_school, school_class=stranger_class, first_name="الف", last_name="ب")
        future = jalali(self.today + timedelta(days=1))
        for fields in ({"student": stranger.pk}, {"text": "   "}, {"text": "ا" * 1001}, {"date": future}, {"date": "نامعتبر"}):
            with self.subTest(fields=list(fields)):
                self.assertEqual(self.add(**fields).status_code, 200)
        self.assertFalse(StudentNote.objects.exists())

    def test_history_of_one_student_and_search(self):
        self.add()
        self.add(student=self.nima.pk, text="گوشی همراه سر کلاس.")
        self.assertNotContains(self.client.get(self.url, {"student": self.nima.pk}), "پنجره")
        self.assertNotContains(self.client.get(self.url, {"q": "گوشی"}), "پنجره")

    def test_notes_are_private_to_the_deputy_of_the_school(self):
        self.add()
        note = StudentNote.objects.get()
        self.as_teacher()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        other = self.account("other", self.other_school, SchoolAccount.DEPUTY)
        self.client.force_login(other.user)
        self.assertNotContains(self.client.get(self.url), "پنجره")
        self.assertEqual(self.client.post(reverse("note_delete", args=[note.pk])).status_code, 404)
        self.assertTrue(StudentNote.objects.exists())

    def test_delete_and_day_feed(self):
        self.add()
        note = StudentNote.objects.get()
        data = school_day(self.school, self.today, self.today, time(12))
        self.assertIn("یادداشت برای آرش رضایی", [item["title"] for item in data["feed"]])
        self.client.post(reverse("note_delete", args=[note.pk]))
        self.assertFalse(StudentNote.objects.exists())

    def test_students_list_links_to_notes(self):
        self.assertContains(self.client.get(reverse("students")), f"{self.url}?student={self.arash.pk}")


class CalendarTests(Fixture):
    def cal(self, year=1405, month=8, selected=None):
        return rail_calendar(self.school, self.deputy, year, month, date(2026, 11, 8), selected)

    def test_days_sit_under_the_right_weekday(self):
        days = self.cal()["days"]
        # 1 Aban 1405 was a Friday, the seventh column; 17 Aban a Sunday, the second.
        self.assertEqual(days.index(next(d for d in days if d and d["day"] == 1)) % 7, 6)
        today = next(d for d in days if d and d["is_today"])
        self.assertEqual((today["day"], days.index(today) % 7), (17, 1))

    def test_month_length_and_navigation(self):
        cal = self.cal(1405, 12)
        self.assertEqual(sum(1 for d in cal["days"] if d), 29)
        self.assertEqual((cal["prev"], cal["next"]), ("1405-11", "1406-01"))
        self.assertEqual(self.cal(1405, 1)["prev"], "1404-12")

    def test_days_with_events_are_marked(self):
        Attendance.objects.create(school=self.school, student=self.arash, date=date(2026, 11, 3), status="absent")
        marked = [d["day"] for d in self.cal()["days"] if d and d["has_events"]]
        self.assertEqual(marked, [jdatetime.date.fromgregorian(date=date(2026, 11, 3)).day])

    def test_month_endpoint_renders_links(self):
        self.as_deputy()
        page = self.client.get(reverse("calendar_month"), {"month": "1405-07"})
        self.assertContains(page, "مهر")
        self.assertContains(page, f"{reverse('dashboard')}?date=1405/07/01")

    def test_bad_month_falls_back_to_today(self):
        current = jdatetime.date.fromgregorian(date=self.today)
        for bad in (None, "", "abcd", "1405-13", "9999-01", "1405-1-1"):
            self.assertEqual(parse_month_key(bad, self.today), (current.year, current.month))

    def test_admin_calendar_has_no_school_links(self):
        cal = rail_calendar(None, None, 1405, 8, date(2026, 11, 8))
        self.assertFalse(cal["linked"])


class DemoSchoolTests(TestCase):
    def run_command(self, *args):
        output = StringIO()
        call_command("seed_demo_school", *args, stdout=output)
        return output.getvalue()

    def test_builds_a_complete_school_that_cannot_text_anyone(self):
        with mock.patch("deputy.sms._open") as mocked_open:
            output = self.run_command("--password", PASSWORD)
        mocked_open.assert_not_called()
        school = School.objects.get(code="DEMOSCHOOL")
        self.assertFalse(school.uses_platform_sms)
        self.assertGreaterEqual(school.classes.count(), 3)
        self.assertGreater(school.students.count(), 40)
        self.assertGreaterEqual(school.bells.count(), 4)
        self.assertTrue(TimetableSlot.objects.filter(school_class__school=school).exists())
        self.assertTrue(school.attendance_records.exists())
        self.assertIn("demo_deputy", output)
        self.assertFalse(SMSLog.objects.filter(school=school, status="sent").exists())
        self.assertFalse(school.students.exclude(parent_mobile__startswith="0900").exists())

    def test_accounts_can_log_in_and_dashboard_opens(self):
        self.run_command("--password", PASSWORD)
        self.assertTrue(self.client.login(username="demo_deputy", password=PASSWORD))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertTrue(self.client.login(username="demo_teacher1", password=PASSWORD))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_refuses_to_overwrite_without_reset_and_reset_rebuilds(self):
        self.run_command("--password", PASSWORD)
        with self.assertRaises(CommandError):
            self.run_command("--password", PASSWORD)
        first_pk = School.objects.get(code="DEMOSCHOOL").pk
        self.run_command("--password", PASSWORD, "--reset")
        self.assertNotEqual(School.objects.get(code="DEMOSCHOOL").pk, first_pk)
        self.assertEqual(School.objects.filter(code="DEMOSCHOOL").count(), 1)

    def test_reset_leaves_other_schools_alone(self):
        other = School.objects.create(name="مدرسه واقعی")
        self.run_command("--password", PASSWORD)
        self.run_command("--password", PASSWORD, "--reset")
        self.assertTrue(School.objects.filter(pk=other.pk).exists())

    def test_random_password_when_none_is_given(self):
        output = self.run_command()
        self.assertIn("رمز همهٔ حساب‌ها", output)
