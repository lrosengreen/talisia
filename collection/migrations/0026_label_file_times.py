from datetime import datetime, time, timezone as utc

from django.db import migrations, models
from django.utils import timezone

# A plant's label_exported_on was the day its label file was made, and the plants of a day
# were one file. It becomes the moment the file was made, so that two files made on one
# day are two files. A day recorded before this has no time: it becomes the start of that
# day here, which keeps the day's plants together as the one file they were.
#
# Written for SQLite, which keeps both a date and a time as text: after the change of
# field the old rows still hold the ten characters of a date.

FIND = "SELECT DISTINCT CAST(label_exported_on AS TEXT) FROM collection_plant WHERE label_exported_on IS NOT NULL"
CHANGE = "UPDATE collection_plant SET label_exported_on = %s WHERE CAST(label_exported_on AS TEXT) = %s"


def _change(schema_editor, changed):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(FIND)
        for (was,) in cursor.fetchall():
            now = changed(was)
            if now:
                cursor.execute(CHANGE, [now, was])


def days_to_moments(apps, schema_editor):
    def start_of_day(was):
        if len(was) != 10:
            return None
        start = timezone.make_aware(datetime.combine(datetime.strptime(was, "%Y-%m-%d"), time.min))
        return schema_editor.connection.ops.adapt_datetimefield_value(start)

    _change(schema_editor, start_of_day)


def moments_to_days(apps, schema_editor):
    def day(was):
        if len(was) == 10:
            return None
        moment = datetime.fromisoformat(was).replace(tzinfo=utc.utc)
        return timezone.localtime(moment).date().isoformat()

    _change(schema_editor, day)


class Migration(migrations.Migration):

    dependencies = [
        ('collection', '0025_description_cards'),
    ]

    operations = [
        migrations.AlterField(
            model_name='plant',
            name='label_exported_on',
            field=models.DateTimeField(blank=True, help_text='When its label file was made. Blank means this plant still needs a label.', null=True),
        ),
        migrations.RunPython(days_to_moments, moments_to_days),
    ]
