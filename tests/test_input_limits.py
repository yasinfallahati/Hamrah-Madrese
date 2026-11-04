import inspect
import json
from io import BytesIO

from django import forms as django_forms
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from deputy import excel, forms
from deputy.forms import PASSWORD_MAX_LENGTH
from deputy.models import Plan, PlatformSettings, School, SchoolAccount, SchoolClass, SMSSettings, Student
from deputy.utils import clean_search, json_for_script

PASSWORD = "SafeSchoolPassword123!"


def workbook_bytes(rows):
    book = Workbook()
    sheet = book.active
    sheet.append(excel.TEMPLATE_HEADERS)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


class FormAuditTests(TestCase):
    def test_every_text_field_in_every_form_has_a_length_limit(self):
        missing = []
        for name, form in inspect.getmembers(forms, inspect.isclass):
            if not issubclass(form, django_forms.BaseForm) or form.__module__ != forms.__name__:
                continue
            # Django sets the username limit when the form starts, and clean() refuses long passwords.
            if form is forms.SchoolAuthenticationForm:
                continue
            for field_name, field in form.base_fields.items():
                if isinstance(field, django_forms.CharField) and field.max_length is None:
                    missing.append(f"{name}.{field_name}")
        self.assertEqual(missing, [])


class HelperTests(TestCase):
    def test_clean_search_trims_clips_and_drops_null_bytes(self):
        self.assertEqual(clean_search("  a\x00b  "), "ab")
        self.assertEqual(len(clean_search("x" * 5000)), 100)
        self.assertEqual(clean_search(None), "")

    def test_json_for_script_cannot_close_the_script_tag(self):
        text = json_for_script({"name": "</script><script>alert(1)</script>"})
        self.assertNotIn("<", text)
        self.assertEqual(json.loads(text)["name"], "</script><script>alert(1)</script>")


