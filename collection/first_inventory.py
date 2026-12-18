"""The first inventory: finding plants by the old number on their tag. TEMPORARY.

Most plants that came in from a spreadsheet still carry a tag with their old number and
nothing else, and nobody yet knows which of them are still alive. This page is for walking
through a greenhouse with a phone: choose the place once, type the number off each tag,
and Talisia records the plant as present there and puts it down as needing a new label.

A spreadsheet's plants come in as alive, which nobody has checked. Before starting, the
status of every plant of the subcollection that has never been checked is set to Unknown.
A plant that is found becomes alive again. Labels are only ever made for plants that are
alive, so they are made for the plants that were found and for no others.

Some tags carry a number from an earlier list that Talisia has never been given, with
letters in front. Such a list can be put beside the database as a spreadsheet (see
old_list below). A number typed from one of those tags is then looked up there: the page
says what the list knows, asks which plant of that name it is, and adds it as a new plant
at one press if it is none of them. A name typed in the box opens Add a plant.

A plant written into a later list under a new number usually lost those details on the
way. So the lists are also looked in by name: a plant found by its own number is offered
the details of the rows of its species, in Edit, and a name typed to add a plant can be
added as one of those rows at one press.

A plant added at one press has never been photographed, so its entry has a button that
opens the phone's camera. The photo is saved as on the plant's own page.

It is all here, so that it can be taken out when the first inventory is done: this file,
templates/collection/first_inventory.html and _first_inventory_log.html, the address in
urls.py, the link on the Check page, the lines marked TEMPORARY in views.py (edit_plant
and add_plant), add_plant.html and _name_found.html, and FirstInventoryTests. The Unknown
status is not part of it and stays (choices.py, Plant.record_check).
"""

import difflib
import re
from datetime import date
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from . import importer, photos
from .forms import AddPlantForm, suggestions, use_label
from .models import Event, Location, Plant, Subcollection, Taxon, one_line

KEPT = 30  # how many of the latest entries the page shows, and can undo
SHOWN = 6  # how many rows of a list are offered for one name


def _digits(text):
    return re.sub(r"\D", "", text)


def _letters_and_digits(text):
    return re.sub(r"[^0-9a-z]", "", text.lower())


def matches(plants, typed):
    """The plants whose old number is the one typed.

    A phone's number keys have no hyphen, so a number typed as digits alone finds an old
    number with the same digits: 2019142 finds 2019-142. Anything else typed is compared
    letter for letter and digit for digit, ignoring capitals, spaces and punctuation.
    """
    typed = typed.strip()
    if not _letters_and_digits(typed):
        return []
    if typed.isdigit():
        return [plant for plant in plants if _digits(plant.legacy_number) == typed]
    wanted = _letters_and_digits(typed)
    return [plant for plant in plants if _letters_and_digits(plant.legacy_number) == wanted]


# Lists of old numbers that Talisia was never given, as spreadsheets in the data folder.
# The letters in a file's name are the letters on the tags: old-numbers-AB.csv holds AB1,
# AB2 and so on, with the columns of a spreadsheet that could be imported and the bare
# number in its number column.
LIST_FILES = "old-numbers-"
ALSO = "Also carried the old number"  # how a plant's notes say it had a second one
_lists = {}  # file -> (when it was last changed, its rows by number as typed)


def old_list():
    """Every row of the lists of old numbers, by its number in small letters: ab453."""
    rows = {}
    for path in sorted(settings.DATA_DIR.glob(LIST_FILES + "*.csv")):
        letters = path.stem[len(LIST_FILES):]
        if not re.fullmatch(r"[A-Za-z]+", letters):
            continue  # without letters its numbers could not be told from any others
        changed = path.stat().st_mtime
        if _lists.get(path, (None,))[0] != changed:
            try:
                read = importer.read_rows(path, importer.Report())
            except (importer.ImportProblem, OSError):
                read = []
            _lists[path] = (changed, {
                _letters_and_digits(letters + row["legacy_number"]): {**row, "old": letters + row["legacy_number"]}
                for row in read if _digits(row["legacy_number"])
            })
        rows.update(_lists[path][1])
    return rows


def listed(typed):
    """What a list of old numbers says about a number, or None."""
    wanted = _letters_and_digits(typed or "")
    return old_list().get(wanted) if re.search(r"[a-z]", wanted) and re.search(r"\d", wanted) else None


def _details(row):
    """What a list knows of how a plant was acquired, as a few words."""
    parts = []
    if row["date_acquired"]:
        parts.append("acquired " + date_format(row["date_acquired"]))
    if row["source"]:
        parts.append("from " + row["source"])
    if row["value"] is not None:
        parts.append(f"${row['value']:,.2f}")
    return ", ".join(parts)


