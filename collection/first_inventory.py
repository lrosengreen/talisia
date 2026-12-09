"""The first inventory: finding plants by the old number on their tag. TEMPORARY.

Most plants that came in from a spreadsheet still carry a tag with their old number and
nothing else, and nobody yet knows which of them are still alive. This page is for walking
through a greenhouse with a phone: choose the place once, type the number off each tag,
and Talisia records the plant as present there and puts it down as needing a new label.

A spreadsheet's plants come in as alive, which nobody has checked. Before starting, the
status of every plant of the subcollection that has never been checked is set to Unknown.
A plant that is found becomes alive again. Labels are only ever made for plants that are
alive, so they are made for the plants that were found and for no others.

It is all here, so that it can be taken out when the first inventory is done: this file,
templates/collection/first_inventory.html and _first_inventory_log.html, the address in
urls.py, the link on the Check page, and FirstInventoryTests. The Unknown status is not
part of it and stays (choices.py, Plant.record_check).
"""

import re

from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone

from .models import Event, Location, Plant, Subcollection, one_line

KEPT = 30  # how many of the latest entries the page shows, and can undo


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


def undo(entry):
    """Put a plant back as it was before an entry, and take the entry's line out of its history."""
    told = entry.pop("undo", None)
    if not told:
        return
    before = told["before"]
    with transaction.atomic():
        if told["event"]:
            Event.objects.filter(pk=told["event"], plant_id=entry["plant"]).delete()
        Plant.objects.filter(pk=entry["plant"]).update(
            location_id=before["location_id"], status=before["status"],
            last_checked=before["last_checked"], last_check_result=before["last_check_result"],
            label_exported_on=before["label_exported_on"], todo=before.get("todo", ""),
        )
    entry["kind"] = "undone"


def _chosen(model, value):
    try:
        return model.objects.filter(pk=value or None).first()
    except (ValueError, ValidationError):  # not an id at all
        return None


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
                    mine.filter(pk=entry["plant"]).update(todo=entry["todo"])
        elif "plant" in request.POST or typed:
            if place is None:
                add({"kind": "said", "text": "Choose where you are first, so that the plant can be recorded there."})
            elif "plant" in request.POST:
                # One of several plants with the same old number, chosen from the list.
                plant = mine.select_related("accession__taxon", "location__parent").filter(pk=request.POST["plant"]).first()
                if plant:
                    # The question it answers has served, and goes.
                    log[:] = [
                        entry for entry in log
                        if entry["kind"] != "choose" or str(plant.pk) not in [choice["plant"] for choice in entry["choices"]]
                    ]
                    add(found(plant, place, request.user))
            else:
                candidates = mine.exclude(legacy_number="").select_related("accession__taxon", "location__parent")
                hits = matches(candidates, typed)
                if len(hits) == 1:
                    add(found(hits[0], place, request.user))
                elif hits:
                    add({"kind": "choose", "typed": typed, "choices": [_described(plant) for plant in hits]})
                else:
                    add({"kind": "none", "typed": typed})
        session.modified = True
        if request.headers.get("X-Requested-With") != "fetch":
            return redirect("first_inventory")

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
        return JsonResponse({"log": render_to_string("collection/_first_inventory_log.html", context, request)})
    return render(request, "collection/first_inventory.html", context)
