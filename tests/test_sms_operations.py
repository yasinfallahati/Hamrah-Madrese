import json
from datetime import timedelta
from importlib import import_module
from io import BytesIO
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from docx import Document

from deputy.fields import decrypt, encrypt
from deputy.models import (
    Announcement,
    PlatformSettings,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolClass,
    SMSLog,
    SMSSettings,
    Student,
)
from deputy.sms import platform_credit, send_queued, send_sms
from deputy.word import report_card_docx

KAVENEGAR_OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')


def parsgreen_credit(amount):
    return (200, json.dumps({"Amount": amount, "R_Success": True, "R_Code": 0}).encode())


class Fixture(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        self.teacher = users.create_user(username="teacher", password="SafeSchoolPassword123!")
        self.other_deputy = users.create_user(username="other", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        SchoolAccount.objects.create(user=self.other_deputy, school=self.other_school)
        self.klass = SchoolClass.objects.create(school=self.school, name="هفتم الف")

    def add_parents(self, count):
        for index in range(count):
            Student.objects.create(
                school=self.school, school_class=self.klass, first_name=f"نام{index}", last_name="خانوادگی",
                parent_mobile=f"0912000{index:04d}",
            )

    def use_platform_panel(self, gateway="kavenegar", limit=None):
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = gateway, "PLATFORM-KEY"
        site.save()
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=True, sms_monthly_limit=limit)
        self.school.refresh_from_db()


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class QueuedAnnouncementTests(Fixture):
    def post_announcement(self, text="جلسه اولیا"):
        self.client.force_login(self.deputy)
        return self.client.post(reverse("announcements"), {"text": text})

    def test_posting_only_queues_and_returns_quickly(self):
        self.add_parents(3)
        with mock.patch("deputy.sms._open") as mocked_open:
            response = self.post_announcement()

        announcement = Announcement.objects.get()
        self.assertRedirects(response, f"{reverse('announcements')}?send={announcement.pk}")
        mocked_open.assert_not_called()
        self.assertEqual(SMSLog.objects.filter(announcement=announcement, status="queued").count(), 3)
        self.assertEqual(announcement.recipients, 3)

    def test_batch_endpoint_sends_everything_once_and_reports_progress(self):
        self.add_parents(3)
        self.use_platform_panel()
        self.post_announcement()
        announcement = Announcement.objects.get()

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            first = self.client.post(reverse("announcement_send", args=[announcement.pk])).json()
            second = self.client.post(reverse("announcement_send", args=[announcement.pk])).json()

        self.assertEqual(first, {"total": 3, "done": 3, "sent": 3, "failed": 0, "finished": True})
        self.assertTrue(second["finished"])
        self.assertEqual(mocked_open.call_count, 3)

    def test_batch_stops_at_time_budget_and_next_batch_continues(self):
        self.add_parents(3)
        self.use_platform_panel()
        self.post_announcement()
        announcement = Announcement.objects.get()

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            partial = send_queued(announcement, seconds=0)
            self.assertFalse(partial["finished"])
            self.assertEqual(mocked_open.call_count, 1)
            done = send_queued(announcement)

        self.assertTrue(done["finished"])
        self.assertEqual(mocked_open.call_count, 3)

    def test_message_claimed_by_a_crashed_batch_is_failed_not_resent(self):
        self.add_parents(1)
        self.use_platform_panel()
        self.post_announcement()
        announcement = Announcement.objects.get()
        SMSLog.objects.filter(announcement=announcement).update(
            status="sending", claimed_at=timezone.now() - timedelta(minutes=20),
        )

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            result = send_queued(announcement)

        mocked_open.assert_not_called()
        self.assertEqual((result["failed"], result["finished"]), (1, True))

    def test_message_being_sent_right_now_is_left_alone(self):
        self.add_parents(1)
        self.post_announcement()
        announcement = Announcement.objects.get()
        SMSLog.objects.filter(announcement=announcement).update(status="sending", claimed_at=timezone.now())

        result = send_queued(announcement)

        self.assertFalse(result["finished"])
        self.assertEqual(SMSLog.objects.get().status, "sending")

    def test_failures_do_not_stop_the_rest(self):
        self.add_parents(2)
        self.use_platform_panel()
        self.post_announcement()

        with mock.patch("deputy.sms._open", side_effect=[OSError("network"), KAVENEGAR_OK]):
            result = send_queued(Announcement.objects.get())

        self.assertEqual((result["sent"], result["failed"], result["finished"]), (1, 1, True))

    def test_page_offers_to_resume_unfinished_announcement(self):
        self.add_parents(2)
        self.post_announcement()
        announcement = Announcement.objects.get()

        page = self.client.get(reverse("announcements"))

        self.assertContains(page, reverse("announcement_send", args=[announcement.pk]))
        self.assertContains(page, "ادامهٔ ارسال")

    def test_other_school_cannot_trigger_sending(self):
        self.add_parents(1)
        self.post_announcement()
        announcement = Announcement.objects.get()
        self.client.force_login(self.other_deputy)

        self.assertEqual(self.client.post(reverse("announcement_send", args=[announcement.pk])).status_code, 404)
        self.assertEqual(SMSLog.objects.get().status, "queued")

    def test_endpoint_requires_post_and_deputy(self):
        self.add_parents(1)
        self.post_announcement()
        url = reverse("announcement_send", args=[Announcement.objects.get().pk])

        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(url).status_code, 403)


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class MonthlyLimitTests(Fixture):
    def test_limit_stops_platform_sending(self):
        self.use_platform_panel(limit=2)

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK) as mocked_open:
            statuses = [send_sms("09120000000", "x", "absent", school=self.school).status for _ in range(3)]

        self.assertEqual(statuses, ["sent", "sent", "failed"])
        self.assertEqual(mocked_open.call_count, 2)
        self.assertIn("سقف", SMSLog.objects.filter(status="failed").get().error)

    def test_limit_counts_only_this_month(self):
        self.use_platform_panel(limit=1)
        old = SMSLog.objects.create(school=self.school, phone="09120000000", message="x", kind="absent", status="sent", via_platform=True)
        SMSLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            self.assertEqual(send_sms("09120000000", "x", "absent", school=self.school).status, "sent")

    def test_limit_ignores_school_own_panel(self):
        SMSSettings.objects.create(school=self.school, gateway_enabled=True, gateway="kavenegar", api_key="OWN")
        School.objects.filter(pk=self.school.pk).update(sms_monthly_limit=0)
        self.school.refresh_from_db()

        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            entry = send_sms("09120000000", "x", "absent", school=self.school)

        self.assertEqual((entry.status, entry.via_platform), ("sent", False))

    def test_no_limit_means_unlimited(self):
        self.use_platform_panel(limit=None)
        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            self.assertEqual(send_sms("09120000000", "x", "absent", school=self.school).status, "sent")


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class CreditAndUsageTests(Fixture):
    def page(self):
        self.client.force_login(self.admin)
        return self.client.get(reverse("platform_sms"))

    def test_page_shows_parsgreen_credit(self):
        self.use_platform_panel("parsgreen")
        with mock.patch("deputy.sms._open", return_value=parsgreen_credit(500000)) as mocked_open:
            page = self.page()

        self.assertContains(page, "۵۰۰٬۰۰۰")
        request = mocked_open.call_args.args[0]
        self.assertEqual(request.full_url, "https://sms.parsgreen.ir/Apiv2/User/Credit")
        self.assertEqual(request.get_header("Authorization"), "basic apikey:PLATFORM-KEY")

    def test_low_credit_warns_on_sms_page_and_dashboard(self):
        self.use_platform_panel("parsgreen")
        PlatformSettings.objects.update(sms_credit_warning=100000)
        with mock.patch("deputy.sms._open", return_value=parsgreen_credit(5000)):
            self.assertContains(self.page(), "اعتبار پنل پیامکی کم است")
            self.assertContains(self.client.get(reverse("school_management")), "اعتبار پنل پیامکی کم است")

    def test_enough_credit_does_not_warn(self):
        self.use_platform_panel("parsgreen")
        PlatformSettings.objects.update(sms_credit_warning=100000)
        with mock.patch("deputy.sms._open", return_value=parsgreen_credit(500000)):
            self.assertNotContains(self.page(), "اعتبار پنل پیامکی کم است")

    def test_credit_failure_does_not_break_page_and_is_reported(self):
        self.use_platform_panel("parsgreen")
        with mock.patch("deputy.sms._open", side_effect=OSError("down")):
            page = self.page()

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "دریافت نشد")

    def test_credit_is_cached_between_page_loads(self):
        self.use_platform_panel("parsgreen")
        with mock.patch("deputy.sms._open", return_value=parsgreen_credit(500000)) as mocked_open:
            self.assertEqual(platform_credit(), 500000)
            self.assertEqual(platform_credit(), 500000)
        self.assertEqual(mocked_open.call_count, 1)

    def test_other_gateways_make_no_credit_request(self):
        self.use_platform_panel("kavenegar")
        with mock.patch("deputy.sms._open") as mocked_open:
            self.assertIsNone(platform_credit())
        mocked_open.assert_not_called()

    def test_usage_lists_this_month_per_school(self):
        self.use_platform_panel(limit=50)
        with mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK):
            send_sms("09120000000", "x", "absent", school=self.school)
            send_sms("09120000001", "x", "absent", school=self.school)
        with mock.patch("deputy.sms._open", side_effect=OSError("اعتبار تمام شد")):
            send_sms("09120000002", "x", "absent", school=self.school)

        page = self.page()

        rows = page.context["usage"]
        self.assertEqual([(s.name, s.month_sent, s.month_failed) for s in rows], [("مدرسه یک", 2, 1)])
        self.assertContains(page, "اعتبار تمام شد")

    def test_real_error_is_kept_for_admin_but_hidden_from_school(self):
        self.use_platform_panel()
        with mock.patch("deputy.sms._open", side_effect=OSError("اعتبار تمام شد")):
            entry = send_sms("09120000000", "x", "absent", school=self.school)

        self.assertEqual(entry.internal_error, "اعتبار تمام شد")
        self.assertNotIn("اعتبار", entry.error)
        self.client.force_login(self.deputy)
        self.assertNotContains(self.client.get(reverse("sms")), "اعتبار تمام شد")


