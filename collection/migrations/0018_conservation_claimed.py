import re

from django.db import migrations, models

# A status as the spreadsheet wrote it, with who lists it so in brackets after it.
LISTING = re.compile(r"^(.+?)\s*\(([^()]+)\)$")
AUTHORITIES = {"us esa": "US Endangered Species Act", "esa": "US Endangered Species Act", "iucn": "IUCN Red List"}


def claims(apps, schema_editor):
    """Statuses that were taken from an imported spreadsheet as they stood are taken back.

    They can be told by their form: "Endangered (IUCN Red List)" in the one box, with no
    authority, no page it was found on and no note, which neither a lookup nor a person
    editing leaves. Each becomes what the spreadsheet said, and the name goes back among
    those waiting to be looked up.
    """
    Taxon = apps.get_model("collection", "Taxon")
    taken = Taxon.objects.filter(
        conservation_status__endswith=")", conservation_authority="", conservation_source="", conservation_note="",
    )
    for taxon in taken:
        match = LISTING.match(" ".join(taxon.conservation_status.split()))
        if match:
            authority = match.group(2).strip()
            authority = AUTHORITIES.get(authority.lower(), authority)
            Taxon.objects.filter(pk=taxon.pk).update(
                conservation_claimed=f"{match.group(1)} ({authority})",
                conservation_status="", conservation_checked=None,
            )


class Migration(migrations.Migration):

    dependencies = [
        ("collection", "0017_greenhouse_kind"),
    ]

    operations = [
        migrations.AddField(
            model_name="taxon",
            name="conservation_claimed",
            field=models.CharField(blank=True, help_text="What an imported spreadsheet gave as the status. It is not taken as the status, and not shown to the public: the name is looked up, and this is kept to compare.", max_length=300, verbose_name="status in the spreadsheet"),
        ),
        migrations.RunPython(claims, migrations.RunPython.noop),
    ]
