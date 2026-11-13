from datetime import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from deputy.models import SMSLog, SMSSettings, weekday_index
from deputy.school_day import principal_report_text
from deputy.sms import send_sms

REPORT_TIME = time(13, 0)
FRIDAY = 6
MAX_TRIES_A_DAY = 3


class Command(BaseCommand):
    help = "Text each principal who asked for it a short report of the school day. Cron runs it every ten minutes."

    def handle(self, *args, **options):
        now = timezone.localtime()
        if now.time() < REPORT_TIME or weekday_index(now.date()) == FRIDAY:
            return
        day = now.date()
        wanted = SMSSettings.objects.filter(send_principal_report=True).exclude(principal_mobile="").select_related("school")
        for cfg in wanted:
            school = cfg.school
            if not (school.is_active and school.is_approved) or school.is_expired(day):
                continue
            today = SMSLog.objects.filter(school=school, kind="principal_report", created_at__date=day)
            # One report a day; a failed one is tried again on the next run, a few times at most.
            if today.exclude(status="failed").exists() or today.count() >= MAX_TRIES_A_DAY:
                continue
            log = send_sms(cfg.principal_mobile, principal_report_text(school, day, now.time()), "principal_report", school=school)
            self.stdout.write(f"{school.pk}: {log.status}")
