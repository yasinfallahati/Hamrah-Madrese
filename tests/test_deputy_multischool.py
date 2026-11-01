from datetime import timedelta
from decimal import Decimal
from io import BytesIO
import json

import jdatetime
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from docx import Document
from openpyxl import load_workbook

from deputy.models import (
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolRegistration,
    SchoolSubject,
    SMSLog,
    Student,
    StudentGrade,
    TeachingAssignment,
)
from deputy.excel import import_students, template_xlsx
from deputy.utils import JMONTHS, current_school_year, jalali, report_period


class MultiSchoolPanelTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.platform_admin = user_model.objects.create_superuser(
            username="platform-admin",
            email="admin@example.test",
            password="SafePlatformPassword123!",
        )
        self.school_one = School.objects.create(name="مدرسه یک")
        self.school_two = School.objects.create(name="مدرسه دو")
        self.school_user_one = user_model.objects.create_user(
            username="school-one",
            password="SafeSchoolPassword123!",
        )
        self.school_user_two = user_model.objects.create_user(
            username="school-two",
            password="SafeSchoolPassword123!",
        )
        SchoolAccount.objects.create(user=self.school_user_one, school=self.school_one)
        SchoolAccount.objects.create(user=self.school_user_two, school=self.school_two)
        self.class_one = SchoolClass.objects.create(school=self.school_one, name="هفتم الف")
        self.class_two = SchoolClass.objects.create(school=self.school_two, name="هفتم الف")
        self.student_one = Student.objects.create(
            school=self.school_one,
            school_class=self.class_one,
            first_name="آرمان",
            last_name="یک",
            parent_mobile="09121110000",
        )
        self.student_two = Student.objects.create(
            school=self.school_two,
            school_class=self.class_two,
            first_name="بهار",
            last_name="دو",
            parent_mobile="09121110001",
        )

    def test_school_users_only_see_and_edit_their_own_school(self):
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("students"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.student_one.full_name)
        self.assertNotContains(response, self.student_two.full_name)
        self.assertEqual(
            self.client.get(reverse("student_edit", args=[self.student_two.pk])).status_code,
            404,
        )
        self.assertEqual(self.client.get(reverse("school_management")).status_code, 403)

    def test_public_school_registration_waits_for_admin_approval_and_issues_credentials(self):
        registration_data = {
            "school_name": "مدرسه تازه",
            "principal_first_name": "مدیر",
            "principal_last_name": "تازه",
            "username": "fresh-school",
            "contact_phone": "09121112222",
            "email": "fresh@example.test",
            "city": "تهران",
            "address": "خیابان نمونه",
            "note": "درخواست آزمایشی",
        }
        response = self.client.get(reverse("login"))
        self.assertContains(response, "پنل ثبت‌نام مدارس")

        response = self.client.post(reverse("school_registration"), registration_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "درخواست مدرسه ثبت شد")
        registration = SchoolRegistration.objects.get(username="fresh-school")
        self.assertEqual(registration.status, SchoolRegistration.PENDING)
        self.assertFalse(School.objects.filter(name="مدرسه تازه").exists())
        self.assertFalse(get_user_model().objects.filter(username="fresh-school").exists())

        self.client.force_login(self.platform_admin)
        response = self.client.get(reverse("school_management"))
        self.assertContains(response, "مدرسه تازه")
        self.assertContains(response, "درخواست‌های ثبت‌نام مدرسه")
        response = self.client.post(
            reverse(
                "review_school_registration",
                args=[registration.pk, "approve"],
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "رمز موقت")
        account = SchoolAccount.objects.select_related("school", "user").get(
            user__username="fresh-school",
        )
        self.assertEqual(account.school.name, "مدرسه تازه")
        self.assertTrue(account.user.check_password(response.context["password"]))
        self.assertFalse(account.user.is_superuser)
        self.assertEqual(account.role, SchoolAccount.DEPUTY)
        registration.refresh_from_db()
        self.assertEqual(registration.status, SchoolRegistration.APPROVED)
        self.assertEqual(registration.school, account.school)
        self.assertNotIn("password", {field.name for field in registration._meta.fields})

    def test_school_registration_rejects_duplicate_username_and_admin_can_reject(self):
        registration_data = {
            "school_name": "مدرسه در انتظار",
            "principal_first_name": "مدیر",
            "principal_last_name": "مدرسه",
            "username": "school-one",
            "contact_phone": "09121112222",
        }
        response = self.client.post(reverse("school_registration"), registration_data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "قبلاً استفاده شده است")
        self.assertFalse(SchoolRegistration.objects.exists())

        registration_data["username"] = "pending-school"
        response = self.client.post(reverse("school_registration"), registration_data)
        registration = SchoolRegistration.objects.get(username="pending-school")
        school_count = School.objects.count()
        self.client.force_login(self.platform_admin)
        response = self.client.post(
            reverse("review_school_registration", args=[registration.pk, "reject"]),
        )
        self.assertEqual(response.status_code, 302)
        registration.refresh_from_db()
        self.assertEqual(registration.status, SchoolRegistration.REJECTED)
        self.assertEqual(School.objects.count(), school_count)

    def test_non_admin_cannot_review_school_registration(self):
        registration = SchoolRegistration.objects.create(
            school_name="مدرسه خصوصی",
            principal_first_name="مدیر",
            principal_last_name="مدرسه",
            username="private-school",
            contact_phone="09121112222",
        )
        self.client.force_login(self.school_user_one)

        response = self.client.post(
            reverse("review_school_registration", args=[registration.pk, "approve"]),
        )

        self.assertEqual(response.status_code, 403)
        registration.refresh_from_db()
        self.assertEqual(registration.status, SchoolRegistration.PENDING)
        self.assertFalse(School.objects.filter(name="مدرسه خصوصی").exists())

    def test_platform_admin_login_redirects_to_school_management(self):
        response = self.client.post(
            reverse("login"),
            {"username": "platform-admin", "password": "SafePlatformPassword123!"},
        )

        self.assertRedirects(response, reverse("school_management"))

    def test_updated_dashboard_renders_workspace_and_weekly_chart_data(self):
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="workspace-rail"')
        self.assertContains(response, "ثبت حضور و غیاب امروز")
        chart = json.loads(response.context["chart_json"])
        self.assertEqual(len(chart["days"]), 7)
        self.assertEqual(len(chart["day_vals"]), 7)
        self.assertEqual(len(chart["week_late"]), 7)
        self.assertEqual(response.context["dashboard_classes"].count(), 1)

    def test_class_delete_only_removes_empty_classes(self):
        self.client.force_login(self.school_user_one)

        response = self.client.post(reverse("class_delete", args=[self.class_one.pk]))

        self.assertRedirects(response, reverse("students"))
        self.assertTrue(SchoolClass.objects.filter(pk=self.class_one.pk).exists())

        empty_class = SchoolClass.objects.create(school=self.school_one, name="هشتم ب")
        response = self.client.post(reverse("class_delete", args=[empty_class.pk]))

        self.assertRedirects(response, reverse("students"))
        self.assertFalse(SchoolClass.objects.filter(pk=empty_class.pk).exists())

    def test_platform_admin_can_view_and_edit_only_the_requested_schools_data(self):
        teacher_user = get_user_model().objects.create_user(
            username="teacher-for-admin",
            password="TeacherPassword123!",
        )
        teacher_account = SchoolAccount.objects.create(
            user=teacher_user,
            school=self.school_one,
            role=SchoolAccount.TEACHER,
        )
        subject = SchoolSubject.objects.create(school=self.school_one, name="ریاضی")
        assignment = TeachingAssignment.objects.create(
            school_account=teacher_account,
            school_class=self.class_one,
            subject=subject,
        )
        assessment = GradeAssessment.objects.create(
            assignment=assignment,
            title="آزمون میان‌ترم",
        )
        grade = StudentGrade.objects.create(
            assessment=assessment,
            student=self.student_one,
            score=14,
        )
        self.client.force_login(self.platform_admin)

        response = self.client.get(
            reverse("platform_school_detail", args=[self.school_one.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "آزمون میان‌ترم")
        self.assertContains(response, "مدرسه یک")
        self.assertNotContains(response, "بهار دو")

        response = self.client.post(
            reverse("platform_grade_edit", args=[grade.pk]),
            {"score": "18.5"},
        )

        self.assertRedirects(
            response,
            reverse("platform_school_detail", args=[self.school_one.pk]),
        )
        grade.refresh_from_db()
        self.assertEqual(grade.score, 18.5)

        response = self.client.post(
            reverse("platform_grade_edit", args=[grade.pk]),
            {"score": "21"},
        )
        self.assertRedirects(
            response,
            reverse("platform_school_detail", args=[self.school_one.pk]),
        )
        grade.refresh_from_db()
        self.assertEqual(grade.score, 18.5)

    def test_platform_admin_report_card_score_edit_recalculates_average(self):
        report_card = ReportCard.objects.create(
            school=self.school_one,
            student=self.student_one,
            title="کارنامهٔ پایانی",
            overall_average=15,
            created_by=self.platform_admin,
        )
        item = ReportCardItem.objects.create(
            report_card=report_card,
            subject="ریاضی",
            calculated_score=15,
            score=15,
        )
        ReportCardItem.objects.create(
            report_card=report_card,
            subject="علوم",
            calculated_score=17,
            score=17,
        )
        self.client.force_login(self.platform_admin)

        response = self.client.post(
            reverse("platform_report_card_score_edit", args=[item.pk]),
            {"score": "19"},
        )

        self.assertRedirects(
            response,
            reverse("platform_school_detail", args=[self.school_one.pk]),
        )
        item.refresh_from_db()
        report_card.refresh_from_db()
        self.assertEqual(item.score, 19)
        self.assertEqual(report_card.overall_average, 18)

        self.client.force_login(self.school_user_one)
        response = self.client.post(
            reverse("platform_report_card_score_edit", args=[item.pk]),
            {"score": "1"},
        )
        self.assertEqual(response.status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.score, 19)

    def test_backup_contains_only_the_current_school(self):
        Student.objects.create(
            school=self.school_one,
            school_class=self.class_one,
            first_name="=1+1",
            last_name="آزمون",
        )
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("backup"))

        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.content), read_only=True, data_only=True)
        names = [row[2] for row in workbook["دانش‌آموزان"].iter_rows(min_row=2, values_only=True)]
        self.assertIn("آرمان", names)
        self.assertNotIn("بهار", names)
        self.assertIn("'=1+1", names)
        workbook.close()

    def test_excel_import_creates_data_only_in_current_school(self):
        created, updated, errors = import_students(BytesIO(template_xlsx()), self.school_one)

        self.assertEqual((created, updated, errors), (2, 0, []))
        self.assertEqual(Student.objects.filter(school=self.school_one).count(), 3)
        self.assertEqual(Student.objects.filter(school=self.school_two).count(), 1)

    def test_school_attendance_and_sms_are_scoped(self):
        self.client.force_login(self.school_user_one)
        today = timezone.localdate()

        response = self.client.post(
            reverse("attendance"),
            {
                "class": self.class_one.pk,
                "date": jalali(today),
                f"s{self.student_one.pk}": "absent",
                f"s{self.student_two.pk}": "absent",
            },
        )

        self.assertEqual(response.status_code, 302)
        attendance = Attendance.objects.get(student=self.student_one)
        self.assertEqual(attendance.school, self.school_one)
        self.assertFalse(Attendance.objects.filter(student=self.student_two).exists())
        sms = SMSLog.objects.get()
        self.assertEqual(sms.school, self.school_one)
        self.assertEqual(sms.student, self.student_one)

    def test_school_account_cannot_log_in_when_school_is_disabled(self):
        self.school_one.is_active = False
        self.school_one.save(update_fields=["is_active"])

        response = self.client.post(
            reverse("login"),
            {"username": "school-one", "password": "SafeSchoolPassword123!"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حساب مدرسه شما فعال نیست")
        self.assertNotIn("_auth_user_id", self.client.session)

    def create_teacher(self, school=None, school_class=None):
        school = school or self.school_one
        school_class = school_class or self.class_one
        user = get_user_model().objects.create_user(
            username=f"teacher-{school.pk}",
            first_name="مرادی",
            last_name="دبیر",
            password="SafeTeacherPassword123!",
        )
        account = SchoolAccount.objects.create(
            user=user,
            school=school,
            role=SchoolAccount.TEACHER,
        )
        subject = SchoolSubject.objects.create(
            school=school,
            name="طراحی سایت با دانش فنی",
        )
        assignment = TeachingAssignment.objects.create(
            school_account=account,
            school_class=school_class,
            subject=subject,
        )
        return user, account, assignment

    def test_deputy_creates_teacher_and_assigns_class_and_subject(self):
        self.client.force_login(self.school_user_one)
        self.assertEqual(self.client.get(reverse("teachers")).status_code, 200)

        response = self.client.post(
            reverse("teachers"),
            {
                "action": "create_teacher",
                "username": "moradi",
                "first_name": "مرادی",
                "last_name": "دبیر",
                "password1": "1234",
                "password2": "1234",
            },
        )
        self.assertRedirects(response, reverse("teachers"))
        teacher_account = SchoolAccount.objects.get(user__username="moradi")
        self.assertEqual(teacher_account.role, SchoolAccount.TEACHER)
        self.assertTrue(teacher_account.user.check_password("1234"))
        response = self.client.post(
            reverse("teachers"),
            {
                "action": "create_subject",
                "name": "طراحی سایت با دانش فنی",
            },
        )
        self.assertRedirects(response, reverse("teachers"))
        subject = SchoolSubject.objects.get(
            school=self.school_one,
            name="طراحی سایت با دانش فنی",
        )
        response = self.client.post(
            reverse("teachers"),
            {
                "action": "assign_subject",
                "school_account": teacher_account.pk,
                "school_class": self.class_one.pk,
                "subject": subject.pk,
            },
        )
        self.assertRedirects(response, reverse("teachers"))
        self.assertTrue(
            TeachingAssignment.objects.filter(
                school_account=teacher_account,
                school_class=self.class_one,
                subject=subject,
            ).exists()
        )

    def test_deputy_can_add_suggested_subjects_for_one_grade_only_to_own_school(self):
        self.client.force_login(self.school_user_one)

        response = self.client.post(
            reverse("teachers"),
            {"action": "add_suggested_subjects", "grade": "10"},
        )

        self.assertRedirects(response, reverse("teachers"))
        self.assertEqual(SchoolSubject.objects.filter(school=self.school_one).count(), 15)
        self.assertTrue(
            SchoolSubject.objects.filter(school=self.school_one, name="فارسی ۱").exists()
        )
        self.assertFalse(
            SchoolSubject.objects.filter(school=self.school_one, name="هوش مصنوعی").exists()
        )
        self.assertFalse(SchoolSubject.objects.filter(school=self.school_two).exists())

        self.client.post(
            reverse("teachers"),
            {
                "action": "add_suggested_subjects",
                "grade": "10",
                "include_optional": "yes",
            },
        )
        self.assertEqual(SchoolSubject.objects.filter(school=self.school_one).count(), 16)
        self.assertTrue(
            SchoolSubject.objects.filter(school=self.school_one, name="هوش مصنوعی").exists()
        )

    def test_adding_suggested_subjects_is_idempotent_and_rejects_invalid_grade(self):
        self.client.force_login(self.school_user_one)
        SchoolSubject.objects.create(school=self.school_one, name="فارسی ۱")

        self.client.post(
            reverse("teachers"),
            {"action": "add_suggested_subjects", "grade": "10"},
        )
        self.client.post(
            reverse("teachers"),
            {"action": "add_suggested_subjects", "grade": "10"},
        )
        self.assertEqual(SchoolSubject.objects.filter(school=self.school_one).count(), 15)

        response = self.client.post(
            reverse("teachers"),
            {"action": "add_suggested_subjects", "grade": "9"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SchoolSubject.objects.filter(school=self.school_one).count(), 15)

    def test_teacher_password_must_have_at_least_four_characters(self):
        self.client.force_login(self.school_user_one)

        response = self.client.post(
            reverse("teachers"),
            {
                "action": "create_teacher",
                "username": "short-password-teacher",
                "first_name": "دبیر",
                "last_name": "آزمایشی",
                "password1": "123",
                "password2": "123",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حداقل ۴ نویسه")
        self.assertFalse(
            get_user_model().objects.filter(username="short-password-teacher").exists()
        )

    def test_teacher_can_only_open_assigned_class_and_save_grades(self):
        teacher, _, assignment = self.create_teacher()
        self.client.force_login(teacher)

        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        response = self.client.get(reverse("teacher_grades", args=[assignment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "طراحی سایت با دانش فنی")

        response = self.client.post(
            reverse("teacher_grades", args=[assignment.pk]),
            {
                "title": "آزمون اول",
                f"score_{self.student_one.pk}": "18.5",
            },
        )

        self.assertRedirects(response, reverse("teacher_grades", args=[assignment.pk]))
        grade = StudentGrade.objects.get(student=self.student_one)
        self.assertEqual(grade.score, 18.5)
        self.assertFalse(StudentGrade.objects.filter(student=self.student_two).exists())
        self.assertEqual(
            self.client.get(reverse("teacher_grades", args=[assignment.pk + 999])).status_code,
            404,
        )
        self.assertEqual(self.client.get(reverse("teachers")).status_code, 403)

    def test_teacher_attendance_waits_for_deputy_approval_before_sms(self):
        teacher, _, _ = self.create_teacher()
        self.client.force_login(teacher)
        today = timezone.localdate()

        self.assertEqual(self.client.get(reverse("teacher_attendance")).status_code, 200)
        response = self.client.post(
            reverse("teacher_attendance"),
            {
                "class": self.class_one.pk,
                "date": jalali(today),
                f"s{self.student_one.pk}": "absent",
            },
        )

        self.assertEqual(response.status_code, 302)
        submission = AttendanceSubmission.objects.get(
            school=self.school_one,
            school_class=self.class_one,
            date=today,
        )
        attendance = Attendance.objects.get(student=self.student_one)
        self.assertEqual(submission.status, AttendanceSubmission.PENDING)
        self.assertFalse(attendance.approved)
        self.assertFalse(SMSLog.objects.exists())

        self.client.force_login(self.school_user_one)
        self.assertEqual(self.client.get(reverse("attendance_approvals")).status_code, 200)
        response = self.client.post(
            reverse(
                "attendance_approval_action",
                args=[submission.pk, "approve"],
            ),
        )

        self.assertRedirects(response, reverse("attendance_approvals"))
        attendance.refresh_from_db()
        submission.refresh_from_db()
        self.assertTrue(attendance.approved)
        self.assertEqual(submission.status, AttendanceSubmission.APPROVED)
        self.assertEqual(SMSLog.objects.get().student, self.student_one)

    def test_report_card_uses_grade_average_and_allows_deputy_override(self):
        _, account, assignment = self.create_teacher()
        first = GradeAssessment.objects.create(assignment=assignment, title="آزمون اول")
        second = GradeAssessment.objects.create(assignment=assignment, title="آزمون دوم")
        StudentGrade.objects.create(assessment=first, student=self.student_one, score=14)
        StudentGrade.objects.create(assessment=second, student=self.student_one, score=18)
        self.client.force_login(self.school_user_one)

        response = self.client.get(
            reverse("report_card_issue", args=[self.student_one.pk]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نمره‌های ثبت‌شده")

        response = self.client.post(
            reverse("report_card_issue", args=[self.student_one.pk]),
            {"title": "کارنامهٔ نوبت", "score_0": "17"},
        )

        report_card = ReportCard.objects.get(student=self.student_one)
        item = ReportCardItem.objects.get(report_card=report_card)
        self.assertRedirects(
            response,
            reverse("report_card_print", args=[report_card.pk]) + "?download=word",
        )
        self.assertEqual(item.subject, "طراحی سایت با دانش فنی")
        self.assertEqual(item.calculated_score, 16)
        self.assertEqual(item.score, 17)
        self.assertEqual(report_card.overall_average, 17)
        self.assertEqual(
            self.client.get(
                reverse("report_card_print", args=[report_card.pk]),
            ).status_code,
            200,
        )

    def test_report_card_downloads_as_rtl_word_file(self):
        report_card = ReportCard.objects.create(
            school=self.school_one, student=self.student_one, title="کارنامهٔ نوبت اول", overall_average="15.63",
        )
        ReportCardItem.objects.create(report_card=report_card, subject="ریاضی", calculated_score="17.25", score="17.25")
        ReportCardItem.objects.create(report_card=report_card, subject="علوم", calculated_score="14", score="14")
        self.client.force_login(self.school_user_one)

        page = self.client.get(reverse("report_card_print", args=[report_card.pk]), {"download": "word"})
        self.assertContains(page, reverse("report_card_docx", args=[report_card.pk]))
        self.assertContains(page, "window.location.href")
        response = self.client.get(reverse("report_card_docx", args=[report_card.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertIn("wordprocessingml", response["Content-Type"])
        self.assertIn("attachment;", response["Content-Disposition"])
        document = Document(BytesIO(response.content))
        text = "\n".join(p.text for p in document.paragraphs)
        cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        self.assertIn("مدرسه یک", text)
        self.assertIn("کارنامهٔ نوبت اول", text)
        self.assertIn("نام دانش‌آموز: آرمان یک", cells)
        self.assertIn("ریاضی", cells)
        self.assertIn("۱۷٫۲۵", cells)
        self.assertIn("۱۵٫۶۳", cells)
        xml = document.element.xml
        self.assertIn("<w:bidi/>", xml)
        self.assertIn("<w:bidiVisual/>", xml)

        self.client.force_login(self.school_user_two)
        self.assertEqual(self.client.get(reverse("report_card_docx", args=[report_card.pk])).status_code, 404)

    def test_monthly_report_card_uses_only_that_months_grades(self):
        _, _, assignment = self.create_teacher()
        this_month = GradeAssessment.objects.create(assignment=assignment, title="کوییز این ماه")
        last_month = GradeAssessment.objects.create(assignment=assignment, title="کوییز ماه قبل")
        GradeAssessment.objects.filter(pk=last_month.pk).update(
            created_at=timezone.now() - timedelta(days=40),
        )
        StudentGrade.objects.create(assessment=this_month, student=self.student_one, score="19.5")
        StudentGrade.objects.create(assessment=last_month, student=self.student_one, score=10)
        today = timezone.localdate()
        period = {
            "period": "monthly",
            "school_year": current_school_year(today),
            "month": jdatetime.date.fromgregorian(date=today).month,
        }
        self.client.force_login(self.school_user_one)

        response = self.client.post(
            reverse("report_card_issue", args=[self.student_one.pk]), {**period, "score_0": "19.5"},
        )

        report_card = ReportCard.objects.get(student=self.student_one)
        item = report_card.items.get()
        self.assertEqual(report_card.period, "monthly")
        self.assertIn(report_card.period_label.split()[0], JMONTHS)
        self.assertEqual(item.grades, ["19.5"])
        self.assertEqual(report_card.overall_average, Decimal("19.5"))
        page = self.client.get(response.url)
        self.assertContains(page, "نمرهٔ 1")
        self.assertContains(page, "معدل کل")
        self.assertContains(page, "ماه کارنامه")

    def test_report_card_without_grades_in_period_is_not_issued(self):
        _, _, assignment = self.create_teacher()
        old = GradeAssessment.objects.create(assignment=assignment, title="قدیمی")
        GradeAssessment.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=400))
        StudentGrade.objects.create(assessment=old, student=self.student_one, score=15)
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("report_card_issue", args=[self.student_one.pk]))

        self.assertContains(response, "در این بازه برای این دانش‌آموز نمره‌ای ثبت نشده است")
        self.assertFalse(ReportCard.objects.exists())

    def test_report_periods_follow_the_school_year(self):
        start, end, label = report_period("term1", 1405)
        self.assertEqual((jalali(start), jalali(end), label), ("1405/07/01", "1405/10/30", "نوبت اول 1405-1406"))
        start, end, label = report_period("term2", 1405)
        self.assertEqual((jalali(start), jalali(end)), ("1405/11/01", "1406/03/31"))
        start, end, label = report_period("monthly", 1405, 2)
        self.assertEqual((jalali(start), label), ("1406/02/01", "اردیبهشت 1406"))

    def test_report_card_print_shows_issue_time_once(self):
        report_card = ReportCard.objects.create(
            school=self.school_one, student=self.student_one, title="کارنامه", overall_average=15,
        )
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("report_card_print", args=[report_card.pk]))

        issued = timezone.localtime(report_card.created_at)
        self.assertContains(response, f"{jalali(issued.date())} {issued:%H:%M}<")

    def test_non_numeric_class_filter_does_not_crash(self):
        self.client.force_login(self.school_user_one)

        self.assertEqual(self.client.get(reverse("students"), {"class": "abc"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("records"), {"class": "abc"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("attendance"), {"class": "abc"}).status_code, 404)

        teacher, _, _ = self.create_teacher()
        self.client.force_login(teacher)
        self.assertEqual(self.client.get(reverse("teacher_attendance"), {"class": "abc"}).status_code, 404)

    def test_dashboard_chart_includes_today_totals(self):
        today = timezone.localdate()
        Attendance.objects.create(school=self.school_one, student=self.student_one, date=today, status="absent")
        self.client.force_login(self.school_user_one)

        chart = json.loads(self.client.get(reverse("dashboard")).context["chart_json"])

        self.assertEqual((chart["today_abs"], chart["today_late"]), (1, 0))

    def test_backup_skips_attendance_waiting_for_approval(self):
        _, account, _ = self.create_teacher()
        submission = AttendanceSubmission.objects.create(
            school=self.school_one, school_class=self.class_one, teacher=account, date=timezone.localdate(),
        )
        Attendance.objects.create(
            school=self.school_one, student=self.student_one, submission=submission,
            date=submission.date, status="absent", approved=False,
        )
        self.client.force_login(self.school_user_one)

        response = self.client.get(reverse("backup"))

        workbook = load_workbook(BytesIO(response.content), read_only=True)
        rows = list(workbook["همه غیبت و تأخیرها"].iter_rows(min_row=2, values_only=True))
        workbook.close()
        self.assertEqual(rows, [])

    def test_out_of_range_grade_shows_only_the_range_error(self):
        teacher, _, assignment = self.create_teacher()
        self.client.force_login(teacher)

        response = self.client.post(
            reverse("teacher_grades", args=[assignment.pk]),
            {"title": "آزمون", f"score_{self.student_one.pk}": "25"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "برای دست‌کم یک دانش‌آموز نمره وارد کنید")
        self.assertFalse(StudentGrade.objects.exists())

    def test_school_registration_validates_contact_phone(self):
        data = {
            "school_name": "مدرسه تازه",
            "principal_first_name": "مدیر",
            "principal_last_name": "تازه",
            "username": "fresh-school",
            "contact_phone": "0912",
        }

        response = self.client.post(reverse("school_registration"), data)
        self.assertContains(response, "شماره تماس معتبر نیست")
        self.assertFalse(SchoolRegistration.objects.exists())

        data["contact_phone"] = "+98 21 1234 5678"
        self.client.post(reverse("school_registration"), data)
        self.assertEqual(SchoolRegistration.objects.get().contact_phone, "02112345678")

    def test_login_is_locked_after_repeated_wrong_passwords(self):
        cache.clear()
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "school-one", "password": "wrong"})

        response = self.client.post(
            reverse("login"),
            {"username": "school-one", "password": "SafeSchoolPassword123!"},
        )

        self.assertContains(response, "تلاش ناموفق بیش از حد مجاز")
        self.assertNotIn("_auth_user_id", self.client.session)
        cache.clear()
        response = self.client.post(
            reverse("login"),
            {"username": "school-one", "password": "SafeSchoolPassword123!"},
        )
        self.assertEqual(response.status_code, 302)
