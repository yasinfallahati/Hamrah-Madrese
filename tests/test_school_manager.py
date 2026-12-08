from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from deputy.feature_access import FEATURE_CHOICES
from deputy.models import School, SchoolAccount, SMSLog, SMSSettings


class SchoolManagerTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه آزمایشی")
        self.other_school = School.objects.create(name="مدرسهٔ دیگر")
        self.manager = self.account("manager-a", SchoolAccount.MANAGER, self.school)
        self.deputy = self.account("deputy-a", SchoolAccount.DEPUTY, self.school)
        self.other = self.account("deputy-b", SchoolAccount.DEPUTY, self.other_school)
        self.client.force_login(self.manager.user)
        self.url = reverse("school_manager")
        self.feature = FEATURE_CHOICES[0][0]

    def account(self, username, role, school):
        user = get_user_model().objects.create_user(username=username, password="School-Safe-984qq!")
        return SchoolAccount.objects.create(user=user, school=school, role=role)

    def test_listing_and_edit_are_isolated_to_same_school_deputies(self):
        response = self.client.get(self.url)
        self.assertContains(response, self.deputy.user.username)
        self.assertNotContains(response, self.other.user.username)
        self.assertEqual(self.client.get(self.url, {"edit": self.other.pk}).status_code, 404)
        for action in ["access", "password", "disable", "enable"]:
            self.assertEqual(self.client.post(self.url, {"action": action, "account_id": self.other.pk}).status_code, 404)
            self.assertEqual(self.client.post(self.url, {"action": action, "account_id": self.manager.pk}).status_code, 404)

    def test_deputy_cannot_view_or_change_panel(self):
        self.client.force_login(self.deputy.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"action": "create"}).status_code, 403)

    def test_creation_hashes_password_and_does_not_elevate(self):
        password = "Unique-Password-F9ZC!"
        response = self.client.post(self.url, {
            "action": "create", "create-username": "new-deputy",
            "create-password1": password, "create-password2": password,
            "create-feature_flags": [self.feature], "is_superuser": True,
        })
        self.assertRedirects(response, self.url)
        account = SchoolAccount.objects.get(user__username="new-deputy")
        self.assertEqual(account.role, SchoolAccount.DEPUTY)
        self.assertEqual(account.school, self.school)
        self.assertEqual(account.feature_flags, [self.feature])
        self.assertNotEqual(account.user.password, password)
        self.assertTrue(account.user.check_password(password))
        self.assertFalse(account.user.is_superuser)
        self.assertFalse(account.user.is_staff)

    def test_update_clear_and_validate_feature_flags(self):
        body = {"action": "access", "account_id": self.deputy.pk}
        self.assertRedirects(self.client.post(self.url, {**body, "access-feature_flags": [self.feature]}), self.url)
        self.deputy.refresh_from_db()
        self.assertEqual(self.deputy.feature_flags, [self.feature])
        self.assertEqual(self.client.post(self.url, {**body, "access-feature_flags": ["invalid"]}).status_code, 200)
        self.deputy.refresh_from_db()
        self.assertEqual(self.deputy.feature_flags, [self.feature])
        self.assertRedirects(self.client.post(self.url, body), self.url)
        self.deputy.refresh_from_db()
        self.assertEqual(self.deputy.feature_flags, [])

    def test_password_reset_and_disable_reenable(self):
        password = "Replaced-Password-Yx78!"
        payload = {"account_id": self.deputy.pk}
        response = self.client.post(self.url, {
            **payload, "action": "password",
            "reset-new_password1": password, "reset-new_password2": password,
        })
        self.assertRedirects(response, self.url)
        self.deputy.user.refresh_from_db()
        self.assertTrue(self.deputy.user.check_password(password))
        for action, expected in (("disable", False), ("enable", True)):
            self.assertRedirects(self.client.post(self.url, {**payload, "action": action}), self.url)
            self.deputy.refresh_from_db()
            self.assertEqual(self.deputy.is_active, expected)
            self.assertEqual(self.deputy.user.is_active, expected)


    def test_only_manager_can_save_school_mobile_without_sending_or_changing_toggle(self):
        cfg = SMSSettings.objects.create(school=self.school, principal_mobile="09120000010", send_principal_report=True)
        other = SMSSettings.objects.create(school=self.other_school, principal_mobile="09120000020")
        payload = {"action": "manager-mobile", "manager-mobile-principal_mobile": "+۹۸ ۹۱۲ ۰۰۰ ۰۰۱۱"}
        self.assertContains(self.client.get(self.url), "09120000010")
        self.assertRedirects(self.client.post(self.url, {**payload, "school": other.school_id}), self.url)
        cfg.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(cfg.principal_mobile, "09120000011")
        self.assertTrue(cfg.send_principal_report)
        self.assertEqual(other.principal_mobile, "09120000020")
        self.assertFalse(SMSLog.objects.exists())

        for invalid in ("", "1234"):
            self.assertEqual(self.client.post(self.url, {**payload, "manager-mobile-principal_mobile": invalid}).status_code, 200)
        cfg.refresh_from_db()
        self.assertEqual(cfg.principal_mobile, "09120000011")
        self.client.force_login(self.deputy.user)
        self.assertEqual(self.client.post(self.url, payload).status_code, 403)
