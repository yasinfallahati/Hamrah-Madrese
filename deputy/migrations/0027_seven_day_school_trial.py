from django.core.validators import MaxValueValidator
from django.db import migrations, models


def shorten_legacy_trial_setting(apps, schema_editor):
    PlatformSettings = apps.get_model("deputy", "PlatformSettings")
    # Replace the previous site-wide default, without overwriting an explicit
    # non-default duration or touching any school access dates or paid plans.
    PlatformSettings.objects.using(schema_editor.connection.alias).filter(
        pk=1, trial_days=30,
    ).update(trial_days=7)


class Migration(migrations.Migration):
    dependencies = [("deputy", "0026_subscription_fixed_periods")]

    operations = [
        migrations.AlterField(
            model_name="platformsettings",
            name="trial_days",
            field=models.PositiveSmallIntegerField(
                "روزهای اشتراک رایگان مدرسهٔ تازه",
                default=7,
                validators=[MaxValueValidator(365)],
            ),
        ),
        # A rollback should not overwrite a later choice in the admin panel.
        migrations.RunPython(shorten_legacy_trial_setting, migrations.RunPython.noop),
    ]
