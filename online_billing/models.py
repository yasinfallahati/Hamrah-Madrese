from django.conf import settings
from django.db import models


class OnlineEntitlement(models.Model):
    school = models.OneToOneField(
        "deputy.School", on_delete=models.CASCADE, related_name="online_entitlement",
    )
    access_until = models.DateTimeField()


class OnlinePaymentRequest(models.Model):
    class Plan(models.TextChoices):
        DAILY = "daily", "روزانه"
        MONTHLY = "monthly", "ماهانه (۳۰ روزه)"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار بررسی"
        APPROVED = "approved", "تأیید شده"
        REJECTED = "rejected", "رد شده"

    school = models.ForeignKey("deputy.School", on_delete=models.CASCADE, related_name="online_payments")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
    )
    plan = models.CharField(max_length=10, choices=Plan)
    duration_days = models.PositiveSmallIntegerField()
    amount_toman = models.PositiveBigIntegerField()
    reference = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    review_note = models.CharField(max_length=500, blank=True)
    granted_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [models.Index(fields=["status", "-created_at"], name="online_bill_status_date_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(duration_days__gte=1, duration_days__lte=365, amount_toman__gt=0),
                name="online_bill_positive_terms",
            ),
        ]
