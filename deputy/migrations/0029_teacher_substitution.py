from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("deputy", "0028_school_account_features")]
    operations = [
        migrations.CreateModel(
            name="TeacherSubstitution",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(verbose_name="تاریخ")),
                ("approved_at", models.DateTimeField(auto_now_add=True)),
                ("slot", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="substitutions", to="deputy.timetableslot")),
                ("bell", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="deputy.schoolbell")),
                ("substitute", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="substitute_lessons", to="deputy.schoolaccount")),
                ("approved_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="deputy.schoolaccount")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("slot", "date"), name="uniq_substitution_slot_date"),
                models.UniqueConstraint(fields=("substitute", "date", "bell"), name="uniq_substitute_bell_date"),
            ]},
        ),
    ]
