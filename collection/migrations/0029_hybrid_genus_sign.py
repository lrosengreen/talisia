from django.db import migrations
from django.db.models import Q


def reparse(apps, schema_editor):
    """Split again the names recorded with a hybrid sign in front of the genus.

    Talisia read no genus after the sign, so such a name had no Latin part at all. Now
    × Fatshedera lizei has the whole as its Latin part. × Brassocattleya 'Maikai', with
    no species, becomes Brassocattleya 'Maikai', unless another name is already written
    so; then it keeps its spelling and only its parts are put right. Nothing else about
    a name is touched.
    """
    from collection.names import parse_name

    Taxon = apps.get_model("collection", "Taxon")
    for taxon in Taxon.objects.filter(Q(full_name__startswith="×") | Q(full_name__istartswith="x ")):
        parsed = parse_name(taxon.full_name)
        changes = {
            field: parsed[field] for field in ("botanical_name", "cultivar", "is_hybrid")
            if getattr(taxon, field) != parsed[field]
        }
        if parsed["full_name"] != taxon.full_name and not Taxon.objects.filter(full_name__iexact=parsed["full_name"]).exists():
            changes["full_name"] = parsed["full_name"]
        if changes:
            Taxon.objects.filter(pk=taxon.pk).update(**changes)


class Migration(migrations.Migration):

    dependencies = [
        ('collection', '0028_location_is_public'),
    ]

    operations = [
        migrations.RunPython(reparse, migrations.RunPython.noop),
    ]
