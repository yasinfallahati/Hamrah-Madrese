import json
import socket
from unittest import mock
from urllib.request import Request

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from deputy import sms
from deputy.models import PlatformSettings, School
from deputy.sms import SMSError, provider_name, send_sms

PUBLIC_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class CentralGatewaySettingsTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username="root", password="SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک", uses_platform_sms=True)
        self.url = reverse("platform_sms")
        self.client.force_login(self.admin)

    def save(self, **data):
        payload = {
            "action": "save", "sms_gateway": "kavenegar", "sms_http_method": "GET", "sms_credit_warning": "100000",
            "schools": [self.school.pk],
        }
        payload.update(data)
        return self.client.post(self.url, payload)

    def test_admin_activates_gateway_without_code_change(self):
        self.assertEqual(provider_name(self.school), "mock")

        response = self.save(sms_api_key="KEY-123456", sms_line_number="۱۰۰۰۴۳۴۶")

        self.assertRedirects(response, self.url)
        site = PlatformSettings.get()
        self.assertEqual((site.sms_api_key, site.sms_line_number), ("KEY-123456", "10004346"))
        self.assertEqual(provider_name(self.school), "kavenegar")

    def test_validation_rejects_incomplete_settings(self):
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.save(sms_gateway="smsir", sms_api_key="k", sms_line_number="").status_code, 200)
        self.assertEqual(
            self.save(sms_gateway="custom", sms_api_url="http://sms.example/send?to={to}&m={message}").status_code, 200,
        )
        self.assertEqual(self.save(sms_gateway="custom", sms_api_url="https://sms.example/send?to={to}").status_code, 200)
        self.assertEqual(PlatformSettings.get().sms_api_key, "")

    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PUBLIC_ADDR)
    @mock.patch("deputy.sms._open")
    def test_custom_url_gateway_sends_with_placeholders(self, mocked_open, _dns):
        mocked_open.return_value = (200, b'{"id": "ref-77"}')
        self.save(
            sms_gateway="custom", sms_api_key="k e y", sms_line_number="3000",
            sms_api_url="https://sms.example.com/send?key={api_key}&to={to}&text={message}&from={sender}",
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
        self.save(sms_gateway="custom", sms_http_method="POST", sms_api_key="tok", sms_api_url="https://sms.example.com/api")

        log = send_sms("09121110000", "متن", "test", school=self.school)

        self.assertEqual(log.status, "sent")
        request = mocked_open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(json.loads(request.data)["to"], "09121110000")

    @mock.patch("deputy.sms.socket.getaddrinfo", return_value=PRIVATE_ADDR)
    @mock.patch("deputy.sms._open")
    def test_custom_gateway_refuses_internal_hosts(self, mocked_open, _dns):
        self.save(sms_gateway="custom", sms_api_url="https://internal.example/send?to={to}&m={message}")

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

    @override_settings(SMS_PROVIDER="kavenegar", SMS_API_KEY="SERVER-KEY")
    def test_empty_central_panel_falls_back_to_server_settings(self):
        self.assertEqual(provider_name(self.school), "kavenegar")
