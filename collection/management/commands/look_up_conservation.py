from django.core.management.base import BaseCommand, CommandError

from collection import choices, conservation
from collection.models import Taxon


class Command(BaseCommand):
    help = (
        "Look up the conservation status of names that have not been looked up yet, one "
        "after another. Each uses a few cents of Anthropic API credit. Stop it with "
        "Control-C at any time; what has been found is kept, and running it again goes on "
        "from there."
    )

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=0, help="Look up at most this many names.")
        parser.add_argument(
            "--all", action="store_true",
            help="Include names that no plant now in the collection has.",
        )

    def handle(self, *args, limit, **options):
        if not conservation.available():
            raise CommandError("There is no ANTHROPIC_API_KEY, so nothing can be looked up.")
        names = Taxon.objects.select_related("family").filter(conservation_checked__isnull=True)
        if not options["all"]:
            names = names.filter(accessions__plants__status__in=choices.IN_COLLECTION).distinct()
        names = list(conservation.in_turn(names)[:limit or None])
        self.stdout.write(f"{len(names)} name{'' if len(names) == 1 else 's'} to look up.")
        failed = 0
        for position, taxon in enumerate(names, start=1):
            try:
                line = conservation.record(taxon)
            except conservation.LookupFailed as problem:
                failed += 1
                line = f"{taxon.full_name}: not looked up. {problem}"
            self.stdout.write(f"{position}/{len(names)}  {line}")
        if failed:
            self.stdout.write(f"{failed} could not be looked up. Run the command again to try them once more.")
