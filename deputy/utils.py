import re
import jdatetime

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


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


def parse_jalali(text):
    """'1405/07/28' -> gregorian date, or None."""
    t = to_en_digits(text).strip().replace("-", "/")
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
