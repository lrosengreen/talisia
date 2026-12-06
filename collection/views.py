import csv
import io
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import checklist, choices, label_reader, photos
from .family_groups import group_for
from .forms import (
    NAME_FIELDS, AddPlantForm, AddToAccessionForm, EditPlantForm, moved_note, source_named, suggestions,
    tidy_name,
)
from .models import Family, Location, Photo, Plant, Source, Taxon
from .names import clean_range, clean_text, parse_name

# Plants in number order. Sorting the number as text would put 2026-10A before 2026-9A.
BY_NUMBER = ("accession__year", "accession__serial", "suffix")
SORTS = {
    "number": BY_NUMBER,
    "name": ("accession__taxon__full_name", *BY_NUMBER),
    "family": ("accession__taxon__family__name", "accession__taxon__full_name", *BY_NUMBER),
    "location": ("location__name", *BY_NUMBER),
}


# A plant number typed without the slash before its letters: LR2024-12A.
NO_SLASH = re.compile(r"^([A-Za-z]*\d{4}-\d+)([A-Za-z]+)$")


# Details a plant can lack, for the "missing" filter of the plant list: what the list
# shows for each, and how to find the plants that lack it.
MISSING = {
    "location": ("No location", Q(location__isnull=True)),
    "value": ("No value", Q(value__isnull=True)),
    "date": ("No date acquired", Q(accession__date_acquired__isnull=True)),
    "source": ("No source", Q(accession__source__isnull=True)),
    "family": ("No family", Q(accession__taxon__family__isnull=True)),
    "common_name": ("No common name", Q(accession__taxon__common_name="")),
    "native_range": ("No native range", Q(accession__taxon__native_range="")),
    "photo": ("No photo", Q(photos__isnull=True)),
    # Not missing, but doubtful: Add plant once filled in today's date unless it was cleared,
    # so a date that is the very day the record was made may only be the day it was typed in.
    "entered": ("Date is the day it was entered", Q(accession__date_acquired=TruncDate("accession__created"))),
}


# The gaps that can be filled in on the plant list itself: the heading of the column of
# boxes, the record the detail belongs to, and the permission needed to change it.
FILLS = {
    "location": {"heading": "Location", "belongs": "plant", "needs": "collection.change_plant"},
    "value": {"heading": "Value ($)", "belongs": "plant", "needs": "collection.view_values"},
    "date": {"heading": "Date acquired", "belongs": "accession", "needs": "collection.change_accession"},
    "entered": {"heading": "Date acquired", "belongs": "accession", "needs": "collection.change_accession"},
    "source": {"heading": "Acquired from", "belongs": "accession", "needs": "collection.change_accession"},
    "family": {"heading": "Family", "belongs": "name", "needs": "collection.change_taxon"},
    "common_name": {"heading": "Common name", "belongs": "name", "needs": "collection.change_taxon"},
    "native_range": {"heading": "Where native", "belongs": "name", "needs": "collection.change_taxon"},
}


def fillable(user):
    """The gaps this person may fill in on the plant list."""
    if not user.has_perm("collection.change_plant"):
        return []
    return [gap for gap, fill in FILLS.items() if user.has_perm(fill["needs"])]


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
        plants = plants.filter(MISSING[params["missing"]][1])

    for word in params.get("q", "").split():
        slashed = NO_SLASH.sub(r"\1/\2", word)  # 2024-12A typed without its slash means 2024-12/A
        plants = plants.filter(
            Q(number__icontains=word) | Q(number__icontains=slashed)
            | Q(former_numbers__icontains=word) | Q(former_numbers__icontains=slashed)
            | Q(legacy_number__iexact=word)
            | Q(accession__taxon__full_name__icontains=word)
            | Q(accession__taxon__common_name__icontains=word)
            | Q(accession__taxon__family__name__icontains=word)
            | Q(accession__taxon__native_range__icontains=word)
        )
    return plants.order_by(*SORTS.get(params.get("sort"), SORTS["number"]))


