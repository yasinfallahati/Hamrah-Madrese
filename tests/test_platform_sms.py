import json
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import PlatformSettings, School, SchoolAccount, SMSLog, SMSSettings
from deputy.sms import SMSError, gateway_config, provider_label, provider_name, send_sms

KAVENEGAR_OK = (200, b'{"return":{"status":200},"entries":[{"messageid":42}]}')
# Sample response from ParsGreen's API documentation.
PARSGREEN_OK = (200, json.dumps({
    "SuccessCount": 1,
    "DataList": [{"SendStatus": 0, "Mobile": "09121110000", "ReqID": "146205132118171224"}],
    "R_Success": True, "R_Code": 0, "R_Error": None, "R_Message": "پیام شما در لیست ارسال قرار گرفت",
}, ensure_ascii=False).encode())


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class PlatformSMSPanelTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.url = reverse("platform_sms")

    def save(self, schools=(), **data):
        payload = {
            "action": "save", "sms_gateway": "kavenegar", "sms_http_method": "GET", "sms_credit_warning": "100000",
            "schools": [s.pk for s in schools],
        }
        payload.update(data)
        return self.client.post(self.url, payload)

    def configure_panel(self, *schools):
        site = PlatformSettings.get()
        site.sms_gateway = "kavenegar"
        site.sms_api_key = "PLATFORM-SECRET-1234"
        site.sms_line_number = "90001111"
        site.save()
        School.objects.filter(pk__in=[s.pk for s in schools]).update(uses_platform_sms=True)
        for school in schools:
            school.refresh_from_db()

    def test_page_lists_schools_with_current_selection(self):
        self.configure_panel(self.school)
        self.client.force_login(self.admin)

        page = self.client.get(self.url)

        # Schools are listed by name, so "مدرسه دو" comes first.
        self.assertContains(page, f'<input type="checkbox" name="schools" value="{self.other_school.pk}" id="id_schools_0">', html=True)
        self.assertContains(page, f'<input type="checkbox" name="schools" value="{self.school.pk}" id="id_schools_1" checked>', html=True)
        self.assertContains(page, self.other_school.state_label)

    def test_only_platform_admin_can_open_page(self):
        self.client.force_login(self.deputy)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_saved_panel_applies_only_to_selected_schools(self):
        self.client.force_login(self.admin)

        response = self.save(schools=[self.school], sms_api_key="PANEL-KEY", sms_line_number="۹۰۰۰۱۱۱۱")

        self.assertRedirects(response, self.url)
        self.school.refresh_from_db()
        self.other_school.refresh_from_db()
        cfg = gateway_config(self.school)
        self.assertEqual(
            (cfg.source, cfg.provider, cfg.api_key, cfg.line_number),
            ("platform", "kavenegar", "PANEL-KEY", "90001111"),
        )
        self.assertEqual(provider_name(self.other_school), "mock")

    def test_unticking_school_stops_it_using_panel(self):
        self.configure_panel(self.school, self.other_school)
        self.client.force_login(self.admin)

        self.save(schools=[self.other_school])

        self.school.refresh_from_db()
        self.other_school.refresh_from_db()
        self.assertFalse(self.school.uses_platform_sms)
        self.assertTrue(self.other_school.uses_platform_sms)

    def test_platform_panel_wins_over_school_panel_until_removed(self):
        SMSSettings.objects.create(school=self.school, gateway_enabled=True, gateway="smsir", api_key="OWN", line_number="3000")
        self.configure_panel(self.school)
        self.assertEqual(gateway_config(self.school).api_key, "PLATFORM-SECRET-1234")

        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=False)
        self.school.refresh_from_db()

        self.assertEqual(gateway_config(self.school).api_key, "OWN")

    def test_selected_school_without_platform_credentials_keeps_old_behavior(self):
        School.objects.filter(pk=self.school.pk).update(uses_platform_sms=True)
        self.school.refresh_from_db()
        self.assertEqual(provider_name(self.school), "mock")

    def test_selecting_schools_requires_credentials(self):
        self.client.force_login(self.admin)

        response = self.save(schools=[self.school])

        self.assertEqual(response.status_code, 200)
        self.school.refresh_from_db()
        self.assertFalse(self.school.uses_platform_sms)

    def test_custom_gateway_url_is_validated(self):
        self.client.force_login(self.admin)

        response = self.save(
            schools=[self.school], sms_gateway="custom",
            sms_api_url="http://sms.example/send?to={to}&m={message}",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(PlatformSettings.get().sms_api_url, "")

    def test_blank_key_keeps_stored_key_and_key_is_not_rendered(self):
        self.client.force_login(self.admin)
        self.save(sms_api_key="PLATFORM-SECRET-1234")

        page = self.client.get(self.url)
        self.assertNotContains(page, "PLATFORM-SECRET-1234")
        self.assertContains(page, "1234")

        self.save(sms_api_key="", sms_line_number="5000")
        site = PlatformSettings.get()
        self.assertEqual((site.sms_api_key, site.sms_line_number), ("PLATFORM-SECRET-1234", "5000"))

    @mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK)
    def test_school_sms_goes_through_platform_panel(self, mocked_open):
        self.configure_panel(self.school)

        log = send_sms("09121110000", "سلام", "absent", school=self.school)

        self.assertEqual((log.status, log.school, log.provider_ref), ("sent", self.school, "42"))
        self.assertIn("/PLATFORM-SECRET-1234/", mocked_open.call_args.args[0].full_url)

    @mock.patch("deputy.sms._open", side_effect=SMSError("اعتبار حساب PLATFORM تمام شده"))
    def test_school_does_not_see_platform_panel_error_details(self, _open):
        self.configure_panel(self.school)

        log = send_sms("09121110000", "سلام", "absent", school=self.school)

        self.assertEqual(log.status, "failed")
        self.assertNotIn("PLATFORM", log.error)
        self.assertIn("پنل پیامکی سامانه", log.error)

    def test_school_page_hides_platform_credentials_and_own_form(self):
        self.configure_panel(self.school)
        self.client.force_login(self.deputy)

        page = self.client.get(reverse("sms_gateway"))

        self.assertContains(page, "پنل پیامکی سامانه")
        self.assertNotContains(page, "PLATFORM-SECRET-1234")
        self.assertNotContains(page, "90001111")
        self.assertNotContains(page, 'name="api_key"')
        self.assertEqual(provider_label(self.school), "پنل پیامکی سامانه")

    def test_school_cannot_change_own_panel_while_on_platform_panel(self):
        self.configure_panel(self.school)
        self.client.force_login(self.deputy)

        self.client.post(reverse("sms_gateway"), {
            "action": "save", "gateway_enabled": "on", "gateway": "kavenegar", "api_key": "OWN", "http_method": "GET",
        })

        self.assertFalse(SMSSettings.objects.filter(school=self.school, gateway_enabled=True).exists())

    def configure_parsgreen(self, line_number=""):
        self.configure_panel(self.school)
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key, site.sms_line_number = "parsgreen", "PG-KEY", line_number
        site.save()

    @mock.patch("deputy.sms._open", return_value=PARSGREEN_OK)
    def test_parsgreen_sends_documented_request(self, mocked_open):
        self.configure_parsgreen(line_number="10009099")

        log = send_sms("09121110000", "سلام", "absent", school=self.school)

        self.assertEqual((log.status, log.provider, log.provider_ref), ("sent", "parsgreen", "146205132118171224"))
        request = mocked_open.call_args.args[0]
        self.assertEqual(request.full_url, "https://sms.parsgreen.ir/Apiv2/Message/SendSms")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "basic apikey:PG-KEY")
        self.assertEqual(
            json.loads(request.data),
            {"SmsBody": "سلام", "Mobiles": ["09121110000"], "SmsNumber": "10009099"},
        )

    @mock.patch("deputy.sms._open", return_value=(200, json.dumps({
        "SuccessCount": 0, "DataList": None, "R_Success": False, "R_Code": 12, "R_Error": None, "R_Message": "اعتبار کافی نیست",
    }, ensure_ascii=False).encode()))
    def test_parsgreen_rejection_reports_provider_message(self, _open):
        self.configure_parsgreen()
        self.client.force_login(self.admin)

        response = self.client.post(self.url, {"action": "test", "phone": "09121110000"}, follow=True)

        self.assertContains(response, "اعتبار کافی نیست")

    @mock.patch("deputy.sms._open", return_value=(200, json.dumps({
        "SuccessCount": 0, "DataList": [], "R_Success": True, "R_Code": 0, "R_Error": None, "R_Message": None,
    }).encode()))
    def test_parsgreen_nothing_queued_counts_as_failure(self, _open):
        self.configure_parsgreen()

        log = send_sms("09121110000", "سلام", "absent", school=self.school)

        self.assertEqual(log.status, "failed")

    @mock.patch("deputy.sms._open", return_value=(200, b'{"Amount": 500000, "R_Success": true}'))
    def test_parsgreen_can_be_chosen_and_requires_key(self, _open):
        self.client.force_login(self.admin)

        rejected = self.save(schools=[self.school], sms_gateway="parsgreen")
        self.assertEqual(rejected.status_code, 200)
        self.assertNotEqual(PlatformSettings.get().sms_gateway, "parsgreen")

        self.assertRedirects(self.save(schools=[self.school], sms_gateway="parsgreen", sms_api_key="PG-KEY"), self.url)
        self.school.refresh_from_db()
        self.assertEqual(provider_name(self.school), "parsgreen")

    def test_school_can_choose_parsgreen_for_own_panel(self):
        self.client.force_login(self.deputy)

        self.client.post(reverse("sms_gateway"), {
            "action": "save", "gateway_enabled": "on", "gateway": "parsgreen", "api_key": "OWN-KEY", "http_method": "GET",
        })

        self.assertEqual(provider_label(self.school), "پارس‌گرین")

    @mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK)
    def test_expired_school_cannot_spend_platform_panel(self, mocked_open):
        self.configure_panel(self.school)
        School.objects.filter(pk=self.school.pk).update(access_until=timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.deputy)

        response = self.client.post(reverse("sms_gateway"), {"action": "test", "phone": "09121110000"})

        self.assertRedirects(response, reverse("subscription"))
        mocked_open.assert_not_called()

    @mock.patch("deputy.sms._open", return_value=KAVENEGAR_OK)
    def test_admin_test_sms_uses_panel_without_school_log(self, mocked_open):
        self.configure_panel()
        self.client.force_login(self.admin)

        response = self.client.post(self.url, {"action": "test", "phone": "۰۹۱۲۱۱۱۰۰۰۰"}, follow=True)

        self.assertIn("/PLATFORM-SECRET-1234/", mocked_open.call_args.args[0].full_url)
        self.assertContains(response, "با موفقیت")
        self.assertFalse(SMSLog.objects.exists())

    @mock.patch("deputy.sms._open", side_effect=SMSError("اعتبار حساب کافی نیست"))
    def test_admin_test_sms_shows_real_error(self, _open):
        self.configure_panel()
        self.client.force_login(self.admin)

        response = self.client.post(self.url, {"action": "test", "phone": "09121110000"}, follow=True)

        self.assertContains(response, "اعتبار حساب کافی نیست")

    @mock.patch("deputy.sms._open")
    def test_admin_test_sms_without_panel_sends_nothing(self, mocked_open):
        self.client.force_login(self.admin)

        response = self.client.post(self.url, {"action": "test", "phone": "09121110000"}, follow=True)

        self.assertContains(response, "ابتدا")
        mocked_open.assert_not_called()
