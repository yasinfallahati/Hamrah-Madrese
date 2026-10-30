from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Attendance(models.Model):
    STATUS_PRESENT = 'present'
    STATUS_ABSENT = 'absent'
    STATUS_LATE = 'late'
    STATUS_CHOICES = [
        (STATUS_PRESENT, 'حاضر'),
        (STATUS_ABSENT, 'غایب'),
        (STATUS_LATE, 'تأخیر'),
    ]

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='attendance_records')
    lesson_session = models.ForeignKey('academics.LessonSession', on_delete=models.CASCADE, related_name='attendance_records')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    recorded_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='attendance_updates')
    notes = models.TextField(blank=True, default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'lesson_session'], name='unique_student_attendance_per_session')
        ]

    def clean(self):
        if self.student_id and self.student.role != "student":
            raise ValidationError({"student": "فقط دانش‌آموز می‌تواند رکورد حضور داشته باشد."})
        if self.lesson_session_id:
            if not self.lesson_session.school_class.enrollments.filter(
                student_id=self.student_id,
                school_year=self.lesson_session.school_class.school_year,
            ).exists():
                raise ValidationError({"student": "دانش‌آموز در این کلاس ثبت‌نام نشده است."})
            if self.recorded_by_id and (
                self.recorded_by.role != "teacher"
                or self.recorded_by_id != self.lesson_session.teacher_id
            ):
                raise ValidationError({"recorded_by": "این دبیر مجاز به ثبت حضور این جلسه نیست."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.get_full_name() or self.student.username} / {self.lesson_session} / {self.status}"