class SchoolProfileTests(Fixture):
    def url(self, school=None):
        return reverse("platform_school_update", args=[(school or self.school).pk])

    def test_admin_renames_school_and_sets_limit(self):
        self.client.force_login(self.admin)

        response = self.client.post(self.url(), {"name": "مدرسه شهید بهرامی", "sms_monthly_limit": "۵۰۰"})

        self.assertRedirects(response, reverse("platform_school_detail", args=[self.school.pk]))
        self.school.refresh_from_db()
        self.assertEqual((self.school.name, self.school.sms_monthly_limit), ("مدرسه شهید بهرامی", 500))

    def test_blank_limit_means_unlimited(self):
        School.objects.filter(pk=self.school.pk).update(sms_monthly_limit=10)
        self.client.force_login(self.admin)

        self.client.post(self.url(), {"name": "مدرسه یک", "sms_monthly_limit": ""})

        self.school.refresh_from_db()
        self.assertIsNone(self.school.sms_monthly_limit)

    def test_empty_name_is_rejected(self):
        self.client.force_login(self.admin)

        self.client.post(self.url(), {"name": "  ", "sms_monthly_limit": ""})

        self.school.refresh_from_db()
        self.assertEqual(self.school.name, "مدرسه یک")

    def test_detail_page_has_the_form(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("platform_school_detail", args=[self.school.pk]))
        self.assertContains(page, self.url())
        self.assertContains(page, 'name="sms_monthly_limit"')

    def test_deputy_cannot_change_it(self):
        self.client.force_login(self.deputy)
        self.assertEqual(self.client.post(self.url(), {"name": "x"}).status_code, 403)


