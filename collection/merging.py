"""Putting together records that turned out to be one: a source entered twice under two
spellings, or plants entered as separate accessions that in fact arrived together.

One record is kept and the others are folded into it. Nothing that was recorded is
thrown away: what the kept record leaves blank is taken from the others.

The same is done for one plant that was recorded twice: one record is kept, and what the
others say, with their photos and history, becomes its own.

And the other way round: plants entered as one accession that did not arrive together
are moved, one or several at a time, to the accession they belong to.
"""
import re

from django.db import transaction
from django.utils import timezone

from .models import ALSO, Accession, Plant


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
        _fill_accession(keep, others)
        for other in others:
            other.delete()
    return moved


def _fill_accession(keep, others):
    """Give the accession `keep` what it lacks and `others` have: its blanks are filled
    from them, and notes are joined."""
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


def _plain(number):
    """An old number without its spaces, hyphens and capitals, to tell whether two are one."""
    return re.sub(r"[^0-9a-z]", "", number.lower())


def fold_plants(keep, others, user=None):
    """Fold `others` into the plant `keep`: records of one plant that was entered more
    than once. Returns the numbers of the accessions that were removed with them.

    The record kept stands as it is, number and label and all. What it leaves blank
    (old number, location, value, the plant it was propagated from, a job to do) is
    taken from the others; the later inventory check is the one it shows; notes are
    joined. The photos and the history of the others become its own. An old number of
    theirs that it does not carry is written in its notes, and the numbers they had in
    Talisia still find it. Each of the others is then removed. Where that leaves its
    accession with no plant, the accession kept takes what it lacks from that one, and
    it is removed too.
    """
    others = list(others)
    if keep in others:
        raise ValueError("The record kept cannot be folded into itself.")
    if any(other.accession.taxon_id != keep.accession.taxon_id for other in others):
        raise ValueError("Records with different names are not one plant.")
    emptied = []
    with transaction.atomic():
        notes, former = [keep.notes], keep.former_numbers.split()
        for other in others:
            if other.legacy_number and not keep.legacy_number:
                keep.legacy_number = other.legacy_number
            elif other.legacy_number and _plain(other.legacy_number) != _plain(keep.legacy_number):
                notes.append(f"{ALSO} {other.legacy_number}.")
            if keep.location_id is None:
                keep.location = other.location
            if keep.propagated_from_id is None and other.propagated_from_id != keep.pk:
                keep.propagated_from = other.propagated_from
            if keep.value is None and other.value is not None:
                keep.value, keep.value_basis = other.value, other.value_basis
            if other.last_checked and (not keep.last_checked or other.last_checked > keep.last_checked):
                keep.last_checked, keep.last_check_result = other.last_checked, other.last_check_result
            if other.todo and not keep.todo:
                keep.todo, keep.todo_done = other.todo, other.todo_done
            elif other.todo and other.todo != keep.todo:
                notes.append(f"To do, from {other.number}: {other.todo}")
            notes.append(other.notes)
            former += [*other.former_numbers.split(), other.number]
            keep.extra = {**(other.extra or {}), **(keep.extra or {})}  # the one kept wins
            other.photos.update(plant=keep)
            other.events.update(plant=keep)
            other.propagations.exclude(pk=keep.pk).update(propagated_from=keep)
        keep.notes = _joined(notes)
        said = []
        for number in former:  # each said once, and never the number it has now
            if number != keep.number and number not in said:
                said.append(number)
        keep.former_numbers = " ".join(said)[-300:].lstrip()
        keep.save()
        for other in others:
            left = other.accession
            keep.events.create(
                date=timezone.localdate(), user=user, kind="note",
                note=f"{other.number} was a second record of this plant, and was folded into this one.",
            )
            other.delete()
            if left.pk != keep.accession_id and not left.plants.exists():
                _fill_accession(keep.accession, [left])
                emptied.append(left.number)
                left.delete()
    return emptied


# What a new accession made for plants that are moved out of another starts with: all
# that the one they leave says. It is put right afterwards, on Edit.
COPIED = ("prefix", "year", "taxon", "id_qualifier", "date_acquired", "date_unknown", "source",
          "received_as", "parentage", "description", "notes")


def move_plants(plants, to=None, user=None):
    """Move plants of one accession to the accession `to`, or with no `to` to a new one
    that starts as a copy of theirs. Returns the plants, each with the number it had
    before, and the accession they are in now.

    Each takes the number of the accession it joins with the next free letters, or the
    letters it had there if it is going back. As for any change of number the old one
    still finds it and it needs a new label, which is Plant.save's doing; its history
    says where it came from. The accession it leaves is left as it is, even with no
    plants: nothing is removed here.
    """
    plants = list(plants)
    left = plants[0].accession
    if any(plant.accession_id != left.pk for plant in plants):
        raise ValueError("Plants are moved from one accession at a time.")
    if to is None and len(plants) == left.plants.count():
        raise ValueError(f"A new accession for every plant of {left.number} would only renumber it.")
    if to is not None and to.pk == left.pk:
        raise ValueError(f"The plants are already in {left.number}.")
    if to is not None and to.taxon_id != left.taxon_id:
        raise ValueError("Plants are moved between accessions of the same name.")
    moved = []
    with transaction.atomic():
        made = to is None
        if made:
            to = Accession.objects.create(
                **{name: getattr(left, name) for name in COPIED}, extra=dict(left.extra or {})
            )
        # The letters a plant had here before, if it is coming back and they are still free.
        taken = set(to.plants.values_list("suffix", flat=True))
        had = {plant: position for position, plant in to.positions_left().items() if position not in taken}
        for plant in plants:
            was = plant.number
            plant.accession, plant.suffix = to, had.get(plant.pk)
            plant._transferring = True  # the line in its history is written here, with the reason
            try:
                plant.save()
            finally:
                plant._transferring = False
            plant.events.create(
                date=timezone.localdate(), user=user, kind="renumbered",
                note=f"Was {was}. Moved from accession {left.number} to {to.number}"
                     + (", a new accession." if made else "."),
            )
            moved.append((plant, was))
    return moved, to
