from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import models


class Homework(models.Model):
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True, default='')
    subject = models.ForeignKey('academics.Subject', on_delete=models.CASCADE, related_name='homeworks')
    school_class = models.ForeignKey('academics.SchoolClass', on_delete=models.CASCADE, related_name='homeworks')
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='homeworks')
    created_at = models.DateTimeField(auto_now_add=True)
    due_date = models.DateField()

    def clean(self):
        if self.teacher_id and self.teacher.role != "teacher":
            raise ValidationError({"teacher": "فقط دبیر می‌تواند تکلیف ایجاد کند."})
        if self.school_class_id and self.subject_id and self.school_class.school_id != self.subject.school_id:
            raise ValidationError({"subject": "درس و کلاس باید متعلق به یک مدرسه باشند."})
        if self.teacher_id and self.school_class_id and self.subject_id:
            assigned = self.school_class.teaching_assignments.filter(
                teacher=self.teacher,
                subject=self.subject,
            ).exists()
            if not assigned:
                raise ValidationError("دبیر برای این درس و کلاس تخصیص تدریس ندارد.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class HomeworkSubmission(models.Model):
    STATUS_CHOICES = [
        ('pending', 'در انتظار'),
        ('submitted', 'تحویل داده شد'),
        ('late', 'تحویل با تأخیر'),
    ]
    homework = models.ForeignKey('homework.Homework', on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='homework_submissions')
    content = models.TextField(blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['homework', 'student'], name='unique_student_homework_submission')
        ]

    def clean(self):
        if self.student_id and self.student.role != "student":
            raise ValidationError({"student": "فقط دانش‌آموز می‌تواند تکلیف تحویل دهد."})
        if self.homework_id and self.student_id and not self.homework.school_class.enrollments.filter(
            student=self.student,
            school_year=self.homework.school_class.school_year,
        ).exists():
            raise ValidationError({"student": "دانش‌آموز در کلاس مربوط به این تکلیف ثبت‌نام نشده است."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