class StatusLabelTests(TestCase):
    def test_sent_label_says_handed_to_provider(self):
        self.assertEqual(SMSLog(status="sent").get_status_display(), "تحویل سرویس پیامک شد")


class ReportCardWordingTests(Fixture):
    def setUp(self):
        super().setUp()
        student = Student.objects.create(school=self.school, school_class=self.klass, first_name="یاسین", last_name="فلاحتی")
        self.card = ReportCard.objects.create(
            school=self.school, student=student, title="کارنامهٔ ماهانهٔ آبان 1405", period="monthly",
            period_label="آبان 1405", overall_average="16",
        )
        ReportCardItem.objects.create(report_card=self.card, subject="فارسی", grades=["14"], calculated_score="14", score="16")

    def test_print_page_calls_the_column_final_score_and_prints_the_title(self):
        self.client.force_login(self.deputy)
        page = self.client.get(reverse("report_card_print", args=[self.card.pk]))
        self.assertContains(page, "نمرهٔ نهایی")
        self.assertNotContains(page, "<th>میانگین</th>")
        self.assertContains(page, '<p class="report-card-title">کارنامهٔ ماهانهٔ آبان ۱۴۰۵</p>')

    def test_word_file_calls_the_column_final_score(self):
        cells = [cell.text for row in Document(BytesIO(report_card_docx(self.card))).tables[1].rows for cell in row.cells]
        self.assertIn("نمرهٔ نهایی", cells)
        self.assertNotIn("میانگین", cells)


