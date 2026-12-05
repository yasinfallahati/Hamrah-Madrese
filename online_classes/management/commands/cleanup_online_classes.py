from django.core.management.base import BaseCommand

from online_classes.services import cleanup_lessons


class Command(BaseCommand):
    help = "End expired or unauthorized online classrooms and retry failed media room closures."

    def handle(self, *args, **options):
        cleanup_lessons()
