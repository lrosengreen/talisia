from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

# Workers add and edit, but never delete, and never see values.
WORKER_MODELS = ("family", "taxon", "source", "location", "accession", "plant", "event", "photo")
WORKER_ACTIONS = ("add", "change", "view")


class Command(BaseCommand):
    help = "Create or refresh the Worker and Manager groups and their permissions."

    def handle(self, *args, **options):
        everything = Permission.objects.filter(content_type__app_label="collection")

        worker, _ = Group.objects.get_or_create(name="Worker")
        codenames = [f"{action}_{model}" for model in WORKER_MODELS for action in WORKER_ACTIONS]
        # The parts of the collection are set up by a manager. A worker passes a plant from
        # one to another on the plant's page, which needs no more than changing a plant.
        codenames.append("view_subcollection")
        worker.permissions.set(everything.filter(codename__in=codenames))

        manager, _ = Group.objects.get_or_create(name="Manager")
        manager.permissions.set(everything)

        self.stdout.write(self.style.SUCCESS("Groups ready: Worker, Manager."))
        self.stdout.write("Put each user in one group and tick 'Staff status' so they can log in.")
