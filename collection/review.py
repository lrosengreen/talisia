"""Checking every name already in the collection against the Kew checklist.

Add plant and Edit check a name as someone types it. A name that came in from a
spreadsheet was never typed there, so most names in a collection that began as a
spreadsheet have never been checked. This goes through them all and records what Kew says
of each: matched, a synonym, only its genus known, or not found.

It is careful to change little. It fills in what a name lacks and Kew has (the author,
Kew's identifier, the native range, the family) and never replaces what is recorded. It
never renames: a synonym or a likely misspelling is marked, and a person decides, working
through them from the plant list's "Name is a synonym" and "Name not found at Kew". A name
whose status someone has set to "Set by hand" in Edit records is left entirely alone,
which is how a name kept on purpose is taken off those lists.
"""

from . import checklist
from .forms import kew_details
from .models import Family, Taxon
from .names import clean_range, clean_text

# What is filled in when the name has none, with the most that each field holds.
FILLED = {"author": 200, "native_range": 300, "powo_id": 30}


def findings(taxon):
    """What the check says of one recorded name: (status, what to fill in, Kew's family).

    None for a name set by hand. Kew's family is "" where the check found no name.
    """
    if taxon.name_status == "manual":
        return None
    result = checklist.check(taxon.botanical_name) if taxon.botanical_name else None
    if result is None or result.match is None:
        return "unmatched", {}, ""
    kew, _ = kew_details(result, taxon.cultivar)
    tidy = {"author": clean_text(kew["author"]), "native_range": clean_range(kew["native_range"]), "powo_id": kew["powo_id"]}
    fill = {
        name: tidy[name] for name, room in FILLED.items()
        if tidy[name] and len(tidy[name]) <= room and not getattr(taxon, name)
    }
    if taxon.family_id is None and kew["family"]:
        fill["family"] = (kew["family"], kew["group"])
    return kew["name_status"], fill, kew["family"]


def record(taxon, status, fill):
    """Save one name's status and the details it lacked. Only these fields are written."""
    fill = dict(fill)
    if "family" in fill:
        name, group = fill["family"]
        fill["family"] = Family.objects.filter(name__iexact=name).first() or Family.objects.create(name=name, group=group)
    Taxon.objects.filter(pk=taxon.pk).update(name_status=status, **fill)
