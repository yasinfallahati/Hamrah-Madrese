"""SMS sending.

The platform admin enters one SMS panel (Kavenegar, SMS.ir, ParsGreen or any HTTP
web service) and switches schools on; every school that is on sends through it, and
a school that is off only simulates messages. Until a panel is entered, the
server-wide .env settings are used; without an API key there, messages are only
simulated too.
"""
import ipaddress
import json
import logging
import socket
import time
from dataclasses import dataclass
from datetime import timedelta
from http.client import HTTPSConnection
from math import ceil
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import jdatetime
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, F
from django.utils import timezone

from .models import PlatformSettings, School, SMSLog, SMSSettings
from .utils import fa_number, jalali_month_key

log = logging.getLogger("deputy.sms")

PROVIDER_LABELS = {
    "mock": "شبیه‌سازی",
    "kavenegar": "کاوه‌نگار",
    "smsir": "SMS.ir",
    "parsgreen": "پارس‌گرین",
    "custom": "سرویس اختصاصی",
}
CUSTOM_PLACEHOLDERS = ("to", "message", "sender", "api_key")
PLATFORM_PANEL_LABEL = "پنل پیامکی سامانه"
SMS_OFF_LABEL = "پیامک این مدرسه خاموش است"
PLATFORM_PANEL_ERROR = "ارسال از پنل پیامکی سامانه ناموفق بود؛ با پشتیبانی تماس بگیرید."
PLATFORM_LIMIT_ERROR = "سقف ماهانهٔ پیامک این مدرسه تمام شده است؛ با پشتیبانی تماس بگیرید."
NO_CREDIT_ERROR = "شارژ پیامک این مدرسه تمام شده است؛ از «پنل پیامک» درخواست شارژ بدهید."
STALE_CLAIM_ERROR ="نتیجهٔ ارسال مشخص نشد؛ برای جلوگیری از پیامک تکراری دوباره ارسال نشد."
# One web request sends for at most this long, well under the server's 60 second limit.
BATCH_SECONDS = 15
STALE_CLAIM = timedelta(minutes=10)
CREDIT_CACHE_KEY = "platform-sms-credit"
CREDIT_CACHE_SECONDS = 300
CREDIT_RETRY_SECONDS = 60


class SMSError(Exception):
    pass


@dataclass
class GatewayConfig:
    provider: str
    api_key: str = ""
    line_number: str = ""
    api_url: str = ""
    http_method: str = "GET"
    source: str = "server"  # "server" (.env), "platform" (platform admin panel) or "off" (school switched off)


class _NoRedirect(HTTPRedirectHandler):
    """Refuse redirects so a configured URL cannot bounce into internal hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "تغییر مسیر (redirect) از سوی درگاه پیامک مجاز نیست.", headers, fp)


def _public_addresses(hostname, port):
    """Resolve once and return the socket addresses, or raise if any of them is not public."""
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise SMSError("نشانی وب‌سرویس پیامک قابل شناسایی نیست.") from exc
    addresses = [info[4] for info in infos]
    if not addresses or not all(ipaddress.ip_address(a[0].split("%")[0]).is_global for a in addresses):
        raise SMSError("نشانی وب‌سرویس پیامک به یک سرور عمومی اشاره نمی‌کند.")
    return addresses


class _PublicHTTPSConnection(HTTPSConnection):
    """Connects to the exact address that passed the public-IP check, so DNS cannot change in between."""

    def connect(self):
        address = _public_addresses(self.host, self.port)[0]
        sock = socket.create_connection(address[:2], self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PublicHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context)


_opener = build_opener(_NoRedirect, _PublicHTTPSHandler)


def _open(request):
    with _opener.open(request, timeout=settings.SMS_TIMEOUT_SECONDS) as response:
        return response.status, response.read(65536)


def _server_config():
    p = (settings.SMS_PROVIDER or "").lower()
    if not settings.SMS_API_KEY or p not in {"kavenegar", "smsir"}:
        return GatewayConfig("mock")
    return GatewayConfig(p, settings.SMS_API_KEY, settings.SMS_LINE_NUMBER)


def platform_config():
    """The platform admin's SMS panel, or None until its credentials are entered."""
    site = PlatformSettings.get()
    if not (site.sms_api_url if site.sms_gateway == SMSSettings.CUSTOM else site.sms_api_key):
        return None
    return GatewayConfig(
        site.sms_gateway, site.sms_api_key, site.sms_line_number, site.sms_api_url, site.sms_http_method,
        source="platform",
    )


ALERTS_PER_HOUR = 30
ALERT_COUNT_KEY = "platform-alert-count"
LOW_CREDIT_ALERT_KEY = "platform-low-credit-alerted"


