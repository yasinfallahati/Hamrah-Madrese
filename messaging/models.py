from django.db import models


class SMSLog(models.Model):
    STATUS_CHOICES = [
        ("queued", "در صف ارسال"),
        ("sent", "ارسال واقعی"),
        ("simulated", "شبیه‌سازی‌شده"),
        ("disabled", "غیرفعال"),
        ("failed", "ناموفق"),
    ]
    school = models.ForeignKey(
        "academics.School",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sms_logs",
    )
    phone_number = models.CharField(max_length=20)
    message_type = models.CharField(max_length=50, default='absence')
    message = models.TextField(blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='queued')
    sent_at = models.DateTimeField(auto_now_add=True)
    provider_message_id = models.CharField(max_length=100, blank=True, default='')
    error_message = models.TextField(blank=True, default='')
    dedupe_key = models.CharField(max_length=120, unique=True, null=True, blank=True)

    def __str__(self):
        return f"{self.phone_number} - {self.status}"
