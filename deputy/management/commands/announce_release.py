import re

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from deputy import releases
from deputy.models import PlatformSettings, School, SMSSettings
from deputy.sms import send_release_sms
from deputy.utils import normalize_mobile


def version_order(version):
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        return tuple(map(int, version.split(".")))
    return None


class Command(BaseCommand):
    help = "Announce a published version once, to schools' saved manager mobiles."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show the recipient count and text without writing or sending.")

        parser.add_argument("--confirm-deployed", action="store_true", help="Confirm the published version is running before sending.")

    def handle(self, *args, dry_run=False, confirm_deployed=False, **options):
        if not dry_run and not confirm_deployed:
            self.stdout.write("Release texts skipped: confirm the deployment before sending (--confirm-deployed).")
            return
        version = settings.APP_VERSION
        order = version_order(version)
        release = releases.current()
        if order is None or release is None or not release.summary:
            self.stdout.write(f"No valid release summary for {version}; nothing to announce.")
            return

        # A dry run may not create the singleton, claim a version or send anything.
        site = (
            PlatformSettings.objects.filter(pk=1).first()
            if dry_run else PlatformSettings.get()
        )
        if site and self._already_claimed(site.announced_version, order):
            self.stdout.write(f"{version} or a newer version was already announced.")
            return
        text = releases.sms_text(release)
        if dry_run:
            state = "disabled" if site and not site.release_sms_enabled else "enabled"
            self.stdout.write(f"{version}: {len(self._targets())} eligible manager mobiles ({state})\n{text}")
            return

        # Claim before calling providers. A conditional UPDATE is an atomic
        # row-locked compare-and-swap on PostgreSQL, and also works on SQLite.
        # If another publisher advanced the version, never overwrite its claim.
        while True:
            if self._already_claimed(site.announced_version, order):
                self.stdout.write(f"{version} or a newer version was already announced.")
                return
            claimed = PlatformSettings.objects.filter(
                pk=site.pk, announced_version=site.announced_version,
                release_sms_enabled=site.release_sms_enabled,
            ).update(announced_version=version, updated_at=timezone.now())
            if claimed:
                break
            site.refresh_from_db(fields=["announced_version", "release_sms_enabled"])

        if not site.release_sms_enabled:
            self.stdout.write("Release texts are turned off in the platform settings.")
            return
        targets = self._targets()
        self.stdout.write(f"{version}: {len(targets)} eligible manager mobiles")
        for school, phone in targets:
            log = send_release_sms(school, phone, text)
            self.stdout.write(f"  {school.pk}: {log.status}")

    @staticmethod
    def _already_claimed(previous, order):
        if not previous:
            return False
        previous_order = version_order(previous)
        return previous_order is None or previous_order >= order

    @staticmethod
    def _targets():
        """Approved, active, unexpired schools with an explicitly saved manager mobile."""
        today = timezone.localdate()
        principals = dict(SMSSettings.objects.exclude(principal_mobile="").values_list("school_id", "principal_mobile"))
        targets, seen = [], set()
        for school in School.objects.filter(is_active=True, approval_status=School.APPROVED).order_by("pk"):
            phone = normalize_mobile(principals.get(school.pk, ""))
            if not phone or phone in seen or school.is_expired(today):
                continue
            seen.add(phone)
            targets.append((school, phone))
        return targets
