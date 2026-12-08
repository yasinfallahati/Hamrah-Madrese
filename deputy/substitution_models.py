from django.db import models


class TeacherSubstitution(models.Model):
    slot = models.ForeignKey("deputy.TimetableSlot", on_delete=models.CASCADE, related_name="substitutions")
    date = models.DateField("تاریخ")
    bell = models.ForeignKey("deputy.SchoolBell", on_delete=models.CASCADE)
    substitute = models.ForeignKey("deputy.SchoolAccount", on_delete=models.CASCADE, related_name="substitute_lessons")
    approved_by = models.ForeignKey("deputy.SchoolAccount", null=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["slot", "date"], name="uniq_substitution_slot_date"),
            models.UniqueConstraint(fields=["substitute", "date", "bell"], name="uniq_substitute_bell_date"),
        ]
