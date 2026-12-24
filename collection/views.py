import csv
import functools
import io
import logging
import os
import re
import subprocess
import tempfile
import uuid
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, Count, IntegerField, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThan
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import (
    ai, checklist, choices, conservation, describer, first_inventory, grexes, label_reader, photos,
    spring_cleaning,
    visitor_photos,
)
from .forms import (
    CONSERVATION_FIELDS, NAME_FIELDS, AddPlantForm, AddToAccessionForm, EditPlantForm, MoveForm, RemoveForm,
    TransferForm, probably_here, suggestions, tidy_name, use_label,
)
from .models import CARD_HOLDS, Accession, Family, Location, Photo, Plant, Source, Subcollection, Taxon
from .names import clean_text, parse_name

# Plants in number order. Sorting the number as text would put 2026-10A before 2026-9A.
BY_NUMBER = ("accession__year", "accession__serial", "suffix")
SORTS = {
    "number": BY_NUMBER,
    "name": ("accession__taxon__full_name", *BY_NUMBER),
    "family": ("accession__taxon__family__name", "accession__taxon__full_name", *BY_NUMBER),
    "location": ("location__name", *BY_NUMBER),
    "acquired": ("accession__date_acquired", *BY_NUMBER),  # plants with no date come first
}


# A plant number typed without the slash before its letters: LR2024-12A.
NO_SLASH = re.compile(r"^([A-Za-z]*\d{4}-\d+)([A-Za-z]+)$")


# Details a plant can lack, for the "missing" filter of the plant list: what the list
# shows for each, and how to find the plants that lack it.

# A date acquired that is still to be filled in. A date that nobody has a record of is not
# one: it is not going to change.
NO_DATE = Q(accession__date_acquired__isnull=True, accession__date_unknown=False)

MISSING = {
    "location": ("No location", Q(location__isnull=True)),
    "value": ("No value", Q(value__isnull=True)),
    "date": ("No date acquired", NO_DATE),
    "source": ("No source", Q(accession__source__isnull=True)),
    "family": ("No family", Q(accession__taxon__family__isnull=True)),
    "common_name": ("No common name", Q(accession__taxon__common_name="")),
    "native_range": ("No native range", Q(accession__taxon__native_range="")),
    "photo": ("No photo", Q(photos__isnull=True)),
    # Not something missing either, but worked through the same way: what the check of
    # every name against Kew's checklist (the check_names command) found to look at.
    "synonym": ("Name is a synonym", Q(accession__taxon__name_status="synonym")),
    "unmatched": ("Name not found at Kew", Q(accession__taxon__name_status="unmatched")),
    # Not missing for every plant: only a name too long to fit on a label needs a shorter
    # one. Worked out when asked, because how long is too long is a setting.
    "label_name": ("Name too long for a label", lambda: name_too_long()),
}
# The menus beside the plant list's search box, by the names they are sent under.
FILTERS = ("status", "sub", "location", "group", "family", "check", "missing")
# The box on the Edit page where each of them is put right. A plant opened from one of
# these lists opens at that box, and not at the top of a form three screens long.
EDIT_AT = {
    "location": "location", "value": "value", "date": "date_acquired", "source": "source",
    "family": "family", "common_name": "common_name", "native_range": "native_range",
    "synonym": "full_name", "unmatched": "full_name", "label_name": "label_name",
}


def name_too_long(accession="accession__"):
    """Finds the plants whose name, as it would be printed on a label, is longer than fits.

    What is printed is the name for labels if one was given, otherwise the whole name,
    and after it any doubt about the identification: (cf.). `accession` is the way from
    the record being filtered to its accession. Agrees with Plant.label_name_too_long.
    """
    taxon = f"{accession}taxon__"
    name = Case(
        When(**{f"{taxon}label_name": ""}, then=Length(f"{taxon}full_name")),
        default=Length(f"{taxon}label_name"), output_field=IntegerField(),
    )
    doubt = Case(
        When(**{f"{accession}id_qualifier": ""}, then=Value(0)),
        default=Length(f"{accession}id_qualifier") + 3, output_field=IntegerField(),  # " (" and ")"
    )
    return Q(GreaterThan(name + doubt, settings.LABEL_NAME_LENGTH))


def _subcollection(value):
    """The subcollection with this id, or None for a blank or unknown one."""
    try:
        return Subcollection.objects.filter(pk=value or None).first()
    except (ValidationError, ValueError):
        return None


def subcollections():
    """The subcollections to choose between; none when the collection is all of a piece."""
    parts = list(Subcollection.objects.all())
    return parts if len(parts) > 1 else []


def missing_choices(with_values):
    """The details that can be filtered on. Values are only for those who may see them."""
    return [(key, label) for key, (label, _) in MISSING.items() if with_values or key != "value"]


def filtered_plants(params, with_values=False):
    """The plants matching the search box and filters in a request."""
    plants = Plant.objects.select_related(
        "accession__taxon__family", "accession__source", "location__parent"
    )
    status = params.get("status", "")
    if status == "":
        plants = plants.filter(status__in=choices.IN_COLLECTION)
    elif status != "all":
        plants = plants.filter(status=status)

    if params.get("sub"):
        part = _subcollection(params["sub"])
        plants = plants.filter(subcollection=part) if part else plants.none()
    if params.get("location"):
        plants = plants.filter(
            Q(location_id=params["location"]) | Q(location__parent_id=params["location"])
        )
    if params.get("family"):
        plants = plants.filter(accession__taxon__family_id=params["family"])
    if params.get("group"):
        plants = plants.filter(accession__taxon__family__group=params["group"])
    if params.get("check") == "never":
        plants = plants.filter(last_checked__isnull=True)
    elif params.get("check") in dict(choices.CHECK_RESULTS):
        plants = plants.filter(last_check_result=params["check"])
    if params.get("missing") in dict(missing_choices(with_values)):
        lacking = MISSING[params["missing"]][1]
        plants = plants.filter(lacking() if callable(lacking) else lacking)

    for word in params.get("q", "").split():
        slashed = NO_SLASH.sub(r"\1/\2", word)  # 2024-12A typed without its slash means 2024-12/A
        plants = plants.filter(
            Q(number__icontains=word) | Q(number__icontains=slashed)
            | Q(former_numbers__icontains=word) | Q(former_numbers__icontains=slashed)
            # The accession's own number: its letters may differ from the plant's.
            | Q(accession__number__icontains=word)
            | Q(legacy_number__iexact=word)
            | Q(accession__taxon__full_name__icontains=word)
            | Q(accession__taxon__common_name__icontains=word)
            | Q(accession__taxon__family__name__icontains=word)
            | Q(accession__taxon__native_range__icontains=word)
        )
    return plants.order_by(*SORTS.get(params.get("sort"), SORTS["number"]))


@login_required
def log_in(request):
    """The way in from the public pages. Someone not logged in is asked to log in first,
    and everyone ends at the plant list. The plant list's own address cannot do the
    asking, because it shows someone who is not logged in the public index."""
    return redirect("plant_list")


def plant_list(request):
    """/collection/: the plants to work on, for someone logged in. Anyone else is shown the
    public index, not the login screen; ?view=public shows it to someone who is logged in,
    as it does on a plant's page."""
    if not request.user.is_authenticated or request.GET.get("view") == "public":
        return public_index(request)
    with_values = request.user.has_perm("collection.view_values")
    plants = filtered_plants(request.GET, with_values)
    if request.GET.get("format") == "csv":
        # Asked for from the Utilities page, for every plant. The page of plants has no
        # link to it, though a search or filter in the address is still followed.
        return plants_csv(plants, with_values)
    if request.GET.get("go"):
        # Typing a number into "find a plant" goes straight to it when there is one match.
        matches = list(plants[:2])
        if len(matches) == 1:
            return redirect(matches[0])
    page = Paginator(plants, 50).get_page(request.GET.get("page"))
    # Remembered so that a plant's page can lead back to this list, filters and all.
    if request.session.get("plant_list") != request.get_full_path():
        request.session["plant_list"] = request.get_full_path()
    # A plant's number opens its Edit page, which returns to this list; on a list of what
    # plants lack, at the box for it. Plants without a photo open at the top, where photos
    # are added. Someone who may not edit gets the page that is only read.
    gap = request.GET.get("missing", "")
    to_edit = request.user.has_perm("collection.change_plant")
    counts = plants.order_by().aggregate(
        accessions=Count("accession", distinct=True),
        families=Count("accession__taxon__family", distinct=True),
    )
    return render(request, "collection/plant_list.html", {
        "page": page,
        "to_edit": to_edit,
        # A filter in use: on a phone the menus, which fold away, are then out already.
        "filtered": any(request.GET.get(name) for name in FILTERS),
        "edit_at": EDIT_AT.get(gap, ""),
        "accessions": counts["accessions"],
        "family_count": counts["families"],
        "total": page.paginator.count,
        "params": request.GET,
        "statuses": choices.STATUSES,
        "check_results": choices.CHECK_RESULTS,
        "missing": missing_choices(with_values),
        "groups": choices.GROUPS,
        "families": Family.objects.all(),
        "locations": Location.objects.select_related("parent"),
        "subcollections": subcollections(),
        "sorts": SORTS,
        # TEMPORARY: see visitor_photos.py
        "visitor_photos": visitor_photos.waiting() if request.user.has_perm("collection.change_photo") else None,
    })


