"""Spring cleaning: a look over the whole collection for what should not be there.

One page, reached from Utilities, that looks afresh each time it is opened and lists
three things:

- plants that may be recorded twice: plants of one name, in different accessions, with
  the same date acquired or the same old number;
- names and sources spelled nearly alike, which may be one name or one source;
- records with no plants: accessions, names and sources that no plant uses.

It changes nothing by itself. Each thing listed is put right by a person, with a page
that says what will happen and that it cannot be undone. Two of those pages are here:
keeping one record of a plant recorded twice, and deleting the records with no plants.
Merging accessions and sources is the "Merge selected" of Edit records, and a name is
corrected with Edit on a plant's page; this page hands over to them and they come back.

A plant that is Unknown (on the books, not yet found) is left out of the first list:
until the inventory has found it, nobody can say whether it is a second record.

Nothing is remembered between visits. A pair that is in fact two plants is listed
again next time.
"""
import re
from collections import Counter, defaultdict
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from django.shortcuts import redirect, render
from django.urls import reverse

from . import merging
from .models import Accession, Plant, Source, Taxon

# Merging and deleting take records away, so the page is for those who may do both.
NEEDED = [
    "collection.delete_plant", "collection.change_accession", "collection.delete_accession",
    "collection.delete_taxon", "collection.change_source", "collection.delete_source",
]
LEFT_OUT = "unknown"  # the status of a plant that has not been found yet
SHORTEST = 5          # words shorter than this are not compared letter by letter
# Said here because counting photos and history lines drops the order a list of plants has by itself.
IN_ORDER = ("accession__year", "accession__serial", "suffix")
APART = 2             # how many letters apart two spellings may be and still look alike


def plain(text):
    """Text without its capitals, spaces and punctuation, to tell whether two are one."""
    return re.sub(r"[\W_]", "", text.lower())


def letters_apart(one, other, most=APART):
    """How many letters must be changed, added or dropped to turn one word into the
    other, or `most` + 1 when it is more than `most`."""
    if abs(len(one) - len(other)) > most:
        return most + 1
    row = list(range(len(other) + 1))
    for i, a in enumerate(one, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(other, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b))
        if min(row) > most:
            return most + 1
    return min(row[-1], most + 1)


def alike(one, other):
    """Whether two words may be one word misspelled: long enough to tell, and a letter
    or two apart. Not when their figures differ: "Sale 2019" is not "Sale 2020" misspelled."""
    if one == other or min(len(one), len(other)) < SHORTEST:
        return False
    return re.sub(r"\D", "", one) == re.sub(r"\D", "", other) and letters_apart(one, other) <= APART


# Plants that may be recorded twice

def recorded_twice():
    """The groups of plants that may be one plant, or may have arrived together.

    Plants of one name whose accessions differ, and that share a date acquired or an
    old number. Each group is a dict: its name, why it is listed, its plants, and what
    differs between them.
    """
    plants = list(
        Plant.objects.exclude(status=LEFT_OUT)
        .select_related("accession__taxon", "accession__source", "location__parent")
        .annotate(photo_count=Count("photos", distinct=True), event_count=Count("events", distinct=True))
        .order_by(*IN_ORDER)
    )
    shared = defaultdict(set)  # (name, what they share, its value) -> accessions
    for plant in plants:
        accession = plant.accession
        if accession.date_acquired:
            shared[accession.taxon_id, "date", accession.date_acquired].add(accession.pk)
        if plain(plant.legacy_number):
            shared[accession.taxon_id, "old", plain(plant.legacy_number)].add(accession.pk)
    groups = []  # [accessions, why]: two that share an accession are one group
    for (_, why, _), accessions in shared.items():
        if len(accessions) < 2:
            continue
        accessions, whys = set(accessions), {why}
        for group in [group for group in groups if group[0] & accessions]:
            accessions |= group[0]
            whys |= group[1]
            groups.remove(group)
        groups.append([accessions, whys])
    waiting = Counter(Plant.objects.filter(status=LEFT_OUT).values_list("accession_id", flat=True))
    listed = []
    for accessions, whys in groups:
        rows = [plant for plant in plants if plant.accession_id in accessions]
        first = rows[0].accession

        def differs(what):
            return len({what(plant) for plant in rows}) > 1

        listed.append({
            "taxon": first.taxon,
            "why": " and ".join(
                words for key, words in (("date", "the same date acquired"), ("old", "the same old number"))
                if key in whys
            ),
            "plants": rows,
            "accessions": sorted(accessions, key=str),
            "date": None if differs(lambda plant: plant.accession.date_acquired) else first.date_acquired,
            "source": None if differs(lambda plant: plant.accession.source_id) else first.source,
            "differs": {
                "date": differs(lambda plant: plant.accession.date_acquired),
                "source": differs(lambda plant: plant.accession.source_id),
                "old": differs(lambda plant: plain(plant.legacy_number)),
                "place": differs(lambda plant: plant.location_id),
                "status": differs(lambda plant: plant.status),
            },
            "not_found": sum(waiting[accession] for accession in accessions),
        })
    listed.sort(key=lambda group: (group["taxon"].full_name.lower(), group["plants"][0].number))
    return listed


