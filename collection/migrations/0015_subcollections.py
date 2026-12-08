import uuid

import collection.models
import django.db.models.deletion
from django.db import migrations, models


def place_plants(apps, schema_editor):
    """Make a subcollection for each set of letters in use, and put every plant in the one
    whose letters its number starts with. No number changes.

    From now on a year and serial belong to one accession whatever its letters, so that a
    plant can change subcollection and keep the rest of its number. Two accessions that
    already share a year and serial under different letters would break that, so they
    stop the update here, before anything is changed.
    """
    Accession = apps.get_model("collection", "Accession")
    Plant = apps.get_model("collection", "Plant")
    Subcollection = apps.get_model("collection", "Subcollection")

    seen, clashes = {}, []
    for number, year, serial in Accession.objects.values_list("number", "year", "serial").order_by("number"):
        if (year, serial) in seen:
            clashes.append(f"{seen[(year, serial)]} and {number}")
        seen[(year, serial)] = number
    if clashes:
        raise RuntimeError(
            "These accessions have the same year and serial under different letters: "
            + "; ".join(clashes[:10]) + (" and more" if len(clashes) > 10 else "")
            + ". Give one of each pair another serial, then run the update again."
        )

    # order_by(): the usual ordering by year and serial would make every accession distinct.
    for prefix in Accession.objects.order_by().values_list("prefix", flat=True).distinct():
        part = Subcollection.objects.create(prefix=prefix, name=prefix or "Collection")
        Plant.objects.filter(accession__prefix=prefix).update(subcollection=part)


def forget(apps, schema_editor):
    """Going back: plants passed to another subcollection keep the letters they have now
    in their stored number, and the subcollections themselves go with the table."""


class Migration(migrations.Migration):

    dependencies = [
        ('collection', '0014_position_recorded'),
    ]

    operations = [
        migrations.CreateModel(
            name='Subcollection',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(help_text='What this part of the collection is called.', max_length=100)),
                ('prefix', models.CharField(blank=True, help_text="The letters in front of its plants' numbers, for example LR.", max_length=8, unique=True, verbose_name='letters')),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AddField(
            model_name='plant',
            name='subcollection',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='plants', to='collection.subcollection'),
        ),
        migrations.RunPython(place_plants, forget),
        migrations.AlterField(
            model_name='plant',
            name='subcollection',
            field=models.ForeignKey(blank=True, help_text="The part of the collection the plant belongs to. Its letters start the plant's number.", on_delete=django.db.models.deletion.PROTECT, related_name='plants', to='collection.subcollection'),
        ),
        migrations.RemoveConstraint(
            model_name='accession',
            name='unique_accession_number',
        ),
        migrations.AddConstraint(
            model_name='accession',
            constraint=models.UniqueConstraint(fields=('year', 'serial'), name='unique_accession_year_serial'),
        ),
        migrations.AlterField(
            model_name='accession',
            name='prefix',
            field=models.CharField(blank=True, default=collection.models.number_prefix, help_text='The letters of the subcollection the plants were first entered in. A plant that has since passed to another subcollection carries that one\'s letters instead.', max_length=8),
        ),
        migrations.AlterField(
            model_name='event',
            name='kind',
            field=models.CharField(choices=[('check', 'Inventory check'), ('moved', 'Moved'), ('relabelled', 'Relabelled'), ('renumbered', 'Renumbered'), ('transferred', 'Transferred'), ('died', 'Died'), ('note', 'Note'), ('test', 'Test'), ('repotted', 'Repotted'), ('flowered', 'Flowered')], max_length=20),
        ),
    ]
