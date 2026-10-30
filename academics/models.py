from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class School(models.Model):
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=50, unique=True)
    address = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class SchoolYear(models.Model):
    school = models.ForeignKey('academics.School', on_delete=models.CASCADE, related_name='school_years')
    name = models.CharField(max_length=50)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["school", "name"], name="unique_school_year_name")
        ]

    def clean(self):
        if self.start_date and self.end_date and self.start_date >= self.end_date:
            raise ValidationError({"end_date": "پایان سال تحصیلی باید بعد از شروع آن باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.school.name} - {self.name}"


class SchoolClass(models.Model):
    school = models.ForeignKey('academics.School', on_delete=models.CASCADE, related_name='classes')
    school_year = models.ForeignKey('academics.SchoolYear', on_delete=models.CASCADE, related_name='classes')
    name = models.CharField(max_length=80)
    grade_level = models.CharField(max_length=20, blank=True, default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['school', 'school_year', 'name'], name='unique_class_name')
        ]

    def clean(self):
        if self.school_id and self.school_year_id and self.school_year.school_id != self.school_id:
            raise ValidationError({"school_year": "سال تحصیلی باید متعلق به مدرسه انتخاب‌شده باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Subject(models.Model):
    school = models.ForeignKey('academics.School', on_delete=models.CASCADE, related_name='subjects')
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=20, unique=True)

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='enrollments')
    school_class = models.ForeignKey('academics.SchoolClass', on_delete=models.CASCADE, related_name='enrollments')
    school_year = models.ForeignKey('academics.SchoolYear', on_delete=models.CASCADE, related_name='enrollments')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'school_year'], name='unique_student_per_school_year'),
        ]

    def clean(self):
        if self.student_id and self.student.role != "student":
            raise ValidationError({"student": "فقط حساب دانش‌آموز را می‌توان در کلاس ثبت‌نام کرد."})
        if self.school_class_id and self.school_year_id:
            if self.school_class.school_year_id != self.school_year_id:
                raise ValidationError({"school_year": "سال تحصیلی باید با سال تحصیلی کلاس یکسان باشد."})
            if self.student.school_id and self.student.school_id != self.school_class.school_id:
                raise ValidationError({"student": "دانش‌آموز و کلاس باید متعلق به یک مدرسه باشند."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.get_full_name() or self.student.username} -> {self.school_class.name}"


class TeachingAssignment(models.Model):
    DAY_CHOICES = [
        ('sat', 'شنبه'),
        ('sun', 'یکشنبه'),
        ('mon', 'دوشنبه'),
        ('tue', 'سه‌شنبه'),
        ('wed', 'چهارشنبه'),
        ('thu', 'پنج‌شنبه'),
    ]
    school = models.ForeignKey('academics.School', on_delete=models.CASCADE, related_name='teaching_assignments')
    school_year = models.ForeignKey('academics.SchoolYear', on_delete=models.CASCADE, related_name='teaching_assignments')
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='teaching_assignments')
    subject = models.ForeignKey('academics.Subject', on_delete=models.CASCADE, related_name='teaching_assignments')
    school_class = models.ForeignKey('academics.SchoolClass', on_delete=models.CASCADE, related_name='teaching_assignments')
    day_of_week = models.CharField(max_length=8, choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    notes = models.TextField(blank=True, default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['teacher', 'subject', 'school_class', 'school_year', 'day_of_week', 'start_time'], name='unique_teaching_assignment'),
            models.CheckConstraint(condition=models.Q(start_time__lt=models.F('end_time')), name='assignment_time_order')
        ]

    def clean(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError('زمان پایان باید بعد از زمان شروع باشد.')
        if self.school_year_id and self.school_class_id and self.school_class.school_year_id != self.school_year_id:
            raise ValidationError({"school_class": "کلاس باید متعلق به سال تحصیلی انتخاب‌شده باشد."})
        if self.school_id and self.school_class_id and self.school_class.school_id != self.school_id:
            raise ValidationError({"school_class": "کلاس باید متعلق به مدرسه انتخاب‌شده باشد."})
        if self.school_id and self.subject_id and self.subject.school_id != self.school_id:
            raise ValidationError({"subject": "درس باید متعلق به مدرسه انتخاب‌شده باشد."})
        if self.school_id and self.teacher_id and self.teacher.school_id != self.school_id:
            raise ValidationError({"teacher": "دبیر باید متعلق به مدرسه انتخاب‌شده باشد."})
        if self.teacher_id and (self.teacher.role != "teacher" or not self.teacher.is_active):
            raise ValidationError({"teacher": "فقط دبیر فعال می‌تواند تخصیص بگیرد."})
        overlapping = TeachingAssignment.objects.filter(
            teacher=self.teacher,
            day_of_week=self.day_of_week,
            school_year=self.school_year,
        ).exclude(pk=self.pk)
        for assignment in overlapping:
            if not (self.end_time <= assignment.start_time or assignment.end_time <= self.start_time):
                raise ValidationError('تداخل زمانی با یک تخصیص دیگر برای این دبیر وجود دارد.')
        class_overlapping = TeachingAssignment.objects.filter(
            school_class=self.school_class,
            day_of_week=self.day_of_week,
            school_year=self.school_year,
        ).exclude(pk=self.pk)
        for assignment in class_overlapping:
            if not (self.end_time <= assignment.start_time or assignment.end_time <= self.start_time):
                raise ValidationError("تداخل زمانی با برنامه همین کلاس وجود دارد.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.teacher.get_full_name() or self.teacher.username} / {self.subject.name} / {self.school_class.name}"


class TimetableEntry(models.Model):
    assignment = models.ForeignKey('academics.TeachingAssignment', on_delete=models.CASCADE, related_name='timetable_entries')
    room = models.CharField(max_length=80, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"برنامه: {self.assignment}"


class LessonSession(models.Model):
    school = models.ForeignKey('academics.School', on_delete=models.CASCADE, related_name='lesson_sessions')
    school_class = models.ForeignKey('academics.SchoolClass', on_delete=models.CASCADE, related_name='lesson_sessions')
    subject = models.ForeignKey('academics.Subject', on_delete=models.CASCADE, related_name='lesson_sessions')
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lesson_sessions')
    session_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='created_sessions', limit_choices_to={'role': 'teacher'})

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(start_time__lt=models.F('end_time')), name='session_time_order'),
            models.UniqueConstraint(
                fields=["teacher", "school_class", "subject", "session_date", "start_time"],
                name="unique_lesson_session",
            ),
        ]

    def clean(self):
        if self.teacher_id and self.teacher.role != "teacher":
            raise ValidationError({"teacher": "جلسه باید به دبیر اختصاص داده شود."})
        if self.school_class_id and self.school_id and self.school_class.school_id != self.school_id:
            raise ValidationError({"school_class": "کلاس انتخاب‌شده متعلق به این مدرسه نیست."})
        if self.school_id and self.teacher_id and self.subject_id and self.school_class_id:
            assignment = TeachingAssignment.objects.filter(
                school_id=self.school_id,
                teacher_id=self.teacher_id,
                subject_id=self.subject_id,
                school_class_id=self.school_class_id,
            ).first()
            if assignment is None:
                raise ValidationError("برای این دبیر، درس و کلاس تخصیص تدریس وجود ندارد.")
            if self.session_date and not (
                assignment.school_year.start_date
                <= self.session_date
                <= assignment.school_year.end_date
            ):
                raise ValidationError({"session_date": "تاریخ جلسه باید در بازه سال تحصیلی باشد."})
            if self.start_time != assignment.start_time or self.end_time != assignment.end_time:
                raise ValidationError("زمان جلسه باید با زمان تخصیص تدریس یکسان باشد.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.subject.name} - {self.school_class.name} - {self.session_date}"
