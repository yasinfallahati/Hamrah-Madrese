from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from deputy import releases
from deputy.models import PlatformSettings, School, SMSSettings
from deputy.sms import send_release_sms


class Command(BaseCommand):
    help = (
        "Text each school's principal the running version's summary from CHANGELOG.md, once per version. "
        "deploy/update.sh runs it after migrating."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show who would get the text without sending it.")

    def handle(self, *args, dry_run=False, **options):
        version = settings.APP_VERSION
        site = PlatformSettings.get()
        if site.announced_version == version:
            self.stdout.write(f"{version} was already announced.")
            return
        release = releases.current()
        if release is None or not release.summary:
            self.stdout.write(f"CHANGELOG.md has no summary line for {version}; nothing to announce.")
            return
        text = releases.sms_text(release)
        targets = self._targets()
        self.stdout.write(f"{version}: {len(targets)} principals\n{text}")
        if dry_run:
            for school, phone in targets:
                self.stdout.write(f"  {school.pk} {school.name}: {phone}")
            return
        # Claimed before sending: a crash halfway must not text the same principals twice.
        site.announced_version = version
        site.save(update_fields=["announced_version", "updated_at"])
        if not site.release_sms_enabled:
            self.stdout.write("Release texts are turned off in the platform settings.")
            return
        for school, phone in targets:
            log = send_release_sms(school, phone, text)
            self.stdout.write(f"  {school.pk}: {log.status}")

    def _targets(self):
        """Approved, active, unexpired schools with the principal's mobile, or the registration mobile."""
        today = timezone.localdate()
        principals = dict(SMSSettings.objects.exclude(principal_mobile="").values_list("school_id", "principal_mobile"))
        targets = []
        for school in School.objects.filter(is_active=True, approval_status=School.APPROVED).order_by("pk"):
            phone = principals.get(school.pk) or school.contact_mobile
            if phone and not school.is_expired(today):
                targets.append((school, phone))
        return targets
