from django.db import migrations


def backfill_school(apps, schema_editor):
    Announcement = apps.get_model("announcements", "Announcement")
    database = schema_editor.connection.alias
    for announcement in Announcement.objects.using(database).filter(school__isnull=True).iterator():
        school_id = None
        if announcement.target_class_id:
            school_id = announcement.target_class.school_id
        if school_id is None and announcement.created_by_id:
            school_id = announcement.created_by.school_id
        if school_id is not None:
            Announcement.objects.using(database).filter(pk=announcement.pk).update(school_id=school_id)


class Migration(migrations.Migration):
    dependencies = [
        ("announcements", "0002_announcement_school"),
    ]

    operations = [
        migrations.RunPython(backfill_school, migrations.RunPython.noop),
    ]
