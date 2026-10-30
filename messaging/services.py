import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from django.conf import settings

from .models import SMSLog


class SMSDeliveryError(Exception):
    pass


class SMSProvider:
    def send(self, log):
        raise NotImplementedError


class MockSMSProvider(SMSProvider):
    def send(self, log):
        return ""


class HTTPJSONSMSProvider(SMSProvider):
    def send(self, log):
        endpoint = settings.SMS_API_URL
        api_key = settings.SMS_API_KEY
        sender = settings.SMS_SENDER
        timeout = settings.SMS_TIMEOUT_SECONDS
        parsed = urlparse(endpoint)
        if not endpoint or not api_key or not sender:
            raise SMSDeliveryError("برای ارسال واقعی، SMS_API_URL و SMS_API_KEY و SMS_SENDER باید تنظیم شوند.")
        if parsed.scheme != "https" and not (settings.DEBUG and parsed.hostname in {"localhost", "127.0.0.1"}):
            raise SMSDeliveryError("نشانی سرویس پیامک باید HTTPS باشد.")

        payload = json.dumps({
            "to": log.phone_number,
            "message": log.message,
            "sender": sender,
        }).encode("utf-8")
        request = Request(
            endpoint,
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Idempotency-Key": log.dedupe_key or f"sms-log-{log.pk}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                status_code = response.status
                body = response.read(65536)
        except HTTPError as exc:
            raise SMSDeliveryError(f"درگاه پیامک پاسخ HTTP {exc.code} داد.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            raise SMSDeliveryError(f"ارتباط با درگاه پیامک برقرار نشد: {reason}") from exc

        if not 200 <= status_code < 300:
            raise SMSDeliveryError(f"درگاه پیامک پاسخ HTTP {status_code} داد.")
        try:
            result = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SMSDeliveryError("پاسخ درگاه پیامک JSON معتبر نیست.") from exc
        if not isinstance(result, dict):
            raise SMSDeliveryError("قالب پاسخ درگاه پیامک معتبر نیست.")
        return str(result.get("message_id") or result.get("id") or "")


def dispatch_sms_log(log):
    if log.status in {"sent", "simulated"}:
        return None
    if settings.SMS_PROVIDER == "mock":
        provider = MockSMSProvider()
        provider.send(log)
        log.status = "simulated"
        log.error_message = ""
        log.save(update_fields=["status", "error_message"])
        return None
    if not settings.SMS_ENABLED:
        log.status = "disabled"
        log.error_message = "ارسال واقعی غیرفعال است؛ پیامک ارسال نشده است."
        log.save(update_fields=["status", "error_message"])
        return SMSDeliveryError(log.error_message)
    if settings.SMS_PROVIDER != "http_json":
        error = SMSDeliveryError(f"سرویس‌دهنده ناشناخته است: {settings.SMS_PROVIDER}")
        log.status = "failed"
        log.error_message = str(error)
        log.save(update_fields=["status", "error_message"])
        return error

    try:
        provider_message_id = HTTPJSONSMSProvider().send(log)
    except SMSDeliveryError as error:
        log.status = "failed"
        log.error_message = str(error)
        log.save(update_fields=["status", "error_message"])
        return error
    log.status = "sent"
    log.provider_message_id = provider_message_id
    log.error_message = ""
    log.save(update_fields=["status", "provider_message_id", "error_message"])
    return None


def log_absence_notice(attendance):
    profile = getattr(attendance.student, "student_profile", None)
    phone = profile.guardian_phone if profile else ""
    if not phone:
        return None
    session = attendance.lesson_session
    message = (
        f"ولی محترم دانش‌آموز، غیبت {attendance.student.get_full_name() or attendance.student.username} "
        f"در کلاس {session.subject.name} در تاریخ {session.session_date} ثبت شده است."
    )
    log, created = SMSLog.objects.get_or_create(
        dedupe_key=f"attendance:{attendance.pk}",
        defaults={
            "school": session.school,
            "phone_number": phone,
            "message_type": "absence",
            "message": message,
            "status": "queued",
        },
    )
    if not created:
        return log, None
    return log, dispatch_sms_log(log)
