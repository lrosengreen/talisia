import tempfile
import urllib.request
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from collection import checklist


class Command(BaseCommand):
    help = (
        "Build the name lookup file from Kew's World Checklist of Vascular Plants, "
        "so that Add plant can check names and fill in author, family and native range. "
        "Run it again whenever you want Kew's latest names."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            help="A copy of wcvp.zip or wcvp_names.csv already on this computer. "
                 "Without this, the file (about 85 MB) is downloaded from Kew.",
        )

    def handle(self, *args, **options):
        if options["file"]:
            source = Path(options["file"])
            if not source.exists():
                raise CommandError(f"There is no file at {source}")
            self.build(source)
            return
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "wcvp.zip"
            self.stdout.write(f"Downloading {checklist.DOWNLOAD_URL} ...")
            try:
                urllib.request.urlretrieve(checklist.DOWNLOAD_URL, source)
            except OSError as problem:
                raise CommandError(f"The download failed: {problem}")
            self.build(source)

    def build(self, source):
        self.stdout.write("Building the lookup file; this takes a minute or two ...")
        count = checklist.build(source, timezone.localdate().isoformat())
        size = checklist.path().stat().st_size / 1_000_000
        self.stdout.write(self.style.SUCCESS(
            f"{count:,} names ready in {checklist.path()} ({size:.0f} MB)."
        ))
