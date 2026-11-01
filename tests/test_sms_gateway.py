import json
import socket
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from urllib.request import Request

from deputy import sms
from deputy.models import School, SchoolAccount, SMSLog, SMSSettings
from deputy.sms import SMSError, provider_name, send_sms

PUBLIC_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class SMSGatewaySettingsTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        self.deputy = users.create_user(username="deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.teacher = users.create_user(username="teacher", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=self.teacher, school=self.school, role=SchoolAccount.TEACHER)
        self.url = reverse("sms_gateway")

    def save(self, **data):
        payload = {"action": "save", "gateway": "kavenegar", "http_method": "GET"}
        payload.update(data)
        return self.client.post(self.url, payload)

    def test_only_deputy_can_open_gateway_settings(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.deputy)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تنظیمات پنل پیامکی")

    def test_deputy_activates_gateway_without_code_change(self):
        self.client.force_login(self.deputy)
        self.assertEqual(provider_name(self.school), "mock")

        response = self.save(gateway_enabled="on", api_key="KEY-123456", line_number="۱۰۰۰۴۳۴۶")

        self.assertRedirects(response, self.url)
        cfg = SMSSettings.objects.get(school=self.school)
        self.assertEqual((cfg.api_key, cfg.line_number), ("KEY-123456", "10004346"))
        self.assertEqual(provider_name(self.school), "kavenegar")
        self.assertEqual(provider_name(self.other_school), "mock")

    def test_blank_key_keeps_stored_key_and_key_is_not_rendered(self):
        self.client.force_login(self.deputy)
        self.save(gateway_enabled="on", api_key="SECRET-KEY-9876")

        page = self.client.get(self.url)
        self.assertNotContains(page, "SECRET-KEY-9876")
        self.assertContains(page, "9876")

        self.save(gateway_enabled="on", api_key="", line_number="3000")
        cfg = SMSSettings.objects.get(school=self.school)
        self.assertEqual((cfg.api_key, cfg.line_number), ("SECRET-KEY-9876", "3000"))

    def test_validation_rejects_incomplete_settings(self):
        self.client.force_login(self.deputy)
        self.assertEqual(self.save(gateway_enabled="on").status_code, 200)
        self.assertEqual(self.save(gateway_enabled="on", gateway="smsir", api_key="k", line_number="").status_code, 200)
        self.assertEqual(
            self.save(gateway_enabled="on", gateway="custom", api_url="http://sms.example/send?to={to}&m={message}").status_code,
            200,
        )
        self.assertEqual(
            self.save(gateway_enabled="on", gateway="custom", api_url="https://sms.example/send?to={to}").status_code,
            200,
        )
        self.assertFalse(SMSSettings.objects.filter(school=self.school, gateway_enabled=True).exists())

    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PUBLIC_ADDR)
    @mock.patch("deputy.sms._open")
    def test_custom_url_gateway_sends_with_placeholders(self, mocked_open, _dns):
        mocked_open.return_value = (200, b'{"id": "ref-77"}')
        self.client.force_login(self.deputy)
        self.save(
            gateway_enabled="on", gateway="custom", api_key="k e y", line_number="3000",
            api_url="https://sms.example.com/send?key={api_key}&to={to}&text={message}&from={sender}",
        )

        log = send_sms("09121110000", "سلام", "test", school=self.school)

        self.assertEqual((log.status, log.provider, log.provider_ref), ("sent", "custom", "ref-77"))
        request = mocked_open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIn("key=k%20e%20y", request.full_url)
        self.assertIn("to=09121110000", request.full_url)
        self.assertIn("from=3000", request.full_url)
        self.assertNotIn("سلام", request.full_url)

    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PUBLIC_ADDR)
    @mock.patch("deputy.sms._open")
    def test_custom_post_gateway_sends_json_with_bearer(self, mocked_open, _dns):
        mocked_open.return_value = (200, b"OK")
        self.client.force_login(self.deputy)
        self.save(gateway_enabled="on", gateway="custom", http_method="POST", api_key="tok", api_url="https://sms.example.com/api")

        log = send_sms("09121110000", "متن", "test", school=self.school)

        self.assertEqual(log.status, "sent")
        request = mocked_open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(json.loads(request.data)["to"], "09121110000")

    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PRIVATE_ADDR)
    @mock.patch("deputy.sms._open")
    def test_custom_gateway_refuses_internal_hosts(self, mocked_open, _dns):
        self.client.force_login(self.deputy)
        self.save(gateway_enabled="on", gateway="custom", api_url="https://internal.example/send?to={to}&m={message}")

        log = send_sms("09121110000", "x", "test", school=self.school)

        self.assertEqual(log.status, "failed")
        mocked_open.assert_not_called()

    @mock.patch("deputy.sms.socket.create_connection")
    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PRIVATE_ADDR)
    def test_connection_refuses_host_that_resolves_to_internal_ip(self, _dns, mocked_connect):
        # The check runs on the lookup used to connect, so a DNS answer that changes
        # after the form/URL check cannot redirect the request to an internal server.
        with self.assertRaises(SMSError):
            sms._open(Request("https://rebind.example/send"))

        mocked_connect.assert_not_called()

    @mock.patch("deputy.sms._open", return_value=(200, b'{"return":{"status":200},"entries":[{"messageid":42}]}'))
    def test_test_sms_button_uses_school_gateway(self, mocked_open):
        self.client.force_login(self.deputy)
        self.save(gateway_enabled="on", api_key="KAVE")

        response = self.client.post(self.url, {"action": "test", "phone": "۰۹۱۲۱۱۱۰۰۰۰"})

        self.assertRedirects(response, self.url)
        log = SMSLog.objects.get(kind="test")
        self.assertEqual((log.school, log.status, log.provider_ref), (self.school, "sent", "42"))
        self.assertIn("/KAVE/", mocked_open.call_args.args[0].full_url)

    @override_settings(SMS_PROVIDER="kavenegar", SMS_API_KEY="SERVER-KEY")
    def test_disabled_school_gateway_falls_back_to_server_settings(self):
        SMSSettings.objects.create(school=self.school, gateway_enabled=False, gateway="smsir", api_key="x")
        self.assertEqual(provider_name(self.school), "kavenegar")
