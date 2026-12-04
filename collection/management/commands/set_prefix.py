from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from collection.models import Accession, Plant, plant_letters


class Command(BaseCommand):
    help = (
        "Give accessions the letters that go in front of their numbers, for example LR. "
        "By default only accessions that have no prefix yet are changed. This is for setting "
        "a collection up: it rewrites numbers without recording a renumbering, so use it "
        "before labels are printed."
    )

    def add_arguments(self, parser):
        parser.add_argument("prefix", help="The new prefix, for example LR.")
        parser.add_argument(
            "--was", default="",
            help="Change accessions that have this prefix now, instead of those with none.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        new, old = options["prefix"].strip().upper(), options["was"].strip().upper()
        if not (new.isascii() and new.isalpha() and len(new) <= 8):
            raise CommandError("The prefix must be one to eight letters.")
        accessions = Accession.objects.filter(prefix=old)
        if Accession.objects.filter(prefix=new, year__in=accessions.values("year")).exists():
            raise CommandError(f"Some accessions already use {new}; their numbers could clash.")
        count = 0
        for accession in accessions:
            number = f"{new}{accession.year}-{accession.serial}"
            Accession.objects.filter(pk=accession.pk).update(prefix=new, number=number)
            for plant in Plant.objects.filter(accession=accession):
                Plant.objects.filter(pk=plant.pk).update(number=f"{number}/{plant_letters(plant.suffix)}")
            count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} accessions now start with {new}."))
        if settings.NUMBER_PREFIX != new:
            self.stdout.write(
                f"New accessions will still get \"{settings.NUMBER_PREFIX}\". "
                f"Put TALISIA_NUMBER_PREFIX={new} in talisia.env and restart to change that."
            )