class SchoolUserFixture(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.admin = users.create_superuser("root", "r@example.test", PASSWORD)
        self.school = School.objects.create(name="مدرسه یک")
        self.deputy = users.create_user("deputy", password=PASSWORD)
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.klass = SchoolClass.objects.create(school=self.school, name="دهم")


class LoginLimitTests(SchoolUserFixture):
    def test_oversized_password_is_refused_without_hashing_it(self):
        response = self.client.post(reverse("login"), {"username": "deputy", "password": "x" * (PASSWORD_MAX_LENGTH + 1)})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "inline-err")

    def test_signup_refuses_oversized_password_and_fields(self):
        response = self.client.post(reverse("school_registration"), {
            "school_name": "ن" * 151, "contact_mobile": "09123456789", "username": "fresh", "majors": ["حسابداری"],
            "password1": "x" * (PASSWORD_MAX_LENGTH + 1), "password2": "x" * (PASSWORD_MAX_LENGTH + 1),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(School.objects.filter(contact_mobile="09123456789").exists())


class SchoolInputTests(SchoolUserFixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)

    def test_announcement_text_has_a_limit(self):
        response = self.client.post(reverse("announcements"), {"text": "ا" * 1001, "send_to_all": "on"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.school.announcements.exists())

    def test_sms_template_has_a_limit(self):
        self.client.post(reverse("sms"), {"absent_template": "ا" * 501})
        self.assertFalse(SMSSettings.objects.filter(school=self.school, absent_template="ا" * 501).exists())

    def test_support_message_has_a_limit(self):
        self.client.post(reverse("support"), {"text": "ا" * 2001})
        self.assertFalse(self.deputy.support_threads.exists())

    def test_oversized_search_does_not_break_the_page(self):
        for name in ("students", "school_grades"):
            self.assertEqual(self.client.get(reverse(name), {"q": "x" * 100000}).status_code, 200)

    def test_null_byte_in_search_does_not_break_the_page(self):
        self.assertEqual(self.client.get(reverse("students"), {"q": "a\x00b"}).status_code, 200)

    def test_bad_numeric_parameters_do_not_crash(self):
        for value in ("abc", "9" * 5000, "-1", "1 OR 1=1"):
            self.assertEqual(self.client.get(reverse("students"), {"class": value}).status_code, 200)
            self.assertEqual(self.client.get(reverse("records"), {"class": value}).status_code, 200)
            self.assertEqual(self.client.get(reverse("support_messages"), {"after": value}).status_code, 200)
            self.assertEqual(self.client.get(reverse("attendance"), {"class": value}).status_code, 404)

    def test_bad_teacher_id_is_a_not_found_page(self):
        response = self.client.post(reverse("teachers"), {"action": "update_teacher", "teacher_id": "abc"})
        self.assertEqual(response.status_code, 404)

    def test_oversized_date_falls_back_safely(self):
        self.assertEqual(self.client.get(reverse("attendance"), {"date": "1" * 5000}).status_code, 200)

    def test_class_name_with_script_cannot_run_on_the_dashboard(self):
        SchoolClass.objects.create(school=self.school, name="</script><script>alert(1)</script>")
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, "<script>alert(1)")


class ImportLimitTests(SchoolUserFixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)

    def upload(self, content, name="students.xlsx"):
        file = SimpleUploadedFile(name, content)
        return self.client.post(reverse("student_import"), {"file": file}, follow=True)

    def test_valid_file_still_imports(self):
        self.upload(workbook_bytes([["دهم", "آرش", "رضایی", "09120000001"]]))
        self.assertTrue(Student.objects.filter(first_name="آرش").exists())

    def test_oversized_file_is_refused(self):
        response = self.upload(b"x" * (forms.IMPORT_MAX_BYTES + 1))
        self.assertContains(response, "مگابایت")
        self.assertFalse(Student.objects.exists())

    def test_other_file_types_are_refused(self):
        response = self.upload(b"<?php echo 1;", name="shell.php")
        self.assertContains(response, ".xlsx")
        self.assertFalse(Student.objects.exists())

    def test_too_many_rows_are_refused(self):
        rows = [["دهم", f"نام{i}", "رضایی", ""] for i in range(excel.IMPORT_MAX_ROWS + 1)]
        response = self.upload(workbook_bytes(rows))
        self.assertContains(response, "ردیف")
        self.assertFalse(Student.objects.exists())

    def test_oversized_cell_is_reported_and_skipped(self):
        response = self.upload(workbook_bytes([["دهم", "ن" * 81, "رضایی", ""], ["دهم", "آرش", "رضایی", ""]]))
        self.assertContains(response, "ردیف 2")
        self.assertEqual(list(Student.objects.values_list("first_name", flat=True)), ["آرش"])

    def test_zip_bomb_is_refused_before_reading(self):
        with self.settings():
            original = excel.IMPORT_MAX_UNZIPPED_BYTES
            excel.IMPORT_MAX_UNZIPPED_BYTES = 10
            try:
                response = self.upload(workbook_bytes([["دهم", "آرش", "رضایی", ""]]))
            finally:
                excel.IMPORT_MAX_UNZIPPED_BYTES = original
        self.assertContains(response, "قابل خواندن نیست")
        self.assertFalse(Student.objects.exists())


class PlatformInputTests(SchoolUserFixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.site = PlatformSettings.get()

    def settings_data(self, **changes):
        site = self.site
        return {
            "trial_days": site.trial_days, "expiry_warning_days": site.expiry_warning_days, "payment_note": site.payment_note,
            "sms_monthly_included": site.sms_monthly_included, "sms_part_price": site.sms_part_price,
            "sms_charge_minimum": site.sms_charge_minimum, "support_phone": site.support_phone, **changes,
        }

    def test_settings_numbers_have_limits(self):
        for field, value in (("trial_days", 366), ("expiry_warning_days", 366), ("sms_part_price", 1_000_001)):
            self.client.post(reverse("platform_settings"), self.settings_data(**{field: value}))
            self.site.refresh_from_db()
            self.assertNotEqual(getattr(self.site, field), value)

    def test_payment_note_has_a_limit(self):
        self.client.post(reverse("platform_settings"), self.settings_data(payment_note="ا" * 1001))
        self.site.refresh_from_db()
        self.assertLessEqual(len(self.site.payment_note), 1000)

    def test_plan_numbers_have_limits(self):
        plan = Plan.objects.get(duration_days=30)
        prefix = f"plan{plan.pk}"
        self.client.post(reverse("platform_plans"), {
            "plan_id": plan.pk, f"{prefix}-name": plan.name, f"{prefix}-duration_days": 999999,
            f"{prefix}-price": plan.price, f"{prefix}-order": 0, f"{prefix}-is_active": "on",
        })
        plan.refresh_from_db()
        self.assertEqual(plan.duration_days, 30)

    def test_bad_plan_id_is_a_not_found_page(self):
        self.assertEqual(self.client.post(reverse("platform_plans"), {"plan_id": "abc"}).status_code, 404)

    def test_sms_credit_add_has_a_limit(self):
        url = reverse("platform_school_addons", args=[self.school.pk])
        self.client.post(url, {"action": "sms_add", "amount": "9" * 30})
        self.school.refresh_from_db()
        self.assertEqual(self.school.sms_balance, 0)

    def test_oversized_bulk_subject_list_is_refused(self):
        url = reverse("platform_school_subjects", args=[self.school.pk])
        self.client.post(url, {"action": "add", "names": "درس\n" * 2000})
        self.assertFalse(self.school.subjects.exists())

    def test_oversized_search_does_not_break_admin_pages(self):
        self.assertEqual(self.client.get(reverse("platform_schools"), {"q": "x" * 100000}).status_code, 200)


class DashboardAddressTests(SchoolUserFixture):
    def test_domain_root_is_always_the_introduction_for_visitors(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "deputy/landing.html")

    def test_dashboard_has_its_own_address(self):
        self.assertEqual(reverse("dashboard"), "/dashboard/")
        self.client.force_login(self.deputy)
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateNotUsed(response, "deputy/landing.html")

    def test_visitor_is_sent_to_login_from_the_dashboard(self):
        self.assertRedirects(self.client.get("/dashboard/"), "/login/?next=/dashboard/")

    def test_signed_in_user_at_the_root_goes_to_the_dashboard(self):
        self.client.force_login(self.deputy)
        self.assertRedirects(self.client.get("/"), "/dashboard/")

    def test_platform_admin_at_the_root_goes_to_management(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get("/"), reverse("school_management"))

    def test_login_lands_on_the_dashboard(self):
        response = self.client.post(reverse("login"), {"username": "deputy", "password": PASSWORD})
        self.assertRedirects(response, "/dashboard/")

    def test_menu_highlights_and_links_the_dashboard(self):
        self.client.force_login(self.deputy)
        self.assertContains(self.client.get("/dashboard/"), 'href="/dashboard/"')

    def test_dashboard_is_not_offered_to_crawlers(self):
        self.assertNotContains(self.client.get("/sitemap.xml"), "/dashboard/")
        self.assertContains(self.client.get("/sitemap.xml"), "<loc>http://testserver/</loc>")
