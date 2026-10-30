from datetime import date, time, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from accounts.models import StudentProfile, TeacherProfile, User
from academics.models import (
    Enrollment,
    LessonSession,
    School,
    SchoolClass,
    SchoolYear,
    Subject,
    TeachingAssignment,
)
from attendance.models import Attendance
from gradebook.models import Grade, GradeAssessment
from messaging.models import SMSLog
from django.core.management.base import CommandError
from audit.models import AuditLog
from django.test import override_settings
from unittest.mock import patch


class CoreWorkflowTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه آزمون", code="TEST-1")
        self.year = SchoolYear.objects.create(
            school=self.school,
            name="1405-1406",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
        )
        self.school_class = SchoolClass.objects.create(
            school=self.school,
            school_year=self.year,
            name="دهم ۱",
        )
        self.subject = Subject.objects.create(school=self.school, name="ریاضی", code="TEST-MATH")
        self.teacher = User.objects.create_user(
            username="teacher_test",
            password="StrongPass123",
            role=User.ROLE_TEACHER,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        TeacherProfile.objects.create(user=self.teacher, school=self.school)
        self.assignment = TeachingAssignment.objects.create(
            school=self.school,
            school_year=self.year,
            teacher=self.teacher,
            subject=self.subject,
            school_class=self.school_class,
            day_of_week="sat",
            start_time=time(8),
            end_time=time(9),
        )
        self.students = []
        for username, student_id, phone in (
            ("student_one", "T-001", "09121110000"),
            ("student_two", "T-002", "09121110001"),
        ):
            student = User.objects.create_user(
                username=username,
                password="StrongPass123",
                role=User.ROLE_STUDENT,
                account_status=User.ACCOUNT_ACTIVE,
                is_active=True,
                school=self.school,
            )
            StudentProfile.objects.create(
                user=student,
                student_id=student_id,
                guardian_phone=phone,
                school=self.school,
                school_class=self.school_class,
            )
            Enrollment.objects.create(
                student=student,
                school_class=self.school_class,
                school_year=self.year,
            )
            self.students.append(student)
        self.outsider = User.objects.create_user(
            username="student_outside",
            password="StrongPass123",
            role=User.ROLE_STUDENT,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        self.session = LessonSession.objects.create(
            school=self.school,
            school_class=self.school_class,
            subject=self.subject,
            teacher=self.teacher,
            session_date=timezone.localdate(),
            start_time=time(8),
            end_time=time(9),
            created_by=self.teacher,
        )
        self.client.force_login(self.teacher)

    def test_attendance_records_only_enrolled_students_and_mock_sms_is_idempotent(self):
        response = self.client.post(
            reverse("mark_attendance", args=[self.session.pk]),
            {
                f"status_{self.students[0].pk}": Attendance.STATUS_ABSENT,
                f"notes_{self.students[0].pk}": "ثبت آزمون",
                f"status_{self.students[1].pk}": Attendance.STATUS_PRESENT,
                f"status_{self.outsider.pk}": Attendance.STATUS_ABSENT,
            },
        )
        self.assertRedirects(response, reverse("attendance_dashboard"))
        self.assertEqual(Attendance.objects.filter(lesson_session=self.session).count(), 2)
        self.assertFalse(Attendance.objects.filter(lesson_session=self.session, student=self.outsider).exists())
        self.assertEqual(SMSLog.objects.filter(school=self.school, status="simulated").count(), 1)

        self.client.post(
            reverse("mark_attendance", args=[self.session.pk]),
            {
                f"status_{self.students[0].pk}": Attendance.STATUS_ABSENT,
                f"status_{self.students[1].pk}": Attendance.STATUS_ABSENT,
            },
        )
        self.assertEqual(Attendance.objects.filter(lesson_session=self.session).count(), 2)
        self.assertEqual(SMSLog.objects.filter(school=self.school, status="simulated").count(), 2)

    @override_settings(
        SMS_PROVIDER="http_json",
        SMS_ENABLED=True,
        SMS_API_URL="https://sms.example.test/send",
        SMS_API_KEY="test-api-key",
        SMS_SENDER="TEST",
        SMS_TIMEOUT_SECONDS=3,
    )
    @patch("messaging.services.urlopen")
    def test_configured_sms_gateway_sends_with_timeout_and_records_provider_id(self, mocked_urlopen):
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                return b'{"message_id":"provider-42"}'

        mocked_urlopen.return_value = Response()
        response = self.client.post(
            reverse("mark_attendance", args=[self.session.pk]),
            {
                f"status_{self.students[0].pk}": Attendance.STATUS_ABSENT,
                f"status_{self.students[1].pk}": Attendance.STATUS_PRESENT,
            },
        )

        self.assertRedirects(response, reverse("attendance_dashboard"))
        log = SMSLog.objects.get(school=self.school)
        self.assertEqual(log.status, "sent")
        self.assertEqual(log.provider_message_id, "provider-42")
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://sms.example.test/send")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-api-key")
        self.assertEqual(mocked_urlopen.call_args.kwargs["timeout"], 3)

    @override_settings(SMS_PROVIDER="http_json", SMS_ENABLED=True, SMS_API_URL="", SMS_API_KEY="", SMS_SENDER="")
    def test_real_sms_configuration_errors_are_logged_and_attendance_is_kept(self):
        response = self.client.post(
            reverse("mark_attendance", args=[self.session.pk]),
            {
                f"status_{self.students[0].pk}": Attendance.STATUS_ABSENT,
                f"status_{self.students[1].pk}": Attendance.STATUS_PRESENT,
            },
        )
        self.assertRedirects(response, reverse("attendance_dashboard"))
        attendance = Attendance.objects.get(student=self.students[0], lesson_session=self.session)
        self.assertEqual(attendance.status, Attendance.STATUS_ABSENT)
        log = SMSLog.objects.get(school=self.school)
        self.assertEqual(log.status, "failed")
        self.assertIn("SMS_API_URL", log.error_message)

    @override_settings(
        SMS_PROVIDER="http_json",
        SMS_ENABLED=True,
        SMS_API_URL="https://sms.example.test/send",
        SMS_API_KEY="test-api-key",
        SMS_SENDER="TEST",
        SMS_TIMEOUT_SECONDS=3,
    )
    @patch("messaging.services.urlopen")
    def test_deputy_can_retry_failed_sms_in_own_school(self, mocked_urlopen):
        from messaging.models import SMSLog

        log = SMSLog.objects.create(
            school=self.school,
            phone_number="09121110000",
            message_type="absence",
            message="پیام آزمایشی",
            status="failed",
            dedupe_key="manual-retry-test",
        )
        deputy = User.objects.create_user(
            username="sms_retry_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                return b'{"message_id":"retry-1"}'

        mocked_urlopen.return_value = Response()
        self.client.force_login(deputy)
        response = self.client.post(reverse("retry_sms", args=[log.pk]))

        self.assertRedirects(response, reverse("sms_log_view"))
        log.refresh_from_db()
        self.assertEqual(log.status, "sent")
        self.assertEqual(log.provider_message_id, "retry-1")
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Idempotency-key"), "manual-retry-test")

    def test_assessment_and_grades_enforce_assignment_and_score_range(self):
        response = self.client.post(
            reverse("create_assessment"),
            {
                "title": "آزمون",
                "subject": self.subject.pk,
                "school_class": self.school_class.pk,
                "assessment_type": "exam",
                "assessment_date": timezone.localdate().isoformat(),
                "max_score": 20,
            },
        )
        self.assertRedirects(response, reverse("grade_dashboard"))
        assessment = GradeAssessment.objects.get(title="آزمون")

        response = self.client.post(
            reverse("create_grade", args=[assessment.pk]),
            {f"score_{self.students[0].pk}": "22"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Grade.objects.filter(assessment=assessment).exists())

        response = self.client.post(
            reverse("create_grade", args=[assessment.pk]),
            {
                f"score_{self.students[0].pk}": "18.5",
                f"score_{self.students[1].pk}": "15",
            },
        )
        self.assertRedirects(response, reverse("grade_dashboard"))
        self.assertEqual(Grade.objects.filter(assessment=assessment).count(), 2)
        self.assertEqual(Grade.objects.get(assessment=assessment, student=self.students[0]).score, Decimal("18.50"))

    def test_student_grade_portal_only_returns_the_authenticated_students_grades(self):
        assessment = GradeAssessment.objects.create(
            title="آزمون",
            subject=self.subject,
            school_class=self.school_class,
            assessment_type="exam",
            assessment_date=timezone.localdate(),
            max_score=20,
            created_by=self.teacher,
        )
        Grade.objects.create(student=self.students[0], assessment=assessment, score=18)
        Grade.objects.create(student=self.students[1], assessment=assessment, score=14)
        self.client.force_login(self.students[0])

        response = self.client.get(reverse("student_grades"))

        self.assertEqual(response.status_code, 200)
        self.assertQuerySetEqual(
            response.context["grades"],
            [Grade.objects.get(student=self.students[0], assessment=assessment)],
        )

    def test_teacher_cannot_open_another_teachers_session(self):
        other_teacher = User.objects.create_user(
            username="other_teacher",
            password="StrongPass123",
            role=User.ROLE_TEACHER,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        TeachingAssignment.objects.create(
            school=self.school,
            school_year=self.year,
            teacher=other_teacher,
            subject=self.subject,
            school_class=self.school_class,
            day_of_week="sun",
            start_time=time(10),
            end_time=time(11),
        )
        other_session = LessonSession.objects.create(
            school=self.school,
            school_class=self.school_class,
            subject=self.subject,
            teacher=other_teacher,
            session_date=timezone.localdate() + timedelta(days=1),
            start_time=time(10),
            end_time=time(11),
            created_by=other_teacher,
        )

        response = self.client.get(reverse("mark_attendance", args=[other_session.pk]))

        self.assertEqual(response.status_code, 404)

    def test_teacher_can_create_session_from_assigned_timetable_only_once(self):
        session_date = date(2026, 10, 17)
        if session_date == timezone.localdate():
            session_date += timedelta(days=7)
        response = self.client.post(
            reverse("create_lesson_session"),
            {"assignment": self.assignment.pk, "session_date": session_date.isoformat()},
        )
        self.assertRedirects(response, reverse("attendance_dashboard"))
        self.assertTrue(
            LessonSession.objects.filter(
                teacher=self.teacher,
                school_class=self.school_class,
                subject=self.subject,
                session_date=session_date,
            ).exists()
        )
        response = self.client.post(
            reverse("create_lesson_session"),
            {"assignment": self.assignment.pk, "session_date": session_date.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            LessonSession.objects.filter(
                teacher=self.teacher,
                school_class=self.school_class,
                subject=self.subject,
                session_date=session_date,
            ).count(),
            1,
        )

    def test_lesson_session_model_rejects_date_outside_assignment_year(self):
        with self.assertRaises(ValidationError):
            LessonSession.objects.create(
                school=self.school,
                school_class=self.school_class,
                subject=self.subject,
                teacher=self.teacher,
                session_date=date(2027, 7, 1),
                start_time=time(8),
                end_time=time(9),
                created_by=self.teacher,
            )

    def test_deputy_can_create_student_only_in_own_school(self):
        from academics.models import SchoolClass

        deputy = User.objects.create_user(
            username="deputy_test",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        self.client.force_login(deputy)
        response = self.client.get(reverse("create_student"))
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse("create_student"),
            {
                "username": "new_student",
                "first_name": "آرمان",
                "last_name": "آزمایشی",
                "email": "",
                "student_id": "T-003",
                "guardian_phone": "09120000002",
                "school_class": self.school_class.pk,
                "password": "MoreSecurePass123!",
            },
        )
        self.assertRedirects(response, reverse("student_list"))
        new_user = User.objects.get(username="new_student")
        self.assertEqual(new_user.role, User.ROLE_STUDENT)
        self.assertTrue(
            Enrollment.objects.filter(
                student=new_user,
                school_class=self.school_class,
                school_year=self.year,
            ).exists()
        )
        self.assertTrue(new_user.check_password("MoreSecurePass123!"))

    def test_deputy_edits_student_and_moves_current_enrollment(self):
        from accounts.models import DeputyProfile

        new_class = SchoolClass.objects.create(
            school=self.school,
            school_year=self.year,
            name="دهم ۲",
        )
        deputy = User.objects.create_user(
            username="student_edit_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        DeputyProfile.objects.create(user=deputy, school=self.school)
        self.client.force_login(deputy)

        response = self.client.post(
            reverse("edit_student", args=[self.students[0].student_profile.pk]),
            {
                "first_name": "نام‌ویرایش‌شده",
                "last_name": "خانوادگی",
                "email": "",
                "phone_number": "",
                "guardian_phone": "09129990000",
                "school_class": new_class.pk,
            },
        )

        self.assertRedirects(response, reverse("student_list"))
        profile = self.students[0].student_profile
        profile.refresh_from_db()
        self.students[0].refresh_from_db()
        self.assertEqual(profile.school_class, new_class)
        self.assertEqual(profile.guardian_phone, "09129990000")
        self.assertEqual(self.students[0].first_name, "نام‌ویرایش‌شده")
        self.assertEqual(Enrollment.objects.filter(student=self.students[0], school_year=self.year).count(), 1)
        self.assertEqual(
            Enrollment.objects.get(student=self.students[0], school_year=self.year).school_class,
            new_class,
        )

    def test_teacher_registration_activates_account_without_approval(self):
        self.client.logout()
        response = self.client.post(
            reverse("teacher_register"),
            {
                "username": "applicant_teacher",
                "first_name": "دبیر",
                "last_name": "آزمایشی",
                "email": "applicant@example.test",
                "phone_number": "09120000003",
                "national_code": "",
                "school": self.school.pk,
                "password1": "AnotherSecurePass123!",
                "password2": "AnotherSecurePass123!",
            },
        )
        self.assertRedirects(response, reverse("login"))
        applicant = User.objects.get(username="applicant_teacher")
        self.assertEqual(applicant.account_status, User.ACCOUNT_ACTIVE)
        self.assertTrue(applicant.is_active)
        self.assertEqual(applicant.teacher_profile.school, self.school)
        login_response = self.client.post(
            reverse("login"),
            {"username": "applicant_teacher", "password": "AnotherSecurePass123!"},
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(login_response.url, reverse("dashboard"))

    def test_homework_is_created_only_for_teacher_assignment_and_submission_is_private(self):
        response = self.client.post(
            reverse("create_homework"),
            {
                "title": "تمرین",
                "description": "تمرین نمونه",
                "school_class": self.school_class.pk,
                "subject": self.subject.pk,
                "due_date": "2026-10-20",
            },
        )
        self.assertRedirects(response, reverse("homework_dashboard"))
        from homework.models import Homework

        homework = Homework.objects.get(title="تمرین")
        self.client.force_login(self.students[0])
        response = self.client.post(
            reverse("submit_homework", args=[homework.pk]),
            {"content": "پاسخ دانش‌آموز"},
        )
        self.assertRedirects(response, reverse("homework_dashboard"))
        self.assertEqual(homework.submissions.get().student, self.students[0])
        self.client.force_login(self.outsider)
        response = self.client.get(reverse("submit_homework", args=[homework.pk]))
        self.assertEqual(response.status_code, 404)

    def test_deputy_report_is_school_scoped_and_excel_is_authorized(self):
        Attendance.objects.create(
            student=self.students[0],
            lesson_session=self.session,
            status=Attendance.STATUS_ABSENT,
            recorded_by=self.teacher,
        )
        deputy = User.objects.create_user(
            username="report_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        self.client.force_login(deputy)
        response = self.client.get(reverse("reports_dashboard"), {"status": "absent"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        response = self.client.get(reverse("export_excel"), {"status": "absent"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_grade_report_and_excel_honor_class_and_date_filters(self):
        assessment = GradeAssessment.objects.create(
            title="گزارش نمره",
            subject=self.subject,
            school_class=self.school_class,
            assessment_type="exam",
            assessment_date=timezone.localdate(),
            max_score=20,
            created_by=self.teacher,
        )
        Grade.objects.create(student=self.students[0], assessment=assessment, score=18)
        deputy = User.objects.create_user(
            username="grade_report_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        self.client.force_login(deputy)
        response = self.client.get(
            reverse("reports_dashboard"),
            {
                "type": "grades",
                "class": self.school_class.pk,
                "from": timezone.localdate().isoformat(),
                "to": timezone.localdate().isoformat(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        response = self.client.get(reverse("export_excel"), {"type": "grades"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("grades.xlsx", response["Content-Disposition"])
        response = self.client.get(reverse("reports_dashboard"), {"type": "classes"})
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        response = self.client.get(reverse("export_excel"), {"type": "classes"})
        self.assertIn("classes.xlsx", response["Content-Disposition"])
        response = self.client.get(reverse("reports_dashboard"), {"type": "assignments", "teacher": self.teacher.pk})
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        response = self.client.get(reverse("export_excel"), {"type": "assignments"})
        self.assertIn("assignments.xlsx", response["Content-Disposition"])

    def test_deputy_can_deactivate_only_teacher_from_own_school(self):
        from accounts.models import DeputyProfile

        deputy = User.objects.create_user(
            username="manage_teacher_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        DeputyProfile.objects.create(user=deputy, school=self.school)
        self.client.force_login(deputy)
        response = self.client.post(
            reverse("set_teacher_status", args=[self.teacher.pk]),
            {"status": User.ACCOUNT_INACTIVE},
        )
        self.assertRedirects(response, reverse("teacher_list"))
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.account_status, User.ACCOUNT_INACTIVE)
        self.assertFalse(self.teacher.is_active)
        self.assertTrue(AuditLog.objects.filter(model_name="User", record_id=self.teacher.pk).exists())

        other_school = School.objects.create(name="مدرسه دیگر", code="TEST-OTHER")
        other_teacher = User.objects.create_user(
            username="teacher_other_school",
            password="StrongPass123",
            role=User.ROLE_TEACHER,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=other_school,
        )
        response = self.client.post(
            reverse("set_teacher_status", args=[other_teacher.pk]),
            {"status": User.ACCOUNT_INACTIVE},
        )
        self.assertEqual(response.status_code, 404)

    def test_announcement_is_visible_to_target_class_and_read_state_persists(self):
        deputy = User.objects.create_user(
            username="announcement_deputy",
            password="StrongPass123",
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        self.client.force_login(deputy)
        response = self.client.post(
            reverse("create_announcement"),
            {
                "title": "اطلاعیه کلاسی",
                "body": "متن اطلاعیه",
                "target_scope": "class",
                "target_class": self.school_class.pk,
                "expires_at": "",
            },
        )
        self.assertRedirects(response, reverse("announcement_list"))
        from announcements.models import Announcement, AnnouncementRead

        announcement = Announcement.objects.get(title="اطلاعیه کلاسی")
        self.client.force_login(self.students[0])
        response = self.client.post(reverse("mark_announcement_read", args=[announcement.pk]))
        self.assertRedirects(response, reverse("announcement_list"))
        self.assertTrue(AnnouncementRead.objects.filter(user=self.students[0], announcement=announcement).exists())
        self.client.force_login(self.outsider)
        self.assertEqual(
            self.client.post(reverse("mark_announcement_read", args=[announcement.pk])).status_code,
            404,
        )

class DemoSeedTests(TestCase):
    @override_settings(DEBUG=True)
    def test_demo_seed_is_idempotent_and_requires_explicit_password(self):
        call_command("seed_demo", password="DemoOnlySecurePass123!")
        count = User.objects.count()
        call_command("seed_demo", password="AnotherSecurePass123!")
        self.assertEqual(User.objects.count(), count)
        self.assertTrue(User.objects.get(username="deputy_demo").check_password("DemoOnlySecurePass123!"))

    def test_demo_seed_is_disabled_when_debug_is_off(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                call_command("seed_demo", password="DemoOnlySecurePass123!")
