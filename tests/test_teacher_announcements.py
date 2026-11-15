from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from deputy.models import Announcement, School, SchoolAccount, SMSLog

PASSWORD = "SafeSchoolPassword123!"


@override_settings(SMS_PROVIDER="mock", SMS_API_KEY="", SMS_LINE_NUMBER="")
class TeacherAnnouncementTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه یک")
        self.other_school = School.objects.create(name="مدرسه دو")
        self.deputy = self.account("deputy", self.school, SchoolAccount.DEPUTY, mobile="09120000099")
        self.bazyar = self.account("bazyar", self.school, SchoolAccount.TEACHER, "مریم", "بازیار", "09120000001")
        self.ahmadi = self.account("ahmadi", self.school, SchoolAccount.TEACHER, "رضا", "احمدی", "09120000002")
        self.no_number = self.account("karimi", self.school, SchoolAccount.TEACHER, "سارا", "کریمی")
        self.retired = self.account("old", self.school, SchoolAccount.TEACHER, "علی", "نوری", "09120000004")
        self.retired.is_active = False
        self.retired.save()
        self.outsider = self.account("outsider", self.other_school, SchoolAccount.TEACHER, mobile="09120000005")
        self.client.force_login(self.deputy.user)

    def account(self, username, school, role, first="", last="", mobile=""):
        user = get_user_model().objects.create_user(username=username, password=PASSWORD, first_name=first, last_name=last)
        return SchoolAccount.objects.create(user=user, school=school, role=role, mobile=mobile)

    def send(self, **data):
        return self.client.post(reverse("sms_teacher_announcement"), {"text": "جلسهٔ شورا پنجشنبه ساعت ۱۰", **data})

    def test_sms_panel_lists_teachers_with_their_numbers(self):
        page = self.client.get(reverse("sms"))
        self.assertContains(page, "اطلاع‌رسانی دبیران")
        self.assertContains(page, 'name="mobile_%d" value="09120000001"' % self.bazyar.pk)
        self.assertContains(page, "سارا کریمی")
        self.assertNotContains(page, "mobile_%d" % self.outsider.pk)
        self.assertNotContains(page, "mobile_%d" % self.deputy.pk)

    def test_save_numbers(self):
        response = self.client.post(reverse("sms_teacher_mobiles"), {
            f"mobile_{self.no_number.pk}": "۰۹۱۲ ۳۴۵ ۶۷۸۹",
            f"mobile_{self.bazyar.pk}": "",
            f"mobile_{self.ahmadi.pk}": "12345",
            f"mobile_{self.outsider.pk}": "09129999999",
        })
        self.assertRedirects(response, reverse("sms") + "#teachers", fetch_redirect_response=False)
        for account in (self.no_number, self.bazyar, self.ahmadi, self.outsider):
            account.refresh_from_db()
        self.assertEqual(self.no_number.mobile, "09123456789")
        self.assertEqual(self.bazyar.mobile, "")
        self.assertEqual(self.ahmadi.mobile, "09120000002")  # a wrong number keeps the old one
        self.assertEqual(self.outsider.mobile, "09120000005")

    def test_send_to_all_active_teachers_with_a_number(self):
        response = self.send(send_to_all="on")

        announcement = Announcement.objects.get()
        self.assertRedirects(response, f"{reverse('sms')}?send={announcement.pk}#teachers", fetch_redirect_response=False)
        self.assertEqual((announcement.audience, announcement.recipients), (Announcement.TEACHERS, 2))
        logs = SMSLog.objects.filter(announcement=announcement)
        self.assertEqual(
            sorted(logs.values_list("phone", "school_account", "kind", "status")),
            [("09120000001", self.bazyar.pk, "teacher_announcement", "queued"),
             ("09120000002", self.ahmadi.pk, "teacher_announcement", "queued")],
        )
        progress = self.client.post(reverse("announcement_send", args=[announcement.pk])).json()
        self.assertTrue(progress["finished"])
        self.assertEqual(set(logs.values_list("status", flat=True)), {"simulated"})

    def test_send_to_chosen_teachers(self):
        self.send(teachers=[self.ahmadi.pk])
        announcement = Announcement.objects.get()
        self.assertEqual(list(announcement.teachers.all()), [self.ahmadi])
        self.assertEqual(list(SMSLog.objects.values_list("phone", flat=True)), ["09120000002"])

    def test_teachers_sharing_a_number_get_one_text(self):
        self.ahmadi.mobile = self.bazyar.mobile
        self.ahmadi.save()
        self.send(send_to_all="on")
        self.assertEqual(SMSLog.objects.count(), 1)

    def test_recipients_are_required_and_limited_to_the_school(self):
        for data in ({}, {"teachers": [self.outsider.pk]}, {"teachers": [self.no_number.pk]}, {"teachers": [self.retired.pk]}):
            with self.subTest(data=data):
                self.assertEqual(self.send(**data).status_code, 200)
        self.assertFalse(Announcement.objects.exists())
        self.assertFalse(SMSLog.objects.exists())

    def test_parent_announcements_page_does_not_list_teacher_messages(self):
        self.send(send_to_all="on")
        self.assertEqual(self.client.get(reverse("announcements")).context["history"], [])
        self.assertEqual(len(self.client.get(reverse("sms")).context["teacher_history"]), 1)

    def test_teachers_cannot_send(self):
        self.client.force_login(self.bazyar.user)
        self.assertEqual(self.send(send_to_all="on").status_code, 403)
        self.assertEqual(self.client.post(reverse("sms_teacher_mobiles"), {f"mobile_{self.bazyar.pk}": "09121111111"}).status_code, 403)
        self.assertFalse(Announcement.objects.exists())