@login_required
def plant_list(request):
    with_values = request.user.has_perm("collection.view_values")
    plants = filtered_plants(request.GET, with_values)
    if request.GET.get("format") == "csv":
        return plants_csv(plants, with_values)
    if request.GET.get("format") == "labels":
        return labels_csv(plants, request.session.get("label_encoding"))
    if request.GET.get("go"):
        # Typing a number into "find a plant" goes straight to it when there is one match.
        matches = list(plants[:2])
        if len(matches) == 1:
            return redirect(matches[0])
    page = Paginator(plants, 50).get_page(request.GET.get("page"))
    # Remembered so that a plant's page can lead back to this list, filters and all.
    if request.session.get("plant_list") != request.get_full_path():
        request.session["plant_list"] = request.get_full_path()
    gap = request.GET.get("missing", "")
    fill = FILLS[gap] if gap in fillable(request.user) and page.paginator.count else None
    return render(request, "collection/plant_list.html", {
        "page": page,
        "fill": fill and {"gap": gap, **fill},
        "sources": Source.objects.values_list("name", flat=True) if gap == "source" else [],
        "value_bases": choices.VALUE_BASES,
        "total": page.paginator.count,
        "params": request.GET,
        "statuses": choices.STATUSES,
        "check_results": choices.CHECK_RESULTS,
        "missing": missing_choices(with_values),
        "groups": choices.GROUPS,
        "families": Family.objects.all(),
        "locations": Location.objects.select_related("parent"),
        "sorts": SORTS,
    })


