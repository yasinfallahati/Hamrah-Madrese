import jdatetime
from django import template
from django.utils import timezone

from ..utils import jalali, score_text

register = template.Library()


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


@register.simple_tag
def now_jalali():
    return jalali(timezone.localdate(), "%A %d %B %Y")
