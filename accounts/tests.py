from io import BytesIO
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from academics.models import Enrollment, School, SchoolClass, SchoolYear
from accounts.models import StudentProfile


class AccountsTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه نمونه", code="sample")
        self.school_year = SchoolYear.objects.create(
            school=self.school,
            name="1405-1406",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
            is_active=True,
        )
        self.school_class = SchoolClass.objects.create(
            school=self.school,
            school_year=self.school_year,
            name="دهم الف",
        )

    def student_registration_data(self, **overrides):
        data = {
            "username": "student_one",
            "first_name": "دانش‌آموز",
            "last_name": "نمونه",
            "email": "student@example.com",
            "student_id": "student-001",
            "guardian_phone": "09120000000",
            "school": self.school.pk,
            "school_class": self.school_class.pk,
            "password1": "A-Strong-Student-Password-2026!",
            "password2": "A-Strong-Student-Password-2026!",
        }
        data.update(overrides)
        return data

    def login_as_deputy(self, school=None):
        deputy = get_user_model().objects.create_user(
            username=f"deputy_{get_user_model().objects.count()}",
            password="A-Strong-Deputy-Password-2026!",
            role=get_user_model().ROLE_DEPUTY,
            account_status=get_user_model().ACCOUNT_ACTIVE,
            is_active=True,
            school=school or self.school,
        )
        self.client.force_login(deputy)
        return deputy

    @staticmethod
    def student_workbook(rows, headers=None):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.append(headers or ["نام", "نام خانوادگی", "شناسه دانش‌آموزی"])
        for row in rows:
            worksheet.append(row)
        content = BytesIO()
        workbook.save(content)
        return SimpleUploadedFile(
            "students.xlsx",
            content.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_login_page_offers_student_and_teacher_registration(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, reverse("student_register"))
        self.assertContains(response, reverse("teacher_register"))
        self.assertContains(response, reverse("deputy_password_login"))
        self.assertContains(response, "ورود معاون")
        self.assertContains(response, "دانش‌آموز، دبیر، معاون و مدیر")

    def test_english_browser_preference_does_not_switch_site_out_of_persian(self):
        response = self.client.get(
            reverse("login"),
            HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9",
        )

        self.assertEqual(response.headers["Content-Language"], "fa")
        self.assertContains(response, '<html lang="fa" dir="rtl">')

        admin_response = self.client.get(
            "/admin/login/",
            HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9",
        )
        self.assertEqual(admin_response.headers["Content-Language"], "fa")
        self.assertContains(admin_response, "ورود")

    def test_deputy_can_login_with_password_only(self):
        deputy = self.login_as_deputy()
        self.client.logout()

        response = self.client.post(
            reverse("deputy_password_login"),
            {"password": "A-Strong-Deputy-Password-2026!"},
        )

        self.assertRedirects(response, reverse("deputy_dashboard"))
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            deputy.pk,
        )

    def test_password_only_deputy_login_rejects_non_deputy_passwords(self):
        get_user_model().objects.create_user(
            username="teacher_login_test",
            password="A-Strong-Teacher-Password-2026!",
            role=get_user_model().ROLE_TEACHER,
            account_status=get_user_model().ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )

        response = self.client.post(
            reverse("deputy_password_login"),
            {"password": "A-Strong-Teacher-Password-2026!"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "رمز معاون معتبر نیست.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_student_can_register_and_login_from_shared_login_page(self):
        response = self.client.post(
            reverse("student_register"),
            self.student_registration_data(role="admin"),
        )

        self.assertRedirects(response, reverse("login"))
        student = get_user_model().objects.get(username="student_one")
        self.assertEqual(student.role, get_user_model().ROLE_STUDENT)
        self.assertEqual(student.account_status, get_user_model().ACCOUNT_ACTIVE)
        self.assertTrue(student.is_active)
        self.assertEqual(student.school, self.school)
        self.assertEqual(student.student_profile.school_class, self.school_class)
        self.assertTrue(
            Enrollment.objects.filter(
                student=student,
                school_class=self.school_class,
                school_year=self.school_year,
            ).exists()
        )

        login_response = self.client.post(
            reverse("login"),
            {"username": "student_one", "password": "A-Strong-Student-Password-2026!"},
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(login_response.url, reverse("dashboard"))
        dashboard_response = self.client.get(login_response.url)
        self.assertRedirects(
            dashboard_response,
            reverse("student_dashboard"),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 200)

    def test_student_cannot_register_in_a_class_from_another_school(self):
        other_school = School.objects.create(name="مدرسه دیگر", code="other")
        other_year = SchoolYear.objects.create(
            school=other_school,
            name="1405-1406",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
            is_active=True,
        )
        other_class = SchoolClass.objects.create(
            school=other_school,
            school_year=other_year,
            name="دهم ب",
        )

        response = self.client.post(
            reverse("student_register"),
            self.student_registration_data(school_class=other_class.pk),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("school_class", response.context["form"].errors)
        self.assertFalse(get_user_model().objects.filter(username="student_one").exists())
        self.assertFalse(StudentProfile.objects.filter(student_id="student-001").exists())

    def test_teacher_can_register_and_login_without_approval(self):
        response = self.client.post(
            reverse("teacher_register"),
            {
                "username": "teacher_one",
                "first_name": "دبیر",
                "last_name": "نمونه",
                "email": "teacher@example.com",
                "phone_number": "09120000001",
                "national_code": "0012345678",
                "school": self.school.pk,
                "password1": "A-Strong-Teacher-Password-2026!",
                "password2": "A-Strong-Teacher-Password-2026!",
                "role": "admin",
                "account_status": "pending",
                "is_active": "false",
            },
        )

        self.assertRedirects(response, reverse("login"))
        teacher = get_user_model().objects.get(username="teacher_one")
        self.assertEqual(teacher.role, get_user_model().ROLE_TEACHER)
        self.assertEqual(teacher.account_status, get_user_model().ACCOUNT_ACTIVE)
        self.assertTrue(teacher.is_active)
        self.assertEqual(teacher.teacher_profile.school, self.school)

        login_response = self.client.post(
            reverse("login"),
            {"username": "teacher_one", "password": "A-Strong-Teacher-Password-2026!"},
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(login_response.url, reverse("dashboard"))

    def test_admin_and_deputy_can_use_the_shared_login_view(self):
        user_model = get_user_model()
        admin = user_model.objects.create_superuser(
            username="school_admin",
            password="A-Strong-Admin-Password-2026!",
        )
        deputy = user_model.objects.create_user(
            username="school_deputy",
            password="A-Strong-Deputy-Password-2026!",
            role=user_model.ROLE_DEPUTY,
            account_status=user_model.ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )

        for user, password in (
            (admin, "A-Strong-Admin-Password-2026!"),
            (deputy, "A-Strong-Deputy-Password-2026!"),
        ):
            response = self.client.post(
                reverse("login"),
                {"username": user.username, "password": password},
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse("dashboard"))
            self.client.logout()

    def test_deputy_can_import_students_into_a_class_from_excel(self):
        self.login_as_deputy()
        roster_response = self.client.get(
            reverse("class_students", args=[self.school_class.pk])
        )
        self.assertEqual(roster_response.status_code, 200)
        self.assertContains(roster_response, "دریافت قالب اکسل")

        response = self.client.post(
            reverse("import_class_students", args=[self.school_class.pk]),
            {
                "file": self.student_workbook([
                    ["علی", "نمونه", "S-1001"],
                    ["مینا", "آزمایشی", "S-1002"],
                ]),
            },
        )

        self.assertRedirects(
            response,
            reverse("class_students", args=[self.school_class.pk]),
        )
        profiles = StudentProfile.objects.filter(school_class=self.school_class).select_related("user")
        self.assertEqual(profiles.count(), 2)
        for profile in profiles:
            self.assertTrue(profile.user.is_active)
            self.assertEqual(profile.user.account_status, get_user_model().ACCOUNT_ACTIVE)
            self.assertFalse(profile.user.has_usable_password())
            self.assertTrue(profile.user.username.startswith("student_"))
            self.assertTrue(
                Enrollment.objects.filter(
                    student=profile.user,
                    school_class=self.school_class,
                    school_year=self.school_year,
                ).exists()
            )

        template_response = self.client.get(reverse("student_import_template"))
        self.assertEqual(template_response.status_code, 200)
        self.assertEqual(
            template_response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_excel_import_rejects_duplicate_ids_without_partial_creation(self):
        self.login_as_deputy()
        StudentProfile.objects.create(
            user=get_user_model().objects.create_user(
                username="existing_student",
                password="A-Strong-Student-Password-2026!",
                role=get_user_model().ROLE_STUDENT,
                account_status=get_user_model().ACCOUNT_ACTIVE,
                is_active=True,
                school=self.school,
            ),
            student_id="S-1001",
            school=self.school,
            school_class=self.school_class,
        )

        response = self.client.post(
            reverse("import_class_students", args=[self.school_class.pk]),
            {"file": self.student_workbook([["تکراری", "دانش‌آموز", "S-1001"]])},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "قبلاً در سامانه ثبت شده است")
        self.assertEqual(StudentProfile.objects.filter(school_class=self.school_class).count(), 1)

    def test_excel_import_requires_the_expected_column_headers(self):
        self.login_as_deputy()

        response = self.client.post(
            reverse("import_class_students", args=[self.school_class.pk]),
            {
                "file": self.student_workbook(
                    [["علی", "نمونه", "S-1001"]],
                    headers=["نام", "نام خانوادگی"],
                ),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ستون‌های ضروری فایل")
        self.assertFalse(StudentProfile.objects.exists())

    def test_excel_import_rejects_duplicate_ids_in_the_same_file(self):
        self.login_as_deputy()

        response = self.client.post(
            reverse("import_class_students", args=[self.school_class.pk]),
            {
                "file": self.student_workbook([
                    ["علی", "نمونه", "S-1001"],
                    ["مینا", "آزمایشی", "S-1001"],
                ]),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "شناسه دانش‌آموزی در فایل تکراری است")
        self.assertFalse(StudentProfile.objects.exists())

    def test_deputy_can_set_imported_student_initial_password(self):
        self.login_as_deputy()
        student = get_user_model().objects.create_user(
            username="imported_student",
            password=None,
            role=get_user_model().ROLE_STUDENT,
            account_status=get_user_model().ACCOUNT_ACTIVE,
            is_active=True,
            school=self.school,
        )
        profile = StudentProfile.objects.create(
            user=student,
            student_id="S-1003",
            school=self.school,
            school_class=self.school_class,
        )

        response = self.client.post(
            reverse("set_student_initial_password", args=[profile.pk]),
            {
                "password1": "A-Strong-Initial-Password-2026!",
                "password2": "A-Strong-Initial-Password-2026!",
            },
        )

        self.assertRedirects(
            response,
            reverse("class_students", args=[self.school_class.pk]),
        )
        student.refresh_from_db()
        self.assertTrue(student.has_usable_password())
        self.assertTrue(student.check_password("A-Strong-Initial-Password-2026!"))

    def test_deputy_cannot_view_another_schools_class_roster(self):
        self.login_as_deputy()
        other_school = School.objects.create(name="مدرسه دیگر", code="other")
        other_year = SchoolYear.objects.create(
            school=other_school,
            name="1405-1406",
            start_date=date(2026, 9, 1),
            end_date=date(2027, 6, 30),
            is_active=True,
        )
        other_class = SchoolClass.objects.create(
            school=other_school,
            school_year=other_year,
            name="دهم ب",
        )

        response = self.client.get(reverse("class_students", args=[other_class.pk]))

        self.assertEqual(response.status_code, 404)