def gateway_config(school=None):
    if school is not None and not school.uses_platform_sms:
        return GatewayConfig("mock", source="off")
    return platform_config() or _server_config()


def provider_name(school=None):
    return gateway_config(school).provider


def provider_label(school=None):
    cfg = gateway_config(school)
    if cfg.source == "platform":
        return PLATFORM_PANEL_LABEL
    if cfg.source == "off":
        return SMS_OFF_LABEL
    return PROVIDER_LABELS.get(cfg.provider, "نامشخص")


def is_public_host(hostname):
    """True when every address the host resolves to is a public (global) IP."""
    if not hostname or hostname.lower() in {"localhost", "localhost.localdomain"}:
        return False
    try:
        infos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses)


def _kavenegar(cfg, phone, text):
    url = f"https://api.kavenegar.com/v1/{quote(cfg.api_key, safe='')}/sms/send.json"
    fields = {"receptor": phone, "message": text}
    if cfg.line_number:
        fields["sender"] = cfg.line_number
    _, raw = _open(Request(url, data=urlencode(fields).encode(), method="POST"))
    body = json.loads(raw.decode())
    if body.get("return", {}).get("status") != 200:
        raise SMSError(str(body.get("return")))
    entries = body.get("entries") or [{}]
    return str(entries[0].get("messageid", ""))


def _smsir(cfg, phone, text):
    payload = json.dumps({"lineNumber": int(cfg.line_number or 0), "messageText": text, "mobiles": [phone]}).encode()
    req = Request("https://api.sms.ir/v1/send/bulk", data=payload, method="POST", headers={
        "X-API-KEY": cfg.api_key, "Content-Type": "application/json", "Accept": "application/json"})
    _, raw = _open(req)
    body = json.loads(raw.decode())
    if body.get("status") != 1:
        raise SMSError(str(body.get("message")))
    return str((body.get("data") or {}).get("packId", ""))


def _parsgreen(cfg, phone, text):
    payload = json.dumps(
        {"SmsBody": text, "Mobiles": [phone], "SmsNumber": cfg.line_number}, ensure_ascii=False,
    ).encode()
    req = Request("https://sms.parsgreen.ir/Apiv2/Message/SendSms", data=payload, method="POST", headers={
        "Authorization": f"basic apikey:{cfg.api_key}", "Content-Type": "application/json", "Accept": "application/json"})
    _, raw = _open(req)
    body = json.loads(raw.decode())
    if not body.get("R_Success"):
        raise SMSError(str(body.get("R_Message") or body.get("R_Error") or f"کد خطای پارس‌گرین: {body.get('R_Code')}"))
    if not body.get("SuccessCount"):
        raise SMSError(str(body.get("R_Message") or "پارس‌گرین پیامک را برای ارسال نپذیرفت."))
    entries = body.get("DataList") or [{}]
    return str(entries[0].get("ReqID", ""))


