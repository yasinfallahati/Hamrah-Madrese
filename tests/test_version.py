import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from deputy.models import School, SchoolAccount
from deputy.utils import fa_number


class VersionTests(TestCase):
    def test_version_file_is_semantic(self):
        self.assertRegex((settings.BASE_DIR / "VERSION").read_text().strip(), r"^\d+\.\d+\.\d+$")

    def test_settings_expose_the_version_file(self):
        self.assertEqual(settings.APP_VERSION, (settings.BASE_DIR / "VERSION").read_text().strip())

    def test_changelog_describes_the_current_version(self):
        changelog = (settings.BASE_DIR / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## {re.escape(settings.APP_VERSION)}\b")

    def test_platform_admin_sees_the_version_in_the_menu(self):
        admin = get_user_model().objects.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.client.force_login(admin)

        page = self.client.get(reverse("school_management"))

        self.assertContains(page, f"نسخهٔ {fa_number(settings.APP_VERSION)}")

    def test_school_users_see_the_version_linked_to_release_notes(self):
        school = School.objects.create(name="مدرسه یک")
        for username, role in (("deputy", SchoolAccount.DEPUTY), ("teacher", SchoolAccount.TEACHER)):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(username=username, password="SafeSchoolPassword123!")
                SchoolAccount.objects.create(user=user, school=school, role=role)
                self.client.force_login(user)

                page = self.client.get(reverse("dashboard"))

                self.assertContains(page, f"نسخهٔ {fa_number(settings.APP_VERSION)}")
                self.assertContains(page, reverse("whats_new"))
