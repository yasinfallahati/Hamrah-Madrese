from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from deputy.models import Announcement, Attendance, School, SchoolAccount, SchoolClass, Student
from .models import AbsenceExplanation, GuardianLink, Invitation


class ParentPortalTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه یک")
        other = School.objects.create(name="مدرسه دو")
        self.cls = SchoolClass.objects.create(school=self.school, name="الف")
        self.alternate = SchoolClass.objects.create(school=self.school, name="ب")
        foreign = SchoolClass.objects.create(school=other, name="خارجی")
        self.student = Student.objects.create(school=self.school, school_class=self.cls, first_name="آزمایشی")
        self.other = Student.objects.create(school=other, school_class=foreign, first_name="غیرمجاز")
        self.staff = get_user_model().objects.create_user("test-deputy", password="NotARealPassword-678")
        SchoolAccount.objects.create(user=self.staff, school=self.school)
        self.guardian = get_user_model().objects.create_user("test-guardian", password="NotARealPassword-678")
        self.link = GuardianLink.objects.create(guardian=self.guardian, student=self.student)
        self.url = reverse("parent_portal:school")
        self.child_url = reverse("parent_portal:child", args=[self.link.pk])

    def invite(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.url, {"action": "invite", "id": self.student.pk})
        self.assertEqual(response.status_code, 200)
        result = urlsplit(response.context["invite_url"]).path
        self.client.logout()
        return result

    def test_scoped_invite_uses_hashed_one_time_token_and_chosen_password(self):
        url = self.invite()
        self.assertNotEqual(url.split("/")[-2], Invitation.objects.get().token_digest)
        data = {"username": "new-guardian", "password1": "PrivateSamplePass-A31!", "password2": "PrivateSamplePass-A31!"}
        self.assertRedirects(self.client.post(url, data), reverse("parent_portal:login"))
        self.assertEqual(self.client.post(url, {**data, "username": "other-guardian"}).status_code, 404)
        user = get_user_model().objects.get(username="new-guardian")
        self.assertTrue(user.check_password(data["password1"]))
        self.assertEqual(user.guardian_links.get().student, self.student)
        self.assertRedirects(self.client.post(reverse("parent_portal:login"), {
            "username": data["username"], "password": data["password1"],
        }), reverse("parent_portal:home"))

    def test_expired_invitation_rejected_and_foreign_student_not_invitable(self):
        url = self.invite()
        Invitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url, {"action": "invite", "id": self.other.pk}).status_code, 404)
        self.assertEqual(Invitation.objects.count(), 1)

    def test_scoped_attendance_and_announcements_and_explanation(self):
        today = timezone.localdate()
        absence = Attendance.objects.create(student=self.student, school=self.school, status=Attendance.ABSENT, date=today)
        hidden = Attendance.objects.create(student=self.other, school=self.other.school, status=Attendance.ABSENT, date=today)
        Attendance.objects.create(student=self.student, school=self.school, status=Attendance.LATE,
                                  approved=False, date=today - timedelta(days=1))
        Announcement.objects.create(school=self.school, text="family-visible", recipients=1)
        Announcement.objects.create(school=self.school, text="teachers-only", audience=Announcement.TEACHERS, recipients=1)
        Announcement.objects.create(school=self.other.school, text="foreign-school", recipients=1)
        Announcement.objects.create(school=self.school, text="not-published")
        Announcement.objects.create(school=self.school, text="other-class", recipients=1).classes.add(self.alternate)
        self.client.force_login(self.guardian)
        response = self.client.get(self.child_url)
        self.assertContains(response, "family-visible")
        for string in ["teachers-only", "foreign-school", "other-class", "not-published", "تأخیر ·"]:
            self.assertNotContains(response, string)
        for record, expected in [(hidden, 404), (absence, 302), (absence, 302)]:
            self.assertEqual(self.client.post(reverse("parent_portal:explain", args=[self.link.pk, record.pk]),
                                              {"reason": "مراجعهٔ پزشکی"}).status_code, expected)
        self.assertEqual(AbsenceExplanation.objects.count(), 1)
        absence.refresh_from_db()
        self.assertEqual(absence.status, Attendance.ABSENT)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(self.url), "مراجعهٔ پزشکی")
        self.assertEqual(self.client.post(self.url, {"action": "review", "id": AbsenceExplanation.objects.get().pk}).status_code, 302)

    def test_revocation_disconnects_existing_session_from_child(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url, {"action": "revoke", "id": self.link.pk}).status_code, 302)
        self.client.force_login(self.guardian)
        self.assertEqual(self.client.get(self.child_url).status_code, 404)

    def test_scoped_deputy_needs_the_explicit_parent_portal_feature(self):
        account = self.staff.school_account
        account.feature_flags = ["attendance"]
        account.save(update_fields=["feature_flags"])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"action": "invite", "id": self.student.pk}).status_code, 403)
        self.assertFalse(Invitation.objects.exists())
        account.feature_flags = ["parent_portal"]
        account.save(update_fields=["feature_flags"])
        self.assertEqual(self.client.get(self.url).status_code, 200)
