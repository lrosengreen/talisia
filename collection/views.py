import csv

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from . import choices
from .models import Family, Location, Plant

SORTS = {
    "number": ("number",),
    "name": ("accession__taxon__full_name", "number"),
    "family": ("accession__taxon__family__name", "accession__taxon__full_name", "number"),
    "location": ("location__name", "number"),
}


def filtered_plants(params):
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

    for word in params.get("q", "").split():
        plants = plants.filter(
            Q(number__icontains=word)
            | Q(legacy_number__iexact=word)
            | Q(accession__taxon__full_name__icontains=word)
            | Q(accession__taxon__common_name__icontains=word)
            | Q(accession__taxon__family__name__icontains=word)
            | Q(accession__taxon__native_range__icontains=word)
        )
    return plants.order_by(*SORTS.get(params.get("sort"), SORTS["number"]))


@login_required
def plant_list(request):
    plants = filtered_plants(request.GET)
    if request.GET.get("format") == "csv":
        return plants_csv(plants, request.user.has_perm("collection.view_values"))
    page = Paginator(plants, 50).get_page(request.GET.get("page"))
    return render(request, "collection/plant_list.html", {
        "page": page,
        "total": page.paginator.count,
        "params": request.GET,
        "statuses": choices.STATUSES,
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
    })


def plant_by_qr(request, pk):
    """The address printed in QR codes: /p/<uuid>. Staff only until public pages exist."""
    return redirect("plant_detail", pk=pk)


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
