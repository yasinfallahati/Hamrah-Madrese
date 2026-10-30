from django.db import migrations


def activate_pending_teachers(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(
        role="teacher",
        account_status="pending",
    ).update(account_status="active", is_active=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(activate_pending_teachers),
    ]
