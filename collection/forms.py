"""The Add plant form: one screen that creates whatever records a new plant needs."""

from django import forms
from django.db import transaction
from django.utils import timezone

from . import checklist, choices
from .family_groups import group_for
from .models import Accession, Family, Location, Plant, Source, Taxon, this_year
from .names import clean_range, clean_text, parse_name

NAME_FIELDS = ("full_name", "author", "family", "group", "common_name", "native_range")
ACQUISITION_FIELDS = (
    "id_qualifier", "date_acquired", "source", "received_as", "count", "location", "new_location",
    "legacy_number",
    "value", "value_basis", "notes",
)
BLANK = [("", "—")]


def tidy_name(name):
    """A typed name with its first letter capitalised, so the genus is recognised."""
    name = clean_text(name)
    return name[:1].upper() + name[1:]


def suggestions(name):
    """What to put in the form for a name, and what was found out about it.

    Returns (initial values, findings). Details come from the collection's own record of
    the name if there is one, and otherwise from the Kew checklist.
    """
    parsed = parse_name(tidy_name(name))
    initial = {
        "full_name": parsed["full_name"],
        "id_qualifier": parsed["qualifier"],
        "date_acquired": timezone.localdate(),
        "count": 1,
        "name_status": "unchecked",
    }
    found = {"parsed": parsed, "taxon": None, "check": None, "checked": False}

    taxon = Taxon.objects.select_related("family").filter(full_name__iexact=parsed["full_name"]).first()
    if taxon:
        found["taxon"] = taxon
        found["plants"] = Plant.objects.filter(accession__taxon=taxon).count()
        initial.update(
            full_name=taxon.full_name, author=taxon.author, common_name=taxon.common_name,
            native_range=taxon.native_range, powo_id=taxon.powo_id, name_status=taxon.name_status,
            family=taxon.family.name if taxon.family else "",
            group=taxon.family.group if taxon.family else "",
        )

    latin = taxon.botanical_name if taxon else parsed["botanical_name"]
    if not checklist.available() or not latin:
        return initial, found
    result = checklist.check(latin)
    found.update(check=result, checked=True)
    if result.match is None:
        if not taxon:
            initial["name_status"] = "unmatched"
        return initial, found

    source = result.source
    family = Family.objects.filter(name__iexact=source.family).first()
    kew = {
        "author": result.match.authors,
        "family": source.family,
        "group": family.group if family and family.group else group_for(source.family, in_checklist=True),
        "native_range": source.native_range,
        "powo_id": result.match.powo_id,
        "name_status": "synonym" if result.kind == "synonym" else "matched",
    }
    # Only the genus was found, and the name says more than the genus: Medinilla sp.
    # 'Gregori Hambali', Hoya 'Mathilde', Paphiopedilum Maudiae. The family and group
    # hold for any plant of the genus; its author and its whole range do not describe
    # this plant, so they are left for a person to fill in.
    found["genus_only"] = result.match.rank == "Genus" and bool(taxon.cultivar if taxon else parsed["cultivar"])
    if found["genus_only"]:
        kew.update(author="", native_range="", powo_id="")
        if result.kind != "synonym":
            kew["name_status"] = "genus"
    if taxon:
        # The collection's own record wins; Kew only fills what it leaves blank.
        if not taxon.powo_id:
            initial["name_status"] = kew["name_status"]
        if not initial["family"]:
            initial["group"] = ""
        initial.update({name: value for name, value in kew.items() if not initial.get(name)})
        return initial, found

    initial.update(kew)
    # Kew's spelling and capitals for the Latin part; the cultivar as typed.
    initial["full_name"] = " ".join(part for part in (result.match.name, parsed["cultivar"]) if part)
    # A cultivar of a species already in the collection shares its common name.
    relative = Taxon.objects.filter(botanical_name__iexact=result.match.name).exclude(common_name="").first()
    if relative and not found["genus_only"]:
        initial["common_name"] = relative.common_name
    return initial, found


class NewLocationField(forms.CharField):
    """A location typed by name, for a place that is not in the list yet."""

    def __init__(self, **kwargs):
        kwargs.setdefault("label", "Or a new location")
        kwargs.setdefault("max_length", 300)
        kwargs.setdefault("required", False)
        kwargs.setdefault("help_text", "For a place not in the list. Greenhouse > Bench 3 puts one inside another.")
        super().__init__(**kwargs)

    def clean(self, value):
        value = super().clean(value)
        Location.names_in(value)  # complains now, before anything is saved
        return value


def chosen_location(data):
    """The location a form asked for: the new one typed, if any, else the one picked."""
    return Location.named(data.get("new_location", "")) or data["location"]


