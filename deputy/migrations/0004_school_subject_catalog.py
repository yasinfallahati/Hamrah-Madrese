import django.db.models.deletion
from django.db import migrations, models


def move_subject_names_to_catalog(apps, schema_editor):
    TeachingAssignment = apps.get_model("deputy", "TeachingAssignment")
    SchoolSubject = apps.get_model("deputy", "SchoolSubject")
    database = schema_editor.connection.alias
    for assignment in TeachingAssignment.objects.using(database).select_related(
        "school_account",
    ).iterator():
        subject_name = assignment.subject.strip() or "درس نامشخص"
        subject, _ = SchoolSubject.objects.using(database).get_or_create(
            school_id=assignment.school_account.school_id,
            name=subject_name,
        )
        assignment.subject_record_id = subject.pk
        assignment.save(update_fields=["subject_record"])


def restore_subject_names(apps, schema_editor):
    TeachingAssignment = apps.get_model("deputy", "TeachingAssignment")
    database = schema_editor.connection.alias
    for assignment in TeachingAssignment.objects.using(database).select_related(
        "subject_record",
    ).iterator():
        assignment.subject = assignment.subject_record.name
        assignment.save(update_fields=["subject"])


class Migration(migrations.Migration):
    dependencies = [
        ("deputy", "0003_gradeassessment_attendance_approved_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="SchoolSubject",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, verbose_name="نام درس")),
                ("school", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="subjects", to="deputy.school")),
            ],
            options={
                "verbose_name": "درس",
                "verbose_name_plural": "درس‌ها",
                "ordering": ["name"],
            },
        ),
        migrations.AddConstraint(
            model_name="schoolsubject",
            constraint=models.UniqueConstraint(fields=("school", "name"), name="uniq_subject_name_per_school"),
        ),
        migrations.AddField(
            model_name="teachingassignment",
            name="subject_record",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="teaching_assignments",
                to="deputy.schoolsubject",
                verbose_name="درس",
            ),
        ),
        migrations.RunPython(move_subject_names_to_catalog, restore_subject_names),
        migrations.RemoveConstraint(
            model_name="teachingassignment",
            name="uniq_teacher_class_subject",
        ),
        migrations.RemoveField(
            model_name="teachingassignment",
            name="subject",
        ),
        migrations.RenameField(
            model_name="teachingassignment",
            old_name="subject_record",
            new_name="subject",
        ),
        migrations.AlterField(
            model_name="teachingassignment",
            name="subject",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="teaching_assignments",
                to="deputy.schoolsubject",
                verbose_name="درس",
            ),
        ),
        migrations.AddConstraint(
            model_name="teachingassignment",
            constraint=models.UniqueConstraint(
                fields=("school_account", "school_class", "subject"),
                name="uniq_teacher_class_subject",
            ),
        ),
    ]
