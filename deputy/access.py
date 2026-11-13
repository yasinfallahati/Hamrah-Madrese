"""When a teacher may open a class: during the teacher's own bell with it, or with the deputy's one-hour grant."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from .models import AccessRequest, TimetableSlot, weekday_index

# A few minutes after the bell to finish the sheet.
LESSON_GRACE = timedelta(minutes=10)
GRANT_LENGTH = timedelta(hours=1)


@dataclass
class ClassAccess:
    klass: object
    allowed: bool
    reason: str = ""  # "open" (no timetable yet), "lesson" or "grant"
    until: datetime | None = None
    pending: bool = False


def class_access(account, klass, day=None):
    """Whether this teacher may see and change this class now; with a lesson, only for today."""
    now = timezone.localtime()
    day = day or now.date()
    if not TimetableSlot.objects.filter(school_class__school_id=account.school_id).exists():
        return ClassAccess(klass, True, "open")
    grant = AccessRequest.objects.filter(
        teacher=account, school_class=klass, status=AccessRequest.APPROVED, expires_at__gt=now,
    ).order_by("-expires_at").first()
    if grant:
        return ClassAccess(klass, True, "grant", timezone.localtime(grant.expires_at))
    if day == now.date():
        slots = TimetableSlot.objects.filter(
            teacher=account, school_class=klass, weekday=weekday_index(day),
        ).select_related("bell")
        for slot in slots:
            start = timezone.make_aware(datetime.combine(day, slot.bell.start_time))
            end = timezone.make_aware(datetime.combine(day, slot.bell.end_time)) + LESSON_GRACE
            if start <= now <= end:
                return ClassAccess(klass, True, "lesson", end)
    pending = AccessRequest.objects.filter(teacher=account, school_class=klass, status=AccessRequest.PENDING).exists()
    return ClassAccess(klass, False, pending=pending)
