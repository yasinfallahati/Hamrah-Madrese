from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class GradeAssessment(models.Model):
    ASSESSMENT_CHOICES = [
        ('exam', 'امتحان'),
        ('quiz', 'کوئیز'),
        ('homework', 'تکلیف'),
    ]
    title = models.CharField(max_length=150)
    subject = models.ForeignKey('academics.Subject', on_delete=models.CASCADE, related_name='assessments')
    school_class = models.ForeignKey('academics.SchoolClass', on_delete=models.CASCADE, related_name='assessments')
    assessment_type = models.CharField(max_length=20, choices=ASSESSMENT_CHOICES)
    assessment_date = models.DateField()
    max_score = models.PositiveIntegerField(default=20)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_assessments')

    def clean(self):
        if self.max_score is not None and self.max_score <= 0:
            raise ValidationError({"max_score": "حداکثر نمره باید بزرگ‌تر از صفر باشد."})
        if self.subject_id and self.school_class_id and self.subject.school_id != self.school_class.school_id:
            raise ValidationError({"subject": "درس و کلاس باید متعلق به یک مدرسه باشند."})
        if self.created_by_id and self.created_by.role == "teacher":
            assigned = self.school_class_id and self.subject_id and self.school_class.teaching_assignments.filter(
                teacher=self.created_by,
                subject=self.subject,
            ).exists()
            if not assigned:
                raise ValidationError("دبیر برای این درس و کلاس تخصیص ندارد.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} - {self.subject.name}"


class Grade(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='grades')
    assessment = models.ForeignKey('gradebook.GradeAssessment', on_delete=models.CASCADE, related_name='grades')
    score = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'assessment'], name='unique_student_grade_per_assessment')
        ]

    def clean(self):
        if self.score < 0 or self.score > self.assessment.max_score:
            raise ValidationError('نمره باید در محدوده مجاز باشد.')
        enrolled = self.assessment.school_class.enrollments.filter(
            student=self.student,
            school_year=self.assessment.school_class.school_year,
        ).exists()
        if not enrolled:
            raise ValidationError({"student": "این دانش‌آموز در کلاس ارزیابی ثبت‌نام نشده است."})
        if getattr(self.student, "role", None) != "student":
            raise ValidationError({"student": "فقط برای حساب دانش‌آموز می‌توان نمره ثبت کرد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.get_full_name() or self.student.username}: {self.score}"
