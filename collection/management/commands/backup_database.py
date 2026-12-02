import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = (
        "Save a copy of the database. Safe to run while the site is in use, "
        "unlike copying the file by hand."
    )

    def add_arguments(self, parser):
        parser.add_argument("--to", help="Folder for the copy. Default: backups/ in the data folder")
        parser.add_argument("--keep", type=int, default=14,
                            help="How many copies to keep in that folder; older ones are deleted. Default 14")

    def handle(self, *args, **options):
        if connection.in_atomic_block:
            # The copy would wait for ever for the unfinished changes around it.
            raise CommandError("backup_database cannot run inside a database transaction.")
        folder = Path(options["to"] or settings.DATA_DIR / "backups")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"talisia-{timezone.localtime():%Y-%m-%d-%H%M%S}.sqlite3"

        connection.ensure_connection()
        copy = sqlite3.connect(target)
        try:
            connection.connection.backup(copy)
        finally:
            copy.close()

        copies = sorted(folder.glob("talisia-*.sqlite3"))
        for old in copies[: max(len(copies) - options["keep"], 0)]:
            old.unlink()
        self.stdout.write(f"Saved {target}")