def _species(name):
    """The first two words of a name, which is as far as two lists can be relied on to agree."""
    return " ".join(re.sub(r"[^a-z\s-]", " ", name.lower()).split()[:2])


def _nearest(wanted, species):
    """A species among others as it is spelled there: the same, or a letter or two off. Two
    lists typed by hand seldom spell alike. "" if there is none."""
    if wanted in species:
        return wanted
    return next(iter(difflib.get_close_matches(wanted, species, n=1, cutoff=0.9)), "")


def _carried():
    """The old numbers that plants carry already, as their old number or in a note of a second one."""
    carried = {_letters_and_digits(old) for old in Plant.objects.exclude(legacy_number="").values_list("legacy_number", flat=True)}
    for notes in Plant.objects.filter(notes__contains=ALSO).values_list("notes", flat=True):
        carried.update(_letters_and_digits(old) for old in re.findall(ALSO + r" (\S+?)\.", notes))
    return carried


def of_species(name):
    """The rows of the lists that are probably plants of a name: of its species, and not
    yet accounted for, in that no plant carries their number.

    Two lists seldom spell alike, so when no row has the species, the one spelled a letter
    or two differently counts. Rows with the whole name, cultivar and all, are given alone
    when there are any. A genus by itself says too little and finds nothing.
    """
    wanted = _species(name)
    if len(wanted.split()) < 2:
        return []
    by_species = {}
    for row in old_list().values():
        by_species.setdefault(_species(row["full_name"]), []).append(row)
    rows = by_species.get(_nearest(wanted, by_species), [])
    if rows:
        carried = _carried()
        rows = [row for row in rows if _letters_and_digits(row["old"]) not in carried]
    whole = [row for row in rows if _letters_and_digits(row["full_name"]) == _letters_and_digits(name)]
    return whole or rows


def _offered(row):
    """A row of a list as an entry of the log shows it."""
    return {"old": row["old"], "name": row["full_name"], "details": _details(row)}


def _fill_address(plant, row):
    """Edit for a plant, with the list's details in its blanks and this page to come back to."""
    return f"{reverse('edit_plant', args=[plant.pk])}?{urlencode({'list': row['old'], 'next': reverse('first_inventory')})}"


def _offer(entry, plant, row=None, chosen=False):
    """Put on a found plant's entry the rows of the lists whose details could go in its blanks.

    The row of the plant's own number, when it has one and the names agree; otherwise the
    rows of its species. A plant with nothing missing is offered nothing, unless the row is
    one that was chosen for it by hand.
    """
    name = plant.accession.taxon.full_name
    no_date = plant.accession.date_acquired is None and not plant.accession.date_unknown
    missing = no_date or plant.accession.source_id is None or plant.value is None
    if row and chosen:
        rows, said = [row], f"{row['old']} on the list of old numbers"
    elif not missing:
        return
    elif row and _species(row["full_name"]) == _species(name):
        rows, said = [row], "It is on the list of old numbers"
    else:
        rows = [each for each in of_species(name) if _details(each)]
        said = "The list of old numbers has " + ("a plant" if len(rows) == 1 else f"{len(rows)} plants") + " of this name"
    if rows:
        entry.update(
            listed=said, more=max(0, len(rows) - SHOWN),
            fills=[{**_offered(each), "href": _fill_address(plant, each)} for each in rows[:SHOWN]],
        )


def fill_blanks(request, plant, values):
    """For Edit, opened from this page: put what a list says about an old number into the
    blanks of a plant's form. Nothing already recorded is changed, and nothing is saved
    until the form is."""
    row = listed(request.GET.get("list"))
    if not row:
        return
    filled = []
    if not values["date_acquired"] and row["date_acquired"]:
        values["date_acquired"] = row["date_acquired"]
        filled.append("the date acquired")
    if not values["source"] and row["source"]:
        values["source"] = row["source"]
        filled.append("where it came from")
    if values["value"] is None and row["value"] is not None and request.user.has_perm("collection.view_values"):
        values.update(value=row["value"], value_basis="purchase")
        filled.append("its value")
    if not values["legacy_number"]:
        values["legacy_number"] = row["old"]
        filled.append("its old number")
    elif _letters_and_digits(values["legacy_number"]) != _letters_and_digits(row["old"]) and row["old"] not in values["notes"]:
        # It has an old number already, which stays. The second one goes in the notes.
        values["notes"] = "\n".join(part for part in (values["notes"], f"{ALSO} {row['old']}.") if part)
        filled.append("a note of this old number")
    if filled:
        messages.info(request, (
            f"Filled in from the list of old numbers, as {row['old']}: {', '.join(filled)}. "
            "Check them, then choose Save. Nothing is saved until then."
        ))
    else:
        messages.info(request, f"The list of old numbers has nothing to add for {row['old']}.")