def plants_csv(plants, with_values):
    """The current list as a CSV file that Excel opens cleanly."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="talisia-plants.csv"'
    response.write("﻿")  # tells Excel the file is UTF-8
    header = [
        "Number", "Old Number", "Scientific Name", "ID Qualifier", "Common Name", "Family",
        "Group", "Where Native", "California Native", "Conservation Status",
        "Date Acquired", "Acquired From", "Location", "Status",
    ]
    if with_values:
        header += ["Value", "Value Basis"]
    header += ["Last Checked", "Notes", "UUID"]
    writer = csv.writer(response)
    writer.writerow(header)
    yes_no = {True: "yes", False: "no", None: ""}
    for plant in plants:
        accession = plant.accession
        taxon = accession.taxon
        row = [
            plant.number, plant.legacy_number, taxon.full_name, accession.id_qualifier,
            taxon.common_name, taxon.family.name if taxon.family else "",
            taxon.family.get_group_display() if taxon.family else "",
            taxon.native_range, yes_no[taxon.california_native], taxon.conservation_status,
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


@login_required
def plant_detail(request, pk):
    plant = get_object_or_404(
        Plant.objects.select_related(
            "accession__taxon__family", "accession__source", "location__parent", "propagated_from"
        ),
        pk=pk,
    )
    return render(request, "collection/plant_detail.html", {
        "plant": plant,
        "accession": plant.accession,
        "taxon": plant.accession.taxon,
        "siblings": plant.accession.plants.exclude(pk=plant.pk).select_related("location__parent"),
        "events": plant.events.select_related("user"),
        "locations": Location.objects.select_related("parent"),
        "photos": plant.photos.all(),
        "list": _last_list(request),
    })


@login_required
def plant_by_qr(request, code):
    """The address printed in QR codes: /p/<uuid>. Staff only until public pages exist."""
    try:
        plant = Plant.objects.filter(pk=uuid.UUID(code.strip())).first()
    except ValueError:
        plant = None
    if plant is None:
        # Say what was scanned: a label printed from another copy of the collection has a
        # perfectly good code that simply belongs to no plant here.
        return render(request, "collection/no_such_plant.html", {"code": code}, status=404)
    return redirect(plant)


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
        "by_location": _breakdown(living, "location__name"),
        "by_family": _breakdown(living, "accession__taxon__family__name"),
        "lost": [
            {"label": status_labels[row["status"]], "plants": row["plants"],
             "total": row["total"] or 0}
            for row in lost
        ],
    })


# Filling in gaps on the plant list

class NotFilled(Exception):
    """Why one box of the plant list could not be saved."""


# Stands for a date ticked as not known, where the list offers that.
NOT_KNOWN = object()


def _fill(plant, gap, typed, request):
    """Put one typed detail where it belongs. Returns a line to tell the person, or ""."""
    accession, taxon = plant.accession, plant.accession.taxon
    if not Plant.objects.filter(MISSING[gap][1], pk=plant.pk).exists():
        # Filled in since the page was shown, usually through a plant it shares the detail with.
        raise NotFilled("left as it is, because that was filled in already")
    if gap == "location":
        place = _location(typed)
        if place is None:
            raise NotFilled("that location is not in the list")
        plant.location = place
        plant.save()
        plant.events.create(
            date=timezone.localdate(), user=request.user, kind="moved", note=moved_note(None, place)
        )
    elif gap == "value":
        try:
            value = Decimal(typed.replace("$", "").replace(",", "").strip())
        except InvalidOperation:
            raise NotFilled(f"“{typed}” is not an amount")
        if not value.is_finite() or value < 0 or value >= Decimal("100000000"):
            raise NotFilled(f"“{typed}” is not an amount")
        plant.value = value.quantize(Decimal("0.01"))
        basis = request.POST.get("basis", "")
        if basis in dict(choices.VALUE_BASES) and not plant.value_basis:
            plant.value_basis = basis
        plant.save()
    elif gap in ("date", "entered"):
        try:
            accession.date_acquired = None if typed is NOT_KNOWN else date.fromisoformat(typed)
        except ValueError:
            raise NotFilled(f"“{typed}” is not a date")
        accession.save()
        if accession.renumbered_from:
            return f"{accession.renumbered_from} is now {accession.number}, to match its date. New labels are needed."
    elif gap == "source":
        if len(clean_text(typed)) > 200:
            raise NotFilled("that is too long")
        accession.source = source_named(typed)
        accession.save()
    else:
        text = clean_range(typed) if gap == "native_range" else clean_text(typed)
        limit = 100 if gap == "family" else Taxon._meta.get_field(gap).max_length
        if len(text) > limit:
            raise NotFilled("that is too long")
        if gap == "family":
            known = Family.objects.filter(name__iexact=text).first()
            taxon.family = known or Family.objects.create(name=text.capitalize(), group=group_for(text))
        else:
            setattr(taxon, gap, text)
        taxon.save()
    return ""


@login_required
@permission_required("collection.change_plant", raise_exception=True)
@require_POST
def fill_missing(request):
    """Save the boxes filled in on a plant list that shows what plants are missing."""
    gap = request.POST.get("gap", "")
    if gap not in fillable(request.user):
        raise PermissionDenied
    typed = {}
    for key, value in request.POST.items():
        marked, _, plant_id = key.partition("-")
        try:
            if marked == "fill" and value.strip():
                typed[uuid.UUID(plant_id)] = value.strip()
            elif marked == "unknown" and gap == "entered":
                typed.setdefault(uuid.UUID(plant_id), NOT_KNOWN)  # a date typed as well wins
        except ValueError:
            pass
    plants = Plant.objects.select_related("accession__taxon__family", "location").filter(pk__in=typed)
    shared = {"plant": "pk", "accession": "accession_id"}.get(FILLS[gap]["belongs"])
    filled, told, problems, given = 0, [], [], {}
    for plant in plants.order_by(*BY_NUMBER):
        value = typed[plant.pk]
        record = getattr(plant, shared) if shared else plant.accession.taxon_id
        if record in given and given[record] == value:
            filled += 1  # the same answer for a plant that shares the detail: already saved
            continue
        try:
            with transaction.atomic():
                line = _fill(plant, gap, value, request)
        except NotFilled as problem:
            problems.append(f"{plant.number}: {problem}.")
        else:
            filled += 1
            given[record] = value
            if line:
                told.append(line)
    if filled:
        what = FILLS[gap]["heading"].lower().replace(" ($)", "")
        did = "Corrected" if gap == "entered" else "Filled in"
        messages.success(request, f"{did} the {what} of {filled} plant{'' if filled == 1 else 's'}.")
    elif not problems:
        messages.info(request, "Nothing was filled in.")
    for line in told:
        messages.info(request, line)
    for problem in problems:
        messages.error(request, problem)
    return _back(request, reverse("plant_list"))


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
]
LABEL_ENCODINGS = [
    ("utf-8-sig", "UTF-8"),
    ("utf-16", "UTF-16"),
    ("cp1252", "Windows Western"),
    ("mac_roman", "Mac Roman"),
]


def labels_csv(plants, encoding=None, filename="talisia-labels.csv"):
    """A file for Brother P-touch to merge into a label template, one row per plant."""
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
            plant.label_name, taxon.botanical_name, taxon.cultivar, taxon.common_name,
            taxon.native_range, plant.number, plant.qr_url,
            taxon.family.name if taxon.family else "",
            # Month/day/year, as on the labels already in the collection.
            accession.date_acquired.strftime("%m/%d/%Y") if accession.date_acquired else "",
            accession.source.name if accession.source else "",
            plant.location.path if plant.location else "",
            plant.legacy_number,
        ])
    response = HttpResponse(text.getvalue().encode(encoding, errors="replace"), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def labels(request):
    """Export label files for plants that need a label, and keep track of what was exported."""
    living = Plant.objects.filter(status__in=choices.IN_COLLECTION)
    needing = living.filter(label_exported_on__isnull=True)

    if request.GET.get("encoding") in dict(LABEL_ENCODINGS):
        request.session["label_encoding"] = request.GET["encoding"]
        return redirect("labels")
    encoding = request.session.get("label_encoding", LABEL_ENCODINGS[0][0])

    def batch(value):
        try:
            return Plant.objects.filter(label_exported_on=date.fromisoformat(value or ""))
        except ValueError:
            return Plant.objects.none()

    if request.GET.get("download"):
        return labels_csv(
            batch(request.GET["download"]), encoding, f"talisia-labels-{request.GET['download']}.csv"
        )

    if request.method == "POST":
        if request.POST.get("action") == "export":
            chosen = needing
            location = _location(request.POST.get("location"))
            if location:
                chosen = chosen.filter(Q(location=location) | Q(location__parent=location))
            today = timezone.localdate()
            count = chosen.update(label_exported_on=today)
            if count:
                messages.success(
                    request,
                    f"{count} plant{'' if count == 1 else 's'} added to today's label file. "
                    "Download it from the list of exports below.",
                )
            else:
                messages.info(request, "No plants there need a label.")
        elif request.POST.get("action") == "undo":
            count = batch(request.POST.get("date")).update(label_exported_on=None)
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
    exports = (
        Plant.objects.filter(label_exported_on__isnull=False)
        .values("label_exported_on").annotate(plants=Count("id")).order_by("-label_exported_on")[:10]
    )
    return render(request, "collection/labels.html", {
        "needing": needing.count(),
        "living": living.count(),
        "rows": rows,
        "unplaced": by_location.get(None),
        "exports": exports,
        "today": timezone.localdate(),
        "encoding": encoding,
        "encodings": LABEL_ENCODINGS,
        "columns": LABEL_COLUMNS,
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


# Editing a plant

def _checked_name(data, typed):
    """Fill the name fields of a form's values with what is known about a name.

    Returns what was found, for the page to show. The same lookup as on Add plant.
    """
    initial, found = suggestions(typed)
    for name in (*NAME_FIELDS, "powo_id", "name_status"):
        data[name] = initial.get(name) or ""
    data["checked_name"] = data["full_name"]
    if found["parsed"]["qualifier"]:
        data["id_qualifier"] = found["parsed"]["qualifier"]
    return found


@login_required
@permission_required("collection.change_plant", raise_exception=True)
def edit_plant(request, pk):
    """One screen for everything usually changed about a plant: its name, its acquisition
    and the plant itself, each saved to the record it belongs to."""
    plant = get_object_or_404(
        Plant.objects.select_related("accession__taxon__family", "accession__source", "location__parent"), pk=pk
    )
    accession, taxon = plant.accession, plant.accession.taxon
    options = {
        "plant": plant,
        "with_values": request.user.has_perm("collection.view_values"),
        "new_locations": request.user.has_perm("collection.add_location"),
        "may_name": request.user.has_perm("collection.change_taxon"),
        "may_acquire": request.user.has_perm("collection.change_accession"),
    }
    found, new_name, form = None, "", None
    back = _next(request)  # the list the Edit link was on, to return to after saving
    if request.method == "POST":
        data = request.POST.copy()
        typed = parse_name(tidy_name(data.get("full_name", "")))["full_name"] if options["may_name"] else ""
        renaming = bool(typed) and typed.lower() != taxon.full_name.lower()
        unchecked = renaming and data.get("checked_name", "").strip().lower() != typed.lower()
        if typed and ("check_name" in data or unchecked):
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
                return redirect(back or form.plant)
    elif request.GET.get("name") and options["may_name"]:
        # A link from the name check: "Use the accepted name", or a similar spelling.
        data = {**EditPlantForm.values_of(plant)}
        found = _checked_name(data, tidy_name(request.GET["name"]))
        form = EditPlantForm(initial=data, **options)
    else:
        form = EditPlantForm(initial=EditPlantForm.values_of(plant), **options)

    if options["may_name"] and not form.is_bound:
        proposed = form.initial.get("full_name", "")
        if proposed.lower() != taxon.full_name.lower():
            new_name = proposed
    siblings = list(accession.plants.exclude(pk=plant.pk))
    return render(request, "collection/edit_plant.html", {
        "plant": plant, "accession": accession, "taxon": taxon,
        "form": form, "found": found,
        "next": back,
        "new_name": new_name,
        "new_taxon": parse_name(new_name) if new_name else None,
        "siblings": siblings,
        "name_plants": Plant.objects.filter(accession__taxon=taxon).count(),
        "other_plants": Plant.objects.filter(accession__taxon=taxon).exclude(accession=accession).count(),
        "checklist": checklist.version(),
        "families": Family.objects.values_list("name", flat=True),
        "sources": Source.objects.values_list("name", flat=True),
    })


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
    with_photos = request.user.has_perm("collection.add_photo")
    if request.method == "POST":
        form = AddPlantForm(request.POST, with_values=with_values, new_locations=new_locations)
        if form.is_valid():
            plants = form.save()
            numbers = plants[0].number if len(plants) == 1 else f"{plants[0].number} to {plants[-1].number}"
            messages.success(request, f"Added {numbers}: {plants[0].accession.taxon.full_name}.")
            request.session.pop("label_reading", None)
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
                    "set it under “It is somewhere else” below."
                ))
            return redirect(plants[0])
        name = request.POST.get("full_name", "")
    elif name:
        initial, found = suggestions(name)
        label = request.session.get("label_reading") if request.GET.get("label") else None
        if label:
            _use_label(initial, label, with_values)
            found["label"] = label
            found["same_number"] = _plants_numbered(label["number"])
        same_place = _last_location(request)
        if same_place:
            initial["location"] = same_place.pk
        form = AddPlantForm(initial=initial, with_values=with_values, new_locations=new_locations)
        if same_place:
            form.fields["location"].help_text = (
                "Where you put the last plant you added. Change it if this one is going somewhere else."
            )
    return render(request, "collection/add_plant.html", {
        "name": name,
        "label_reader": label_reader.available(),
        "form": form,
        "found": found,
        "with_photos": with_photos,
        "checklist": checklist.version(),
        "families": Family.objects.values_list("name", flat=True) if form else [],
        "sources": Source.objects.values_list("name", flat=True) if form else [],
    })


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


def _use_label(initial, label, with_values):
    """Put what was read from a label photo into the form.

    The name check has already filled in what it knows. The label only adds to that: its
    family and native range are used where the check found none.
    """
    for name in ("common_name", "native_range"):
        if label[name] and not initial.get(name):
            initial[name] = label[name]
    if label["family"] and not initial.get("family"):
        initial["family"] = label["family"].capitalize()
        known = Family.objects.filter(name__iexact=label["family"]).first()
        initial["group"] = known.group if known and known.group else group_for(label["family"])
    if label["source"]:
        initial["source"] = label["source"]
    if label["acquired"]:
        initial["date_acquired"] = date.fromisoformat(label["acquired"])
    if label["value"] and with_values:
        initial.update(value=Decimal(label["value"]), value_basis="purchase")
    if label["number"]:
        initial["legacy_number"] = label["number"]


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
    """Names starting with what has been typed, for the Add plant name box."""
    return JsonResponse({"names": checklist.complete(request.GET.get("q", ""))})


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
@permission_required("collection.add_photo", raise_exception=True)
@require_POST
def add_photos(request, pk):
    """Pictures chosen on a plant's page."""
    plant = get_object_or_404(Plant, pk=pk)
    if not _save_photos(request, plant):
        messages.error(request, "No picture was chosen.")
    return redirect(plant.get_absolute_url() + "#photos")


@login_required
def photo(request, pk):
    """One photo, large, with its date and caption."""
    picture = get_object_or_404(Photo.objects.select_related("plant__accession__taxon", "added_by"), pk=pk)
    if request.method == "POST":
        if not request.user.has_perm("collection.change_photo"):
            return HttpResponse(status=403)
        picture.caption = request.POST.get("caption", "").strip()[:200]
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
    picture = get_object_or_404(Photo, pk=pk)
    field = picture.small if size == "small" else picture.image
    try:
        response = FileResponse(field.open("rb"), content_type="image/jpeg")
    except FileNotFoundError:
        raise Http404("The file for this photo is missing.")
    # A photo's file never changes, so the browser may keep its copy.
    response["Cache-Control"] = "private, max-age=2592000, immutable"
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
