import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from collection.models import Accession, Taxon

COLUMNS = ("name", "accession", "common_name", "description")


class Command(BaseCommand):
    help = (
        "Put descriptions written elsewhere on accessions, from a CSV file with the columns "
        "name, accession, common_name and description. A row with a name gives its "
        "description to every accession of that name, exactly as the name is recorded; a "
        "row with an accession number gives it to that accession alone, for a text that "
        "suits one plant and not its namesakes. Where a row with a name also gives a common "
        "name, the name's common name is set to it, so that the cards and the public pages "
        "call the plant what the description calls it. A description already there is left "
        "alone unless --replace is given. Nothing is changed unless --save is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", help="The CSV file, in UTF-8.")
        parser.add_argument("--replace", action="store_true", help="Replace a description that is already there and differs.")
        parser.add_argument("--save", action="store_true", help="Make the change. Without it, only report.")

    @transaction.atomic
    def handle(self, *args, file, replace=False, save=False, **options):
        try:
            with open(file, newline="", encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        except (OSError, UnicodeDecodeError) as problem:
            raise CommandError(f"The file could not be read: {problem}")
        if not rows or not {"description"} <= set(rows[0]) or not {"name", "accession"} & set(rows[0]):
            raise CommandError("The file needs a first row naming its columns: " + ", ".join(COLUMNS) + ".")

        say = self.stdout.write
        written = same = kept = renamed = 0
        for line, row in enumerate(rows, start=2):
            name, number, common = (" ".join((row.get(column) or "").split()) for column in COLUMNS[:3])
            text = "\n".join((row.get("description") or "").splitlines()).strip()
            if not text and not common:
                continue
            if number:
                accessions = list(Accession.objects.filter(number__iexact=number))
                what = f"accession {number}"
            elif name:
                accessions = list(Accession.objects.filter(taxon__full_name=name).order_by("year", "serial"))
                what = name
            else:
                say(f"Row {line}: no name and no accession number. Left out.")
                continue
            if not accessions:
                say(f"Row {line}: there is no {what if number else 'accession of ' + what}. Left out.")
                continue

            if common and name and not number:
                for taxon in Taxon.objects.filter(full_name=name).exclude(common_name=common):
                    say(f"{name}: common name {taxon.common_name or '(none)'} → {common}")
                    renamed += 1
                    if save:
                        Taxon.objects.filter(pk=taxon.pk).update(common_name=common)
            if not text:
                continue
            for accession in accessions:
                if accession.description.strip() == text:
                    same += 1
                elif accession.description.strip() and not replace:
                    kept += 1
                    say(f"{accession.number} ({what}): has another description already. Left alone.")
                else:
                    written += 1
                    if save:
                        Accession.objects.filter(pk=accession.pk).update(description=text)

        would = "" if save else "would be "
        say(f"{written} accession{'' if written == 1 else 's'} {would}given a description.")
        if same:
            say(f"{same} already {'has' if same == 1 else 'have'} the same one.")
        if kept:
            say(f"{kept} with another description {'was' if kept == 1 else 'were'} left alone; --replace writes over {'it' if kept == 1 else 'them'}.")
        if renamed:
            say(f"{renamed} common name{'' if renamed == 1 else 's'} {would}changed.")
        say(self.style.SUCCESS("Done.") if save else "Nothing was changed. Run it again with --save to make the change.")
