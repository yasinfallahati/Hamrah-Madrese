from datetime import date, time, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy import progress, releases
from deputy.models import (
    Attendance,
    GradeAssessment,
    PlatformSettings,
    ProgressReport,
    School,
    SchoolBell,
    SMSLog,
    SMSSettings,
    Student,
    StudentExit,
    StudentGrade,
    StudentNote,
)
from deputy.utils import fa_number
from tests.test_bells import Fixture


class NewAbsenceSmsTests(Fixture):
    """With bells, each new absence is texted; bells missed in a row are one absence."""

    def setUp(self):
        super().setUp()
        self.bell3 = SchoolBell.objects.create(school=self.school, number=3, start_time=time(11), end_time=time(12, 15))
        self.as_deputy()

    def record(self, bell, **marks):
        return self.client.post(reverse("attendance"), {"class": self.klass.pk, "date": self.jtoday, "bell": bell.pk, **marks})

    def absent(self, student):
        return {f"s{student.pk}": "absent"}

    def texts(self, student):
        return list(SMSLog.objects.filter(student=student, kind="absent").values_list("attendance__bell__number", flat=True))

    def test_present_in_bell_one_and_missing_in_bell_two_is_texted(self):
        self.record(self.bell1)
        self.record(self.bell2, **self.absent(self.arash))
        self.assertEqual(self.texts(self.arash), [2])

    def test_back_in_class_then_missing_again_is_texted_again(self):
        self.record(self.bell1, **self.absent(self.arash))
        self.record(self.bell2)
        self.record(self.bell3, **self.absent(self.arash))
        self.assertEqual(sorted(self.texts(self.arash)), [1, 3])

    def test_bells_missed_in_a_row_send_one_text(self):
        for bell in (self.bell1, self.bell2, self.bell3):
            self.record(bell, **self.absent(self.arash))
        self.assertEqual(self.texts(self.arash), [1])

    def test_a_bell_without_a_sheet_does_not_split_an_absence(self):
        self.record(self.bell1, **self.absent(self.arash))
        self.record(self.bell3, **self.absent(self.arash))  # bell 2 had no lesson
        self.assertEqual(self.texts(self.arash), [1])

    def test_recorded_exit_stops_later_absence_texts(self):
        self.record(self.bell1)
        StudentExit.objects.create(school=self.school, student=self.arash, date=self.today, time=time(9, 40), reason="بیماری")
        self.record(self.bell2, **self.absent(self.arash))
        self.record(self.bell3, **self.absent(self.arash))
        self.assertEqual(self.texts(self.arash), [])

    def test_exit_after_the_bell_does_not_hide_its_absence(self):
        self.record(self.bell1)
        StudentExit.objects.create(school=self.school, student=self.arash, date=self.today, time=time(11, 30), reason="بیماری")
        self.record(self.bell2, **self.absent(self.arash))
        self.assertEqual(self.texts(self.arash), [2])

    def test_sheets_approved_out_of_order_still_send_one_text(self):
        self.record(self.bell2, **self.absent(self.arash))
        self.record(self.bell1, **self.absent(self.arash))
        self.assertEqual(self.texts(self.arash), [2])

    def test_bell_placeholder(self):
        cfg = SMSSettings.get(self.school)
        cfg.absent_template = "{name} در {bell} غایب بود."
        cfg.save()
        self.record(self.bell1)
        self.record(self.bell2, **self.absent(self.arash))
        self.assertEqual(SMSLog.objects.get().message, "آرش رضایی در زنگ ۲ غایب بود.")

    def test_bell_placeholder_is_accepted_by_the_form(self):
        response = self.client.post(reverse("sms"), {
            "absent_template": "{name} {klass} {date} {bell}",
            "exit_template": SMSSettings.get(self.school).exit_template,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SMSSettings.get(self.school).absent_template, "{name} {klass} {date} {bell}")


class PeriodTests(TestCase):
    def test_periods_are_two_weeks_from_saturday_to_friday(self):
        self.assertEqual(progress.last_period(date(2026, 11, 14)), (date(2026, 10, 31), date(2026, 11, 13)))
        self.assertEqual(progress.last_period(date(2026, 11, 13)), (date(2026, 10, 17), date(2026, 10, 30)))
        start, end = progress.last_period(date(2027, 3, 1))
        self.assertEqual((end - start).days, 13)
        self.assertEqual(start.weekday(), 5)  # Saturday

    def test_due_report_is_made_once_and_replaces_an_undecided_older_one(self):
        school = School.objects.create(name="مدرسه یک")
        School.objects.filter(pk=school.pk).update(created_at=timezone.now() - timedelta(days=100))
        school.refresh_from_db()
        old = progress.due_report(school, date(2026, 11, 1))
        self.assertEqual(progress.due_report(school, date(2026, 11, 2)), old)

        new = progress.due_report(school, date(2026, 11, 14))

        old.refresh_from_db()
        self.assertEqual(old.status, ProgressReport.SKIPPED)
        self.assertEqual((new.start_date, new.status), (date(2026, 10, 31), ProgressReport.PENDING))

    def test_no_report_when_turned_off_or_before_the_school_existed(self):
        school = School.objects.create(name="مدرسه یک")
        self.assertIsNone(progress.due_report(school, timezone.localdate()))  # created during this period
        SMSSettings.objects.filter(school=school).update(send_progress_report=False)
        self.assertIsNone(progress.due_report(school, timezone.localdate() + timedelta(days=30)))


class ProgressReportTests(Fixture):
    def setUp(self):
        super().setUp()
        School.objects.filter(pk=self.school.pk).update(created_at=timezone.now() - timedelta(days=60))
        self.school.refresh_from_db()
        self.start, self.end = progress.last_period(timezone.localdate())
        day = self.start + timedelta(days=2)
        for bell in (self.bell1, self.bell2):
            Attendance.objects.create(school=self.school, student=self.arash, date=day, bell=bell, status="absent")
        Attendance.objects.create(school=self.school, student=self.arash, date=day + timedelta(days=1), bell=self.bell1, status="absent")
        Attendance.objects.create(school=self.school, student=self.arash, date=day + timedelta(days=2), bell=self.bell1, status="late")
        Attendance.objects.create(school=self.school, student=self.arash, date=self.start - timedelta(days=1), status="absent")
        StudentExit.objects.create(school=self.school, student=self.arash, date=day, time=time(10), reason="بیماری")
        StudentNote.objects.create(school=self.school, student=self.arash, date=day, text="درگیری")
        exam = GradeAssessment.objects.create(assignment=self.a_persian, title="آزمون")
        grade = StudentGrade.objects.create(assessment=exam, student=self.arash, score=Decimal("17.5"))
        StudentGrade.objects.filter(pk=grade.pk).update(created_at=timezone.make_aware(timezone.datetime.combine(day, time(10))))
        self.no_mobile = Student.objects.create(school=self.school, school_class=self.klass, first_name="سارا", last_name="نوری")
        self.as_deputy()

    def rows(self):
        return {row["student"].pk: row for row in progress.student_rows(self.school, self.start, self.end)}

    def test_summary_counts_only_the_period(self):
        text = progress.summary_text(self.rows()[self.arash.pk])
        self.assertEqual(text, "غیبت ۲ روز (۳ زنگ)، تأخیر ۱، خروج از مدرسه ۱، تذکر انضباطی ۱، میانگین ۱ نمره ۱۷٫۵")
        self.assertEqual(progress.summary_text(self.rows()[self.nima.pk]), "بدون غیبت")

    def test_page_previews_every_text_and_sends_nothing(self):
        page = self.client.get(reverse("progress_reports"))
        self.assertContains(page, "آرش رضایی")
        self.assertContains(page, "غیبت ۲ روز (۳ زنگ)")
        self.assertContains(page, "بدون موبایل ولی")
        self.assertEqual(page.context["sms_count"], 2)
        self.assertFalse(SMSLog.objects.exists())

    def test_approval_texts_parents_with_a_mobile_once(self):
        report = progress.due_report(self.school, timezone.localdate())
        url = reverse("progress_decide", args=[report.pk, "send"])

        self.client.post(url)

        report.refresh_from_db()
        self.assertEqual((report.status, report.sent_count, report.decided_by), (ProgressReport.SENT, 2, self.deputy.user))
        logs = SMSLog.objects.filter(kind="progress")
        self.assertEqual(sorted(logs.values_list("phone", flat=True)), ["09120000001", "09120000002"])
        self.assertIn("گزارش دو هفتهٔ آرش رضایی", logs.get(student=self.arash).message)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(SMSLog.objects.filter(kind="progress").count(), 2)

    def test_skip_sends_nothing(self):
        report = progress.due_report(self.school, timezone.localdate())
        self.client.post(reverse("progress_decide", args=[report.pk, "skip"]))
        report.refresh_from_db()
        self.assertEqual(report.status, ProgressReport.SKIPPED)
        self.assertFalse(SMSLog.objects.exists())

    def test_template_must_keep_the_summary(self):
        response = self.client.post(reverse("progress_settings"), {"send_progress_report": "on", "progress_template": "سلام {name}"})
        self.assertContains(response, "باید {summary} را داشته باشد")
        self.client.post(reverse("progress_settings"), {"send_progress_report": "on", "progress_template": "{name}: {summary}"})
        self.assertEqual(SMSSettings.get(self.school).progress_template, "{name}: {summary}")

    def test_dashboard_and_menu_show_a_waiting_report(self):
        progress.due_report(self.school, timezone.localdate())
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "گزارش دوهفته‌ای والدین منتظر تأیید")

    def test_teachers_and_other_schools_are_kept_out(self):
        report = progress.due_report(self.school, timezone.localdate())
        self.as_teacher()
        self.assertEqual(self.client.get(reverse("progress_reports")).status_code, 403)
        self.assertEqual(self.client.post(reverse("progress_decide", args=[report.pk, "send"])).status_code, 403)
        other = self.account("other", self.other_school, "deputy")
        self.client.force_login(other.user)
        self.assertEqual(self.client.post(reverse("progress_decide", args=[report.pk, "send"])).status_code, 404)


