from django.db import migrations

# As in conservation.py when this was written: a status or an authority fits one line.
BRIEF = 40


def brief(text):
    text = " ".join(text.split())
    if len(text) > BRIEF and " (" in text:
        text = text.split(" (")[0]
    return text


def trim(apps, schema_editor):
    """Statuses and authorities that a lookup explained at length lose the explanation.

    Before lookups were asked to be brief, some came back as "1B.2 (Rare, Threatened or
    Endangered in California and Elsewhere; Moderately threatened in Californi", cut off
    at the field's length. One longer than a line loses what is in brackets after it;
    anything shorter, and anything without brackets, is left exactly as it is.
    """
    Taxon = apps.get_model("collection", "Taxon")
    for taxon in Taxon.objects.exclude(conservation_status="", conservation_authority=""):
        status, authority = brief(taxon.conservation_status), brief(taxon.conservation_authority)
        if (status, authority) != (taxon.conservation_status, taxon.conservation_authority):
            Taxon.objects.filter(pk=taxon.pk).update(conservation_status=status, conservation_authority=authority)


class Migration(migrations.Migration):

    dependencies = [
        ("collection", "0018_conservation_claimed"),
    ]

    operations = [
        migrations.RunPython(trim, migrations.RunPython.noop),
    ]
