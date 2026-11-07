from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse

from deputy.models import (
    Announcement,
    PlatformSettings,
    School,
    SchoolAccount,
    SchoolClass,
    SMSLog,
    SMSSettings,
    Student,
)
from deputy.sms import gateway_config, provider_label, provider_name, send_sms

KAVENEGAR_OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class Fixture(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک", uses_platform_sms=True)
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.class_a = SchoolClass.objects.create(school=self.school, name="الف")
        self.class_b = SchoolClass.objects.create(school=self.school, name="ب")
        self.a1 = self.student(self.class_a, "09120000001")
        self.a2 = self.student(self.class_a, "09120000002")
        self.b1 = self.student(self.class_b, "09120000003")

    def student(self, klass, mobile, **fields):
        return Student.objects.create(
            school=self.school, school_class=klass, first_name="نام", last_name=mobile, parent_mobile=mobile, **fields,
        )

    def configure_panel(self):
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "CENTRAL-KEY"
        site.save()


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class CentralGatewayTests(Fixture):
    def test_school_own_panel_is_ignored(self):
        self.configure_panel()
        SMSSettings.objects.create(school=self.school, gateway_enabled=True, gateway="smsir", api_key="OWN", line_number="3000")

        cfg = gateway_config(self.school)

        self.assertEqual((cfg.provider, cfg.api_key, cfg.source), ("kavenegar", "CENTRAL-KEY", "platform"))

    def test_switched_off_school_sends_nothing_real(self):
        self.configure_panel()
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.school.refresh_from_db()

        with mock.patch("deputy.sms._open") as mocked_open:
            entry = send_sms("09120000001", "x", "absent", school=self.school)

        mocked_open.assert_not_called()
        self.assertEqual(entry.status, "simulated")
        self.assertEqual(provider_label(self.school), "پیامک این مدرسه خاموش است")

    @override_settings(SMS_PROVIDER="kavenegar", SMS_API_KEY="SERVER-KEY")
    def test_switched_off_school_cannot_use_server_panel_either(self):
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.school.refresh_from_db()
        self.assertEqual(provider_name(self.school), "mock")

    @override_settings(SMS_PROVIDER="kavenegar", SMS_API_KEY="SERVER-KEY")
    def test_server_settings_are_used_until_central_panel_is_entered(self):
        self.assertEqual(provider_name(self.school), "kavenegar")

    def test_new_school_stays_off_until_admin_switches_it_on(self):
        self.assertFalse(School.objects.create(name="مدرسه تازه").uses_platform_sms)

    def test_migration_switches_on_existing_schools(self):
        off = School.objects.create(name="مدرسه قدیمی")
        migration = import_module("deputy.migrations.0013_all_schools_use_platform_sms")

        migration.switch_on_existing_schools(apps, None)

        off.refresh_from_db()
        self.assertTrue(off.uses_platform_sms)


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class DeputyPanelTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)

    def test_gateway_settings_page_is_gone(self):
        with self.assertRaises(NoReverseMatch):
            reverse("sms_gateway")
        self.assertEqual(self.client.get("/sms/gateway/").status_code, 404)

    def test_menu_has_no_gateway_settings(self):
        page = self.client.get(reverse("sms"))
        self.assertNotContains(page, "تنظیمات پنل پیامکی")
        self.assertContains(page, reverse("announcements"))

    def test_sms_page_only_edits_absent_and_exit_text(self):
        page = self.client.get(reverse("sms"))
        self.assertContains(page, 'name="absent_template"')
        self.assertContains(page, 'name="exit_template"')
        for field in ("late_template", "send_on_absent", "send_on_late"):
            self.assertNotContains(page, f'name="{field}"')

    def test_deputy_saves_absent_text_without_touching_other_rules(self):
        SMSSettings.objects.update_or_create(school=self.school, defaults={"send_on_late": True})

        response = self.client.post(reverse("sms"), {
            "absent_template": "غیبت {name} در {klass} تاریخ {date}",
            "exit_template": SMSSettings.get(self.school).exit_template,
        })

        self.assertRedirects(response, reverse("sms"))
        cfg = SMSSettings.objects.get(school=self.school)
        self.assertEqual(cfg.absent_template, "غیبت {name} در {klass} تاریخ {date}")
        self.assertTrue(cfg.send_on_late)
        self.assertTrue(cfg.send_on_absent)

    def test_bad_placeholder_in_absent_text_is_rejected(self):
        self.client.post(reverse("sms"), {"absent_template": "غیبت {student}"})
        self.assertNotIn("{student}", SMSSettings.get(self.school).absent_template)

    def test_deputy_cannot_change_panel_through_sms_page(self):
        self.client.post(reverse("sms"), {"absent_template": "{name}", "gateway_enabled": "on", "api_key": "OWN"})
        cfg = SMSSettings.objects.get(school=self.school)
        self.assertEqual((cfg.gateway_enabled, cfg.api_key), (False, ""))

    def test_dashboard_sends_deputy_to_platform_admin_when_sms_is_off(self):
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.assertContains(self.client.get(reverse("dashboard")), "مدیر سامانه")


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class SendToAllTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.deputy)

    def post(self, **data):
        return self.client.post(reverse("announcements"), {"text": "جلسه اولیا", **data})

    def recipients(self):
        return sorted(SMSLog.objects.values_list("phone", flat=True))

    def test_page_offers_send_to_all_with_number_count(self):
        page = self.client.get(reverse("announcements"))
        self.assertContains(page, 'name="send_to_all"')
        self.assertContains(page, "ارسال برای همه")
        self.assertContains(page, "۳ شماره")

    def test_send_to_all_reaches_every_registered_number(self):
        self.post(send_to_all="on")
        self.assertEqual(self.recipients(), ["09120000001", "09120000002", "09120000003"])

    def test_send_to_all_ignores_selected_classes(self):
        self.post(send_to_all="on", classes=[self.class_a.pk])
        self.assertEqual(len(self.recipients()), 3)
        self.assertFalse(Announcement.objects.get().classes.exists())

    def test_selected_classes_reach_only_those_classes(self):
        self.post(classes=[self.class_b.pk])
        self.assertEqual(self.recipients(), ["09120000003"])

    def test_nothing_selected_is_rejected_instead_of_texting_everyone(self):
        response = self.post()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ارسال برای همه")
        self.assertFalse(Announcement.objects.exists())

    def test_shared_number_gets_one_message(self):
        self.student(self.class_b, "09120000001")
        self.post(send_to_all="on")
        self.assertEqual(self.recipients().count("09120000001"), 1)

    def test_students_without_a_number_or_inactive_are_skipped(self):
        self.student(self.class_a, "")
        self.student(self.class_a, "09120000009", is_active=False)
        self.post(send_to_all="on")
        self.assertEqual(len(self.recipients()), 3)

    def test_no_registered_numbers_creates_nothing(self):
        Student.objects.update(parent_mobile="")

        response = self.post(send_to_all="on")

        self.assertRedirects(response, reverse("announcements"))
        self.assertFalse(Announcement.objects.exists())


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class AdminControlTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.url = reverse("platform_school_update", args=[self.school.pk])

    def save(self, **data):
        return self.client.post(self.url, {"name": "مدرسه یک", "sms_monthly_limit": "", **data})

    def test_admin_switches_school_and_message_rules(self):
        self.save(uses_platform_sms="on", send_on_late="on")

        self.school.refresh_from_db()
        cfg = SMSSettings.objects.get(school=self.school)
        self.assertTrue(self.school.uses_platform_sms)
        self.assertEqual((cfg.send_on_absent, cfg.send_on_late), (False, True))

    def test_admin_switches_school_off(self):
        self.save()
        self.school.refresh_from_db()
        self.assertFalse(self.school.uses_platform_sms)

    def test_form_shows_current_values(self):
        SMSSettings.objects.update_or_create(school=self.school, defaults={"send_on_absent": True, "send_on_late": False})

        page = self.client.get(reverse("platform_school_detail", args=[self.school.pk]))

        form = page.context["profile_form"]
        self.assertTrue(form["uses_platform_sms"].value())
        self.assertTrue(form["send_on_absent"].value())
        self.assertFalse(form["send_on_late"].value())

    def test_saving_school_keeps_deputy_absent_text(self):
        SMSSettings.objects.update_or_create(school=self.school, defaults={"absent_template": "متن معاون {name}"})
        self.save(uses_platform_sms="on", send_on_absent="on")
        self.assertEqual(SMSSettings.objects.get(school=self.school).absent_template, "متن معاون {name}")

    def test_sms_page_explains_every_school_uses_this_panel(self):
        self.assertContains(self.client.get(reverse("platform_sms")), "همهٔ مدارس تیک‌خورده از همین پنل پیامک می‌فرستند")
