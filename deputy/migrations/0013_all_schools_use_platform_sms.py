from django.db import migrations


def switch_on_existing_schools(apps, schema_editor):
    """Every existing school moves to the central SMS panel; new schools wait for the admin."""
    apps.get_model("deputy", "School").objects.update(uses_platform_sms=True)


class Migration(migrations.Migration):

    dependencies = [
        ('deputy', '0012_sms_operations'),
    ]

    operations = [
        migrations.RunPython(switch_on_existing_schools, migrations.RunPython.noop),
    ]
