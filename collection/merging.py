"""Putting together records that turned out to be one: a source entered twice under two
spellings, or plants entered as separate accessions that in fact arrived together.

One record is kept and the others are folded into it. Nothing that was recorded is
thrown away: what the kept record leaves blank is taken from the others.
"""
from django.db import transaction
from django.utils import timezone

from .models import Accession, Plant


def _joined(notes):
    """Several notes as one, each said once, in the order given."""
    said = []
    for note in notes:
        note = note.strip()
        if note and note not in said:
            said.append(note)
    return "\n".join(said)


def merge_sources(keep, others):
    """Fold `others` into the source `keep`. Returns how many accessions changed source."""
    with transaction.atomic():
        moved = Accession.objects.filter(source__in=others).update(source=keep)
        keep.kind = keep.kind or next((other.kind for other in others if other.kind), "")
        keep.notes = _joined([keep.notes, *(other.notes for other in others)])
        keep.save()
        for other in others:
            other.delete()
    return moved


# What an accession says about how its plants arrived. A blank in the one kept is filled
# from the others. Not the doubt about the name: a blank there means there is none.
ACCESSION_DETAILS = ("date_acquired", "source", "received_as", "parentage", "description")


def merge_accessions(keep, others, user=None):
    """Fold `others` into the accession `keep`. Returns the plants that moved, each with
    the number it had before.

    The accession kept keeps its number and its plants theirs. The plants of the others
    take its number with the next free letters, in the order they had. For each, the old
    number still finds it, its history says what happened and it needs a new label; all
    of that is Plant.save's doing, as for any change of number.
    """
    if any(other.taxon_id != keep.taxon_id for other in others):
        raise ValueError("Accessions with different names cannot be merged.")
    moved = []
    with transaction.atomic():
        for plant in Plant.objects.filter(accession__in=others).select_related("accession", "subcollection"):
            was, came_from = plant.number, plant.accession.number
            plant.accession, plant.suffix = keep, None
            plant._transferring = True  # the line in its history is written here, with the reason
            try:
                plant.save()
            finally:
                plant._transferring = False
            plant.events.create(
                date=timezone.localdate(), user=user, kind="renumbered",
                note=f"Was {was}. Accession {came_from} was merged into {keep.number}.",
            )
            moved.append((plant, was))
        filled = {
            name: next((getattr(other, name) for other in others if getattr(other, name)), getattr(keep, name))
            for name in ACCESSION_DETAILS if not getattr(keep, name)
        }
        filled["date_unknown"] = not (keep.date_acquired or filled.get("date_acquired")) and (
            keep.date_unknown or any(other.date_unknown for other in others)
        )
        filled["notes"] = _joined([keep.notes, *(other.notes for other in others)])
        extra = {}
        for accession in (*reversed(others), keep):  # where two say different things, the one kept wins
            extra.update(accession.extra or {})
        filled["extra"] = extra
        # Not through save(): while numbers may change, a date in another year would give
        # the accession a new number, and merging never changes the number of the one kept.
        Accession.objects.filter(pk=keep.pk).update(**filled)
        keep.refresh_from_db()
        for other in others:
            other.delete()
    return moved
