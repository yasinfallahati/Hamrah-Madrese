from uuid import uuid4

from django.db import models
from django.db.models import Q


class TeacherRoom(models.Model):
    teacher = models.OneToOneField("deputy.SchoolAccount", on_delete=models.CASCADE)
    slug = models.UUIDField(default=uuid4, unique=True, editable=False)


class Lesson(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    room = models.ForeignKey(TeacherRoom, on_delete=models.CASCADE, related_name="lessons")
    school = models.ForeignKey("deputy.School", on_delete=models.CASCADE)
    started_at = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField(db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # True only when the RTC server has removed the associated room.
    rtc_closed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("room",), condition=Q(closed_at__isnull=True), name="oc_one_open_lesson"
            )
        ]

    @property
    def rtc_name(self):
        return f"school-class-{self.id.hex}"


class ClassParticipant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="participants")
    display_name = models.CharField(max_length=60)
    joined_at = models.DateTimeField(auto_now_add=True)
    hand_raised = models.BooleanField(default=False)
    microphone = models.BooleanField(default=False)
    camera = models.BooleanField(default=False)

    @property
    def identity(self):
        return f"student-{self.id.hex}"
