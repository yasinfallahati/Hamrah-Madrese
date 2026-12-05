import base64
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from deputy.models import SchoolAccount
from online_billing.services import has_online_access, online_access_until

from . import rtc
from .models import ClassParticipant, Lesson, TeacherRoom

MAX_STUDENTS = 80
DURATION = timedelta(hours=2)
TOKEN_TTL = 90


def teacher_allowed(teacher):
    return (
        teacher.role == SchoolAccount.TEACHER
        and teacher.is_active
        and teacher.user.is_active
        and has_online_access(teacher.school)
    )


def admission_code(lesson):
    # 96 unpredictable bits keyed by the deployment's private signing key.
    # Only the verified teacher gets this value; it never appears in a URL or log.
    mac = salted_hmac("online-classes.admission.v1", lesson.id.hex, algorithm="sha256").digest()[:12]
    return base64.urlsafe_b64encode(mac).decode("ascii")


def close_lesson(lesson):
    """Prevent issuing new tokens even if the upstream removal requires retry."""
    if not lesson.closed_at:
        lesson.closed_at = timezone.now()
        lesson.save(update_fields=["closed_at"])
        # No class roster or attendance record is needed after the classroom closes.
        ClassParticipant.objects.filter(lesson=lesson).delete()
    if not lesson.rtc_closed:
        if not rtc.configured():
            return False
        try:
            rtc.close_room(lesson)
        except rtc.RTCError:
            return False
        lesson.rtc_closed = True
        lesson.save(update_fields=["rtc_closed"])
    return True


def access_deadline(now, teacher):
    school = teacher.school
    paid = online_access_until(school)
    if paid is None:
        return now
    deadline = min(paid, now + DURATION)
    if school.access_until:
        deadline = min(deadline, timezone.make_aware(
            datetime.combine(school.access_until + timedelta(days=1), time.min)
        ))
    return deadline


def is_current(lesson, teacher, allowed, now):
    return (
        allowed and lesson.closed_at is None and lesson.school_id == teacher.school_id and lesson.ends_at > now
    )


def cleanup_lessons():
    """Disconnect rooms whose lesson, account, or entitlement has ended; retry failed deletions."""
    open_lesson_ids = Lesson.objects.filter(rtc_closed=False).values_list("room_id", "pk")
    for room_id, lesson_id in open_lesson_ids.iterator():
        with transaction.atomic():
            if TeacherRoom.objects.select_for_update().filter(pk=room_id).first() is None:
                continue
            lesson = Lesson.objects.select_related(
                "room__teacher__school", "room__teacher__user"
            ).filter(pk=lesson_id, rtc_closed=False).first()
            if lesson:
                teacher = lesson.room.teacher
                if not is_current(lesson, teacher, teacher_allowed(teacher), timezone.now()):
                    close_lesson(lesson)
