from django.conf import settings
from django.db import models


class GuardianLink(models.Model):
    guardian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guardian_links")
    student = models.ForeignKey("deputy.Student", on_delete=models.CASCADE)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["guardian", "student"], name="parent_unique_link")]


class Invitation(models.Model):
    student = models.ForeignKey("deputy.Student", on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class AbsenceExplanation(models.Model):
    link = models.ForeignKey(GuardianLink, on_delete=models.PROTECT)
    attendance = models.ForeignKey("deputy.Attendance", on_delete=models.CASCADE)
    text = models.CharField(max_length=600)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["link", "attendance"], name="parent_unique_explanation")]
        ordering = ["-created_at"]
