from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("deputy", "0027_seven_day_school_trial"),
    ]

    operations = [
        migrations.CreateModel(
            name="GuardianLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("guardian", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="guardian_links", to=settings.AUTH_USER_MODEL)),
                ("student", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="deputy.student")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("guardian", "student"), name="parent_unique_link")]},
        ),
        migrations.CreateModel(
            name="Invitation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("token_digest", models.CharField(editable=False, max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                 to=settings.AUTH_USER_MODEL)),
                ("student", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="deputy.student")),
            ],
        ),
        migrations.CreateModel(
            name="AbsenceExplanation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("text", models.CharField(max_length=600)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("attendance", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="deputy.attendance")),
                ("link", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="parent_portal.guardianlink")),
                ("reviewed_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"], "constraints": [
                models.UniqueConstraint(fields=("link", "attendance"), name="parent_unique_explanation"),
            ]},
        ),
    ]