def as_label(typed):
    """For Add a plant, opened from this page: a list's row in the shape of a label that
    has been read, so that the form is filled in the same way."""
    row = listed(typed)
    if not row:
        return None
    return {
        "common_name": row["common_name"], "family": row["family"], "native_range": row["native_range"],
        "source": row["source"], "acquired": row["date_acquired"].isoformat() if row["date_acquired"] else "",
        "value": str(row["value"]) if row["value"] is not None else "",
        "number": row["old"], "other_text": row["notes"], "from_list": row["old"],
    }


def _described(plant):
    return {
        "plant": str(plant.pk), "old": plant.legacy_number, "number": plant.number,
        "name": plant.accession.taxon.full_name, "place": plant.location.path if plant.location else "",
    }


def found(plant, place, user):
    """Record a plant as found at a place: alive, there, and needing a label. Returns the
    log entry.

    A plant with no place recorded is simply put there. One recorded somewhere else is
    moved, which its history says. A plant whose status was unknown, or dead, is alive.
    The entry carries what is needed to undo all of it.
    """
    before = {
        "location_id": str(plant.location_id) if plant.location_id else None,
        "last_checked": plant.last_checked.isoformat() if plant.last_checked else None,
        "last_check_result": plant.last_check_result, "status": plant.status, "todo": plant.todo,
        "label_exported_on": plant.label_exported_on.isoformat() if plant.label_exported_on else None,
    }
    was = plant.location.path if plant.location else ""
    with transaction.atomic():
        if plant.location_id is None:
            plant.location = place
            event = plant.record_check("present", user=user, note="Found at the first inventory; no place was recorded before.")
        elif plant.location_id != place.pk:
            event = plant.record_check("wrong_location", user=user, location=place)
        else:
            event = plant.record_check("present", user=user)
        Plant.objects.filter(pk=plant.pk).update(label_exported_on=None)
    repeated = getattr(event, "repeated", False)
    entry = {
        "kind": "found", **_described(plant), "todo": plant.todo,
        "undo": {"before": before, "event": None if repeated else str(event.pk)},
    }
    if repeated:
        entry["note"] = "Already recorded here today."
    elif was and was != place.path:
        entry["note"] = f"Moved from {was}."
    return entry


def _plants_of(plants, name):
    """The plants of a name's species, however that is spelled among them."""
    plants = list(plants.select_related("accession__taxon", "location__parent").order_by("last_checked"))
    by_species = {}
    for plant in plants:
        by_species.setdefault(_species(plant.accession.taxon.full_name), []).append(plant)
    return by_species.get(_nearest(_species(name), by_species), [])


def _question(row, typed, mine):
    """The entry that asks which plant a row of a list is: one of its name in the part being
    counted, or one of its name in any part that was acquired on the same day."""
    same_day = _plants_of(Plant.objects.filter(accession__date_acquired=row["date_acquired"]), row["full_name"]) if row["date_acquired"] else []
    plants = same_day + [plant for plant in _plants_of(mine, row["full_name"]) if plant not in same_day]
    return {
        "kind": "listed", "typed": typed, "old": row["old"], "name": row["full_name"], "details": _details(row),
        "choices": [_described(plant) for plant in plants[:8]], "same_day": len(same_day),
    }


def add_from(row, part, place, user):
    """Add the plant of a list's row and record it as found at a place. Returns the log entry,
    or None if Add a plant would not take the row as it stands.

    It is added as Add a plant would add it if it were opened for the row and saved as it
    opened, with the row's notes as the plant's.
    """
    with_values = user.has_perm("collection.view_values")
    initial, checked = suggestions(row["full_name"])
    use_label(initial, as_label(row["old"]), with_values)
    initial.update(location=place.pk, subcollection=part.pk, notes=row["notes"], id_qualifier=row["qualifier"])
    form = AddPlantForm({name: "" if value is None else str(value) for name, value in initial.items()}, with_values=with_values)
    if not form.is_valid():
        return None
    known = Taxon.objects.filter(full_name__iexact=form.cleaned_data["full_name"]).exists()
    plant = form.save()[0]
    entry = found(plant, place, user)
    entry.update(added=_details(row) or "no details", undo={"added": True, "name": not known})
    check = checked["check"]
    if check and check.kind == "synonym":
        entry["note"] = f"Kew has this name as a synonym of {check.accepted.name}."
    elif check and check.match is None:
        entry["note"] = "Kew does not know this name as it is spelled."
    return entry


