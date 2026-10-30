import django.db.models.deletion
import deputy.models
from django.conf import settings
from django.db import migrations, models


def move_existing_data_to_legacy_school(apps, schema_editor):
    School = apps.get_model("deputy", "School")
    SchoolClass = apps.get_model("deputy", "SchoolClass")
    Student = apps.get_model("deputy", "Student")
    Attendance = apps.get_model("deputy", "Attendance")
    Announcement = apps.get_model("deputy", "Announcement")
    SMSLog = apps.get_model("deputy", "SMSLog")
    SMSSettings = apps.get_model("deputy", "SMSSettings")
    database = schema_editor.connection.alias
    models_with_data = (SchoolClass, Student, Attendance, Announcement, SMSLog, SMSSettings)
    if not any(model.objects.using(database).exists() for model in models_with_data):
        return

    school, _ = School.objects.using(database).get_or_create(
        code="LEGACY",
        defaults={"name": "مدرسه قبلی"},
    )
    for model in models_with_data:
        model.objects.using(database).all().update(school_id=school.pk)

    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    SchoolAccount = apps.get_model("deputy", "SchoolAccount")
    for user in User.objects.using(database).filter(is_superuser=False).iterator():
        SchoolAccount.objects.using(database).get_or_create(
            user_id=user.pk,
            defaults={"school_id": school.pk, "is_active": user.is_active},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("deputy", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="School",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=150, verbose_name="نام مدرسه")),
                ("code", models.CharField(default=deputy.models.school_code, editable=False, max_length=10, unique=True, verbose_name="شناسه")),
                ("is_active", models.BooleanField(default=True, verbose_name="فعال")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "مدرسه",
                "verbose_name_plural": "مدارس",
                "ordering": ["name", "id"],
            },
        ),
        migrations.CreateModel(
            name="SchoolAccount",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_active", models.BooleanField(default=True, verbose_name="حساب فعال")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("school", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="accounts", to="deputy.school")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="school_account", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "حساب مدرسه",
                "verbose_name_plural": "حساب‌های مدارس",
            },
        ),
        migrations.AlterField(
            model_name="schoolclass",
            name="name",
            field=models.CharField(max_length=60, verbose_name="نام کلاس"),
        ),
        migrations.AddField(
            model_name="announcement",
            name="school",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="announcements", to="deputy.school"),
        ),
        migrations.AddField(
            model_name="attendance",
            name="school",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="attendance_records", to="deputy.school"),
        ),
        migrations.AddField(
            model_name="schoolclass",
            name="school",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="classes", to="deputy.school"),
        ),
        migrations.AddField(
            model_name="smslog",
            name="school",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="sms_logs", to="deputy.school"),
        ),
        migrations.AddField(
            model_name="smssettings",
            name="school",
            field=models.OneToOneField(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="sms_settings", to="deputy.school"),
        ),
        migrations.AddField(
            model_name="student",
            name="school",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="students", to="deputy.school"),
        ),
        migrations.RunPython(move_existing_data_to_legacy_school, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="announcement",
            name="school",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="announcements", to="deputy.school"),
        ),
        migrations.AlterField(
            model_name="attendance",
            name="school",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="attendance_records", to="deputy.school"),
        ),
        migrations.AlterField(
            model_name="schoolclass",
            name="school",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="classes", to="deputy.school"),
        ),
        migrations.AlterField(
            model_name="smslog",
            name="school",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sms_logs", to="deputy.school"),
        ),
        migrations.AlterField(
            model_name="smssettings",
            name="school",
            field=models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="sms_settings", to="deputy.school"),
        ),
        migrations.AlterField(
            model_name="student",
            name="school",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="students", to="deputy.school"),
        ),
        migrations.AddConstraint(
            model_name="schoolclass",
            constraint=models.UniqueConstraint(fields=("school", "name"), name="uniq_class_name_per_school"),
        ),
    ]
