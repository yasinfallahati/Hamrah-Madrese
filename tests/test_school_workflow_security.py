from datetime import datetime, time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from deputy.models import AttendanceSubmission, PlatformSettings, School, SchoolAccount, TimetableSlot, weekday_index
from deputy.substitution_models import TeacherSubstitution
from deputy.utils import jalali
from tests.test_bells import Fixture


class ScopedDeputySecurityTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="dots access checks")
        self.deputy = SchoolAccount.objects.create(
            user=get_user_model().objects.create_user("test-scoped"), school=self.school,
            role=SchoolAccount.DEPUTY, feature_flags=["attendance"],
        )
        self.client.force_login(self.deputy.user)

    def test_denies_direct_routes_and_exports(self):
        self.assertEqual(self.client.get(reverse("attendance")).status_code, 200)
        for route in ("students", "accounting", "school_grades", "records", "backup",
                      "payment_card_image", "school_manager", "online_billing:plans",
                      "parent_portal:school", "teacher_substitutions", "deputy_work_inbox",
                      "school_management"):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.assertEqual(self.client.post(reverse("accounting_entry_delete", args=[15])).status_code, 403)
        self.assertEqual(self.client.post(reverse("teacher_substitutions"), data={"action": "assign"}).status_code, 403)

    def test_scoped_navigation_and_immediate_revocation(self):
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, reverse("attendance"))
        for route in ("students", "accounting", "records", "backup", "school_manager", "parent_portal:school"):
            self.assertNotContains(response, f'href="{reverse(route)}"')
        self.deputy.feature_flags = []
        self.deputy.save(update_fields=["feature_flags"])
        self.assertEqual(self.client.get(reverse("attendance")).status_code, 403)
        self.assertContains(self.client.get(reverse("dashboard")), "فعلاً هیچ بخشی فعال نشده است.")

    def test_manager_is_not_platform_admin_and_mutations_need_csrf(self):
        manager = SchoolAccount.objects.create(
            user=get_user_model().objects.create_user("test-manager-csrf"), school=self.school,
            role=SchoolAccount.MANAGER,
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(manager.user)
        self.assertEqual(client.get(reverse("school_manager")).status_code, 200)
        self.assertEqual(client.get(reverse("school_management")).status_code, 403)
        self.assertEqual(client.post(reverse("school_manager"), {"action": "disable", "account_id": self.deputy.pk}).status_code, 403)
        self.deputy.refresh_from_db()
        self.assertTrue(self.deputy.is_active)

    def test_public_seo_and_private_headers(self):
        self.client.logout()
        for route in ("school_manager", "deputy_work_inbox", "teacher_substitutions", "parent_portal:home"):
            response = self.client.get(reverse(route))
            self.assertIn("noindex", response.headers.get("X-Robots-Tag", ""))
            self.assertIn("no-store", response.headers.get("Cache-Control", ""))
        sitemap = self.client.get(reverse("sitemap_xml"))
        self.assertContains(sitemap, reverse("catalog"))
        self.assertNotContains(sitemap, "<loc>http://testserver/parents/</loc>")
        self.assertNotContains(sitemap, "<loc>http://testserver/school-manager/</loc>")
        for route in ("catalog", "home"):
            response = self.client.get(reverse(route))
            self.assertContains(response, "دبیر جایگزین")
            self.assertContains(response, "پنل اولیای دانش‌آموزان")
            self.assertContains(response, 'rel="canonical"')


class SubstituteAttendanceIntegrationTests(Fixture):
    def test_substitute_can_submit_only_for_confirmed_bell(self):
        slot = TimetableSlot.objects.create(
            assignment=self.a_persian, bell=self.bell1, weekday=weekday_index(self.today),
        )
        TeacherSubstitution.objects.create(
            slot=slot, date=self.today, bell=self.bell1, substitute=self.teacher2, approved_by=self.deputy,
        )
        post = {"class": str(slot.school_class_id), "bell": str(self.bell1.pk), "date": jalali(self.today)}
        exact_now = timezone.make_aware(datetime.combine(self.today, self.bell1.start_time))
        with patch("deputy.views.timezone.localtime", return_value=exact_now):
            self.client.force_login(self.teacher.user)
            self.client.post(reverse("teacher_attendance"), post)
            self.assertFalse(AttendanceSubmission.objects.exists())
            self.client.force_login(self.teacher2.user)
            bad = self.client.post(reverse("teacher_attendance"), {**post, "bell": self.bell2.pk})
            self.assertIn(bad.status_code, (302, 404))
            self.assertFalse(AttendanceSubmission.objects.exists())
            response = self.client.post(reverse("teacher_attendance"), post)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceSubmission.objects.get().teacher, self.teacher2)
