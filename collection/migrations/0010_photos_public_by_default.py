from django.db import migrations, models


def make_public(apps, schema_editor):
    """Photos taken before the public plant page existed were all recorded as not public,
    because nothing used the setting. They are shown from now on; one that should not be
    is marked private on its own page."""
    apps.get_model("collection", "Photo").objects.update(is_public=True)


class Migration(migrations.Migration):

    dependencies = [
        ("collection", "0009_remove_loans"),
    ]

    operations = [
        migrations.AlterField(
            model_name="photo",
            name="is_public",
            field=models.BooleanField(
                default=True, help_text="Untick to keep this photo off the plant's public page."
            ),
        ),
        # Going back leaves the photos as they are: which were public by choice is not known.
        migrations.RunPython(make_public, migrations.RunPython.noop),
    ]