def plants_csv(plants, with_values):
    """The current list as a CSV file that Excel opens cleanly."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="talisia-plants.csv"'
    response.write("﻿")  # tells Excel the file is UTF-8
    several = bool(subcollections())
    header = [
        "Number", *(["Subcollection"] if several else []), "Old Number", "Scientific Name", "ID Qualifier", "Common Name", "Family",
        "Group", "Where Native", "California Native", "Conservation Status", "Listed By",
        "Date Acquired", "Acquired From", "Location", "Status",
    ]
    if with_values:
        header += ["Value", "Value Basis"]
    header += ["Last Checked", "Notes", "UUID"]
    writer = csv.writer(response)
    writer.writerow(header)
    yes_no = {True: "yes", False: "no", None: ""}
    if several:
        plants = plants.select_related("subcollection")
    for plant in plants:
        accession = plant.accession
        taxon = accession.taxon
        row = [
            plant.number, *([plant.subcollection.name] if several else []),
            plant.legacy_number, taxon.full_name, accession.id_qualifier,
            taxon.common_name, taxon.family.name if taxon.family else "",
            taxon.family.get_group_display() if taxon.family else "",
            taxon.native_range, "endemic" if taxon.california_endemic else yes_no[taxon.california_native],
            taxon.conservation_status, taxon.conservation_authority,
            accession.date_acquired or "", accession.source.name if accession.source else "",
            plant.location.path if plant.location else "", plant.get_status_display(),
        ]
        if with_values:
            row += ["" if plant.value is None else plant.value, plant.get_value_basis_display()]
        row += [plant.last_checked or "", plant.notes, plant.id]
        writer.writerow(row)
    return response


def _last_list(request):
    """The plant list as this person last saw it: (its address, whether it was filtered)."""
    plain = reverse("plant_list")
    last = request.session.get("plant_list") or ""
    if not isinstance(last, str) or not last.startswith(plain + "?"):
        return plain, False
    return last, True


def _next(request):
    """The page a link or form asked to return to, if it is on this site. Otherwise ""."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    safe = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if target and safe else ""


def _around(request, plant):
    """What a plant's page shows around its details: the rest of its accession, its photos
    and its history, and the way back to the list. For Edit, and for the page that someone
    who may not edit gets."""
    siblings = list(plant.accession.plants.exclude(pk=plant.pk).select_related("location__parent"))
    return {
        "several": bool(subcollections()),
        "siblings": siblings,
        # Offered only where there is another accession to go to, or others to leave behind.
        "may_move": request.user.has_perms(MAY_MOVE) and (
            bool(siblings) or plant.accession.taxon.accessions.exclude(pk=plant.accession_id).exists()
        ),
        "events": plant.events.select_related("user"),
        "photos": plant.photos.all(),
        "list": _last_list(request),
    }


@login_required
def plant_detail(request, pk):
    """A plant's own address: where a scanned label, a search that finds one plant, and a
    plant's number on most pages lead.

    For anyone who may edit plants that is the Edit page, which holds everything about the
    plant. Someone who may not is shown the same things to read.
    """
    if request.user.has_perm("collection.change_plant"):
        return redirect("edit_plant", pk=pk)
    plant = get_object_or_404(
        Plant.objects.select_related(
            "accession__taxon__family", "accession__source", "location__parent", "propagated_from",
            "subcollection",
        ),
        pk=pk,
    )
    return render(request, "collection/plant_detail.html", {
        "plant": plant,
        "accession": plant.accession,
        "taxon": plant.accession.taxon,
        **_around(request, plant),
    })


# The public side: what a visitor who is not logged in sees after scanning a label

# The most pictures shown on a plant's public page.
PUBLIC_PHOTOS = 12


def _scanned(code):
    """The plant a QR code belongs to, or None."""
    try:
        return (
            Plant.objects.select_related("accession__taxon__family", "location__parent__parent")
            .filter(pk=uuid.UUID(code.strip())).first()
        )
    except ValueError:
        return None


def _on_public_view(plant):
    """Whether a visitor may see this plant. Someone who may edit can hide a plant, every
    plant of a name, or every plant in a place."""
    return (
        plant is not None and plant.is_public and plant.accession.taxon.is_public
        and (plant.location is None or plant.location.on_public_view)
    )


def plant_by_qr(request, code):
    """The address printed in QR codes: /p/<uuid>.

    Someone who is logged in goes on to the plant's working page. Anyone else gets its
    public page, which shows the name, where it is from, its pictures and where it is, and
    never the value, the source, the notes or the history. Adding ?view=public shows the
    public page to someone who is logged in.
    """
    plant = _scanned(code)
    if request.user.is_authenticated and request.GET.get("view") != "public":
        if plant is None:
            # Say what was scanned: a label printed from another copy of the collection has
            # a perfectly good code that simply belongs to no plant here.
            return render(request, "collection/no_such_plant.html", {"code": code}, status=404)
        return redirect(plant)
    if not _on_public_view(plant):
        # The same page for a hidden plant as for a code that belongs to none.
        return render(request, "collection/public_none.html", status=404)
    return render(request, "collection/public_plant.html", {
        "plant": plant,
        "accession": plant.accession,
        "taxon": plant.accession.taxon,
        "photos": list(plant.photos.filter(is_public=True)[:PUBLIC_PHOTOS]),  # newest first
        "visitor_photos": visitor_photos.offer(request, plant),  # TEMPORARY: see visitor_photos.py
    })


def public_photo(request, code, pk, size):
    """A picture on a plant's public page. Only for photos marked public, of plants on view."""
    plant = _scanned(code)
    if size not in ("small", "full") or not _on_public_view(plant):
        raise Http404
    picture = get_object_or_404(Photo, pk=pk, plant=plant, is_public=True)
    # Kept for a day only, so that a photo taken off public view soon stops being shown.
    return _photo_response(picture, size, "public, max-age=86400")


def _filed(name):
    """A name as it is put in order: from its first letter, so that a hybrid sign or a
    quotation mark in front does not send it to the end, and without regard to capitals."""
    return next((name[at:] for at, character in enumerate(name) if character.isalpha()), "").casefold()


def public_index(request):
    """The collection for someone not logged in, at /collection/.

    Every plant that is alive and on public view, under its name. The names are arranged
    by group and family, or from A to Z with ?by=name. A name opens to its plants, each
    with where it is and a link to its public page. Never shown: the value, the source,
    the notes or the history, or a plant in a place that is hidden.
    """
    plants = (
        Plant.objects.filter(status__in=choices.IN_COLLECTION, is_public=True, accession__taxon__is_public=True)
        # Every place a plant is inside, read with it: places go at most six deep.
        .select_related("accession__taxon__family", "location__parent__parent__parent__parent__parent")
        .order_by(*BY_NUMBER)
    )
    names = {}  # each name once, with its plants in number order
    for plant in plants:
        if plant.location is None or plant.location.on_public_view:
            names.setdefault(plant.accession.taxon, []).append(plant)
    entries = sorted(
        ({"taxon": taxon, "plants": found} for taxon, found in names.items()),
        key=lambda entry: _filed(entry["taxon"].full_name),
    )
    families = {}  # each family with its names; None holds the names that have no family
    for entry in entries:
        families.setdefault(entry["taxon"].family, []).append(entry)
    unplaced = families.pop(None, [])

    by = "name" if request.GET.get("by") == "name" else "family"
    if by == "name":
        letters = {}
        for entry in entries:
            # "#" for a name with no letter in it, which is put last.
            letters.setdefault(_filed(entry["taxon"].full_name)[:1].upper() or "#", []).append(entry)
        sections = [
            {"title": letter, "entries": found}
            for letter, found in sorted(letters.items(), key=lambda item: (item[0] == "#", item[0]))
        ]
    else:
        # The groups in their usual order, mosses first. A family that has been given no
        # group comes after them, and the names with no family last of all.
        groups = {key: [] for key, label in choices.GROUPS} | {"": []}
        for family, found in sorted(families.items(), key=lambda item: item[0].name.casefold()):
            groups[family.group].append({"name": family.name, "entries": found})
        labels = dict(choices.GROUPS)
        sections = [
            {"title": labels[key] + "s" if key else "Other families", "families": found}
            for key, found in groups.items() if found
        ]
        if unplaced:
            sections.append({"title": "Family not recorded", "entries": unplaced})
    return render(request, "collection/public_index.html", {
        "by": by,
        "sections": sections,
        "plant_count": sum(len(entry["plants"]) for entry in entries),
        "name_count": len(entries),
        "family_count": len(families),
        # Someone logged in who is looking at the public pages stays on them.
        "looking": request.user.is_authenticated,
    })


