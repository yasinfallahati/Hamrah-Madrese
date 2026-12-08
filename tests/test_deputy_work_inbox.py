from datetime import time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from deputy.models import (
    AccessRequest, Attendance, AttendanceSubmission, School, SchoolAccount, SchoolBell,
    SchoolClass, SchoolSubject, Student, TeachingAssignment, TimetableSlot, weekday_index,
)
from deputy.work_inbox import missing_slots, repeated_absences


class DeputyWorkInboxTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.school = School.objects.create(name="مدرسه نخست")
        self.other = School.objects.create(name="مدرسه دوم")
        self.klass = SchoolClass.objects.create(school=self.school, name="کلاس نخست")
        self.other_klass = SchoolClass.objects.create(school=self.other, name="کلاس خارجی")
        self.deputy = self.make_account(self.school, "test-deputy", SchoolAccount.DEPUTY)
        self.teacher = self.make_account(self.school, "test-teacher", SchoolAccount.TEACHER)
        self.other_teacher = self.make_account(self.other, "different-teacher", SchoolAccount.TEACHER)

    def make_account(self, school, username, role):
        return SchoolAccount.objects.create(school=school, user=get_user_model().objects.create_user(username), role=role)

    def make_slot(self, teacher, klass, num, start, end):
        bell = SchoolBell.objects.create(school=klass.school, number=num, start_time=time(start), end_time=time(end))
        subject, _ = SchoolSubject.objects.get_or_create(school=klass.school, name="ریاضی")
        assignment, _ = TeachingAssignment.objects.get_or_create(
            school_account=teacher, school_class=klass, subject=subject,
        )
        return TimetableSlot.objects.create(
            assignment=assignment, school_class=klass, teacher=teacher, bell=bell,
            weekday=weekday_index(self.today),
        )

    def test_only_ended_same_school_slots_without_an_accepted_or_pending_sheet(self):
        missing = self.make_slot(self.teacher, self.klass, 1, 7, 8)
        submitted = self.make_slot(self.teacher, self.klass, 2, 8, 9)
        self.make_slot(self.teacher, self.klass, 3, 10, 11)
        self.make_slot(self.other_teacher, self.other_klass, 1, 7, 8)
        sheet = AttendanceSubmission.objects.create(
            school=self.school, school_class=self.klass, teacher=self.teacher, date=self.today, bell=submitted.bell,
        )
        self.assertEqual(list(missing_slots(self.school, self.today, time(10))), [missing])
        sheet.status = AttendanceSubmission.REJECTED
        sheet.save()
        self.assertEqual(list(missing_slots(self.school, self.today, time(10))), [missing, submitted])

    def test_absence_alert_counts_distinct_approved_absence_days_not_periods(self):
        student = Student.objects.create(school=self.school, school_class=self.klass, first_name="نخست", last_name="آزمایشی")
        other = Student.objects.create(school=self.other, school_class=self.other_klass, first_name="دیگر", last_name="آزمایشی")
        bell = self.make_slot(self.teacher, self.klass, 1, 7, 8).bell
        for offset in (0, 1, 2):
            day = self.today - timedelta(days=offset)
            Attendance.objects.create(school=self.other, student=other, date=day, status=Attendance.ABSENT)
            Attendance.objects.create(
                school=self.school, student=student, date=day, status=Attendance.ABSENT,
                approved=offset < 2,
            )
        Attendance.objects.create(school=self.school, student=student, date=self.today, bell=bell, status=Attendance.ABSENT)
        self.assertEqual(list(repeated_absences(self.school, self.today)), [])
        Attendance.objects.filter(student=student).update(approved=True)
        self.assertEqual([(x.pk, x.absence_days) for x in repeated_absences(self.school, self.today)], [(student.pk, 3)])

    def test_view_filters_approvals_and_links_by_school_and_permission(self):
        AccessRequest.objects.create(school=self.school, school_class=self.klass, teacher=self.teacher, reason="test")
        AccessRequest.objects.create(school=self.other, school_class=self.other_klass, teacher=self.other_teacher, reason="outside")
        self.client.force_login(self.deputy.user)
        with patch("deputy.work_inbox.has_school_feature", side_effect=lambda account, feature: feature == "access"):
            response = self.client.get(reverse("deputy_work_inbox"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["access_pending"], 1)
        self.assertNotIn("attendance_pending", response.context)
        self.assertContains(response, reverse("access_requests"))
        self.assertNotContains(response, "برگهٔ حضور و غیاب</a>")
        self.assertNotContains(response, self.other_klass.name)

    def test_teacher_cannot_read_inbox(self):
        self.client.force_login(self.teacher.user)
        self.assertEqual(self.client.get(reverse("deputy_work_inbox")).status_code, 403)
