from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from collection.models import MONTHS, Accession, Plant, Subcollection, plant_letters


class Command(BaseCommand):
    help = (
        "Give a subcollection the letters that go in front of its plants' numbers, for example "
        "LR. By default it is the one that has no letters yet. This is for setting a collection "
        "up: it rewrites numbers without recording a renumbering, so use it before labels are "
        "printed."
    )

    def add_arguments(self, parser):
        parser.add_argument("prefix", help="The new letters, for example LR.")
        parser.add_argument(
            "--was", default="",
            help="Change the subcollection that has these letters now, instead of the one with none.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        new, old = options["prefix"].strip().upper(), options["was"].strip().upper()
        if not (new.isascii() and new.isalpha() and len(new) <= 8):
            raise CommandError("The prefix must be one to eight letters.")
        if new in MONTHS:
            raise CommandError(f"Spreadsheets would read {new} as a month. Choose other letters.")
        if new != old and (Subcollection.objects.filter(prefix=new).exists() or Accession.objects.filter(prefix=new).exists()):
            raise CommandError(f"A subcollection already uses {new}. Plants are passed to it with Transfer.")
        # The accessions first entered under the old letters say so in their own number.
        accessions = 0
        for accession in Accession.objects.filter(prefix=old):
            Accession.objects.filter(pk=accession.pk).update(prefix=new, number=f"{new}{accession.bare_number}")
            accessions += 1
        plants = 0
        part = Subcollection.objects.filter(prefix=old).first()
        if part:
            name = new if part.name in (old, "Collection") else part.name
            Subcollection.objects.filter(pk=part.pk).update(prefix=new, name=name)
            for plant in Plant.objects.filter(subcollection=part).select_related("accession"):
                number = f"{new}{plant.accession.bare_number}/{plant_letters(plant.suffix)}"
                Plant.objects.filter(pk=plant.pk).update(number=number)
                plants += 1
        self.stdout.write(self.style.SUCCESS(
            f"{plants} plants in {accessions} accessions now start with {new}."
        ))
        if settings.NUMBER_PREFIX != new:
            self.stdout.write(
                f"New plants will still get \"{settings.NUMBER_PREFIX}\" unless a subcollection is chosen. "
                f"Put TALISIA_NUMBER_PREFIX={new} in talisia.env and restart to change that."
            )
