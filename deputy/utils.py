import ipaddress
import json
import re
from datetime import timedelta
from decimal import Decimal

import jdatetime
from django.conf import settings

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


SEARCH_MAX_LENGTH = 100
# Same escapes as Django's json_script.
_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


def to_en_digits(value):
    return str(value or "").translate(_FA)


def normalize_mobile(value):
    v = re.sub(r"\D", "", to_en_digits(value))
    if v.startswith("0098"):
        v = "0" + v[4:]
    elif v.startswith("98") and len(v) == 12:
        v = "0" + v[2:]
    elif v.startswith("9") and len(v) == 10:
        v = "0" + v
    return v if re.fullmatch(r"09\d{9}", v) else ""


def jalali(d, fmt="%Y/%m/%d"):
    if not d:
        return ""
    return jdatetime.date.fromgregorian(date=d, locale="fa_IR").strftime(fmt)


def jalali_month_key(d):
    """Identifies a Jalali month: gregorian date -> '1405-08'."""
    jd = jdatetime.date.fromgregorian(date=d)
    return f"{jd.year}-{jd.month:02d}"


def clean_search(value, limit=SEARCH_MAX_LENGTH):
    """A search box value: no null bytes, which PostgreSQL rejects, and no unbounded length."""
    return str(value or "").replace("\x00", "").strip()[:limit]


def json_for_script(data):
    """JSON that is safe inside a <script> tag, even when it holds text people typed."""
    return json.dumps(data, ensure_ascii=False).translate(_JSON_SCRIPT_ESCAPES)


def parse_jalali(text):
    """'1405/07/28' -> gregorian date, or None."""
    t = to_en_digits(text).strip().replace("-", "/")
    if len(t) > 20:
        return None
    try:
        y, m, d = (int(x) for x in t.split("/"))
        return jdatetime.date(y, m, d).togregorian()
    except (TypeError, ValueError, OverflowError):
        return None


JMONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
J_WEEKDAYS = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def jalali_display(d, include_weekday=False):
    if not d:
        return ""
    date = jdatetime.date.fromgregorian(date=d, locale="fa_IR")
    formatted = f"{date.day:02d} {JMONTHS[date.month - 1]} {date.year}"
    if include_weekday:
        formatted = f"{J_WEEKDAYS[d.weekday()]} {formatted}"
    return formatted.translate(_FA_DIGITS)


def jalali_month_label(d):
    j = jdatetime.date.fromgregorian(date=d)
    return f"{JMONTHS[j.month - 1]} {j.year}"


# The Iranian school year runs from Mehr (month 7) to Shahrivar (month 6) of the next year.
SCHOOL_MONTHS = [7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6]
TERM_LABELS = {"term1": "نوبت اول", "term2": "نوبت دوم"}


def current_school_year(d):
    j = jdatetime.date.fromgregorian(date=d)
    return j.year if j.month >= 7 else j.year - 1


def _month_bounds(jy, jm):
    start = jdatetime.date(jy, jm, 1)
    next_start = jdatetime.date(jy + 1, 1, 1) if jm == 12 else jdatetime.date(jy, jm + 1, 1)
    return start.togregorian(), next_start.togregorian() - timedelta(days=1)


def report_period(period, school_year, month=None):
    """(start, end, label) of a report card period, as gregorian dates and a Persian label."""
    if period == "monthly":
        jy = school_year if month >= 7 else school_year + 1
        start, end = _month_bounds(jy, month)
        return start, end, f"{JMONTHS[month - 1]} {jy}"
    if period == "term1":
        start, end = _month_bounds(school_year, 7)[0], _month_bounds(school_year, 10)[1]
    else:
        start, end = _month_bounds(school_year, 11)[0], _month_bounds(school_year + 1, 3)[1]
    return start, end, f"{TERM_LABELS[period]} {school_year}-{school_year + 1}"


_FA_NUMBER = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa_number(value):
    """Persian digits; a '.' between digits becomes the Persian decimal separator."""
    text = str(value)
    if text.replace(".", "", 1).isdigit():
        return text.translate(_FA_NUMBER)
    return text.translate(_FA_DIGITS)


def _ip(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def client_ip(request):
    """The visitor's address, used for rate limits.

    Behind the local Nginx every request arrives from 127.0.0.1, so the X-Real-IP header Nginx sets is
    used instead. It is only trusted from a loopback peer, where no visitor can set it themselves.
    """
    remote = request.META.get("REMOTE_ADDR", "")
    peer = _ip(remote)
    real = request.META.get("HTTP_X_REAL_IP", "").strip()
    if settings.TRUST_X_REAL_IP and peer is not None and peer.is_loopback and _ip(real) is not None:
        return real
    return remote


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def unknown_placeholders(template, allowed):
    """Placeholders a message template uses that are not in `allowed`, plus any stray brace."""
    names = {name for name in _PLACEHOLDER.findall(template) if name not in allowed}
    if "{" in _PLACEHOLDER.sub("", template) or "}" in _PLACEHOLDER.sub("", template):
        names.add("{")
    return names


def fill_template(template, **values):
    """Put values in a message template's {name} placeholders. Unlike str.format, it reads no attributes."""
    return _PLACEHOLDER.sub(lambda match: str(values.get(match.group(1), match.group(0))), template)


def score_text(value):
    """Decimal score without trailing zeros: 19.50 -> '19.5', 20.00 -> '20'."""
    if value in (None, ""):
        return ""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text