# Names and sources spelled nearly alike

def names_alike():
    """Pairs of names that may be one name: the same but for capitals, spaces and
    punctuation, or the same but for one word that is a letter or two apart."""
    names = list(Taxon.objects.annotate(plant_count=Count("accessions__plants")))
    pairs = {}

    def pair(one, other):
        one, other = sorted((one, other), key=lambda taxon: taxon.full_name)
        pairs[one.pk, other.pk] = (one, other)

    same = defaultdict(list)
    one_word_out = defaultdict(list)  # the name with one word left out -> (that word, the name)
    for taxon in names:
        same[plain(taxon.full_name)].append(taxon)
        words = taxon.full_name.lower().split()
        for at, word in enumerate(words):
            one_word_out[at, tuple(words[:at] + words[at + 1:])].append((plain(word), taxon))
    for group in same.values():
        for at, one in enumerate(group):
            for other in group[at + 1:]:
                pair(one, other)
    for group in one_word_out.values():
        for at, (word, one) in enumerate(group):
            for other_word, other in group[at + 1:]:
                if alike(word, other_word):
                    pair(one, other)
    found = []
    for one, other in sorted(pairs.values(), key=lambda pair: pair[0].full_name.lower()):
        found.append({"one": one, "other": other, "use_one": _rename(other, one), "use_other": _rename(one, other)})
    return found


def _rename(wrong, right):
    """The address of Edit, on a plant called `wrong`, with `right` offered as the name
    for every plant called that. "" when no plant has the name."""
    plant = Plant.objects.filter(accession__taxon=wrong).first()
    if plant is None:
        return ""
    asked = urlencode({"name": right.full_name, "scope": "all", "next": reverse("spring_cleaning")})
    return reverse("edit_plant", args=[plant.pk]) + "?" + asked


def sources_alike():
    """Pairs of sources that may be one source, by the same rule as for names but on the
    whole name, since a source's name is short."""
    sources = list(Source.objects.annotate(accession_count=Count("accessions")).order_by("name"))
    found = []
    for at, one in enumerate(sources):
        for other in sources[at + 1:]:
            a, b = plain(one.name), plain(other.name)
            if a and (a == b or alike(a, b)):
                found.append({"one": one, "other": other})
    return found


# Records with no plants

def no_plants():
    """The accessions, names and sources that no plant uses, each with whether it is
    offered ticked. One that carries notes is not: somebody wrote them."""
    accessions = [
        {"record": accession, "ticked": not (accession.notes or accession.description or accession.parentage),
         "said": "has notes" if accession.notes or accession.description or accession.parentage else ""}
        for accession in Accession.objects.filter(plants__isnull=True).select_related("taxon", "source")
    ]

    def rows(model, role):
        found = []
        for record in model.objects.exclude(accessions__plants__isnull=False).prefetch_related("accessions"):
            # Any accession it still has is one of those above: it can go once they have.
            held = [accession.number for accession in record.accessions.all()]
            noted = bool(getattr(record, "notes", "") or getattr(record, "care_notes", ""))
            said = [f"{role} {', '.join(held)}, which goes first"] if held else []
            found.append({
                "record": record, "ticked": not noted,
                "said": "; ".join(said + (["has notes"] if noted else [])),
            })
        return found

    return {
        "accessions": accessions,
        "names": rows(Taxon, "the name of"),
        "sources": rows(Source, "the source of"),
    }


# The pages

