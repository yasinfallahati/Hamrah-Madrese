from django.db import migrations, models


def upgrade_pending_signup_role(apps, schema_editor):
    School = apps.get_model("deputy", "School")
    Account = apps.get_model("deputy", "SchoolAccount")
    db = schema_editor.connection.alias
    pending = School.objects.using(db).filter(approval_status="pending", is_active=False)
    for school_id in pending.values_list("pk", flat=True).iterator():
        accounts = list(Account.objects.using(db).filter(school_id=school_id).values_list("pk", "role")[:2])
        if len(accounts) == 1 and accounts[0][1] == "deputy":
            Account.objects.using(db).filter(pk=accounts[0][0], role="deputy").update(role="manager")


class Migration(migrations.Migration):
    dependencies = [("deputy", "0027_seven_day_school_trial")]
    operations = [
        migrations.AlterField(
            model_name="schoolaccount", name="role",
            field=models.CharField(
                "نقش", max_length=10, default="deputy",
                choices=[("manager", "مدیر مدرسه"), ("deputy", "معاون"), ("teacher", "دبیر")],
            ),
        ),
        migrations.AddField(
            model_name="schoolaccount", name="feature_flags",
            field=models.JSONField("دسترسی‌های معاون", blank=True, null=True, default=None),
        ),
        migrations.RunPython(upgrade_pending_signup_role, migrations.RunPython.noop),
    ]