SAMPLE = """# تاریخچه

## 3.0.0 — 2027-01-02

> خلاصهٔ کوتاه.

### قابلیت‌های تازه

- **قابلیت یک:** توضیح یک.
- بدون عنوان.

### رفع باگ‌ها

- یک باگ.
- باگ دیگر.

### نکته‌های دیپلوی

- Migration جدید.

## 2.9.0 — منتشر نشده

- تغییر قدیمی.
"""


class ReleaseNotesTests(TestCase):
    def test_parse_keeps_public_sections_only(self):
        new, old = releases.parse(SAMPLE)
        self.assertEqual((new.version, new.date, new.summary), ("3.0.0", date(2027, 1, 2), "خلاصهٔ کوتاه."))
        self.assertEqual(new.items, [("قابلیت یک", "توضیح یک."), ("", "بدون عنوان.")])
        self.assertEqual(new.fixes, 2)
        self.assertEqual((old.version, old.date, old.items), ("2.9.0", None, [("", "تغییر قدیمی.")]))

    def test_running_version_has_a_summary_for_the_principals(self):
        release = releases.current()
        self.assertIsNotNone(release)
        self.assertTrue(release.summary)
        self.assertLessEqual(len(releases.sms_text(release)), 300)

    def test_whats_new_page_is_public(self):
        page = self.client.get(reverse("whats_new"))
        self.assertContains(page, f"نسخهٔ {fa_number(settings.APP_VERSION)}")
        self.assertContains(page, releases.current().summary)
        self.assertContains(page, "videos/releases/v2.1.0.mp4")
        self.assertNotContains(page, "نکته‌های دیپلوی")
        self.assertNotContains(page, "Migration")

    def test_whats_new_is_in_the_sitemap(self):
        self.assertContains(self.client.get(reverse("sitemap_xml")), reverse("whats_new"))


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class AnnounceReleaseTests(TestCase):
    def setUp(self):
        self.with_principal = School.objects.create(name="مدرسه یک", contact_mobile="09120000010")
        self.with_contact = School.objects.create(name="مدرسه دو", contact_mobile="09120000020")
        School.objects.create(name="در انتظار", contact_mobile="09120000030", approval_status=School.PENDING)
        School.objects.create(name="غیرفعال", contact_mobile="09120000040", is_active=False)

    def run_command(self, *args, confirmed=True):
        out = StringIO()
        if confirmed and "--dry-run" not in args:
            args = (*args, "--confirm-deployed")
        call_command("announce_release", *args, stdout=out)
        return out.getvalue()

    def test_principals_get_one_text_per_version(self):
        cfg = SMSSettings.get(self.with_principal)
        cfg.principal_mobile = "09120000011"
        cfg.save()

        self.run_command()
        self.run_command()

        logs = SMSLog.objects.filter(kind="release")
        self.assertEqual(sorted(logs.values_list("phone", flat=True)), ["09120000011"])
        self.assertTrue(all(log.cost_included == 0 and log.cost_extra == 0 for log in logs))
        self.assertIn(fa_number(settings.APP_VERSION), logs.first().message)
        self.assertEqual(PlatformSettings.get().announced_version, settings.APP_VERSION)

    def test_dry_run_never_claims_creates_settings_or_reveals_phones(self):
        SMSSettings.objects.create(school=self.with_principal, principal_mobile="09120000011")
        self.assertFalse(PlatformSettings.objects.exists())
        out = self.run_command("--dry-run")
        self.assertIn("1 eligible manager mobiles", out)
        self.assertNotIn("09120000011", out)
        self.assertNotIn("09120000020", out)
        self.assertFalse(SMSLog.objects.exists())
        self.assertFalse(PlatformSettings.objects.exists())

    def test_normalizes_and_deduplicates_manager_mobiles_and_skips_ineligible_schools(self):
        SMSSettings.objects.create(school=self.with_principal, principal_mobile="۰۹۱۲۰۰۰۰۰۱۱")
        SMSSettings.objects.create(school=self.with_contact, principal_mobile="9120000011")
        for name in ("در انتظار", "غیرفعال"):
            SMSSettings.objects.create(school=School.objects.get(name=name), principal_mobile="09120000059")
        expired = School.objects.create(name="منقضی", access_until=timezone.localdate() - timedelta(days=1))
        SMSSettings.objects.create(school=expired, principal_mobile="09120000060")
        invalid = School.objects.create(name="نامعتبر", contact_mobile="09120000088")
        SMSSettings.objects.create(school=invalid, principal_mobile="1234")

        self.run_command()
        self.assertEqual(list(SMSLog.objects.filter(kind="release").values_list("phone", flat=True)), ["09120000011"])

    def test_rollback_to_older_numeric_version_does_not_send_or_lower_claim(self):
        site = PlatformSettings.get()
        site.announced_version = "900.0.0"
        site.save(update_fields=["announced_version"])
        SMSSettings.objects.create(school=self.with_principal, principal_mobile="09120000011")
        self.assertIn("or a newer version", self.run_command())
        self.assertFalse(SMSLog.objects.exists())
        site.refresh_from_db()
        self.assertEqual(site.announced_version, "900.0.0")

    def test_stale_reader_cannot_reclaim_a_concurrently_claimed_version(self):
        stale = PlatformSettings.get()
        PlatformSettings.objects.filter(pk=stale.pk).update(announced_version=settings.APP_VERSION)
        SMSSettings.objects.create(school=self.with_principal, principal_mobile="09120000011")
        with patch("deputy.management.commands.announce_release.PlatformSettings.get", return_value=stale):
            self.assertIn("or a newer version", self.run_command())
        self.assertFalse(SMSLog.objects.exists())

    def test_pre_restart_invocation_never_claims_or_sends(self):
        SMSSettings.objects.create(school=self.with_principal, principal_mobile="09120000011")
        self.assertIn("confirm the deployment", self.run_command(confirmed=False))
        self.assertFalse(PlatformSettings.objects.exists())
        self.assertFalse(SMSLog.objects.exists())
        self.run_command()
        self.assertEqual(SMSLog.objects.filter(kind="release").count(), 1)

    def test_turned_off_marks_the_version_without_texting(self):
        PlatformSettings.objects.update_or_create(pk=1, defaults={"release_sms_enabled": False})
        self.run_command()
        self.assertFalse(SMSLog.objects.exists())
        self.assertEqual(PlatformSettings.get().announced_version, settings.APP_VERSION)
