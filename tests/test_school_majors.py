from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from deputy.models import Plan, PlatformSettings, School, SchoolAccount, SchoolClass, SchoolSubject, SMSLog, TeachingAssignment
from deputy.sms import ALERTS_PER_HOUR, alert_platform_admin, send_sms
from deputy.vocational_subjects import ACCOUNTING, NETWORK, PHOTO, TECHNICAL_MAJORS, THEORETICAL_MAJORS

PASSWORD = "Sabz-Kelas-2026"


def signup_data(**changes):
    return {
        "school_name": "هنرستان تازه",
        "contact_mobile": "09123456789",
        "username": "fresh-school",
        "password1": PASSWORD,
        "password2": PASSWORD,
        "majors": [ACCOUNTING],
        **changes,
    }


class SignupMajorsTests(TestCase):
    def setUp(self):
        cache.clear()

    def post(self, **changes):
        return self.client.post(reverse("school_registration"), signup_data(**changes))

    def test_form_offers_ten_popular_technical_and_theoretical_majors(self):
        self.assertEqual(len(TECHNICAL_MAJORS) + len(THEORETICAL_MAJORS), 10)
        response = self.client.get(reverse("school_registration"))
        for major in (*TECHNICAL_MAJORS, *THEORETICAL_MAJORS):
            self.assertContains(response, f'value="{major}"')
        self.assertContains(response, 'name="other_majors"')

    def test_school_keeps_chosen_and_written_majors(self):
        self.post(majors=[NETWORK, "علوم تجربی"], other_majors=" معماری ")
        self.assertEqual(School.objects.get().majors, [NETWORK, "علوم تجربی", "معماری"])

    def test_free_text_alone_is_enough(self):
        data = signup_data(other_majors="پایهٔ هفتم تا نهم")
        del data["majors"]
        self.client.post(reverse("school_registration"), data)
        self.assertEqual(School.objects.get().majors, ["پایهٔ هفتم تا نهم"])

    def test_at_least_one_major_is_required(self):
        data = signup_data()
        del data["majors"]
        response = self.client.post(reverse("school_registration"), data)
        self.assertContains(response, "دست‌کم یک رشته")
        self.assertFalse(School.objects.exists())

    def test_unknown_major_choice_is_rejected(self):
        response = self.post(majors=["رشتهٔ ساختگی"])
        self.assertEqual(response.status_code, 200)
        self.assertFalse(School.objects.exists())

    def test_subjects_wait_for_approval(self):
        self.post()
        self.assertFalse(SchoolSubject.objects.exists())


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class ApprovalSubjectsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = get_user_model().objects.create_superuser("root", "r@example.test", "SafePlatformPassword123!")

    def approve(self, majors):
        self.client.post(reverse("school_registration"), signup_data(majors=majors))
        school = School.objects.get()
        self.client.force_login(self.admin)
        response = self.client.post(reverse("review_school", args=[school.pk, "approve"]), follow=True)
        return school, response

    def test_ready_majors_are_entered_on_approval(self):
        school, response = self.approve([ACCOUNTING])
        names = set(school.subjects.values_list("name", flat=True))
        self.assertIn("حسابداری حقوق و دستمزد", names)
        self.assertIn("دین و زندگی (۱)", names)
        self.assertNotIn("طراح سایت", names)
        self.assertContains(response, "درس رشته‌های آماده")

    def test_majors_that_are_not_ready_are_flagged_for_the_admin(self):
        school, response = self.approve([ACCOUNTING, "الکترونیک"])
        self.assertContains(response, "الکترونیک")
        self.assertContains(response, "آماده نیست")
        self.assertEqual(school.majors, [ACCOUNTING, "الکترونیک"])
        page = self.client.get(reverse("platform_school_detail", args=[school.pk]))
        self.assertContains(page, "درس‌های «الکترونیک» آماده نیست")

    def test_school_with_only_unready_majors_gets_no_subjects(self):
        school, _ = self.approve(["علوم تجربی"])
        self.assertFalse(school.subjects.exists())


class PlatformSubjectsTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser("root", "r@example.test", "SafePlatformPassword123!")
        self.school = School.objects.create(name="هنرستان نمونه", majors=[ACCOUNTING, "معماری"])
        self.url = reverse("platform_school_subjects", args=[self.school.pk])
        self.client.force_login(self.admin)

    def test_requests_and_school_page_show_the_majors(self):
        School.objects.filter(pk=self.school.pk).update(approval_status=School.PENDING, is_active=False)
        self.assertContains(self.client.get(reverse("school_management")), "حسابداری، معماری")
        self.assertContains(self.client.get(reverse("platform_school_detail", args=[self.school.pk])), "حسابداری، معماری")

    def test_official_subjects_of_the_chosen_major_are_added(self):
        self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]})
        names = set(self.school.subjects.values_list("name", flat=True))
        self.assertIn("حسابداری حقوق و دستمزد", names)
        self.assertIn("مدیریت تولید", names)
        self.assertNotIn("طراح سایت", names)
        self.assertNotIn("دستیار عکاسی", names)

    def test_adding_twice_changes_nothing_and_keeps_assignments(self):
        self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]})
        count = self.school.subjects.count()
        user = get_user_model().objects.create_user("teacher", password="SafeSchoolPassword123!")
        teacher = SchoolAccount.objects.create(user=user, school=self.school, role=SchoolAccount.TEACHER)
        klass = SchoolClass.objects.create(school=self.school, name="دهم حسابداری")
        assignment = TeachingAssignment.objects.create(
            school_account=teacher, school_class=klass, subject=self.school.subjects.get(name="ریاضی (۱)"),
        )
        self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]})
        self.assertEqual(self.school.subjects.count(), count)
        self.assertTrue(TeachingAssignment.objects.filter(pk=assignment.pk).exists())

    def test_existing_subjects_of_the_school_are_kept(self):
        SchoolSubject.objects.create(school=self.school, name="درس خود مدرسه")
        self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]})
        self.assertTrue(self.school.subjects.filter(name="درس خود مدرسه").exists())

    def test_no_major_chosen_adds_nothing(self):
        response = self.client.post(self.url, {"action": "official"}, follow=True)
        self.assertContains(response, "یک رشته را انتخاب کنید")
        self.assertFalse(self.school.subjects.exists())

    def test_major_without_a_ready_list_adds_nothing(self):
        self.client.post(self.url, {"action": "official", "majors": ["معماری"]})
        self.assertFalse(self.school.subjects.exists())

    def test_admin_enters_many_subjects_of_another_major_at_once(self):
        self.client.post(self.url, {"action": "add", "names": "نقشه‌کشی معماری\n\n  ترسیم فنی  \n", "grade": "11", "major": "معماری"})
        self.assertEqual(
            list(self.school.subjects.values_list("name", "grade", "major")),
            [("نقشه‌کشی معماری", "11", "معماری"), ("ترسیم فنی", "11", "معماری")],
        )

    def test_duplicates_are_skipped(self):
        SchoolSubject.objects.create(school=self.school, name="ریاضی")
        self.client.post(self.url, {"action": "add", "names": "ریاضی\nفیزیک"})
        self.assertEqual(self.school.subjects.count(), 2)

    def test_empty_list_is_refused(self):
        self.client.post(self.url, {"action": "add", "names": "  \n "})
        self.assertFalse(self.school.subjects.exists())

    def test_other_schools_are_untouched(self):
        other = School.objects.create(name="مدرسه دیگر")
        self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]})
        self.assertFalse(other.subjects.exists())

    def test_deputy_cannot_use_it(self):
        user = get_user_model().objects.create_user("deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=self.school)
        self.client.force_login(user)
        self.assertEqual(self.client.post(self.url, {"action": "official", "majors": [ACCOUNTING]}).status_code, 403)
        self.assertFalse(self.school.subjects.exists())


class FreeSupportCopyTests(TestCase):
    def test_home_and_support_say_data_entry_is_free(self):
        self.assertContains(self.client.get(reverse("dashboard")), "به‌صورت رایگان")
        self.assertContains(self.client.get(reverse("support")), "به‌صورت رایگان")


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class PlatformAlertTests(TestCase):
    def setUp(self):
        cache.clear()
        site = PlatformSettings.get()
        site.sms_gateway, site.sms_api_key = "kavenegar", "CENTRAL-KEY"
        site.save()
        patcher = patch("deputy.sms.deliver", return_value=("ref", None))
        self.deliver = patcher.start()
        self.addCleanup(patcher.stop)
        self.school = School.objects.create(name="مدرسه یک")
        self.deputy = get_user_model().objects.create_user("deputy", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)

    def sent(self):
        return [call.args[1:] for call in self.deliver.call_args_list]

    def test_default_alert_number(self):
        self.assertEqual(PlatformSettings.get().alert_mobile, "09116721342")

    def test_new_school_request_alerts_the_admin(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("school_registration"), signup_data())
        [(phone, text)] = self.sent()
        self.assertEqual(phone, "09116721342")
        self.assertIn("هنرستان تازه", text)
        entry = SMSLog.objects.get(kind="platform_alert")
        self.assertIsNone(entry.school)
        self.assertEqual(entry.status, "sent")

    def test_failed_signup_sends_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("school_registration"), signup_data(contact_mobile="1"))
        self.assertEqual(self.sent(), [])

    def test_subscription_payment_alerts_the_admin(self):
        self.client.force_login(self.deputy)
        plan = Plan.objects.get(duration_days=30)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("subscription"), {"plan": plan.pk, "reference": "1"})
        [(phone, text)] = self.sent()
        self.assertEqual(phone, "09116721342")
        self.assertIn("مدرسه یک", text)
        self.assertIn("۱٬۰۰۰٬۰۰۰", text)

    def test_sms_recharge_alerts_the_admin(self):
        self.client.force_login(self.deputy)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("sms_charge"), {"amount": "100000", "reference": "1"})
        [(_, text)] = self.sent()
        self.assertIn("شارژ پیامک", text)
        self.assertIn("۱۰۰٬۰۰۰", text)

    def test_support_alerts_once_until_the_admin_reads_it(self):
        self.client.force_login(self.deputy)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("support"), {"text": "اول"})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("support"), {"text": "دوم"})
        self.assertEqual(len(self.sent()), 1)
        admin = get_user_model().objects.create_superuser("root", "r@example.test", "SafePlatformPassword123!")
        thread = self.deputy.support_threads.get()
        self.client.force_login(admin)
        self.client.get(reverse("platform_support_thread", args=[thread.pk]))
        self.client.force_login(self.deputy)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("support"), {"text": "سوم"})
        self.assertEqual(len(self.sent()), 2)

    def test_guest_support_message_alerts_without_the_message_text(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("support"), {"guest_name": "آقای رضایی", "guest_mobile": "09123456789", "text": "متن خصوصی"})
        [(_, text)] = self.sent()
        self.assertIn("آقای رضایی", text)
        self.assertNotIn("متن خصوصی", text)

    def test_low_credit_alerts_at_most_once_a_day(self):
        with patch("deputy.sms.platform_credit_is_low", return_value=True):
            School.objects.filter(pk=self.school.pk).update(uses_platform_sms=True)
            self.school.refresh_from_db()
            with self.captureOnCommitCallbacks(execute=True):
                send_sms("09120000001", "پیام", "absent", school=self.school)
            with self.captureOnCommitCallbacks(execute=True):
                send_sms("09120000002", "پیام", "absent", school=self.school)
        alerts = SMSLog.objects.filter(kind="platform_alert")
        self.assertEqual(alerts.count(), 1)
        self.assertIn("اعتبار پنل پیامکی", alerts.get().message)

    def test_hourly_cap_protects_the_panel_credit(self):
        with self.captureOnCommitCallbacks(execute=True):
            for index in range(ALERTS_PER_HOUR + 5):
                alert_platform_admin(f"پیام {index}")
        self.assertEqual(len(self.sent()), ALERTS_PER_HOUR)

    def test_empty_number_turns_alerts_off(self):
        PlatformSettings.objects.update(alert_mobile="")
        with self.captureOnCommitCallbacks(execute=True):
            alert_platform_admin("پیام")
        self.assertEqual(self.sent(), [])

    def test_alert_does_not_touch_any_school_credit_or_log(self):
        with self.captureOnCommitCallbacks(execute=True):
            alert_platform_admin("پیام")
        self.school.refresh_from_db()
        self.assertEqual((self.school.sms_included_spent, self.school.sms_balance), (0, 0))
        self.assertFalse(SMSLog.objects.filter(school=self.school).exists())

    def test_failed_alert_does_not_break_the_request(self):
        self.deliver.return_value = ("", "خطای درگاه")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("school_registration"), signup_data())
        self.assertRedirects(response, reverse("school_registration_done"))
        self.assertEqual(SMSLog.objects.get(kind="platform_alert").status, "failed")

    def test_settings_page_changes_the_number_and_validates_it(self):
        site = PlatformSettings.get()
        admin = get_user_model().objects.create_superuser("root", "r@example.test", "SafePlatformPassword123!")
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("platform_settings")), 'name="alert_mobile"')
        data = {
            "trial_days": site.trial_days, "expiry_warning_days": site.expiry_warning_days, "payment_note": site.payment_note,
            "sms_monthly_included": site.sms_monthly_included, "sms_part_price": site.sms_part_price,
            "sms_charge_minimum": site.sms_charge_minimum, "support_phone": site.support_phone,
        }
        self.client.post(reverse("platform_settings"), {**data, "alert_mobile": "۰۹۱۲۰۰۰۰۰۰۱"})
        site.refresh_from_db()
        self.assertEqual(site.alert_mobile, "09120000001")
        self.client.post(reverse("platform_settings"), {**data, "alert_mobile": "123"})
        site.refresh_from_db()
        self.assertEqual(site.alert_mobile, "09120000001")