def _parsgreen_credit(cfg):
    req = Request("https://sms.parsgreen.ir/Apiv2/User/Credit", data=b"{}", method="POST", headers={
        "Authorization": f"basic apikey:{cfg.api_key}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        _, raw = _open(req)
        body = json.loads(raw.decode())
    except (SMSError, URLError, OSError, ValueError) as exc:
        log.warning("[SMS-CREDIT-FAILED] %s", exc)
        return None
    return body.get("Amount") if body.get("R_Success") else None


def platform_credit():
    """The platform panel's remaining credit (cached), or None when it can't be read."""
    cfg = platform_config()
    if cfg is None or cfg.provider != "parsgreen":
        return None
    cached = cache.get(CREDIT_CACHE_KEY)
    if cached is not None:
        return cached["amount"]
    amount = _parsgreen_credit(cfg)
    cache.set(CREDIT_CACHE_KEY, {"amount": amount}, CREDIT_RETRY_SECONDS if amount is None else CREDIT_CACHE_SECONDS)
    return amount


def platform_credit_is_low():
    credit = platform_credit()
    return credit is not None and credit < PlatformSettings.get().sms_credit_warning


def _custom(cfg, phone, text):
    values = {"to": phone, "message": text, "sender": cfg.line_number, "api_key": cfg.api_key}
    url = cfg.api_url
    for key, value in values.items():
        url = url.replace("{" + key + "}", quote(value or "", safe=""))
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise SMSError("نشانی وب‌سرویس پیامک باید با https شروع شود.")
    if not is_public_host(parts.hostname):
        raise SMSError("نشانی وب‌سرویس پیامک به یک سرور عمومی اشاره نمی‌کند.")

    headers = {"Accept": "application/json, text/plain, */*"}
    if cfg.http_method == "POST":
        headers["Content-Type"] = "application/json"
        if cfg.api_key and "{api_key}" not in cfg.api_url:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        data = json.dumps({"to": phone, "message": text, "sender": cfg.line_number}, ensure_ascii=False).encode()
        req = Request(url, data=data, headers=headers, method="POST")
    else:
        req = Request(url, headers=headers, method="GET")

    status, raw = _open(req)
    if not 200 <= status < 300:
        raise SMSError(f"درگاه پیامک پاسخ HTTP {status} داد.")
    text_body = raw.decode("utf-8", errors="replace").strip()
    try:
        body = json.loads(text_body) if text_body else {}
    except json.JSONDecodeError:
        return text_body[:100]
    if isinstance(body, dict):
        ref = body.get("message_id") or body.get("messageid") or body.get("id") or body.get("RetStatus")
        return str(ref if ref is not None else text_body)[:100]
    return text_body[:100]


_SENDERS = {"kavenegar": _kavenegar, "smsir": _smsir, "parsgreen": _parsgreen, "custom": _custom}


def deliver(cfg, phone, text):
    """Send through cfg and return (provider_ref, error); error is None on success."""
    try:
        return _SENDERS[cfg.provider](cfg, phone, text)[:100], None
    except HTTPError as exc:
        return "", f"درگاه پیامک پاسخ HTTP {exc.code} داد."
    except (SMSError, URLError, OSError, ValueError, KeyError) as exc:
        return "", str(exc)[:500]


def month_start(today=None):
    """Gregorian date of the first day of the current Jalali month."""
    return jdatetime.date.fromgregorian(date=today or timezone.localdate()).replace(day=1).togregorian()


def _limit_reached(school):
    if school.sms_monthly_limit is None:
        return False
    used = SMSLog.objects.filter(
        school=school, via_platform=True, status="sent", created_at__date__gte=month_start(),
    ).count()
    return used >= school.sms_monthly_limit


def sms_parts(text):
    """How many SMS parts a message takes; non-Latin text fits far less in each part."""
    single, multi = (70, 67) if any(ord(char) > 127 for char in text) else (160, 153)
    return 1 if len(text) <= single else ceil(len(text) / multi)


def sms_wallet(school):
    """What a school can still spend on the platform panel."""
    site = PlatformSettings.get()
    included_left = max(site.sms_monthly_included - school.sms_included_spent_now, 0)
    return {
        "month": jalali_month_key(timezone.localdate()),
        "included_total": site.sms_monthly_included,
        "included_left": included_left,
        "balance": school.sms_balance,
        "part_price": site.sms_part_price,
        "active": gateway_config(school).source == "platform",
    }


def _reserve_credit(entry):
    """Charge the message to the monthly share, then to bought credit; False when it can't be paid."""
    site = PlatformSettings.get()
    cost = sms_parts(entry.message) * site.sms_part_price
    month = jalali_month_key(timezone.localdate())
    with transaction.atomic():
        school = School.objects.select_for_update().get(pk=entry.school_id)
        spent = school.sms_included_spent if school.sms_included_month == month else 0
        from_share = min(cost, max(site.sms_monthly_included - spent, 0))
        from_balance = cost - from_share
        if from_balance > school.sms_balance:
            return False
        School.objects.filter(pk=school.pk).update(
            sms_included_month=month,
            sms_included_spent=spent + from_share,
            sms_balance=F("sms_balance") - from_balance,
        )
    entry.cost_included, entry.cost_extra = from_share, from_balance
    return True


def _refund_credit(entry):
    with transaction.atomic():
        school = School.objects.select_for_update().get(pk=entry.school_id)
        School.objects.filter(pk=school.pk).update(
            sms_included_spent=max(school.sms_included_spent - entry.cost_included, 0),
            sms_balance=F("sms_balance") + entry.cost_extra,
        )
    entry.cost_included = entry.cost_extra = 0


def _dispatch(entry, cfg):
    """Send a log entry through cfg and record the outcome on it, without saving."""
    entry.provider = cfg.provider
    entry.via_platform = cfg.source == "platform"
    if cfg.provider == "mock":
        entry.status = "simulated"
        log.warning("[SMS-SIMULATED] to=%s kind=%s text=%s", entry.phone, entry.kind, entry.message)
        return
    if entry.via_platform and _limit_reached(entry.school):
        entry.status = "failed"
        entry.error = entry.internal_error = PLATFORM_LIMIT_ERROR
        return
    if entry.via_platform and not _reserve_credit(entry):
        entry.status = "failed"
        entry.error = entry.internal_error = NO_CREDIT_ERROR
        return
    entry.provider_ref, error = deliver(cfg, entry.phone, entry.message)
    entry.status = "sent" if error is None else "failed"
    if error is not None and entry.via_platform:
        _refund_credit(entry)
        # Details about the platform admin's account stay out of the school's log.
        log.error("[SMS-PLATFORM-FAILED] school=%s kind=%s error=%s", entry.school_id, entry.kind, error)
        entry.internal_error = error
        error = PLATFORM_PANEL_ERROR
    entry.error = error or ""
    if entry.via_platform:
        alert_if_credit_low()


def send_sms(phone, text, kind, **links):
    entry = SMSLog(phone=phone, message=text, kind=kind, **links)
    _dispatch(entry, gateway_config(links.get("school")))
    entry.save()
    return entry


def _send_from_platform(phone, text, kind, school=None):
    """Send a message the platform itself pays for, so no school's credit is touched."""
    cfg = gateway_config()
    entry = SMSLog(
        school=school, phone=phone, message=text, kind=kind,
        provider=cfg.provider, via_platform=cfg.source == "platform",
    )
    if cfg.provider == "mock":
        entry.status = "simulated"
        log.warning("[SMS-SIMULATED] to=%s kind=%s text=%s", phone, kind, text)
    else:
        entry.provider_ref, error = deliver(cfg, phone, text)
        entry.status = "sent" if error is None else "failed"
        if error is not None:
            log.error("[SMS-PLATFORM-MESSAGE-FAILED] kind=%s error=%s", kind, error)
            entry.error, entry.internal_error = PLATFORM_PANEL_ERROR, error
    entry.save()
    return entry


def send_release_sms(school, phone, text):
    """Tell a school's principal about a new version; the platform pays, not the school."""
    return _send_from_platform(phone, text, "release", school=school)


def send_school_approved_sms(school, login_url, trial_days, *, manager=False):
    """Tell the school it was approved."""
    trial = f" {fa_number(trial_days)} روز استفادهٔ رایگان از امروز فعال است." if trial_days else ""
    portal = "پنل مدیر مدرسه" if manager else "پنل"
    text = f"مدرسهٔ «{school.name}» در همیار مدرسه تأیید شد.{trial}\nورود به {portal}:\n{login_url}"
    return _send_from_platform(school.contact_mobile, text, "approval", school=school)


def _send_platform_alert(text):
    phone = PlatformSettings.get().alert_mobile
    if not phone:
        return
    # Public forms can trigger these, so a flood must not be able to drain the panel's credit.
    cache.add(ALERT_COUNT_KEY, 0, 60 * 60)
    if cache.incr(ALERT_COUNT_KEY) > ALERTS_PER_HOUR:
        log.warning("[SMS-ALERT-DROPPED] hourly cap reached: %s", text)
        return
    _send_from_platform(phone, text, "platform_alert")


def alert_platform_admin(text):
    """Text the platform admin about something waiting in the panel, once the change is committed."""
    transaction.on_commit(lambda: _send_platform_alert(f"همیار مدرسه: {text}"))


def alert_if_credit_low():
    if platform_credit_is_low() and cache.add(LOW_CREDIT_ALERT_KEY, 1, 24 * 60 * 60):
        alert_platform_admin("اعتبار پنل پیامکی کم است.")


def queue_sms(phone, text, kind, **links):
    return SMSLog.objects.create(phone=phone, message=text, kind=kind, status="queued", **links)


def announcement_progress(announcement):
    counts = dict(announcement.sms_logs.order_by().values_list("status").annotate(n=Count("pk")))
    total = sum(counts.values())
    pending = counts.get("queued", 0) + counts.get("sending", 0)
    return {
        "total": total,
        "done": total - pending,
        "sent": counts.get("sent", 0) + counts.get("simulated", 0),
        "failed": counts.get("failed", 0),
        "finished": pending == 0,
    }


def send_queued_logs(logs, seconds=BATCH_SECONDS):
    """Send the queued messages in `logs` for up to `seconds`, and at least one.

    Each message is claimed before sending, so overlapping requests and the cron job never send it
    twice. A message claimed by a process that died is failed instead of resent, since it may have gone out.
    """
    logs.filter(status="sending", claimed_at__lt=timezone.now() - STALE_CLAIM).update(
        status="failed", error=STALE_CLAIM_ERROR,
    )
    configs = {}
    deadline = time.monotonic() + seconds
    while True:
        entry = logs.filter(status="queued").order_by("pk").select_related("school").first()
        if entry is None:
            break
        if logs.filter(pk=entry.pk, status="queued").update(status="sending", claimed_at=timezone.now()):
            if entry.school_id not in configs:
                configs[entry.school_id] = gateway_config(entry.school)
            _dispatch(entry, configs[entry.school_id])
            entry.save()
        if time.monotonic() >= deadline:
            break


def send_queued(announcement, seconds=BATCH_SECONDS):
    """Send an announcement's queued messages for up to `seconds` and report its progress."""
    send_queued_logs(announcement.sms_logs, seconds)
    return announcement_progress(announcement)
