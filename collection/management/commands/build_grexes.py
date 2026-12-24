from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from collection import grexes


class Command(BaseCommand):
    help = (
        "Build the orchid grex lookup file from a CSV file of grexes, so that Add plant can "
        "suggest and check the names of orchid hybrids, which Kew's checklist does not hold. "
        "The file needs a column botanical_name (the genus) and a column cultivar (the grex). "
        "Run it again whenever the file has changed. No such file comes with Talisia: "
        "'Making a list of grexes' in USING.md says how to make one."
    )

    def add_arguments(self, parser):
        parser.add_argument("file", help="The CSV file of grexes. It is read and left as it is.")

    def handle(self, *args, **options):
        source = Path(options["file"])
        if not source.exists():
            raise CommandError(f"There is no file at {source}")
        try:
            count = grexes.build(source, timezone.localdate().isoformat())
        except UnicodeDecodeError:
            raise CommandError(f"{source.name} is not text in UTF-8. Save it as CSV UTF-8 and try again.")
        except ValueError as problem:
            raise CommandError(str(problem))
        size = grexes.path().stat().st_size / 1_000_000
        self.stdout.write(self.style.SUCCESS(f"{count:,} grexes ready in {grexes.path()} ({size:.0f} MB)."))
