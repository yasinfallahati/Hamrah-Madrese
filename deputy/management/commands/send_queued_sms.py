from collections import Counter

from django.core.management.base import BaseCommand

from deputy.models import SMSLog
from deputy.sms import send_queued_logs


class Command(BaseCommand):
    help = "Send SMS messages still waiting in the queue. Cron runs it every minute (see deploy/schedule.sh)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--seconds", type=int, default=50,
            help="Stop starting new messages after this many seconds, so runs don't pile up.",
        )

    def handle(self, *args, seconds, **options):
        waiting = SMSLog.objects.filter(status="queued")
        ids = list(waiting.values_list("pk", flat=True))
        if not ids:
            return
        send_queued_logs(SMSLog.objects.all(), seconds=max(seconds, 1))
        counts = Counter(SMSLog.objects.filter(pk__in=ids).values_list("status", flat=True))
        self.stdout.write(", ".join(f"{status}={count}" for status, count in sorted(counts.items())))