# Which version this is, and from when. Both are asked of git once, when the front page is
# first shown: an update pulls the code with git and restarts Talisia, so the answers are
# always those of the code that is running.

def _git(*words):
    """What git says of this copy of the code, or "" if it cannot be asked or has no answer."""
    try:
        done = subprocess.run(
            ["git", "-C", str(settings.BASE_DIR), *words], capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


@functools.lru_cache(maxsize=None)
def version():
    """The version, as git describes it: the latest version tag and how far the code has
    come since. "0.1" for the commit tagged v0.1; "0.1-3-g18a916a" three commits later,
    ending in the short name of the latest one. "" where there is no such tag to go by.

    A new version is made by tagging a commit, not by changing anything here:
    git tag -a v0.2 -m "Talisia 0.2", then git push origin v0.2.
    """
    return _git("describe", "--tags", "--match", "v[0-9]*").removeprefix("v")


@functools.lru_cache(maxsize=None)
def last_changed():
    """The day of the latest change to this copy of Talisia, or None if it cannot be told."""
    try:
        return date.fromisoformat(_git("log", "-1", "--format=%cs"))
    except ValueError:
        return None


def front(request):
    """The bare domain: a picture, the name, and which version this is. It leads to the
    public index of the plants, and has two small links: from the version to the code on
    GitHub, and "Log in". The page is the same for everyone and never redirects."""
    return render(request, "collection/front.html", {
        "version": version(), "changed": last_changed(),
        "site": settings.PUBLIC_URL,  # the address the site is known by, for the page to give as its own
    })


def not_found(request, exception=None):
    """An address that leads nowhere.

    Someone who is logged in is offered the way back to the plant list. A visitor is
    shown a public page that leads nowhere but the front page: an address typed wrongly
    does not itself land anyone on the login screen.
    """
    user = getattr(request, "user", None)
    staff = user is not None and user.is_authenticated
    return render(request, "404.html" if staff else "collection/public_404.html", status=404)


@login_required
def utilities(request):
    """What is needed now and then, kept out of the top bar: the way into Edit records,
    the whole collection as a spreadsheet, spring cleaning, and changing one's password."""
    return render(request, "collection/utilities.html", {
        "may_clean": request.user.has_perms(spring_cleaning.NEEDED),
    })


def _breakdown(plants, field):
    rows = (
        plants.values(field)
        .annotate(plants=Count("id"), valued=Count("value"), total=Sum("value"))
        .order_by("-total")
    )
    return [
        {"label": row[field] or "(none)", "plants": row["plants"],
         "valued": row["valued"], "total": row["total"] or 0}
        for row in rows
    ]


@login_required
@permission_required("collection.view_values", raise_exception=True)
def value_report(request):
    living = Plant.objects.filter(status__in=choices.IN_COLLECTION)
    summary = living.aggregate(plants=Count("id"), valued=Count("value"), total=Sum("value"))
    group_labels = dict(choices.GROUPS)
    by_group = _breakdown(living, "accession__taxon__family__group")
    for row in by_group:
        row["label"] = group_labels.get(row["label"], row["label"])
    lost = (
        Plant.objects.exclude(status__in=choices.IN_COLLECTION)
        .values("status")
        .annotate(plants=Count("id"), total=Sum("value"))
        .order_by("status")
    )
    status_labels = dict(choices.STATUSES)
    return render(request, "collection/value_report.html", {
        "plants": summary["plants"],
        "valued": summary["valued"],
        "unvalued": summary["plants"] - summary["valued"],
        "total": summary["total"] or 0,
        "by_group": by_group,
        "by_subcollection": _breakdown(living, "subcollection__name") if subcollections() else [],
        "by_location": _breakdown(living, "location__name"),
        "by_family": _breakdown(living, "accession__taxon__family__name"),
        "lost": [
            {"label": status_labels[row["status"]], "plants": row["plants"],
             "total": row["total"] or 0}
            for row in lost
        ],
    })


# Conservation status

# The most names looked up for one press of the button. With the pause between searches
# a name takes a minute or a little more, so this many take about two hours.
LOOKUPS_AT_ONCE = 100


@login_required
def conservation_page(request):
    """The collection's plants with a special conservation status, and the names whose
    status has not been looked up yet, with a button to look some up."""
    growing = Q(accessions__plants__status__in=choices.IN_COLLECTION)
    names = (
        Taxon.objects.select_related("family")
        .annotate(plants=Count("accessions__plants", filter=growing, distinct=True))
        .filter(plants__gt=0)
    )
    waiting = names.filter(conservation_checked__isnull=True)
    may_look_up = request.user.has_perm("collection.change_taxon")
    if request.method == "POST":
        if not may_look_up:
            return HttpResponse(status=403)
        if "again" in request.POST:
            _look_up_again(request, names)
            return redirect("conservation")
        try:
            wanted = max(1, min(int(request.POST.get("count", "")), LOOKUPS_AT_ONCE))
        except ValueError:
            wanted = 10
        chosen = list(conservation.in_turn(waiting).values_list("pk", flat=True)[:wanted])
        if not chosen:
            messages.info(request, "Every name has been looked up.")
        else:
            try:
                started = conservation.start_batch(chosen)
            except conservation.Busy:
                messages.info(request, "Names are already being looked up. Wait until those are done, then ask for more.")
            else:
                if started:
                    minutes = max(1, round(len(chosen) * (conservation.PAUSE + 45) / 60))
                    messages.success(request, (
                        f"Looking up {len(chosen)} name{'' if len(chosen) == 1 else 's'} in the background, "
                        f"one at a time with a pause between: about {minutes} minute{'' if minutes == 1 else 's'} in all. "
                        "Load this page again to see them arrive."
                    ))
                else:
                    messages.error(request, "Looking up conservation status is not set up on this computer.")
        return redirect("conservation")

    # One plant of each name, for the Edit link: a name's status is changed on a plant's Edit page.
    a_plant = Plant.objects.filter(accession__taxon=OuterRef("pk"), status__in=choices.IN_COLLECTION)
    a_plant = a_plant.order_by("accession__year", "accession__serial", "suffix").values("pk")[:1]
    listed = sorted(
        (name for name in names.exclude(conservation_status="").annotate(a_plant=Subquery(a_plant)) if name.conservation_level),
        key=lambda name: (name.conservation_level != "danger", name.full_name.lower()),
    )
    for name in listed:
        name.has_species = conservation.has_species(name)  # a hybrid has nothing to look up
    return render(request, "collection/conservation.html", {
        "listed": listed,
        "may_edit": may_look_up and request.user.has_perm("collection.change_plant"),
        "plants": sum(name.plants for name in listed),
        "unremarkable": names.exclude(conservation_status="").count() - len(listed),
        "nothing_found": names.filter(conservation_checked__isnull=False, conservation_status="").count(),
        "waiting": waiting.count(),
        "next_up": conservation.in_turn(waiting)[:5],
        # Names whose status came with a spreadsheet and has yet to be checked.
        "claims_waiting": waiting.exclude(conservation_claimed="").count(),
        "may_look_up": may_look_up,
        "available": conservation.available() and settings.CONSERVATION_LOOKUPS,
        "ai": ai.service(),
        "at_once": LOOKUPS_AT_ONCE,
        "running": conservation.running(),
        "pause": conservation.PAUSE,
    })


def _look_up_again(request, names):
    """Look up again beside a name on the Conservation page: the name goes back among those
    not looked up, and is looked up afresh at once. Says what it said before, since a new
    answer takes its place and one set by hand may have been the better one."""
    try:
        name = names.filter(pk=request.POST["again"]).first()
    except (ValueError, ValidationError):
        name = None
    if name is None:
        messages.error(request, "That name is not on this page any more.")
    elif not conservation.has_species(name):
        messages.error(request, f"{name.full_name} is a hybrid or has no species, so there is nothing to look up. Change it with Edit.")
    else:
        before = " · ".join(part for part in (name.conservation_status, name.conservation_authority) if part)
        said = f" Until then it says what it did: {before}." if before else ""
        if conservation.again(name):
            messages.success(request, (
                f"Looking up {name.full_name} again, in the background: about a minute. "
                f"Load this page again to see the answer.{said}"
            ))
        else:
            messages.info(request, (
                f"{name.full_name} is back among the names not looked up. Looking up is not set up "
                f"on this computer, so it waits there.{said}"
            ))


# Inventory checks

def _location(value):
    """The location with this id, or None for a blank or unknown one."""
    try:
        return Location.objects.select_related("parent").filter(pk=value or None).first()
    except (ValidationError, ValueError):
        return None


def _back(request, fallback, anchor=""):
    """Return to the page a form was sent from, if it named one on this site."""
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(target + anchor)
    return redirect(fallback)


@login_required
@permission_required("collection.add_event", raise_exception=True)
@require_POST
def plant_check(request, pk):
    """Record what an inventory check found for one plant."""
    plant = get_object_or_404(Plant.objects.select_related("location__parent"), pk=pk)
    result = request.POST.get("result", "")
    try:
        with transaction.atomic():
            location = _location(request.POST.get("location"))
            new_place = request.POST.get("new_location", "").strip()
            if result == "wrong_location" and new_place:
                if not request.user.has_perm("collection.add_location"):
                    raise ValueError("You are not allowed to add locations; choose one from the list.")
                location = Location.named(new_place)
            event = plant.record_check(
                result,
                user=request.user,
                note=request.POST.get("note", "").strip(),
                location=location,
            )
    except (ValueError, ValidationError) as problem:
        text = problem.messages[0] if isinstance(problem, ValidationError) else problem
        messages.error(request, f"{plant.number}: nothing recorded. {text}")
    else:
        found = event.get_result_display().lower()
        if getattr(event, "repeated", False):
            messages.info(request, f"{plant.number} was already recorded as {found} today.")
        else:
            messages.success(request, f"{plant.number} recorded as {found}.")
    return _back(request, plant, anchor=f"#p-{plant.pk}")


def _since(request):
    """The date an inventory round started: plants checked on or after it count as done."""
    try:
        since = date.fromisoformat(request.GET["since"])
        request.session["check_since"] = since.isoformat()
        return since
    except (KeyError, ValueError):
        pass
    try:
        return date.fromisoformat(request.session["check_since"])
    except (KeyError, ValueError):
        return timezone.localdate() - timedelta(days=30)


@login_required
def check(request):
    """Walk through a location, ticking off each plant; or choose a location to walk."""
    since = _since(request)
    living = Plant.objects.filter(status__in=choices.IN_COLLECTION)
    done = Q(last_checked__gte=since)
    context = {"since": since, "can_check": request.user.has_perm("collection.add_event")}

    # "none" walks through the plants that have no location recorded.
    unplaced = request.GET.get("location") == "none"
    location = None if unplaced else _location(request.GET.get("location"))
    if location is None and not unplaced:
        counts = {
            row["location"]: row
            for row in living.values("location").annotate(
                plants=Count("id"),
                checked=Count("id", filter=done),
                not_found=Count("id", filter=Q(last_check_result="not_found")),
            )
        }
        # Every location is listed, with or without plants, so a new one can be seen.
        empty = {"plants": 0, "checked": 0, "not_found": 0}
        rows = [
            {**counts.get(place.pk, empty), "location": place}
            for place in Location.objects.select_related("parent")
        ]
        rows.sort(key=lambda row: row["location"].path.lower())
        totals = living.aggregate(plants=Count("id"), checked=Count("id", filter=done))
        context.update(rows=rows, totals=totals, unplaced=counts.get(None))
        return render(request, "collection/check.html", context)

    if unplaced:
        here = living.filter(location__isnull=True)
    else:
        here = living.filter(Q(location=location) | Q(location__parent=location))
    totals = here.aggregate(plants=Count("id"), checked=Count("id", filter=done))
    plants = here.select_related("accession__taxon", "location").order_by(
        "accession__taxon__full_name", *BY_NUMBER
    )
    todo_only = bool(request.GET.get("todo"))
    if todo_only:
        plants = plants.exclude(done)
    plants = list(plants)
    for plant in plants:
        plant.done = bool(plant.last_checked and plant.last_checked >= since)
    context.update(
        place=location.path if location else "No location recorded",
        place_id=location.pk if location else "none",
        plants=plants, totals=totals, todo_only=todo_only,
    )
    return render(request, "collection/check_location.html", context)


# Labels

# The first row of the file holds these names, and a P-touch label template refers to
# the columns by them. Once templates exist, add new columns at the end and never rename
# or reorder, or the templates stop finding their data.
LABEL_COLUMNS = [
    "scientific_name", "botanical_name", "cultivar", "common_name", "native_range",
    "plant_number", "qr_url", "family", "date_acquired", "source", "location", "old_number",
    # Added later, so last: a layout made against the file finds its columns where they were.
    "label_name",
]
LABEL_ENCODINGS = [
    ("utf-8-sig", "UTF-8"),
    ("utf-16", "UTF-16"),
    ("cp1252", "Windows Western"),
    ("mac_roman", "Mac Roman"),
]


# Every label file has this name, so that a P-touch layout linked to it finds the new
# file where the old one was, with nothing to change in the layout.
LABEL_FILE_NAME = "talisia-labels.csv"


def label_file(plants, encoding=None):
    """The label file for these plants, as bytes: one row per plant, for Brother P-touch
    to merge into a label template."""
    if encoding not in dict(LABEL_ENCODINGS):
        encoding = LABEL_ENCODINGS[0][0]
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\r\n")
    writer.writerow(LABEL_COLUMNS)
    plants = plants.select_related(
        "accession__taxon__family", "accession__source", "location__parent"
    ).order_by("location__name", "accession__taxon__full_name", *BY_NUMBER)
    for plant in plants:
        accession = plant.accession
        taxon = accession.taxon
        writer.writerow([
            plant.qualified_name, taxon.botanical_name, taxon.cultivar, taxon.common_name,
            taxon.native_range, plant.number, plant.qr_url,
            taxon.family.name if taxon.family else "",
            # Month/day/year, as on the labels already in the collection.
            accession.date_acquired.strftime("%m/%d/%Y") if accession.date_acquired else "",
            accession.source.name if accession.source else "",
            plant.location.path if plant.location else "",
            plant.legacy_number,
            plant.label_name,
        ])
    return text.getvalue().encode(encoding, errors="replace")


def keep_label_file(contents):
    """Save a label file on the server too, where one is wanted, so that it can be fetched
    with scp. Returns where it was saved, or None.

    It replaces the file saved before: the one kept is always the label file asked for
    last. Nothing is kept unless TALISIA_LABEL_FILE_FOLDER names a folder.
    """
    folder = settings.LABEL_FILE_FOLDER
    if not folder:
        return None
    try:
        # Written beside its final place and then moved, so nobody fetches half a file.
        handle, partial = tempfile.mkstemp(dir=folder, prefix=".talisia-labels-")
        with os.fdopen(handle, "wb") as out:
            out.write(contents)
        os.chmod(partial, 0o644)  # the folder decides who may read it
        os.replace(partial, folder / LABEL_FILE_NAME)
    except OSError as problem:
        logging.getLogger(__name__).error("The label file could not be saved in %s: %s", folder, problem)
        return None
    return folder / LABEL_FILE_NAME


def labels_csv(plants, encoding=None):
    """A label file as a download. Where the server keeps a copy, that is saved as well."""
    contents = label_file(plants, encoding)
    keep_label_file(contents)
    response = HttpResponse(contents, content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{LABEL_FILE_NAME}"'
    return response


def _kept_label_file():
    """The copy of the label file kept on the server, for the Labels page: where it is,
    when it was saved if it is there, and the address to fetch it from."""
    folder = settings.LABEL_FILE_FOLDER
    if not folder:
        return None
    path = folder / LABEL_FILE_NAME
    try:
        saved = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.get_current_timezone())
    except OSError:
        saved = None
    return {"path": path, "saved": saved, "host": settings.HOSTS[0] if settings.HOSTS else "SERVER"}


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def labels(request):
    """Export label files for plants that need a label, and keep track of what was exported."""
    if request.GET.get("encoding") in dict(LABEL_ENCODINGS):
        request.session["label_encoding"] = request.GET["encoding"]
        return redirect("labels")
    encoding = request.session.get("label_encoding", LABEL_ENCODINGS[0][0])

    # Each subcollection has labels of its own colour, so its labels are made apart from
    # the others'. The page is about one subcollection at a time, or about all of them;
    # which is remembered. A form or link on the page says which it was made for.
    parts = subcollections()
    if parts and "sub" in request.GET and not request.GET.get("download"):
        request.session["label_sub"] = request.GET["sub"]
        return redirect("labels")
    if request.method == "POST" or request.GET.get("download"):
        part = _subcollection(request.POST.get("sub") or request.GET.get("sub"))
    else:
        part = _subcollection(request.session.get("label_sub")) if parts else None

    def of_part(plants):
        return plants.filter(subcollection=part) if part else plants

    living = of_part(Plant.objects.filter(status__in=choices.IN_COLLECTION))
    needing = living.filter(label_exported_on__isnull=True)

    # A label file is the plants whose labels were made at one moment: each making is a
    # file of its own, however many are made in a day. A form or link names the file by
    # that moment, in seconds.
    def batch(value):
        try:
            made = datetime.fromtimestamp(int(value or ""), tz=timezone.get_current_timezone())
        except (ValueError, OverflowError, OSError):
            return Plant.objects.none()
        return of_part(Plant.objects.filter(label_exported_on=made))

    if request.GET.get("download"):
        return labels_csv(batch(request.GET["download"]), encoding)

    if request.method == "POST":
        if request.POST.get("action") == "export":
            chosen = needing
            location = _location(request.POST.get("location"))
            if location:
                chosen = chosen.filter(Q(location=location) | Q(location__parent=location))
            elif request.POST.get("location") == "none":
                chosen = chosen.filter(location__isnull=True)  # the plants nobody has placed yet
            # The last check before a file is made. Two kinds of plant are left needing a
            # label, unless the person chose to let them through: one whose name is too
            # long for a label, and one with no date acquired yet. The year in its number
            # comes from that date, so while numbers may change its label may have to be
            # printed again once the date is filled in. The label does not print the date.
            def left_out(why, unless):
                return [] if request.POST.get(unless) else list(chosen.filter(why).values_list("pk", flat=True))

            long_names, undated = left_out(name_too_long(), "long"), left_out(NO_DATE, "undated")
            held = {*long_names, *undated}
            # To the second, which is as fine as a file is told from another.
            now = timezone.now().replace(microsecond=0)
            count = chosen.exclude(pk__in=held).update(label_exported_on=now)
            if count:
                # The file saved is of these plants only: a file made earlier today is
                # another file, and merging this one prints nothing a second time.
                saved = keep_label_file(label_file(of_part(Plant.objects.filter(label_exported_on=now)), encoding))
                messages.success(
                    request,
                    f"A new label file was made, with {count} plant{'' if count == 1 else 's'}. "
                    + ("It is saved on the server, ready to fetch; or download it below." if saved
                       else "Download it from the list of label files below."),
                )
                if settings.LABEL_FILE_FOLDER and not saved:
                    messages.error(request, (
                        f"The file could not be saved on the server in {settings.LABEL_FILE_FOLDER}. "
                        "Check that the folder exists and that Talisia may write to it."
                    ))
            elif not held:
                messages.info(request, "No plants there need a label.")
            for left, one, several in (
                (long_names, "its name is too long for a label", "their names are too long for a label"),
                (undated, "it has no date acquired", "they have no date acquired"),
            ):
                if left:
                    messages.warning(
                        request,
                        f"{len(left)} plant{' was' if len(left) == 1 else 's were'} left out, because "
                        f"{one if len(left) == 1 else several}. See below for what to do.",
                    )
        elif request.POST.get("action") == "undo":
            count = batch(request.POST.get("file")).update(label_exported_on=None)
            messages.success(request, f"{count} plant{'' if count == 1 else 's'} need a label again.")
        return redirect("labels")

    by_location = {
        row["location"]: row["plants"]
        for row in needing.values("location").annotate(plants=Count("id"))
    }
    rows = [
        {"location": place, "plants": by_location[place.pk]}
        for place in Location.objects.select_related("parent") if place.pk in by_location
    ]
    rows.sort(key=lambda row: row["location"].path.lower())
    # The files offered: every one made today, the newest first, and the last one made
    # before today. A file from when only the day was recorded has no time to show.
    today, exports = timezone.localdate(), []
    made = (
        of_part(Plant.objects.filter(label_exported_on__isnull=False))
        .values("label_exported_on").annotate(plants=Count("id")).order_by("-label_exported_on")
    )
    for row in made.iterator():
        moment = timezone.localtime(row["label_exported_on"])
        exports.append({"made": moment, "plants": row["plants"], "timed": moment.time() != time.min})
        if moment.date() < today:
            break
    return render(request, "collection/labels.html", {
        "needing": needing.count(),
        # Plants about to get a label whose name will not fit on it.
        "too_long": needing.filter(name_too_long()).count(),
        # And those with no date acquired yet, whose label would not last.
        "undated": needing.filter(NO_DATE).count(),
        "living": living.count(),
        "subcollections": parts,
        "part": part,
        "rows": rows,
        "unplaced": by_location.get(None),
        "exports": exports,
        "file_name": LABEL_FILE_NAME,
        "kept": _kept_label_file(),
        "encoding": encoding,
        "encodings": LABEL_ENCODINGS,
        "columns": LABEL_COLUMNS,
        "name_length": settings.LABEL_NAME_LENGTH,
    })


@login_required
@permission_required("collection.change_plant", raise_exception=True)
@require_POST
def plant_relabel(request, pk):
    """Put one plant back on the list of plants that need a label."""
    plant = get_object_or_404(Plant, pk=pk)
    Plant.objects.filter(pk=plant.pk).update(label_exported_on=None)
    messages.success(request, f"{plant.number} will be in the next label file.")
    return _back(request, plant)


# Cards: an accession's description, printed to stand beside its plants

def _cards():
    """The accessions that have a card, in order of name: those with a description and a
    plant still in the collection. Each is given its living plants, as ``living``, and
    the places they are in, as ``places``."""
    accessions = [
        accession for accession in
        Accession.objects.exclude(description="").filter(plants__status__in=choices.IN_COLLECTION)
        .distinct().select_related("taxon").order_by("taxon__full_name", "year", "serial")
        if accession.description.strip()
    ]
    found = {accession.pk: accession for accession in accessions}
    for accession in accessions:
        accession.living = []
    plants = Plant.objects.filter(accession__in=accessions, status__in=choices.IN_COLLECTION)
    for plant in plants.select_related("location__parent").order_by(*BY_NUMBER):
        found[plant.accession_id].living.append(plant)
    for accession in accessions:
        accession.places = sorted({plant.location.path for plant in accession.living if plant.location}, key=str.lower)
    return accessions


@login_required
@permission_required("collection.change_accession", raise_exception=True)
def cards(request):
    """The description cards that are due for printing, and marking them as printed.

    A card is due when it has never been printed, or says something other than it did
    when it was: the description, a name, the status or the accession number has changed.
    """
    accessions = _cards()
    if request.method == "POST":
        # Only a card that still says what the printed page said is marked: one changed
        # since that page was opened stays due.
        shown = {key[5:]: mark for key, mark in request.POST.items() if key.startswith("card-")}
        marked = 0
        for accession in accessions:
            mark = accession.card_mark
            if shown.get(str(accession.pk)) == mark and accession.card_printed != mark:
                marked += Accession.objects.filter(pk=accession.pk).update(card_printed=mark)
        messages.success(request, f"{marked} card{'' if marked == 1 else 's'} marked as printed.")
        return redirect("cards")
    return render(request, "collection/cards.html", {
        "due": [accession for accession in accessions if accession.card_due],
        "count": len(accessions),
    })


@login_required
@permission_required("collection.change_accession", raise_exception=True)
def cards_print(request, pk=None):
    """The cards themselves, one to a page 6 inches wide and 4 high, for the browser to
    print or save as a PDF: those that are due, all of them, or one accession's."""
    if pk:
        # One card can be shown whatever has become of the plants: to see it, or replace it.
        chosen = list(Accession.objects.select_related("taxon").filter(pk=pk).exclude(description=""))
        if not chosen:
            raise Http404
    else:
        chosen = _cards()
        if "all" not in request.GET:
            chosen = [accession for accession in chosen if accession.card_due]
    return render(request, "collection/cards_print.html", {
        "cards": chosen,
        "due": [accession for accession in chosen if accession.card_due],
    })


# To do: a line of work written on a plant, gathered into a list by location

def _with_jobs():
    return Plant.objects.exclude(todo="").select_related("accession__taxon", "location__parent")


def _by_place(plants):
    """Plants in groups by place, in the order of the places' names; those nobody has
    placed come last. Within a place they are in number order."""
    places = {}
    for plant in plants.order_by(*BY_NUMBER):
        places.setdefault(plant.location.path if plant.location else "", []).append(plant)
    return [
        {"place": place or "No location recorded", "plants": plants}
        for place, plants in sorted(places.items(), key=lambda item: (item[0] == "", item[0].lower()))
    ]


@login_required
def todo_list(request):
    """The jobs written on plants, for whoever looks after the list: those still to do,
    place by place, and those ticked off on the checklist; and clearing either."""
    listed = _with_jobs()
    if request.method == "POST":
        if not request.user.has_perm("collection.clear_todos"):
            return HttpResponse(status=403)
        # Only what the page showed is cleared: a job written or changed since stays. So
        # does one shown as done that somebody has unticked since.
        if "finished" in request.POST:
            listed = listed.filter(todo_done__isnull=False)
        shown = {key[5:]: text for key, text in request.POST.items() if key.startswith("todo-")}
        cleared = 0
        for plant in listed:
            if shown.get(str(plant.pk)) == plant.todo:
                cleared += listed.filter(pk=plant.pk, todo=plant.todo).update(todo="", todo_done=None)
        messages.success(request, f"{cleared} to-do item{'' if cleared == 1 else 's'} cleared.")
        return redirect("todo_list")

    groups = _by_place(listed.filter(todo_done__isnull=True))
    plain = "\n\n".join(
        "\n".join([group["place"]] + [
            f"{plant.number} ({plant.label_name}): {plant.todo}" for plant in group["plants"]
        ])
        for group in groups
    )
    return render(request, "collection/todo.html", {
        "groups": groups, "count": sum(len(group["plants"]) for group in groups), "plain": plain,
        "finished": list(listed.filter(todo_done__isnull=False).order_by("-todo_done")),
        # The address to share is for managers to hand out.
        "shared": request.build_absolute_uri(reverse("todo_shared", args=[settings.TODO_LINK]))
        if settings.TODO_LINK and request.user.has_perm("collection.clear_todos") else "",
    })


def _checklist(request):
    """The jobs as a checklist, to be ticked off from a phone beside the plants.

    People without a login see this, so it is given the few things it shows and not the
    plants themselves: the place, the number, the name, the job and whether it is done.
    A plant's value, source, notes and history never reach the page.

    A tick can be taken back, and wipes nothing: that is for whoever clears the list.
    """
    if request.method == "POST":
        try:
            pk = uuid.UUID(request.POST.get("plant", ""))
        except ValueError:
            raise Http404
        # The job as the page showed it. One reworded or cleared since is not ticked unseen.
        job = _with_jobs().filter(pk=pk, todo=request.POST.get("todo", ""))
        if not job.exists():
            return redirect(f"{request.path}?changed=1")
        # What is asked for is a state, not a change of it: two people ticking the same job
        # leave it ticked, at the time of the first.
        if request.POST.get("done"):
            job.filter(todo_done__isnull=True).update(todo_done=timezone.now())
        else:
            job.update(todo_done=None)
        return redirect(f"{request.path}#job-{pk}")

    groups = [
        {"place": group["place"], "jobs": [
            {
                "id": plant.pk, "number": plant.number, "taxon": plant.accession.taxon,
                "qualifier": plant.accession.id_qualifier, "text": plant.todo, "done": plant.todo_done is not None,
                # A plant hidden from the public has no page to lead a visitor to.
                "link": reverse("plant_by_qr", args=[plant.pk])
                if request.user.is_authenticated or _on_public_view(plant) else "",
            }
            for plant in group["plants"]
        ]}
        for group in _by_place(_with_jobs())
    ]
    jobs = [job for group in groups for job in group["jobs"]]
    return render(request, "collection/todo_checklist.html", {
        "groups": groups, "count": len(jobs), "done": sum(job["done"] for job in jobs),
        "changed": "changed" in request.GET,
    })


@login_required
@permission_required("collection.change_plant", raise_exception=True)
@never_cache
def todo_checklist(request):
    """The checklist for someone logged in."""
    return _checklist(request)


@never_cache
def todo_shared(request, code):
    """The checklist for anyone who was given its address: see TALISIA_TODO_LINK."""
    if not settings.TODO_LINK or not constant_time_compare(code, settings.TODO_LINK):
        raise Http404
    return _checklist(request)


# Editing a plant

def _checked_name(data, typed):
    """Fill the name fields of a form's values with what is known about a name.

    Returns what was found, for the page to show. The same lookup as on Add plant.
    """
    initial, found = suggestions(typed)
    for name in (*NAME_FIELDS, *CONSERVATION_FIELDS, "powo_id", "name_status"):
        data[name] = initial.get(name) or ""
    data["checked_name"] = data["full_name"]
    if found["parsed"]["qualifier"]:
        data["id_qualifier"] = found["parsed"]["qualifier"]
    return found


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def edit_plant(request, pk):
    """A plant's page for anyone who may edit it. One screen for everything usually changed
    about a plant: its name, its acquisition and the plant itself, each saved to the record
    it belongs to. Around the boxes are its photos, what else is recorded, the rest of its
    accession and its history."""
    plant = get_object_or_404(
        Plant.objects.select_related(
            "accession__taxon__family", "accession__source", "location__parent", "propagated_from",
            "subcollection",
        ),
        pk=pk,
    )
    accession, taxon = plant.accession, plant.accession.taxon
    options = {
        "plant": plant,
        "with_values": request.user.has_perm("collection.view_values"),
        "new_locations": request.user.has_perm("collection.add_location"),
        "may_name": request.user.has_perm("collection.change_taxon"),
        "may_acquire": request.user.has_perm("collection.change_accession"),
    }
    found, new_name, form, described = None, "", None, None
    back = _next(request)  # the list the Edit link was on, to return to after saving
    if request.method == "POST":
        data = request.POST.copy()
        typed = parse_name(tidy_name(data.get("full_name", "")))["full_name"] if options["may_name"] else ""
        renaming = bool(typed) and typed.lower() != taxon.full_name.lower()
        unchecked = renaming and data.get("checked_name", "").strip().lower() != typed.lower()
        if "describe" in data and options["may_acquire"]:
            # Proofread, the button under the description. What comes back goes into the
            # box with everything else as it was typed, and nothing is saved.
            if typed:
                data["full_name"] = typed
            described = _described(data)
            form = EditPlantForm(initial=data.dict(), **options)
        elif typed and ("check_name" in data or unchecked):
            # A new name is looked up before it is saved, so that the details saved with it
            # are its own and not those of the name it replaces.
            found = _checked_name(data, typed)
            form = EditPlantForm(initial=data.dict(), **options)
        else:
            form = EditPlantForm(data, **options)
            if form.is_valid():
                told = form.save(request.user)
                messages.success(request, f"Saved {form.plant.number}.")
                for line in told:
                    messages.info(request, line)
                # Back to the list it was opened from; otherwise the page stays, saved.
                return redirect(back or reverse("edit_plant", args=[form.plant.pk]))
    elif request.GET.get("name") and options["may_name"]:
        # A link from the name check: "Use the accepted name", or a similar spelling.
        data = {**EditPlantForm.values_of(plant)}
        if request.GET.get("scope") == "all":
            data["rename_scope"] = "all"  # from Spring cleaning: one name spelled two ways
        found = _checked_name(data, tidy_name(request.GET["name"]))
        form = EditPlantForm(initial=data, **options)
    else:
        values = EditPlantForm.values_of(plant)
        first_inventory.fill_blanks(request, plant, values)  # TEMPORARY: see first_inventory.py
        form = EditPlantForm(initial=values, **options)

    if options["may_name"] and not form.is_bound:
        proposed = form.initial.get("full_name", "")
        if proposed.lower() != taxon.full_name.lower():
            new_name = proposed
    return render(request, "collection/edit_plant.html", {
        **_around(request, plant),
        "plant": plant, "accession": accession, "taxon": taxon,
        "form": form, "found": found,
        "describer": describer.available(), "described": described, "longest": CARD_HOLDS,
        "ai": ai.service(),
        "next": back,
        "new_name": new_name,
        "new_taxon": parse_name(new_name) if new_name else None,
        "name_plants": Plant.objects.filter(accession__taxon=taxon).count(),
        "other_plants": Plant.objects.filter(accession__taxon=taxon).exclude(accession=accession).count(),
        "checklist": checklist.version(),
        "families": Family.objects.values_list("name", flat=True),
        "sources": Source.objects.values_list("name", flat=True),
    })


def _described(data):
    """Have the description in a posted Edit form proofread, and put the answer into the
    form. Returns what to say under the box."""
    text = data.get("description", "").strip()
    if not text:
        return {"ok": False, "said": "There is nothing to proofread: the description is empty."}
    try:
        corrected, changes = describer.proofread(text)
    except describer.DescribeError as problem:
        return {"ok": False, "said": str(problem)}
    data["description"] = corrected
    unsaved = "Nothing is saved until you choose Save."
    if changes:
        count = f"{len(changes)} change{'s' if len(changes) != 1 else ''}"
        return {"ok": True, "said": f"Proofread by {ai.name()}: {count}. {unsaved}", "changes": changes}
    if corrected != text:
        return {"ok": True, "said": f"Proofread by {ai.name()}: only the spacing was changed. {unsaved}"}
    return {"ok": True, "said": f"Proofread by {ai.name()}, which found nothing to correct."}


# Adding plants

@login_required
@permission_required("collection.add_plant", raise_exception=True)
def add_plant(request):
    """One screen for a new plant: check the name, fill in the rest, and create every
    record it needs (family, name, source, accession and the plants themselves)."""
    with_values = request.user.has_perm("collection.view_values")
    new_locations = request.user.has_perm("collection.add_location")
    name = tidy_name(request.GET.get("name", ""))
    form = found = None
    same = []
    name_folded = False
    with_photos = request.user.has_perm("collection.add_photo")
    if request.method == "POST":
        form = AddPlantForm(request.POST, with_values=with_values, new_locations=new_locations)
        plants = None
        if form.is_valid():
            with transaction.atomic():  # so that a button pressed twice cannot slip two past the check
                same = probably_here(
                    form.cleaned_data["full_name"], form.cleaned_data["date_acquired"], form.old_numbers,
                )
                # Asked once. Saving again with the same plants in view is the answer.
                if {str(plant.pk) for plant in same} <= set(request.POST.get("asked", "").split()):
                    plants = form.save()
        if plants:
            numbers = plants[0].number if len(plants) == 1 else f"{plants[0].number} to {plants[-1].number}"
            messages.success(request, f"Added {numbers}: {plants[0].accession.taxon.full_name}.")
            request.session.pop("label_reading", None)
            # The next plant is probably for the same subcollection.
            request.session["subcollection"] = str(plants[0].subcollection_id)
            if with_photos:
                _save_photos(request, plants[0])
            if plants[0].location:
                # The next plant is probably going to the same place.
                request.session["last_location"] = {
                    "id": str(plants[0].location_id), "at": timezone.now().timestamp(),
                }
            else:
                messages.info(request, (
                    "No location was given. If you know where it is, "
                    "set it under “This plant” below."
                ))
            return redirect(plants[0])
        name = request.POST.get("full_name", "")
    elif name:
        initial, found = suggestions(name)
        if found["taxon"]:
            found["same_name"] = (
                Plant.objects.filter(accession__taxon=found["taxon"])
                .select_related("accession__source", "location__parent").order_by("-created")[:5]
            )
        label = request.session.get("label_reading") if request.GET.get("label") else None
        label = label or first_inventory.as_label(request.GET.get("list"))  # TEMPORARY: see first_inventory.py
        if label:
            use_label(initial, label, with_values)
            found["label"] = label
            found["same_number"] = _plants_numbered(label["number"])
        same_place = _last_location(request)
        if same_place:
            initial["location"] = same_place.pk
        # The subcollection of the plant added before; failing that, this computer's own.
        initial["subcollection"] = (
            _subcollection(request.session.get("subcollection")) or Subcollection.default()
        ).pk
        form = AddPlantForm(initial=initial, with_values=with_values, new_locations=new_locations)
        if same_place:
            form.fields["location"].help_text = (
                "Where you put the last plant you added. Change it if this one is going somewhere else."
            )
        name_folded = _name_settled(found, form)
    return render(request, "collection/add_plant.html", {
        "name": name,
        "label_reader": label_reader.available(),
        "ai": ai.service(),
        "form": form,
        "found": found,
        "same": same,
        "photos_lost": bool(same and request.FILES.getlist("photos")),
        "name_folded": name_folded,
        "with_photos": with_photos,
        "checklist": checklist.version(),
        "grex_list": grexes.version(),
        "families": Family.objects.values_list("name", flat=True) if form else [],
        "sources": Source.objects.values_list("name", flat=True) if form else [],
    })


def _name_settled(found, form):
    """Whether Add plant shows The name folded away, as one line that opens.

    It does when the name check found the name as one Kew accepts and filled in its boxes,
    so that nothing there has to be looked at before saving. Anything unsure keeps the
    boxes out: a synonym, a name Kew does not know or has not placed, a genus with no
    species, a blank among the boxes the check fills, a name too long for a label, and
    details read from a label or from a list of old numbers, which are there to be checked.
    A common name is not something the check fills; the line says when there is none.
    """
    check = found.get("check")
    return bool(
        check and check.kind == "accepted" and not found.get("genus_only") and not found.get("label")
        and all(form[name].value() for name in ("author", "family", "native_range"))
        and not getattr(form.fields["label_name"], "wanted", False)
    )


# How long Add plant goes on suggesting the location of the plant added before.
SAME_PLACE_FOR = timedelta(hours=2)


def _last_location(request):
    """Where this person put the last plant they added, if that was not long ago."""
    last = request.session.get("last_location") or {}
    try:
        recent = timezone.now().timestamp() - float(last["at"]) <= SAME_PLACE_FOR.total_seconds()
    except (KeyError, TypeError, ValueError):
        return None
    return _location(last.get("id")) if recent else None


def _save_photos(request, plant):
    """Save the pictures sent with a form as photos of this plant, and say how it went."""
    uploads = request.FILES.getlist("photos")
    days = request.POST.getlist("taken")  # one per picture, from the browser
    saved, problems = 0, []
    for position, upload in enumerate(uploads[:photos.MOST_AT_ONCE]):
        try:
            taken = date.fromisoformat(days[position]) if position < len(days) else None
        except ValueError:
            taken = None
        try:
            photos.add(plant, upload, request.user, taken)
            saved += 1
        except photos.PhotoError as problem:
            problems.append(str(problem))
    if saved:
        messages.success(request, "Photo added." if saved == 1 else f"{saved} photos added.")
    for problem in sorted(set(problems)):
        messages.error(request, problem)
    if len(uploads) > photos.MOST_AT_ONCE:
        messages.error(request, f"Only the first {photos.MOST_AT_ONCE} were added. Add the rest in another go.")
    return len(uploads)


def _plants_numbered(number):
    """Plants already recorded under the number on a label, however it was written there."""
    plain = number.strip().lstrip("#").strip()
    bare = re.sub(r"^[A-Za-z]+[ -]?", "", plain)  # LR663 -> 663
    wanted = {value for value in (number.strip(), plain, bare) if value}
    if not wanted:
        return []
    match = Q(number__iexact=plain) | Q(number__iexact=NO_SLASH.sub(r"\1/\2", plain))
    if re.search(r"\d{4}-\d+", plain):  # a number Talisia itself gave, since replaced
        match |= Q(former_numbers__icontains=plain)
    for value in wanted:
        match |= Q(legacy_number__iexact=value)
    return list(Plant.objects.filter(match).select_related("accession__taxon")[:5])


@login_required
@permission_required("collection.add_plant", raise_exception=True)
@require_POST
def read_label(request):
    """Read a photographed label and open Add plant with what it says filled in."""
    try:
        photo = request.FILES.get("photo")
        if photo is None:
            raise label_reader.LabelError("Take or choose a photo of the label first.")
        reading = label_reader.read(photo)
    except label_reader.LabelError as problem:
        messages.error(request, str(problem))
        return redirect("add_plant")

    name = tidy_name(reading.scientific_name)
    if not name:
        seen = reading.common_name or reading.other_text
        messages.error(
            request,
            "No scientific name could be read from that photo."
            + (f" It says: {seen}." if seen else "")
            + " Type the name instead, or try another photo.",
        )
        return redirect("add_plant")

    # Kept until the plant is saved, so that reloading the page, or choosing a corrected
    # spelling of the name, does not read the photo again. Used only by links marked label=1.
    request.session["label_reading"] = {
        "common_name": reading.common_name.strip(),
        "family": reading.family.strip(),
        "native_range": reading.native_range.strip(),
        "source": reading.source.strip(),
        "acquired": reading.acquired.isoformat() if reading.acquired else "",
        "value": str(reading.value) if reading.value is not None else "",
        "number": reading.number.strip(),
        "other_text": reading.other_text.strip(),
    }
    return redirect(f"{reverse('add_plant')}?{urlencode({'name': name, 'label': 1})}")


@login_required
def name_suggestions(request):
    """Names starting with what has been typed, for the name box on Add plant and Edit.

    Kew's names and orchid grexes together, twelve at most. A species is written small
    and a grex with a capital, so the first letter after the genus says which is meant
    and comes first; the other list fills what room is left.
    """
    typed = request.GET.get("q", "")
    species, registered = checklist.complete(typed), grexes.complete(typed)
    grex_meant = clean_text(typed).partition(" ")[2][:1].isupper()
    return JsonResponse({"names": (registered + species if grex_meant else species + registered)[:12]})


@login_required
@permission_required("collection.add_plant", raise_exception=True)
def add_to_accession(request, pk):
    """More plants for the accession a plant belongs to: ones that arrived with it and
    were found later, or divisions and cuttings taken from it."""
    parent = get_object_or_404(
        Plant.objects.select_related("accession__taxon", "location__parent"), pk=pk
    )
    form = AddToAccessionForm(
        request.POST or None, initial={"location": parent.location_id},
        new_locations=request.user.has_perm("collection.add_location"),
    )
    if request.method == "POST" and form.is_valid():
        plants = form.save(parent)
        numbers = plants[0].number if len(plants) == 1 else f"{plants[0].number} to {plants[-1].number}"
        if form.cleaned_data["origin"] == "propagated":
            messages.success(request, f"Added {numbers}, propagated from {parent.number}.")
        else:
            messages.success(request, f"Added {numbers} to accession {parent.accession.number}.")
        return redirect(plants[0])
    return render(request, "collection/add_to_accession.html", {
        "parent": parent, "accession": parent.accession, "taxon": parent.accession.taxon, "form": form,
        "existing": parent.accession.plants.count(),
    })


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def transfer_plant(request, pk):
    """Pass a plant to another subcollection. Only the letters in front of its number change."""
    plant = get_object_or_404(
        Plant.objects.select_related("accession__taxon", "location__parent", "subcollection"), pk=pk
    )
    if not subcollections():
        messages.info(request, "There is only one subcollection, so there is nowhere to transfer a plant to.")
        return redirect(plant)
    form = TransferForm(
        request.POST or None, plant=plant, new_locations=request.user.has_perm("collection.add_location"),
    )
    if request.method == "POST" and form.is_valid():
        done = form.save(request.user)
        to = form.cleaned_data["to"]
        if len(done) == 1:
            messages.success(request, f"{done[0][1]} is now {done[0][0].number}, in {to.name}. It needs a new label.")
        else:
            messages.success(request, (
                f"{len(done)} plants are now in {to.name}: "
                + ", ".join(moved.number for moved, _ in done) + ". They need new labels."
            ))
        return redirect(done[0][0])
    # What each number would become, for the page to show beside the choice.
    bare = plant.number[len(plant.subcollection.prefix):]
    return render(request, "collection/transfer.html", {
        "plant": plant, "accession": plant.accession, "taxon": plant.accession.taxon, "form": form,
        "becomes": [(part, f"{part.prefix}{bare}") for part in form.fields["to"].queryset],
    })


# Moving a plant to another accession corrects the records as merging accessions does,
# so it asks for the same rights: to change, and to delete (which a Worker never has).
MAY_MOVE = ("collection.change_plant", "collection.delete_accession")


@login_required
@permission_required(MAY_MOVE, raise_exception=True)
def move_plant(request, pk):
    """Move a plant to another accession of its name, or to a new one made for it: for
    plants that were entered as one accession and did not arrive together."""
    plant = get_object_or_404(
        Plant.objects.select_related("accession__taxon", "accession__source", "location__parent"), pk=pk
    )
    left = plant.accession
    form = MoveForm(request.POST or None, plant=plant)
    if not form.anywhere:
        messages.info(request, (
            f"{plant.number} is the only plant of the only accession of its name, so there is "
            "no other accession to move it to."
        ))
        return redirect(plant)
    if request.method == "POST" and form.is_valid():
        new = form.cleaned_data["to"] == form.NEW
        done, to = form.save(request.user)
        where = f"the new accession {to.number}" if new else f"accession {to.number}"
        if len(done) == 1:
            said = f"{done[0][1]} is now {done[0][0].number}, in {where}. It needs a new label."
        else:
            said = (
                f"{len(done)} plants are now in {where}: "
                + ", ".join(moved.number for moved, _ in done) + ". They need new labels."
            )
        messages.success(request, said)
        if new:
            messages.info(request, (
                f"{to.number} starts as a copy of {left.number}. Correct its date, source and notes with Edit."
            ))
        if not left.plants.exists():
            messages.info(request, (
                f"Accession {left.number} has no plants left. It is kept as it is; if it is not "
                "wanted, remove it under Edit records → Accessions, with Not in use."
            ))
        return redirect(done[0][0])
    return render(request, "collection/move_plant.html", {
        "plant": plant, "accession": left, "taxon": left.taxon, "form": form,
        "existing": left.plants.count(),
    })


MAY_DELETE = ("collection.delete_plant", "collection.delete_accession")


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def remove_plant(request, pk):
    """The one place to go for a plant that should no longer be among the living plants.

    One that died, was given away or was thrown out is recorded so here: its record is
    kept, with the status that says which and the reason in its history. One that is a
    second record of another plant is handed to the page that keeps one record of the
    two, and one that should never have been entered to Delete; those two are offered to
    whoever may do them.
    """
    plant = get_object_or_404(
        Plant.objects.select_related("accession__taxon", "accession__source", "location__parent"), pk=pk
    )
    taxon = plant.accession.taxon
    gone = plant.status in dict(RemoveForm.LEFT)  # it has left already
    form = RemoveForm(request.POST or None, plant=plant)
    if request.method == "POST" and not gone and form.is_valid():
        now = form.save(request.user)
        messages.success(request, f"{plant.number} is recorded as {now}, and is off the lists. Its record is kept.")
        return redirect(plant)
    may_merge = request.user.has_perms(spring_cleaning.NEEDED)
    others = Plant.objects.filter(accession__taxon=taxon).exclude(pk=plant.pk)
    return render(request, "collection/remove_plant.html", {
        "plant": plant, "accession": plant.accession, "taxon": taxon, "form": form, "gone": gone,
        "may_merge": may_merge, "may_delete": request.user.has_perms(MAY_DELETE),
        "others": others.select_related("accession__source", "location__parent").order_by(*BY_NUMBER) if may_merge else [],
    })


@login_required
@permission_required(MAY_DELETE, raise_exception=True)
def delete_plant(request, pk):
    """Delete a plant that should never have been entered, once a page has said what goes
    with it. Its accession goes too if it has no other plant. (One entered twice is better
    merged with its other record, which keeps what this one says: remove_plant leads there.)"""
    plant = get_object_or_404(
        Plant.objects.select_related("accession__taxon", "accession__source", "location__parent"), pk=pk
    )
    accession, taxon = plant.accession, plant.accession.taxon
    alone = not accession.plants.exclude(pk=plant.pk).exists()
    if request.method == "POST":
        with transaction.atomic():
            # Listed under Recent actions in Edit records, like anything deleted there.
            LogEntry.objects.log_actions(request.user.pk, [plant], DELETION, single_object=True)
            plant.delete()
            if alone:
                accession.delete()
        messages.success(request, f"Deleted {plant.number}, {taxon.full_name}.")
        return redirect(_last_list(request)[0])
    others = Plant.objects.filter(accession__taxon=taxon).exclude(pk=plant.pk)
    return render(request, "collection/delete_plant.html", {
        "plant": plant, "accession": accession, "taxon": taxon, "alone": alone,
        "photos": plant.photos.count(), "events": plant.events.count(), "cuttings": plant.propagations.count(),
        "others": others.select_related("accession__source", "location__parent").order_by("-created")[:5],
        "other_count": others.count(),
    })


@login_required
@permission_required("collection.add_photo", raise_exception=True)
@require_POST
def add_photos(request, pk):
    """Pictures chosen on a plant's page. The page comes back as it was, at its photos."""
    plant = get_object_or_404(Plant, pk=pk)
    if not _save_photos(request, plant):
        messages.error(request, "No picture was chosen.")
    return _back(request, plant.get_absolute_url() + "#photos", anchor="#photos")


@login_required
def photo(request, pk):
    """One photo, large, with its date and caption."""
    picture = get_object_or_404(Photo.objects.select_related("plant__accession__taxon", "added_by"), pk=pk)
    if request.method == "POST":
        if not request.user.has_perm("collection.change_photo"):
            return HttpResponse(status=403)
        picture.caption = request.POST.get("caption", "").strip()[:200]
        picture.is_public = "private" not in request.POST
        try:
            picture.date = photos.sensible(date.fromisoformat(request.POST.get("date", ""))) or picture.date
        except ValueError:
            pass
        picture.save()
        messages.success(request, "Saved.")
        return redirect(picture)
    return render(request, "collection/photo.html", {
        "photo": picture, "plant": picture.plant, "taxon": picture.plant.accession.taxon,
    })


@login_required
def photo_file(request, pk, size):
    """The picture itself. Only for people who are logged in."""
    if size not in ("small", "full"):
        raise Http404
    # A photo's file never changes, so the browser may keep its copy.
    return _photo_response(get_object_or_404(Photo, pk=pk), size, "private, max-age=2592000, immutable")


def _photo_response(picture, size, caching):
    field = picture.small if size == "small" else picture.image
    try:
        response = FileResponse(field.open("rb"), content_type="image/jpeg")
    except FileNotFoundError:
        raise Http404("The file for this photo is missing.")
    response["Cache-Control"] = caching
    return response


@login_required
@permission_required("collection.delete_photo", raise_exception=True)
@require_POST
def delete_photo(request, pk):
    picture = get_object_or_404(Photo.objects.select_related("plant"), pk=pk)
    plant = picture.plant
    picture.delete()
    messages.success(request, "Photo deleted.")
    return redirect(plant.get_absolute_url() + "#photos")


@login_required
@permission_required("collection.add_location", raise_exception=True)
@require_POST
def add_location(request):
    """A new location, typed on the Check page."""
    try:
        before = Location.objects.count()
        place = Location.named(request.POST.get("name", ""))
    except ValidationError as problem:
        messages.error(request, problem.messages[0])
    else:
        if place is None:
            messages.error(request, "Type a name for the location.")
        elif Location.objects.count() == before:
            messages.info(request, f"{place.path} is already a location.")
        else:
            messages.success(request, f"Added the location {place.path}.")
    return redirect(reverse("check") + "#locations")