@login_required
@permission_required(NEEDED, raise_exception=True)
def page(request):
    """Everything found, each with what can be done about it."""
    names, sources, unused = names_alike(), sources_alike(), no_plants()
    return render(request, "collection/spring_cleaning.html", {
        "plants": Plant.objects.count(),
        "accessions": Accession.objects.count(),
        "left_out": Plant.objects.filter(status=LEFT_OUT).count(),
        "twice": recorded_twice(),
        "names": names,
        "sources": sources,
        "alike_count": len(names) + len(sources),
        "unused": unused,
        "unused_count": sum(len(rows) for rows in unused.values()),
        "merge_accessions": reverse("admin:collection_accession_changelist"),
        "merge_sources": reverse("admin:collection_source_changelist"),
    })


@login_required
@permission_required(NEEDED, raise_exception=True)
def one_plant(request):
    """One plant that was recorded more than once: asks which record to keep, says what
    becomes of the others, and then folds them into it."""
    asked = request.POST.getlist("plant") or request.GET.getlist("plant")
    try:
        plants = list(
            Plant.objects.filter(pk__in=asked)
            .select_related("accession__taxon", "accession__source", "location__parent")
            .annotate(photo_count=Count("photos", distinct=True), event_count=Count("events", distinct=True))
        .order_by(*IN_ORDER)
        )
    except (ValueError, TypeError, ValidationError):  # not the id of a plant
        plants = []
    # Opened from a plant's page (Remove or merge) it goes back there, and ends on the record kept.
    asked_from = request.POST.get("from") or request.GET.get("from")
    came_from = next((plant for plant in plants if str(plant.pk) == asked_from), None)
    back = reverse("remove_plant", args=[came_from.pk]) if came_from else reverse("spring_cleaning")
    if len(plants) < 2 or len({plant.accession.taxon_id for plant in plants}) > 1:
        # Put right from another page meanwhile, or not an address this page gave out.
        messages.error(request, "Those records are no longer there to be compared.")
        return redirect(back)
    error = ""
    if request.method == "POST":
        keep = next((plant for plant in plants if str(plant.pk) == request.POST.get("keep")), None)
        if len(plants) == 2:
            others = [plant for plant in plants if plant != keep]
        else:
            same = request.POST.getlist("same")
            others = [plant for plant in plants if str(plant.pk) in same and plant != keep]
        if keep is None:
            error = "Choose the record to keep."
        elif not others:
            error = "Tick the records that are the same plant as the one you keep."
        else:
            numbers = ", ".join(other.number for other in others)
            with transaction.atomic():
                # Listed under Recent actions in Edit records, like anything deleted there.
                LogEntry.objects.log_actions(request.user.pk, others, DELETION)
                emptied = merging.fold_plants(keep, others, request.user)
            said = f"{numbers} {'was' if len(others) == 1 else 'were'} folded into {keep.number}, which is kept."
            if emptied:
                said += f" Removed with {'it' if len(emptied) == 1 else 'them'}: accession {', '.join(emptied)}."
            messages.success(request, said)
            return redirect(keep if came_from else back)
    return render(request, "collection/one_plant.html", {
        "plants": plants, "taxon": plants[0].accession.taxon, "error": error, "several": len(plants) > 2,
        "came_from": came_from, "back": back,
        "kept": request.POST.get("keep", ""), "same": request.POST.getlist("same"),
    })


@login_required
@permission_required(NEEDED, raise_exception=True)
def delete_unused(request):
    """Deletes the ticked records with no plants, once a page has listed them."""
    asked = request.POST if request.method == "POST" else request.GET
    unused = no_plants()
    chosen = {
        kind: [row["record"] for row in rows if str(row["record"].pk) in asked.getlist(kind)]
        for kind, rows in unused.items()
    }
    count = sum(len(records) for records in chosen.values())
    back = reverse("spring_cleaning")
    if not count:
        messages.error(request, "Nothing was ticked.")
        return redirect(back + "#no-plants")
    if request.method == "POST":
        deleted, kept = [], []
        # Accessions first: a name or a source can only go once no accession has it.
        for kind in ("accessions", "names", "sources"):
            for record in chosen[kind]:
                try:
                    with transaction.atomic():
                        LogEntry.objects.log_actions(request.user.pk, [record], DELETION, single_object=True)
                        record.delete()
                    deleted.append(str(record))
                except ProtectedError:
                    kept.append(str(record))
        if deleted:
            messages.success(request, f"Deleted {len(deleted)} record{'' if len(deleted) == 1 else 's'}: {', '.join(deleted)}.")
        if kept:
            messages.warning(request, f"Kept, because an accession still uses {'it' if len(kept) == 1 else 'them'}: {', '.join(kept)}.")
        return redirect(back + "#no-plants")
    return render(request, "collection/delete_unused.html", {"chosen": chosen, "count": count})
