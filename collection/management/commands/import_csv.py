from django.core.management.base import BaseCommand, CommandError

from collection.importer import ImportProblem, run_import


class Command(BaseCommand):
    help = "Import a collection spreadsheet saved as CSV."

    def add_arguments(self, parser):
        parser.add_argument("path", help="The CSV file to import.")
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Show what would be imported without saving anything.",
        )
        parser.add_argument(
            "--replace", action="store_true",
            help="Delete all existing collection records first (user accounts are kept).",
        )
        parser.add_argument(
            "--no-batches", action="store_true",
            help="Give every row its own accession instead of grouping batches.",
        )
        parser.add_argument(
            "--year", type=int,
            help="Year for the numbers of undated plants (default: this year).",
        )

    def handle(self, *args, **options):
        try:
            report = run_import(
                options["path"],
                group_batches=not options["no_batches"],
                import_year=options["year"],
                replace=options["replace"],
                dry_run=options["dry_run"],
            )
        except (ImportProblem, OSError) as problem:
            raise CommandError(str(problem))
        for line in report.lines():
            self.stdout.write(line)
        self.stdout.write("")
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run: nothing was saved."))
        else:
            self.stdout.write(self.style.SUCCESS("Import saved."))
