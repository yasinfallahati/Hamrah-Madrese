import jdatetime
from django import template
from django.conf import settings
from django.utils import timezone

from ..utils import fa_number, jalali, score_text

register = template.Library()
register.filter("fa_number", fa_number)


@register.filter
def jdate(value, fmt="%Y/%m/%d"):
    if not value:
        return ""
    if hasattr(value, "hour"):
        value = timezone.localtime(value)
        if "%H" in fmt or "%M" in fmt:
            return jdatetime.datetime.fromgregorian(datetime=value, locale="fa_IR").strftime(fmt)
        return jalali(value.date(), fmt) + " " + value.strftime("%H:%M")
    return jalali(value, fmt)


@register.filter
def score(value):
    return score_text(value)



_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


@register.filter
def fa(value):
    """Persian digits."""
    return str(value if value is not None else "").translate(_FA_DIGITS)


@register.filter
def toman(value):
    """1000000 -> '۱٬۰۰۰٬۰۰۰'."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return ""
    return f"{number:,}".replace(",", "٬").translate(_FA_DIGITS)


@register.filter
def card_groups(value):
    """'6037990000000000' -> '6037 9900 0000 0000' (Latin digits, read left to right)."""
    digits = str(value or "")
    return " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))


@register.simple_tag
def app_version():
    return fa_number(settings.APP_VERSION)


@register.simple_tag
def now_jalali():
    return jalali(timezone.localdate(), "%A %d %B %Y")