def _take_back(entry, with_name):
    """Delete a plant that an entry added, unless more has been done with it since."""
    plant = Plant.objects.select_related("accession__taxon").filter(pk=entry["plant"]).first()
    if plant is None:
        return True
    accession, taxon = plant.accession, plant.accession.taxon
    if plant.photos.exists() or plant.label_exported_on or plant.events.count() > 1 or accession.plants.count() > 1:
        return False
    plant.delete()
    accession.delete()
    if with_name and not taxon.accessions.exists():
        taxon.delete()
    return True


def undo(entry):
    """Put a plant back as it was before an entry, and take the entry's line out of its
    history. A plant that the entry added is deleted."""
    told = entry.pop("undo", None)
    if not told:
        return
    if "added" in told:
        with transaction.atomic():
            if _take_back(entry, told["name"]):
                entry["kind"] = "undone"
            else:
                entry["note"] = "It is kept: more has been recorded for it since it was added."
        return
    before = told["before"]
    with transaction.atomic():
        if told["event"]:
            Event.objects.filter(pk=told["event"], plant_id=entry["plant"]).delete()
        Plant.objects.filter(pk=entry["plant"]).update(
            location_id=before["location_id"], status=before["status"],
            last_checked=before["last_checked"], last_check_result=before["last_check_result"],
            label_exported_on=before["label_exported_on"],
        )
        Plant.write_todo(entry["plant"], before.get("todo", ""))
    entry["kind"] = "undone"


def photograph(entry, upload, taken, user):
    """Save a picture sent from a plant's entry as a photo of the plant. The entry says how
    it went: how many it has had, or why this one could not be used.

    `taken` is the day the browser believes the picture is from, as on the plant's page.
    """
    plant = Plant.objects.filter(pk=entry["plant"]).first()
    entry.pop("photo_problem", None)
    if plant is None or upload is None:
        return
    try:
        day = date.fromisoformat(taken or "")
    except ValueError:
        day = None
    try:
        photos.add(plant, upload, user, day)
    except photos.PhotoError as problem:
        entry["photo_problem"] = str(problem)
    else:
        entry["photos"] = entry.get("photos", 0) + 1


def _chosen(model, value):
    try:
        return model.objects.filter(pk=value or None).first()
    except (ValueError, ValidationError):  # not an id at all
        return None


def _ready_to_add(session, part, place):
    """So that Add a plant opens for the part of the collection and the place being walked."""
    session["subcollection"] = str(part.pk)
    session["last_location"] = {"id": str(place.pk), "at": timezone.now().timestamp()}


