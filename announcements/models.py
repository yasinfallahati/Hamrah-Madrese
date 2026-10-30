from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Announcement(models.Model):
    school = models.ForeignKey(
        "academics.School",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="announcements",
    )
    TARGET_CHOICES = [
        ('school', 'کل مدرسه'),
        ('class', 'کلاس خاص'),
    ]
    title = models.CharField(max_length=150)
    body = models.TextField()
    target_scope = models.CharField(max_length=20, choices=TARGET_CHOICES, default='school')
    target_class = models.ForeignKey('academics.SchoolClass', null=True, blank=True, on_delete=models.SET_NULL, related_name='announcements')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='announcements')
    published_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    def clean(self):
        if self.target_scope == "class" and not self.target_class_id:
            raise ValidationError({"target_class": "اطلاعیه کلاسی باید یک کلاس داشته باشد."})
        if self.target_scope == "school" and self.target_class_id:
            raise ValidationError({"target_class": "اطلاعیه مدرسه نباید کلاس اختصاصی داشته باشد."})
        if self.target_class_id and self.school_id and self.target_class.school_id != self.school_id:
            raise ValidationError({"target_class": "کلاس باید متعلق به مدرسه انتخاب‌شده باشد."})
        if self.created_by_id and self.school_id and self.created_by.school_id != self.school_id:
            raise ValidationError({"created_by": "منتشرکننده و اطلاعیه باید متعلق به یک مدرسه باشند."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class AnnouncementRead(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='read_announcements')
    announcement = models.ForeignKey('announcements.Announcement', on_delete=models.CASCADE, related_name='reads')
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'announcement'], name='unique_read_announcement')
        ]
