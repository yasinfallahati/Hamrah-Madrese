from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("deputy", "0025_teacher_announcements"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="OnlineEntitlement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("access_until", models.DateTimeField()),
                ("school", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="online_entitlement", to="deputy.school")),
            ],
        ),
        migrations.CreateModel(
            name="OnlinePaymentRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("plan", models.CharField(choices=[("daily", "روزانه"), ("monthly", "ماهانه (۳۰ روزه)")], max_length=10)),
                ("duration_days", models.PositiveSmallIntegerField()),
                ("amount_toman", models.PositiveBigIntegerField()),
                ("reference", models.CharField(max_length=64, unique=True)),
                ("status", models.CharField(choices=[("pending", "در انتظار بررسی"), ("approved", "تأیید شده"), ("rejected", "رد شده")], default="pending", max_length=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=500)),
                ("granted_until", models.DateTimeField(blank=True, null=True)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("school", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="online_payments", to="deputy.school")),
                ("submitted_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ("-created_at", "-pk"),
                "indexes": [models.Index(fields=["status", "-created_at"], name="online_bill_status_date_idx")],
                "constraints": [models.CheckConstraint(condition=models.Q(duration_days__gte=1, duration_days__lte=365, amount_toman__gt=0), name="online_bill_positive_terms")],
            },
        ),
    ]