@login_required
@permission_required(["collection.add_event", "collection.change_plant"], raise_exception=True)
def page(request):
    session = request.session
    state = session.setdefault("first_inventory", {"sub": None, "place": None, "log": [], "next": 1})
    for name in ("sub", "place"):
        if name in request.POST:
            state[name] = request.POST[name] or None
    # Until one is chosen, the part of the collection with the most plants.
    part = _chosen(Subcollection, state["sub"]) or Subcollection.objects.annotate(size=Count("plants")).order_by("-size").first()
    place = _chosen(Location, state["place"])
    log = state["log"]
    mine = Plant.objects.filter(subcollection=part) if part else Plant.objects.none()
    # Down as alive on a spreadsheet's word alone.
    waiting = mine.filter(status="alive", last_checked__isnull=True)

    def add(entry):
        entry["id"] = state["next"]
        state["next"] += 1
        log.insert(0, entry)
        del log[KEPT:]

    go = ""  # another page to open, when what was typed asks for one
    if request.method == "POST":
        typed = request.POST.get("old", "").strip()
        if "start" in request.POST:
            count = waiting.update(status="unknown")
            add({"kind": "said", "text": f"The status of {count:,} plants of {part.name} that have never been checked is now Unknown."})
        elif "undo" in request.POST:
            for entry in log:
                if str(entry["id"]) == request.POST["undo"]:
                    undo(entry)
        elif "todo" in request.POST:
            # A job for a plant just found, written while standing at it. It goes on the To do list.
            for entry in log:
                if str(entry["id"]) == request.POST["todo"] and entry["kind"] == "found":
                    entry["todo"] = one_line(request.POST.get("text", ""))
                    Plant.write_todo(entry["plant"], entry["todo"])
        elif "photo" in request.POST:
            # A photo of a plant just added, taken while standing at it.
            if not request.user.has_perm("collection.add_photo"):
                raise PermissionDenied
            for entry in log:
                if str(entry["id"]) == request.POST["photo"] and entry["kind"] == "found":
                    photograph(entry, request.FILES.get("photos"), request.POST.get("taken"), request.user)
        elif "plant" in request.POST or "add" in request.POST or typed:
            if place is None:
                add({"kind": "said", "text": "Choose where you are first, so that the plant can be recorded there."})
            elif "plant" in request.POST:
                # One of the plants a question offered, chosen from its list.
                asked = next((
                    entry for entry in log if entry["kind"] in ("choose", "listed")
                    and request.POST["plant"] in [choice["plant"] for choice in entry["choices"]]
                ), None)
                plant = asked and Plant.objects.select_related("accession__taxon", "location__parent").filter(pk=request.POST["plant"]).first()
                if plant:
                    log.remove(asked)  # the question has served, and goes
                    entry = found(plant, place, request.user)
                    _offer(entry, plant, listed(asked["old"]) if asked["kind"] == "listed" else None, chosen=True)
                    add(entry)
            elif "add" in request.POST:
                # A row of a list that an entry offered, to be added as a new plant.
                if not request.user.has_perm("collection.add_plant"):
                    raise PermissionDenied
                old = request.POST["add"]
                asked = next((
                    entry for entry in log if (entry["kind"] == "listed" and entry["old"] == old)
                    or (entry["kind"] == "named" and old in [each["old"] for each in entry["rows"]])
                ), None)
                row = asked and listed(old)
                if row:
                    log.remove(asked)
                    question = _question(row, old, mine)
                    with transaction.atomic():  # so that a button pressed twice adds one plant
                        here = matches(Plant.objects.exclude(legacy_number="").select_related("accession__taxon", "location__parent"), old)
                        if here:
                            add(found(here[0], place, request.user))
                        elif asked["kind"] == "named" and question["same_day"]:
                            # It may be here already under another number, which typing a name did not ask.
                            add(question)
                        else:
                            entry = add_from(row, part, place, request.user)
                            if entry:
                                add(entry)
                            else:
                                _ready_to_add(session, part, place)
                                go = f"{reverse('add_plant')}?{urlencode({'name': row['full_name'], 'list': row['old']})}"
                                add({"kind": "said", "text": f"Add a plant was opened for {row['old']}, which needs a look before it is saved."})
            else:
                wanted = Plant.objects.exclude(legacy_number="").select_related("accession__taxon", "accession__source", "location__parent")
                hits = matches(wanted.filter(subcollection=part), typed)
                row = listed(typed)
                lettered = bool(re.search(r"[a-z]", typed, re.I)) and bool(_digits(typed))
                if not hits and lettered:
                    # A number with letters is another list's, so its plant may belong to another part.
                    hits = matches(wanted.exclude(subcollection=part), typed)
                if len(hits) == 1:
                    entry = found(hits[0], place, request.user)
                    _offer(entry, hits[0], row)
                    add(entry)
                elif hits:
                    add({"kind": "choose", "typed": typed, "choices": [_described(plant) for plant in hits]})
                elif row:
                    # A number Talisia has never been given. It is probably a plant recorded
                    # here under some other number, and one of that name.
                    add(_question(row, typed, mine))
                elif not _digits(typed) and len(_letters_and_digits(typed)) >= 3:
                    # Not a number at all: a name, for a plant that is to be added. If a
                    # list has plants of that name, it is first asked whether this is one.
                    _ready_to_add(session, part, place)
                    plain = f"{reverse('add_plant')}?{urlencode({'name': typed})}"
                    rows = of_species(typed)
                    if rows:
                        add({
                            "kind": "named", "typed": typed, "add": plain, "more": max(0, len(rows) - SHOWN),
                            "rows": [_offered(each) for each in rows[:SHOWN]],
                        })
                    else:
                        go = plain
                        add({"kind": "said", "text": f"Add a plant was opened for {typed}."})
                else:
                    add({"kind": "none", "typed": typed, "anywhere": lettered})
        session.modified = True
        if request.headers.get("X-Requested-With") != "fetch":
            return redirect(go or "first_inventory")

    context = {
        "part": part, "place": place, "log": log,
        "parts": Subcollection.objects.order_by("prefix"),
        "places": sorted(Location.objects.select_related("parent"), key=lambda where: where.path.lower()),
        "waiting": waiting.count(),
        "to_label": mine.filter(status="alive", label_exported_on__isnull=True, last_checked__isnull=False).count(),
        "unknown": mine.filter(status="unknown").count(),
        "plants": mine.count(),
    }
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"log": render_to_string("collection/_first_inventory_log.html", context, request), "go": go})
    return render(request, "collection/first_inventory.html", context)
