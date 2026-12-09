from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from collection.importer import LEGACY_WITH_YEAR
from collection.models import Accession, Plant, Subcollection, numbers_given, plant_letters


def year_is_known(accession, plants):
    """Whether anything says which year the accession is from.

    An acquisition date does; so does an old number that names the year (2019-31), and a
    spreadsheet's date column that held only a year. An imported accession with none of
    these was given the year the import was run in, which says nothing about the plant.
    One with no old number was entered by hand, in the year it carries.
    """
    if accession.date_acquired or not any(plant.legacy_number for plant in plants):
        return True
    for plant in plants:
        match = LEGACY_WITH_YEAR.match(plant.legacy_number)
        if match and int(match.group(1)) == accession.year:
            return True
        if str((plant.extra or {}).get("Date Acquired", "")).strip() == str(accession.year):
            return True
    return False


class Command(BaseCommand):
    help = (
        "Give a year to the imported accessions of a subcollection that have none of their "
        "own: no date acquired, no year in the old number, none in the spreadsheet. An "
        "import numbers such accessions in the year it is run; this moves them to the year "
        "given, numbered from the next free number in that year, in the order they are in "
        "now. Accessions whose year is known are left alone. Nothing is changed unless "
        "--save is given. This is for setting a collection up: it rewrites numbers without "
        "recording a renumbering, so it leaves out any accession with a label already made."
    )

    def add_arguments(self, parser):
        parser.add_argument("year", type=int, help="The year to give, for example 2014.")
        parser.add_argument("--subcollection", required=True, help="The letters of the subcollection, for example LR.")
        parser.add_argument("--save", action="store_true", help="Make the change. Without it, only report.")

    @transaction.atomic
    def handle(self, *args, year, subcollection, save=False, **options):
        part = Subcollection.objects.filter(prefix__iexact=subcollection.strip()).first()
        if part is None:
            raise CommandError(f"There is no subcollection with the letters {subcollection}.")
        if not 1900 <= year <= 2100:
            raise CommandError("Give a year of four digits, for example 2014.")

        moving, labelled, were = [], 0, {}
        accessions = Accession.objects.filter(plants__subcollection=part).distinct().order_by("year", "serial")
        for accession in accessions.prefetch_related("plants"):
            plants = list(accession.plants.all())
            if accession.year == year or year_is_known(accession, plants):
                continue
            if any(plant.label_exported_on for plant in plants):
                labelled += 1
                continue
            moving.append((accession, plants))
            were[accession.year] = were.get(accession.year, 0) + 1

        say = self.stdout.write
        if not moving:
            say(f"No accession of {part.name} lacks a year of its own. Nothing to change.")
        else:
            serial = max((given for of_year, given in numbers_given() if of_year == year and given), default=0)
            first = last = None
            for accession, plants in moving:
                serial += 1
                number = f"{accession.prefix}{year}-{serial}"
                first, last = first or number, number
                if save:
                    Accession.objects.filter(pk=accession.pk).update(year=year, serial=serial, number=number)
                    for plant in plants:
                        Plant.objects.filter(pk=plant.pk).update(
                            number=f"{plant.subcollection.prefix}{year}-{serial}/{plant_letters(plant.suffix)}"
                        )
            plants_moved = sum(len(plants) for _, plants in moving)
            now = ", ".join(f"{how_many} in {was}" for was, how_many in sorted(were.items()))
            say(
                f"{len(moving)} accessions of {part.name} ({plants_moved} plants) have no date acquired and no "
                f"year of their own. They are numbered {now}."
            )
            say(f"{'They are now' if save else 'They would become'} {first} to {last}.")
        if labelled:
            say(
                f"{labelled} more {'has' if labelled == 1 else 'have'} a label already made, and "
                f"{'is' if labelled == 1 else 'are'} left as {'it is' if labelled == 1 else 'they are'}. "
                "Give each its date acquired on the Edit page instead."
            )
        if moving:
            say(self.style.SUCCESS("Done.") if save else "Nothing was changed. Run it again with --save to make the change.")
