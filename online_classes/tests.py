import base64
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from deputy.models import School, SchoolAccount
from online_billing.models import OnlineEntitlement

from . import rtc
from .models import Lesson, TeacherRoom


def claims(token):
    raw = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


@override_settings(LIVEKIT_URL="wss://rtc.example.test", LIVEKIT_API_KEY="test-key",
                   LIVEKIT_API_SECRET="test-secret-with-32-bytes-at-least")
class ClassroomTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="مدرسه یک")
        self.account = self._account("teacher", self.school)
        self.room = TeacherRoom.objects.create(teacher=self.account)
        self.entitlement = OnlineEntitlement.objects.create(
            school=self.school, access_until=timezone.now() + timedelta(days=1)
        )
        self.teacher = Client()
        self.teacher.force_login(self.account.user)
        self.student = Client()
        self.path = reverse("online_classes:api", kwargs={"slug": self.room.slug})
        for operation in ("create_room", "close_room", "moderate"):
            api_mock = patch(f"online_classes.rtc.{operation}")
            self.addCleanup(api_mock.stop)
            setattr(self, f"mock_{operation}", api_mock.start())

    def _account(self, name, school, role=SchoolAccount.TEACHER):
        user = get_user_model().objects.create_user(username=name)
        return SchoolAccount.objects.create(user=user, school=school, role=role)

    def _call(self, client, action, path=None, **payload):
        return client.post(path or self.path, {"action": action, **payload}, content_type="application/json")

    def _start(self):
        result = self._call(self.teacher, "start")
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["admission_code"]

    def _admit(self, client=None):
        result = self._call(client or self.student, "admit", name="دانش‌آموز الف", code=self._start())
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["identity"]

    def test_subscription_required_and_unauthenticated_or_deputy_cannot_start(self):
        self.assertEqual(self._call(self.student, "start").status_code, 403)
        deputy = Client()
        deputy.force_login(self._account("deputy", self.school, SchoolAccount.DEPUTY).user)
        self.assertEqual(self._call(deputy, "start").status_code, 403)
        self.entitlement.delete()
        self.assertEqual(self._call(self.teacher, "start").status_code, 403)
        self.assertFalse(Lesson.objects.exists())
        self.mock_create_room.assert_not_called()

    def test_browser_session_room_and_lesson_scoped(self):
        code = self._start()
        self.assertEqual(self._call(self.student, "token").status_code, 403)
        self.assertEqual(self._call(self.student, "admit", name="نام", code="wrong").status_code, 403)
        self._admit()
        self.assertEqual(self._call(Client(), "token").status_code, 403)
        self.assertEqual(self._call(self.teacher, "end").status_code, 200)
        next_code = self._start()
        self.assertNotEqual(code, next_code)
        self.assertEqual(self._call(self.student, "token").status_code, 403)
        self.assertEqual(self._call(self.student, "admit", name="نام", code=code).status_code, 403)

    def test_student_raise_and_owner_grant_revoke_only_for_room(self):
        identity = self._admit()
        result = self._call(self.student, "hand", raised=True)
        self.assertTrue(result.json()["hand_raised"])
        self.assertTrue(self._call(self.teacher, "state").json()["participants"][0]["hand_raised"])
        self.assertEqual(self._call(self.student, "moderate", participant=identity, camera=True, microphone=True).status_code, 403)
        other_school = School.objects.create(name="مدرسه دو")
        non_owner = Client()
        non_owner.force_login(self._account("other-teacher", other_school).user)
        self.assertEqual(self._call(non_owner, "moderate", participant=identity, camera=True, microphone=True).status_code, 403)
        # Even a valid owner cannot moderate a real participant belonging to a different lesson.
        another_room = TeacherRoom.objects.create(teacher=self._account("alternate-teacher", self.school))
        alternate = Client()
        alternate.force_login(another_room.teacher.user)
        alternate_path = reverse("online_classes:api", kwargs={"slug": another_room.slug})
        self.assertEqual(self._call(alternate, "start", path=alternate_path).status_code, 200)
        self.assertEqual(self._call(alternate, "moderate", path=alternate_path, participant=identity,
                                    camera=True, microphone=True).status_code, 404)
        self.mock_moderate.assert_not_called()
        self.assertEqual(self._call(self.teacher, "moderate", participant=identity,
                                    microphone=True, camera=False).status_code, 200)
        first_lesson = self.room.lessons.get()
        self.mock_moderate.assert_called_once_with(first_lesson, identity, True, False)
        state = self._call(self.student, "state").json()
        self.assertFalse(state["hand_raised"])
        self.assertTrue(state["microphone"])
        self.assertFalse(state["camera"])
        self.assertEqual(self._call(self.student, "sync").status_code, 200)
        self.mock_moderate.assert_called_with(first_lesson, identity, True, False)
        self.assertEqual(self._call(self.teacher, "moderate", participant=identity,
                                    microphone=False, camera=False).status_code, 200)
        self.mock_moderate.assert_called_with(first_lesson, identity, False, False)
        self.assertFalse(self._call(self.student, "state").json()["microphone"])

    def test_livekit_jwt_is_room_scoped_short_lived_and_has_no_admin_rights(self):
        identity = self._admit()
        self._call(self.teacher, "moderate", participant=identity, microphone=True, camera=True)
        for client, can_publish in ((self.teacher, True), (self.student, False)):
            result = self._call(client, "token").json()
            token_claims = claims(result["token"])
            video = token_claims["video"]
            self.assertTrue(video["roomJoin"])
            self.assertEqual(video["room"], self.room.lessons.get().rtc_name)
            self.assertEqual(video["canPublish"], can_publish)
            self.assertFalse(video["canPublishData"])
            self.assertFalse(video.get("roomAdmin"))
            self.assertFalse(video.get("roomRecord"))
            self.assertEqual(set(video.get("canPublishSources") or []),
                             {"microphone", "camera"} if can_publish else set())
            self.assertLessEqual(token_claims["exp"] - token_claims["nbf"], 90)
            self.assertNotIn("test-secret", result["token"])
        guest_state = self._call(Client(), "state").json()
        self.assertNotIn("admission_code", guest_state)
        self.assertFalse(guest_state["participants"])

    def test_expiry_and_cleanup_disconnect_class(self):
        self.entitlement.access_until = timezone.now() + timedelta(seconds=35)
        self.entitlement.save()
        self._admit()
        lesson = self.room.lessons.get()
        self.assertEqual(lesson.ends_at, self.entitlement.access_until)
        self.assertLessEqual(self._call(self.student, "token").json()["token_ttl"], 35)
        self.account.is_active = False
        self.account.save()
        call_command("cleanup_online_classes")
        self.mock_close_room.assert_called_once_with(lesson)
        lesson.refresh_from_db()
        self.assertTrue(lesson.rtc_closed)
        self.assertIsNotNone(lesson.closed_at)
        self.assertFalse(lesson.participants.exists())
        self.assertEqual(self._call(self.student, "token").status_code, 403)

    def test_end_closes_application_when_livekit_configuration_disappears(self):
        self._start()
        with override_settings(LIVEKIT_URL="", LIVEKIT_API_KEY="", LIVEKIT_API_SECRET=""):
            response = self._call(self.teacher, "end")
        self.assertEqual(response.status_code, 503)
        lesson = self.room.lessons.get()
        self.assertIsNotNone(lesson.closed_at)
        self.assertFalse(lesson.rtc_closed)
        self.mock_close_room.assert_not_called()
        self.assertEqual(self._call(self.teacher, "state").json()["active"], False)
        call_command("cleanup_online_classes")
        self.assertTrue(self.room.lessons.get().rtc_closed)

    def test_teacher_can_end_after_online_access_expires(self):
        self._start()
        self.entitlement.access_until = timezone.now() - timedelta(seconds=1)
        self.entitlement.save(update_fields=["access_until"])
        response = self._call(self.teacher, "end")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(self.room.lessons.get().closed_at)

    def test_close_failure_disables_application_then_cleanup_retries(self):
        self._admit()
        self.mock_close_room.side_effect = rtc.RTCError
        self.assertEqual(self._call(self.teacher, "end").status_code, 503)
        self.assertEqual(self._call(self.student, "token").status_code, 409)
        self.assertFalse(self.room.lessons.get().rtc_closed)
        self.mock_close_room.side_effect = None
        call_command("cleanup_online_classes")
        self.assertTrue(self.room.lessons.get().rtc_closed)

    @override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_teacher_page_has_stable_link_but_join_never_discloses_code(self):
        code = self._start()
        teacher_path = reverse("online_classes:teacher")
        join_path = reverse("online_classes:join", kwargs={"slug": self.room.slug})
        page = self.teacher.get(teacher_path)
        self.assertContains(page, join_path)
        self.assertContains(page, code)
        guest_page = self.student.get(join_path)
        self.assertNotContains(guest_page, code)
        self.assertIn("no-store", guest_page.headers["Cache-Control"])
        self.assertIn("csrftoken", guest_page.cookies)
        self._call(self.teacher, "end")
        self.assertContains(self.teacher.get(teacher_path), join_path)

    def test_malformed_action_and_payload_rejected(self):
        self.assertEqual(self._call(self.student, ["state"]).status_code, 400)
        self.assertEqual(self.student.post(self.path, "x" * 4097,
                                           content_type="application/json").status_code, 413)

    def test_transfer_invalidates_old_school_session(self):
        self._admit()
        other_school = School.objects.create(name="مدرسهٔ تازه")
        OnlineEntitlement.objects.create(school=other_school, access_until=timezone.now() + timedelta(days=1))
        self.account.school = other_school
        self.account.save()
        self.assertEqual(self._call(self.student, "token").status_code, 409)
        self.mock_close_room.assert_called_once()
        self.assertEqual(self._call(self.teacher, "start").status_code, 200)
        self.assertEqual(self.room.lessons.get(closed_at__isnull=True).school, other_school)

    def test_mutations_require_csrf_and_no_cache(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.account.user)
        self.assertEqual(self._call(client, "start").status_code, 403)
        state = self._call(self.teacher, "state")
        self.assertIn("no-store", state.headers["Cache-Control"])


@override_settings(LIVEKIT_URL="wss://rtc.example.test", LIVEKIT_API_KEY="test-key",
                   LIVEKIT_API_SECRET="test-secret-with-32-bytes-at-least")
class RTCAdapterTests(TestCase):
    def test_only_chosen_sources_reach_livekit(self):
        from livekit import api

        lesson = Lesson()
        with patch("online_classes.rtc._room_call") as mock:
            rtc.moderate(lesson, "student-test", True, False)
            args, kwargs = mock.await_args
            self.assertEqual(args[0], "update_participant")
            self.assertEqual(list(args[1].permission.can_publish_sources), [api.TrackSource.MICROPHONE])
            self.assertFalse(args[1].permission.can_publish_data)
            self.assertTrue(kwargs["ignore_absent"])
            rtc.moderate(lesson, "student-test", False, True)
            self.assertEqual(list(mock.await_args.args[1].permission.can_publish_sources), [api.TrackSource.CAMERA])
            rtc.moderate(lesson, "student-test", False, False)
            self.assertFalse(mock.await_args.args[1].permission.can_publish)
