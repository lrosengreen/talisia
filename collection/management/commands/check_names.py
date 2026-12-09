from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from collection import checklist, choices, review
from collection.models import Taxon


class Command(BaseCommand):
    help = (
        "Check every name in the collection against the Kew checklist and say what it "
        "finds. Nothing is changed unless --save is given. With --save, each name's status "
        "is recorded and the details it lacks (author, Kew ID, native range, family) are "
        "filled in; nothing recorded is replaced and no name is changed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--save", action="store_true", help="Record what is found. Without it, only report.")

    def handle(self, *args, save=False, **options):
        if not checklist.available():
            raise CommandError("Name checking is not set up here. Run build_names first.")
        statuses, fills, differing, by_hand = Counter(), Counter(), [], 0
        names = Taxon.objects.select_related("family").order_by("full_name")
        for taxon in names:
            found = review.findings(taxon)
            if found is None:
                by_hand += 1
                continue
            status, fill, kew_family = found
            statuses[status] += 1
            fills.update(fill.keys())
            if taxon.family and kew_family and taxon.family.name.lower() != kew_family.lower():
                differing.append(f"  {taxon.full_name}: recorded in {taxon.family.name}, Kew has {kew_family}")
            if save:
                review.record(taxon, status, fill)

        say, labels = self.stdout.write, dict(choices.NAME_STATUSES)
        say(f"{sum(statuses.values()) + by_hand} names checked against Kew's checklist ({checklist.version()}).")
        for status in ("matched", "genus", "synonym", "unmatched"):
            say(f"  {statuses[status]:5d}  {labels[status]}")
        if by_hand:
            say(f"  {by_hand:5d}  {labels['manual']}, so left alone")
        say(
            "Details that are blank and Kew can fill: "
            f"author for {fills['author']}, Kew ID for {fills['powo_id']}, "
            f"native range for {fills['native_range']}, family for {fills['family']}."
        )
        if differing:
            say(f"{len(differing)} names are recorded in a different family from Kew's. They are left as they are:")
            for line in differing:
                say(line)
        if save:
            say(self.style.SUCCESS(
                "Recorded. In the plant list, Missing… now finds the plants whose name is a "
                "synonym or was not found at Kew."
            ))
        else:
            say("Nothing was changed. Run it again with --save to record this.")