class AddPlantForm(forms.Form):
    # The name
    full_name = forms.CharField(label="Scientific name", max_length=200)
    author = forms.CharField(label="Author", max_length=200, required=False)
    family = forms.CharField(max_length=100, required=False)
    group = forms.ChoiceField(choices=BLANK + choices.GROUPS, required=False)
    common_name = forms.CharField(max_length=200, required=False)
    native_range = forms.CharField(label="Where native", max_length=300, required=False)
    powo_id = forms.CharField(required=False, widget=forms.HiddenInput)
    name_status = forms.CharField(required=False, widget=forms.HiddenInput)

    # This acquisition
    id_qualifier = forms.CharField(
        label="Doubt about the name", max_length=20, required=False,
        help_text="Leave blank if the name is certain. Otherwise ?, cf. or aff.",
    )
    date_acquired = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        help_text="Leave blank if unknown.",
    )
    source = forms.CharField(label="Acquired from", max_length=200, required=False)
    received_as = forms.ChoiceField(choices=BLANK + choices.RECEIVED_AS, required=False)
    count = forms.IntegerField(
        label="How many plants", min_value=1, max_value=200, initial=1,
        help_text="Plants that arrived together share one accession number and get a letter each: /A, /B, …",
    )
    location = forms.ModelChoiceField(
        Location.objects.select_related("parent"), required=False, empty_label="—"
    )
    new_location = NewLocationField()
    legacy_number = forms.CharField(
        label="Old number", max_length=30, required=False,
        help_text="The number on an earlier label, if the plant has one. It stays searchable.",
    )
    value = forms.DecimalField(
        label="Value of each plant ($)", max_digits=10, decimal_places=2, min_value=0, required=False
    )
    value_basis = forms.ChoiceField(choices=BLANK + choices.VALUE_BASES, required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, with_values=False, new_locations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].label_from_instance = lambda place: place.path
        if not with_values:
            del self.fields["value"], self.fields["value_basis"]
        if not new_locations:  # only for people allowed to add locations
            del self.fields["new_location"]

    def name_fields(self):
        return [self[name] for name in NAME_FIELDS]

    def acquisition_fields(self):
        return [self[name] for name in ACQUISITION_FIELDS if name in self.fields]

    def clean_full_name(self):
        return parse_name(tidy_name(self.cleaned_data["full_name"]))["full_name"]

    def clean_family(self):
        return clean_text(self.cleaned_data["family"]).capitalize()

    def clean(self):
        data = super().clean()
        if data.get("group") and not data.get("family"):
            self.add_error("family", "Give the family that this group belongs to.")
        return data

    @transaction.atomic
    def save(self):
        """Create the plants, and the name, family, source and accession they need."""
        data = self.cleaned_data
        family = None
        if data["family"]:
            family = Family.objects.filter(name__iexact=data["family"]).first()
            if family is None:
                family = Family.objects.create(name=data["family"], group=data["group"])
            elif data["group"] and family.group != data["group"]:
                family.group = data["group"]
                family.save()

        details = {
            "author": clean_text(data["author"]),
            "common_name": clean_text(data["common_name"]),
            "native_range": clean_range(data["native_range"]),
        }
        taxon = Taxon.objects.filter(full_name__iexact=data["full_name"]).first()
        if taxon is None:
            parsed = parse_name(data["full_name"])
            taxon = Taxon.objects.create(
                full_name=parsed["full_name"], botanical_name=parsed["botanical_name"],
                cultivar=parsed["cultivar"], is_hybrid=parsed["is_hybrid"], family=family,
                powo_id=data["powo_id"], name_status=data["name_status"] or "unchecked", **details,
            )
        else:
            # A name already in use: what was typed here corrects it; blanks change nothing.
            for name, value in details.items():
                if value:
                    setattr(taxon, name, value)
            if family:
                taxon.family = family
            if data["powo_id"] and not taxon.powo_id:
                taxon.powo_id = data["powo_id"]
                taxon.name_status = data["name_status"] or taxon.name_status
            taxon.save()

        source = None
        if clean_text(data["source"]):
            name = clean_text(data["source"])
            source = Source.objects.filter(name__iexact=name).first() or Source.objects.create(name=name)

        location = chosen_location(data)
        acquired = data["date_acquired"]
        accession = Accession.objects.create(
            year=acquired.year if acquired else this_year(),
            taxon=taxon, id_qualifier=data["id_qualifier"].strip(), date_acquired=acquired,
            source=source, received_as=data["received_as"],
        )
        return [
            Plant.objects.create(
                accession=accession, location=location, notes=data["notes"].strip(),
                value=data.get("value"), value_basis=data.get("value_basis", ""),
                # An old number belongs to one plant: the first, when several are added.
                legacy_number=data["legacy_number"].strip() if position == 0 else "",
            )
            for position in range(data["count"])
        ]


class AddToAccessionForm(forms.Form):
    """More plants for an accession that already exists: divisions or cuttings of a plant."""

    count = forms.IntegerField(label="How many new plants", min_value=1, max_value=200, initial=1)
    location = forms.ModelChoiceField(
        Location.objects.select_related("parent"), required=False, empty_label="—"
    )
    new_location = NewLocationField()
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, new_locations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].label_from_instance = lambda place: place.path
        if not new_locations:
            del self.fields["new_location"]

    @transaction.atomic
    def save(self, parent):
        data = self.cleaned_data
        location = chosen_location(data)
        return [
            Plant.objects.create(
                accession=parent.accession, propagated_from=parent,
                location=location, notes=data["notes"].strip(),
            )
            for _ in range(data["count"])
        ]