class ApiKeyEncryptionTests(Fixture):
    def raw(self, table, column, pk):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT {column} FROM {table} WHERE id = %s", [pk])
            return cursor.fetchone()[0]

    def test_round_trip(self):
        token = encrypt("SECRET-1234")
        self.assertNotIn("SECRET", token)
        self.assertEqual(decrypt(token), "SECRET-1234")

    def test_platform_key_is_encrypted_in_database(self):
        self.use_platform_panel()
        site = PlatformSettings.get()

        self.assertNotIn("PLATFORM-KEY", self.raw("deputy_platformsettings", "sms_api_key", site.pk))
        self.assertEqual(site.sms_api_key, "PLATFORM-KEY")

    def test_school_key_is_encrypted_in_database(self):
        cfg = SMSSettings.objects.create(school=self.school, api_key="OWN-KEY-999")

        self.assertNotIn("OWN-KEY-999", self.raw("deputy_smssettings", "api_key", cfg.pk))
        cfg.refresh_from_db()
        self.assertEqual(cfg.api_key, "OWN-KEY-999")

    def test_old_plain_value_still_reads(self):
        cfg = SMSSettings.objects.create(school=self.school, api_key="x")
        with connection.cursor() as cursor:
            cursor.execute("UPDATE deputy_smssettings SET api_key = %s WHERE id = %s", ["LEGACY-KEY", cfg.pk])
        cfg.refresh_from_db()
        self.assertEqual(cfg.api_key, "LEGACY-KEY")

    def test_migration_encrypts_existing_plain_keys(self):
        migration = import_module("deputy.migrations.0012_sms_operations")
        cfg = SMSSettings.objects.create(school=self.school, api_key="x")
        site = PlatformSettings.get()
        with connection.cursor() as cursor:
            cursor.execute("UPDATE deputy_smssettings SET api_key = %s WHERE id = %s", ["LEGACY-SCHOOL", cfg.pk])
            cursor.execute("UPDATE deputy_platformsettings SET sms_api_key = %s WHERE id = %s", ["LEGACY-PANEL", site.pk])

        migration.encrypt_existing_keys(apps, None)

        self.assertTrue(self.raw("deputy_smssettings", "api_key", cfg.pk).startswith("enc1:"))
        self.assertTrue(self.raw("deputy_platformsettings", "sms_api_key", site.pk).startswith("enc1:"))
        cfg.refresh_from_db()
        self.assertEqual((cfg.api_key, PlatformSettings.get().sms_api_key), ("LEGACY-SCHOOL", "LEGACY-PANEL"))

    def test_empty_key_stays_empty(self):
        cfg = SMSSettings.objects.create(school=self.school)
        self.assertEqual(self.raw("deputy_smssettings", "api_key", cfg.pk), "")

    def test_changed_secret_does_not_crash(self):
        self.use_platform_panel()
        with override_settings(SMS_ENCRYPTION_KEY="another-secret"):
            self.assertEqual(PlatformSettings.get().sms_api_key, "")

    def test_too_long_key_is_rejected_by_form(self):
        from deputy.forms import SMSGatewayForm

        form = SMSGatewayForm({"gateway": "kavenegar", "api_key": "k" * 256, "http_method": "GET"}, instance=SMSSettings(school=self.school))
        self.assertIn("api_key", form.errors)
