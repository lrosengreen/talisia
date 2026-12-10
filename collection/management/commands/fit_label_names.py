from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from collection.models import Accession, Plant, Taxon

# A plant that has left the collection gets no new label.
GONE = ("dead", "donated", "removed")


class Command(BaseCommand):
    help = (
        "For after the number of characters that fit on a label has been raised. A name "
        "that was too long was given a shorter one to print; where the whole name now "
        "fits, this empties the name for labels, and puts each plant of the name that "
        "has had a label made back among those needing one, so that its next label "
        "carries the whole name. Names that are still too long are left alone. Nothing "
        "is changed unless --save is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("--save", action="store_true", help="Make the change. Without it, only report.")

    @transaction.atomic
    def handle(self, *args, save=False, **options):
        limit = settings.LABEL_NAME_LENGTH
        say = self.stdout.write
        say(f"{limit} characters of a name fit on a label.")

        names = relabel = kept = 0
        for taxon in Taxon.objects.exclude(label_name="").order_by("full_name"):
            # Any doubt about the identification is printed after the name: " (cf.)".
            doubts = set(Accession.objects.filter(taxon=taxon).values_list("id_qualifier", flat=True)) or {""}
            longest = max(len(taxon.full_name) + (len(doubt) + 3 if doubt else 0) for doubt in doubts)
            if longest > limit:
                kept += 1
                continue
            labelled = Plant.objects.filter(accession__taxon=taxon, label_exported_on__isnull=False).exclude(status__in=GONE)
            count = labelled.count()
            say(
                f"  {taxon.full_name} ({longest}), printed until now as {taxon.label_name}: "
                + (f"{count} label{'' if count == 1 else 's'} to make again" if count else "no label made yet")
            )
            names += 1
            relabel += count
            if save:
                labelled.update(label_exported_on=None)
                Taxon.objects.filter(pk=taxon.pk).update(label_name="")

        if not names:
            say("No name with a name for labels fits in full. Nothing to change.")
        else:
            prints = ("now prints" if names == 1 else "now print") if save else "would print"
            needs = ("needs" if relabel == 1 else "need") if save else "would need"
            say(
                f"{names} name{'' if names == 1 else 's'} {prints} in full, and "
                f"{relabel} plant{'' if relabel == 1 else 's'} {needs} a new label."
            )
        if kept:
            say(f"{kept} name{' is' if kept == 1 else 's are'} still too long, and keep{'s its' if kept == 1 else ' their'} name for labels.")
        if names:
            say(self.style.SUCCESS("Done.") if save else "Nothing was changed. Run it again with --save to make the change.")
