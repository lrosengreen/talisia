"""The forms of the plant pages: Add plant, which creates whatever records a new plant
needs, and Edit, which changes them from one screen."""

import re
from datetime import date, timedelta
from decimal import Decimal

from django import forms
from django.conf import settings
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from django.utils.formats import date_format

from . import checklist, choices, conservation, grexes, merging
from .family_groups import group_for
from .models import (
    TODO_LENGTH, Accession, Family, Location, Plant, Source, Subcollection, Taxon, one_line, split_listing, this_year,
)
from .names import clean_range, clean_text, parse_name

class TypedDateField(forms.DateField):
    """A date typed as month/day/year, the way it is written on the labels: 10/29/2020.

    The date acquired is typed rather than picked from the browser's calendar. Many plants
    are entered years after they arrived, and a phone's calendar makes an old date hard to
    reach; an iPhone's also puts today's date in the box as soon as it is touched. The page
    puts the slashes in as digits are typed (base.html), and eight bare digits are read the
    same way here in case it did not.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("input_formats", ["%m/%d/%Y", "%Y-%m-%d"])
        kwargs.setdefault("widget", forms.DateInput(format="%m/%d/%Y", attrs={
            "inputmode": "numeric", "placeholder": "MM/DD/YYYY", "autocomplete": "off", "data-date": "",
        }))
        kwargs.setdefault("error_messages", {
            "invalid": "Type the date as month/day/year, for example 10/29/2020.",
        })
        super().__init__(**kwargs)

    def to_python(self, value):
        if isinstance(value, str) and re.fullmatch(r"\d{8}", value.strip()):
            value = value.strip()
            value = f"{value[:2]}/{value[2:4]}/{value[4:]}"
        return super().to_python(value)


NAME_FIELDS = ("full_name", "author", "family", "group", "common_name", "native_range", "label_name")
# Looked up by Talisia itself, and so only on the Edit page, for putting right.
CONSERVATION_FIELDS = ("conservation_status", "conservation_authority")
# In the order of the Add plant page: first what is known standing at the plant with a
# phone (whose it is, how many, where, the number on its old tag), then where it came
# from, then what is seldom filled in on the spot. A job to do comes beside the notes, as
# on Edit.
ACQUISITION_FIELDS = (
    "subcollection", "count", "location", "new_location", "legacy_number",
    "date_acquired", "source",
    "id_qualifier", "received_as", "value", "value_basis", "description", "todo", "notes",
)
BLANK = [("", "—")]


def tidy_name(name):
    """A typed name with its first letter capitalised, so the genus is recognised."""
    name = clean_text(name)
    return name[:1].upper() + name[1:]


def kew_details(result, cultivar):
    """What a check that found the name gives for it, and whether only its genus was found.

    Returns (details, genus only). The details are the author, family, group, native range,
    Kew's identifier and the status to record for the name.
    """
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
    genus_only = result.match.rank == "Genus" and bool(cultivar)
    if genus_only:
        kew.update(author="", native_range="", powo_id="")
        if result.kind != "synonym":
            kew["name_status"] = "genus"
    return kew, genus_only


def suggestions(name):
    """What to put in the form for a name, and what was found out about it.

    Returns (initial values, findings). Details come from the collection's own record of
    the name if there is one, and otherwise from the Kew checklist. For a name new to the
    collection that is a genus and a grex, the findings also hold what the orchid grex
    list says of the grex; that changes nothing in the form.
    """
    parsed = parse_name(tidy_name(name))
    initial = {
        "full_name": parsed["full_name"],
        "id_qualifier": parsed["qualifier"],
        # No date acquired: a blank says it is not known yet, and can be searched for.
        "count": 1,
        "name_status": "unchecked",
    }
    found = {"parsed": parsed, "taxon": None, "check": None, "checked": False, "grex": None}

    taxon = Taxon.objects.select_related("family").filter(full_name__iexact=parsed["full_name"]).first()
    if taxon:
        found["taxon"] = taxon
        found["plants"] = Plant.objects.filter(accession__taxon=taxon).count()
        initial.update(
            full_name=taxon.full_name, author=taxon.author, common_name=taxon.common_name,
            label_name=taxon.label_name,
            conservation_status=taxon.conservation_status, conservation_authority=taxon.conservation_authority,
            native_range=taxon.native_range, powo_id=taxon.powo_id, name_status=taxon.name_status,
            family=taxon.family.name if taxon.family else "",
            group=taxon.family.group if taxon.family else "",
        )

    latin = taxon.botanical_name if taxon else parsed["botanical_name"]
    if not taxon and " " not in latin:
        found["grex"] = grexes.check(latin, parsed["cultivar"])
    if not checklist.available() or not latin:
        return initial, found
    result = checklist.check(latin)
    found.update(check=result, checked=True)
    if result.match is None:
        if not taxon:
            initial["name_status"] = "unmatched"
            # Not a species Kew knows: it may be a grex typed without its capitals.
            found["grex"] = found["grex"] or grexes.typed_small(latin, parsed["cultivar"])
        return initial, found

    kew, found["genus_only"] = kew_details(result, taxon.cultivar if taxon else parsed["cultivar"])
    if taxon:
        # The collection's own record wins; Kew only fills what it leaves blank.
        if not taxon.powo_id:
            initial["name_status"] = kew["name_status"]
        if not initial["family"]:
            initial["group"] = ""
        initial.update({name: value for name, value in kew.items() if not initial.get(name)})
        return initial, found

    initial.update(kew)
    # Kew's spelling and capitals for the Latin part; the cultivar as typed. Read as any
    # name is, so that the box shows what will be saved: Kew writes a hybrid genus with
    # its sign in front, and a grex or a cultivar on one is written without it.
    kews = " ".join(part for part in (result.match.name, parsed["cultivar"]) if part)
    initial["full_name"] = parse_name(kews)["full_name"]
    # A cultivar of a species already in the collection shares its common name.
    relative = Taxon.objects.filter(botanical_name__iexact=result.match.name).exclude(common_name="").first()
    if relative and not found["genus_only"]:
        initial["common_name"] = relative.common_name
    return initial, found


def use_label(initial, label, with_values):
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


def probably_here(name, acquired, numbers):
    """The plants already recorded that a new one of this name may be, added a second time.

    Plants of the same name that were acquired on the same day, or carry one of the same
    old numbers. When neither has a date or an old number to tell them apart, a plant added
    within the last day. The name alone is not enough: the same plant is often bought again,
    and is then another one.
    """
    def plain(number):
        return re.sub(r"[^0-9a-z]", "", number.lower())

    numbers = {plain(number) for number in numbers} - {""}
    lately = timezone.now() - timedelta(days=1)
    plants = Plant.objects.filter(accession__taxon__full_name__iexact=name)
    found = []
    for plant in plants.select_related("accession__taxon", "accession__source", "location__parent"):
        number, day = plain(plant.legacy_number), plant.accession.date_acquired
        nothing_known = not (acquired or day or numbers or number)
        if number in numbers or (acquired and acquired == day) or (nothing_known and plant.created > lately):
            found.append(plant)
    return found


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


class OldNumbersField(forms.CharField):
    """The numbers on earlier labels: one for a single plant, or several with commas between."""

    def __init__(self, **kwargs):
        kwargs.setdefault("label", "Old number")
        kwargs.setdefault("max_length", 600)
        kwargs.setdefault("required", False)
        kwargs.setdefault("help_text", (
            "The number on an earlier label, if there is one. It stays searchable. "
            "For several plants, give one each with commas between: 663, 664."
        ))
        super().__init__(**kwargs)


class TodoField(forms.CharField):
    """A job that wants doing for a plant, as one line. It goes on the To do list."""

    def __init__(self, **kwargs):
        kwargs.setdefault("label", "To do")
        kwargs.setdefault("max_length", TODO_LENGTH)
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", forms.TextInput(attrs={"autocomplete": "off"}))
        super().__init__(**kwargs)


def todo_help(*said):
    """What stands under a To do box: what it is for, and who can read what is typed in it."""
    return " ".join(filter(None, [
        *said, settings.TODO_LINK and "People without a login can read this on the checklist.",
    ]))


def old_numbers(form, count):
    """The old numbers typed in a form, one per plant in order, padded with blanks."""
    numbers = [part.strip() for part in form.cleaned_data.get("legacy_number", "").split(",")]
    numbers = [number for number in numbers if number]
    if len(numbers) > count:
        plants = "1 plant" if count == 1 else f"{count} plants"
        form.add_error("legacy_number", f"That is {len(numbers)} old numbers for {plants}.")
    if any(len(number) > 30 for number in numbers):
        form.add_error("legacy_number", "An old number can be at most 30 characters.")
    return numbers + [""] * (count - len(numbers))


def chosen_location(data):
    """The location a form asked for: the new one typed, if any, else the one picked."""
    return Location.named(data.get("new_location", "")) or data["location"]


def family_named(name, group):
    """The family typed in a form, created if it is new, with its group brought up to date."""
    if not name:
        return None
    family = Family.objects.filter(name__iexact=name).first()
    if family is None:
        return Family.objects.create(name=name, group=group)
    if group and family.group != group:
        family.group = group
        family.save()
    return family


def source_named(name):
    """The source typed in a form, created if it is new. None for a blank."""
    name = clean_text(name)
    if not name:
        return None
    return Source.objects.filter(name__iexact=name).first() or Source.objects.create(name=name)


def new_taxon(full_name, **details):
    """A name not yet in the collection, split into its Latin and cultivar parts."""
    parsed = parse_name(full_name)
    taxon = Taxon.objects.create(
        full_name=parsed["full_name"], botanical_name=parsed["botanical_name"],
        cultivar=parsed["cultivar"], is_hybrid=parsed["is_hybrid"], **details,
    )
    conservation.schedule(taxon)  # its conservation status is looked up in the background
    return taxon


def doubt_after(qualifier):
    """A doubt about the name as it is printed after it: " (cf.)"."""
    qualifier = (qualifier or "").strip()
    return f" ({qualifier})" if qualifier else ""


# The boxes that hold a scientific name, or a part of one.
LATIN_BOXES = ("full_name", "author", "family", "label_name", "parentage")


def leave_latin_alone(form):
    """Ask a phone not to correct what is typed in the boxes for a scientific name.

    Such a name is not English: Safari marked variegata as a mistake and offered variegate.
    The first letter is still capitalised for the typist, which suits a genus.
    """
    for name in LATIN_BOXES:
        if name in form.fields:
            form.fields[name].widget.attrs.update(autocorrect="off", spellcheck="false")


def ask_for_label_name(form, doubt=""):
    """Say beside the Name for labels box whether this name needs one.

    Only so much of a name fits on a label (36 characters, unless set otherwise). What to leave out of a longer one is a
    matter of judgement (the cultivar, the species, all but the initial of the genus), so
    a person decides, and Talisia only asks. `doubt` is what is printed after the name.
    """
    if "label_name" not in form.fields:
        return
    if "id_qualifier" in form.fields:
        doubt = doubt_after(form["id_qualifier"].value())
    limit = settings.LABEL_NAME_LENGTH
    field = form.fields["label_name"]
    name = clean_text(form["full_name"].value() or "")
    given = clean_text(form["label_name"].value() or "")
    printed = (given or name) + doubt
    field.wanted = len(printed) > limit
    # The page counts the characters as they are typed, and takes this request away while
    # what is in the box fits.
    field.widget.attrs["data-limit"] = limit - len(doubt)
    if field.wanted:
        # Say which name is too long: this is read beside a box that is usually still empty.
        with_doubt = f"With{doubt} after it, " if doubt else ""
        if given:
            asks = f"{with_doubt}this name for labels is too long: about {limit} characters fit on a label."
        else:
            asks = (
                f"{with_doubt}the scientific name above is {len(printed)} characters, "
                f"and about {limit} fit on a label."
            )
        field.help_text = (
            f"{asks[0].upper()}{asks[1:]} Give a shorter one here to print instead. The whole "
            "scientific name stays on the plant's record and its public page."
        )
    else:
        field.help_text = (
            f"Only for a name longer than {limit} characters, which is about what fits on a label. "
            "Blank prints the name in full."
        )
    form["label_name"].help_text = field.help_text  # the form has already read the old one


def check_label_name(form, doubt=""):
    """Refuse a name for labels that would not fit either, counting any doubt after it."""
    data = form.cleaned_data
    if "id_qualifier" in data:
        doubt = doubt_after(data["id_qualifier"])
    name = data.get("label_name")
    limit = settings.LABEL_NAME_LENGTH
    if name and len(name + doubt) > limit:
        form.add_error("label_name", (
            f"With{doubt} after it that is {len(name + doubt)} characters." if doubt
            else f"That is {len(name)} characters."
        ) + f" About {limit} fit on a label.")


class AddPlantForm(forms.Form):
    # The name
    full_name = forms.CharField(label="Scientific name", max_length=200)
    author = forms.CharField(label="Author", max_length=200, required=False)
    family = forms.CharField(max_length=100, required=False)
    group = forms.ChoiceField(choices=BLANK + choices.GROUPS, required=False)
    common_name = forms.CharField(max_length=200, required=False)
    native_range = forms.CharField(label="Where native", max_length=300, required=False)
    label_name = forms.CharField(label="Name for labels", max_length=100, required=False)
    powo_id = forms.CharField(required=False, widget=forms.HiddenInput)
    name_status = forms.CharField(required=False, widget=forms.HiddenInput)

    # This acquisition
    subcollection = forms.ModelChoiceField(
        Subcollection.objects.all(), empty_label=None,
        help_text="Whose plant it is. Its letters go in front of the plant's number.",
    )
    id_qualifier = forms.CharField(
        label="Doubt about the name", max_length=20, required=False,
        help_text="Leave blank if the name is certain. Otherwise ?, cf. or aff.",
    )
    date_acquired = TypedDateField(
        help_text="When the plant was acquired, not today's date. Leave blank if unknown.",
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
    legacy_number = OldNumbersField()
    value = forms.DecimalField(
        label="Value of each plant ($)", max_digits=10, decimal_places=2, min_value=0, required=False
    )
    value_basis = forms.ChoiceField(choices=BLANK + choices.VALUE_BASES, required=False)
    description = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}),
        help_text=(
            "A short paragraph about the plant for visitors. Shown on its public page, which the label's QR "
            "code leads to, and printed on its card. *Asterisks* around a botanical name set it in italics."
        ),
    )
    todo = TodoField()
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, with_values=False, new_locations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].label_from_instance = lambda place: place.path
        self.fields["subcollection"].label_from_instance = lambda part: part.label
        self.fields["todo"].help_text = todo_help(
            "A job that wants doing, for the To do list. With several plants, each gets it.",
        )
        if Subcollection.objects.count() < 2:  # nothing to choose between
            del self.fields["subcollection"]
        if not with_values:
            del self.fields["value"], self.fields["value_basis"]
        if not new_locations:  # only for people allowed to add locations
            del self.fields["new_location"]
        ask_for_label_name(self)
        leave_latin_alone(self)

    def name_fields(self):
        return [self[name] for name in NAME_FIELDS]

    def clean_label_name(self):
        return clean_text(self.cleaned_data["label_name"])

    def acquisition_fields(self):
        return [self[name] for name in ACQUISITION_FIELDS if name in self.fields]

    def clean_full_name(self):
        return parse_name(tidy_name(self.cleaned_data["full_name"]))["full_name"]

    def clean_family(self):
        return clean_text(self.cleaned_data["family"]).capitalize()

    def clean_todo(self):
        return one_line(self.cleaned_data["todo"])

    def clean(self):
        data = super().clean()
        if data.get("group") and not data.get("family"):
            self.add_error("family", "Give the family that this group belongs to.")
        if data.get("count"):
            self.old_numbers = old_numbers(self, data["count"])
        check_label_name(self)
        return data

    @transaction.atomic
    def save(self):
        """Create the plants, and the name, family, source and accession they need."""
        data = self.cleaned_data
        family = family_named(data["family"], data["group"])

        details = {
            "author": clean_text(data["author"]),
            "common_name": clean_text(data["common_name"]),
            "native_range": clean_range(data["native_range"]),
            "label_name": data["label_name"],
        }
        taxon = Taxon.objects.filter(full_name__iexact=data["full_name"]).first()
        if taxon is None:
            taxon = new_taxon(
                data["full_name"], family=family, powo_id=data["powo_id"],
                name_status=data["name_status"] or "unchecked", **details,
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

        source = source_named(data["source"])
        location = chosen_location(data)
        acquired = data["date_acquired"]
        part = data.get("subcollection") or Subcollection.default()
        accession = Accession.objects.create(
            year=acquired.year if acquired else this_year(), prefix=part.prefix,
            taxon=taxon, id_qualifier=data["id_qualifier"].strip(), date_acquired=acquired,
            source=source, received_as=data["received_as"], description=data["description"].strip(),
        )
        return [
            Plant.objects.create(
                accession=accession, subcollection=part, location=location, notes=data["notes"].strip(),
                value=data.get("value"), value_basis=data.get("value_basis", ""),
                legacy_number=self.old_numbers[position], todo=data["todo"],
            )
            for position in range(data["count"])
        ]


class AddToAccessionForm(forms.Form):
    """More plants for an accession that already exists.

    Either plants that arrived with the others and were found or counted later, or
    divisions and cuttings taken from one of them.
    """

    ORIGINS = [
        ("same", "arrived with this plant (same acquisition)"),
        ("propagated", "are divisions or cuttings of this plant"),
    ]

    count = forms.IntegerField(label="How many new plants", min_value=1, max_value=200, initial=1)
    origin = forms.ChoiceField(
        label="The new plants", choices=BLANK + ORIGINS,
        help_text="Either way they join this accession and take its next letters.",
    )
    location = forms.ModelChoiceField(
        Location.objects.select_related("parent"), required=False, empty_label="—"
    )
    new_location = NewLocationField()
    legacy_number = OldNumbersField()
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, new_locations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].label_from_instance = lambda place: place.path
        if not new_locations:
            del self.fields["new_location"]

    def clean(self):
        data = super().clean()
        if data.get("count"):
            self.old_numbers = old_numbers(self, data["count"])
        check_label_name(self)
        return data

    @transaction.atomic
    def save(self, parent):
        data = self.cleaned_data
        location = chosen_location(data)
        return [
            Plant.objects.create(
                # In the subcollection of the plant they were added from, which may not be
                # the one the accession was first entered in.
                accession=parent.accession, subcollection=parent.subcollection,
                propagated_from=parent if data["origin"] == "propagated" else None,
                location=location, notes=data["notes"].strip(), legacy_number=self.old_numbers[position],
            )
            for position in range(data["count"])
        ]


class EditPlantForm(forms.Form):
    """Everything usually changed about one plant, on one screen.

    A plant's details live in three records. Its name is shared by every plant of that
    name, its acquisition by the other plants of its accession, and the rest is its own.
    The form shows all three together and saves each change where it belongs.

    A changed name does not rename the old one for everybody. It moves this accession
    (or, if asked, every accession of the old name) to the new name, which is looked
    up first in the same way as on Add plant.
    """

    # The name
    full_name = forms.CharField(label="Scientific name", max_length=200)
    author = forms.CharField(label="Author", max_length=200, required=False)
    family = forms.CharField(max_length=100, required=False)
    group = forms.ChoiceField(choices=BLANK + choices.GROUPS, required=False)
    common_name = forms.CharField(max_length=200, required=False)
    native_range = forms.CharField(label="Where native", max_length=300, required=False)
    label_name = forms.CharField(label="Name for labels", max_length=100, required=False)
    conservation_status = forms.CharField(
        max_length=100, required=False,
        help_text="As the listing authority words it: Endangered, Vulnerable, Rare. A special status is shown on the public page.",
    )
    conservation_authority = forms.CharField(label="Listed by", max_length=200, required=False)
    powo_id = forms.CharField(required=False, widget=forms.HiddenInput)
    name_status = forms.CharField(required=False, widget=forms.HiddenInput)
    # The name whose details the name fields were last filled in for.
    checked_name = forms.CharField(required=False, widget=forms.HiddenInput)
    rename_scope = forms.ChoiceField(choices=[("accession", ""), ("all", "")], required=False)

    # The acquisition
    id_qualifier = forms.CharField(
        label="Doubt about the name", max_length=20, required=False,
        help_text="Leave blank if the name is certain. Otherwise ?, cf. or aff.",
    )
    date_acquired = TypedDateField(help_text="Leave blank if unknown.")
    date_unknown = forms.BooleanField(
        label="There is no record of the date", required=False,
        help_text="Takes the plant off the list of plants with no date acquired. Anything that is known can go in the notes.",
    )
    source = forms.CharField(label="Acquired from", max_length=200, required=False)
    received_as = forms.ChoiceField(choices=BLANK + choices.RECEIVED_AS, required=False)
    parentage = forms.CharField(max_length=300, required=False)
    description = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}),
        help_text=(
            "A short paragraph about the plant for visitors. Shown on its public page, which the label's QR "
            "code leads to, and printed on its card. *Asterisks* around a botanical name set it in italics."
        ),
    )

    # The plant
    location = forms.ModelChoiceField(
        Location.objects.select_related("parent"), required=False, empty_label="—"
    )
    new_location = NewLocationField()
    legacy_number = forms.CharField(
        label="Old number", max_length=30, required=False,
        help_text="The number on an earlier label, if there is one. It stays searchable.",
    )
    status = forms.ChoiceField(choices=choices.STATUSES)
    value = forms.DecimalField(label="Value ($)", max_digits=10, decimal_places=2, min_value=0, required=False)
    value_basis = forms.ChoiceField(choices=BLANK + choices.VALUE_BASES, required=False)
    todo = TodoField()
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))

    NAME = (*NAME_FIELDS, *CONSERVATION_FIELDS)
    ACQUISITION = ("id_qualifier", "date_acquired", "date_unknown", "source", "received_as", "parentage", "description")
    PLANT = ("location", "new_location", "legacy_number", "status", "value", "value_basis", "todo", "notes")

    def __init__(self, *args, plant, with_values=False, new_locations=False,
                 may_name=True, may_acquire=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.plant = plant
        self.may_name, self.may_acquire = may_name, may_acquire
        self.fields["location"].label_from_instance = lambda place: place.path
        if settings.NUMBERS_MAY_CHANGE:
            self.fields["date_acquired"].help_text = (
                "Leave blank if unknown. A date in another year moves the plant's number to that year."
            )
        unwanted = []
        if not with_values:
            unwanted += ["value", "value_basis"]
        if not new_locations:
            unwanted += ["new_location"]
        if not may_name:  # the name belongs to every plant that has it
            unwanted += [*self.NAME, "powo_id", "name_status", "checked_name", "rename_scope"]
        if not may_acquire:
            unwanted += self.ACQUISITION
        for name in unwanted:
            del self.fields[name]
        ask_for_label_name(self, doubt_after(plant.accession.id_qualifier))
        leave_latin_alone(self)
        self.fields["todo"].help_text = todo_help(
            "A job for this plant, for the To do list.",
            plant.todo_done and f"Done {date_format(timezone.localtime(plant.todo_done), 'j F Y')}. "
                                "Writing another job here replaces it.",
        )
        if "conservation_authority" in self.fields:
            taxon = plant.accession.taxon
            if taxon.conservation_checked is None:
                found = "Not looked up yet. Talisia looks it up by itself; what you put here is kept instead."
            else:
                found = f"Looked up or set on {taxon.conservation_checked:%-d %B %Y}. Correct it here if it is wrong."
                if taxon.conservation_note:
                    found = f"{taxon.conservation_note} {found}"
            self.fields["conservation_authority"].help_text = found

    @staticmethod
    def values_of(plant):
        """What the form shows for a plant as it stands."""
        accession, taxon = plant.accession, plant.accession.taxon
        return {
            "full_name": taxon.full_name, "author": taxon.author,
            "family": taxon.family.name if taxon.family else "",
            "group": taxon.family.group if taxon.family else "",
            "common_name": taxon.common_name, "native_range": taxon.native_range,
            "label_name": taxon.label_name,
            "conservation_status": taxon.conservation_status, "conservation_authority": taxon.conservation_authority,
            "powo_id": taxon.powo_id, "name_status": taxon.name_status, "checked_name": taxon.full_name,
            "rename_scope": "accession",
            "id_qualifier": accession.id_qualifier, "date_acquired": accession.date_acquired,
            "date_unknown": accession.date_unknown,
            "source": accession.source.name if accession.source else "",
            "received_as": accession.received_as, "parentage": accession.parentage,
            "description": accession.description,
            "location": plant.location_id, "legacy_number": plant.legacy_number, "status": plant.status,
            "value": plant.value, "value_basis": plant.value_basis, "notes": plant.notes,
            "todo": plant.todo,
        }

    def _some(self, names):
        return [self[name] for name in names if name in self.fields]

    def name_fields(self):
        return self._some(self.NAME)

    def acquisition_fields(self):
        return self._some(self.ACQUISITION)

    def plant_fields(self):
        return self._some(self.PLANT)

    def clean_full_name(self):
        return parse_name(tidy_name(self.cleaned_data["full_name"]))["full_name"]

    def clean_family(self):
        return clean_text(self.cleaned_data["family"]).capitalize()

    def clean_legacy_number(self):
        return self.cleaned_data["legacy_number"].strip()

    def clean_todo(self):
        return one_line(self.cleaned_data["todo"])

    def clean_label_name(self):
        return clean_text(self.cleaned_data["label_name"])

    def clean(self):
        data = super().clean()
        if data.get("group") and not data.get("family"):
            self.add_error("family", "Give the family that this group belongs to.")
        check_label_name(self, doubt_after(self.plant.accession.id_qualifier))
        return data

    @transaction.atomic
    def save(self, user=None):
        """Save every change where it belongs. Returns what the person should be told."""
        data = self.cleaned_data
        plant = self.plant
        accession, taxon = plant.accession, plant.accession.taxon
        told = []
        today = timezone.localdate()

        if self.may_name:
            target = taxon
            typed = data["full_name"]
            if typed.lower() != taxon.full_name.lower():
                target = Taxon.objects.filter(full_name__iexact=typed).first()
                if target is None:
                    target = new_taxon(typed, powo_id=data["powo_id"], name_status=data["name_status"] or "unchecked")
                others = list(taxon.accessions.exclude(pk=accession.pk)) if data.get("rename_scope") == "all" else []
                for other in others:
                    other.taxon = target
                    other.save()
                accession.taxon = target
                # The printed labels show the old name.
                Plant.objects.filter(accession__in=[accession, *others]).update(label_exported_on=None)
                moved = Plant.objects.filter(accession__in=[accession, *others]).count()
                told.append(
                    f"The name is now {target.full_name}"
                    + (f" for {moved} plants" if moved > 1 else "")
                    + ". New labels are needed."
                )
                if not taxon.accessions.exclude(pk=accession.pk).exists():
                    told.append(f"No plant is called {taxon.full_name} any more, so that name was removed.")
                    accession.save()  # off the old name before it goes
                    taxon.delete()
            elif typed != taxon.full_name:
                # Only the capitals differ: a correction to the spelling of the same name.
                parsed = parse_name(typed)
                target.full_name, target.botanical_name = parsed["full_name"], parsed["botanical_name"]
                target.cultivar, target.is_hybrid = parsed["cultivar"], parsed["is_hybrid"]
            target.author = clean_text(data["author"])
            target.common_name = clean_text(data["common_name"])
            target.native_range = clean_range(data["native_range"])
            if data["label_name"] != target.label_name:
                target.label_name = data["label_name"]
                # Labels already made for plants of this name show what it was before.
                again = Plant.objects.filter(accession__taxon=target, label_exported_on__isnull=False)
                count = again.update(label_exported_on=None)
                if count:
                    told.append(
                        f"The name on labels changed, so {count} plant{'' if count == 1 else 's'} "
                        f"need{'s' if count == 1 else ''} a new label."
                    )
            target.family = family_named(data["family"], data["group"])
            # Typed as "Endangered (IUCN Red List)" in the one box, it is put in the two.
            listing = split_listing(clean_text(data["conservation_status"]), clean_text(data["conservation_authority"]))
            if listing != (target.conservation_status, target.conservation_authority):
                # Put right by a person. Marked as looked up, so that it is not looked up
                # over what they set; the page it once came from no longer applies.
                target.conservation_status, target.conservation_authority = listing
                target.conservation_source, target.conservation_note = "", "Set by hand."
                target.conservation_checked = today
            if data["powo_id"] and not target.powo_id:
                target.powo_id = data["powo_id"]
                target.name_status = data["name_status"] or target.name_status
            target.save()

        if self.may_acquire:
            accession.id_qualifier = data["id_qualifier"].strip()
            accession.date_acquired = data["date_acquired"]
            accession.date_unknown = data["date_unknown"]  # saving unticks it when there is a date
            accession.source = source_named(data["source"])
            accession.received_as = data["received_as"]
            accession.parentage = clean_text(data["parentage"])
            accession.description = data["description"].strip()
        accession.save()
        if accession.renumbered_from:
            told.append(f"{accession.renumbered_from} is now {accession.number}, to match its date. New labels are needed.")

        # Saving the accession may have renumbered its plants, so start from what is stored.
        plant = Plant.objects.select_related("accession__taxon", "location__parent").get(pk=plant.pk)
        was_at, was_status = plant.location, plant.status
        plant.location = chosen_location(data)
        plant.legacy_number = data["legacy_number"]
        plant.status = data["status"]
        if "value" in self.fields:
            plant.value, plant.value_basis = data["value"], data["value_basis"]
        plant.notes = data["notes"].strip()
        plant.save()
        Plant.write_todo(plant.pk, data["todo"])
        if plant.location != was_at:
            plant.events.create(date=today, user=user, kind="moved", note=moved_note(was_at, plant.location))
        if plant.status != was_status:
            status_changed(plant, was_status, user)
        self.plant = plant
        return told


def status_changed(plant, was, user=None, why=""):
    """The line in a plant's history for a change of status, with the reason if one was given."""
    labels = dict(choices.STATUSES)
    said = f"Status changed from {labels[was].lower()} to {labels[plant.status].lower()}."
    plant.events.create(
        date=timezone.localdate(), user=user, kind="died" if plant.status == "dead" else "note",
        note=f"{said} {why}".strip(),
    )


class RemoveForm(forms.Form):
    """How a plant left the collection: it died, was given away or was thrown out. Its
    record is kept, with the status that says which, and the reason goes in its history."""

    # The statuses of a plant that has left, each with what it means.
    LEFT = [
        ("dead", "Dead: it died"),
        ("donated", "Donated: it was given away"),
        ("removed", "Removed: it was thrown out, or left some other way"),
    ]
    status = forms.ChoiceField(
        label="What happened", choices=LEFT, widget=forms.RadioSelect,
        error_messages={"required": "Choose what happened to the plant."},
    )
    note = forms.CharField(
        required=False, max_length=300, widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Who it went to, or why. It is written in the plant's history.",
    )

    def __init__(self, *args, plant, **kwargs):
        super().__init__(*args, **kwargs)
        self.plant = plant

    @transaction.atomic
    def save(self, user=None):
        """Record that the plant has left. Returns the words for its new status."""
        plant = self.plant
        was, plant.status = plant.status, self.cleaned_data["status"]
        plant.save()
        status_changed(plant, was, user, clean_text(self.cleaned_data["note"]))
        return plant.get_status_display().lower()


class TransferForm(forms.Form):
    """Passing a plant to another subcollection, with any of its accession that go too."""

    to = forms.ModelChoiceField(Subcollection.objects.none(), label="Transfer to", empty_label=None)
    others = forms.ModelMultipleChoiceField(
        Plant.objects.none(), label="Also transfer", required=False, widget=forms.CheckboxSelectMultiple,
        help_text="The other plants of this accession that are in the same subcollection now.",
    )
    location = forms.ModelChoiceField(
        Location.objects.select_related("parent"), required=False, empty_label="It stays where it is",
        label="Where it is going",
    )
    new_location = NewLocationField()
    note = forms.CharField(required=False, max_length=300)

    def __init__(self, *args, plant, new_locations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.plant = plant
        elsewhere = Subcollection.objects.exclude(pk=plant.subcollection_id)
        self.fields["to"].queryset = elsewhere
        self.fields["to"].label_from_instance = lambda part: part.label
        if len(elsewhere) == 1:
            self.fields["to"].initial = elsewhere[0]
        together = plant.accession.plants.filter(subcollection=plant.subcollection).exclude(pk=plant.pk)
        self.fields["others"].queryset = together
        self.fields["others"].label_from_instance = lambda other: (
            other.number + (f" · {other.location.path}" if other.location else "")
            + ("" if other.in_collection else f" · {other.get_status_display().lower()}")
        )
        if not together.exists():
            del self.fields["others"]
        self.fields["location"].label_from_instance = lambda place: place.path
        if not new_locations:
            del self.fields["new_location"]

    @transaction.atomic
    def save(self, user=None):
        """Transfer the plants. Returns them with what each was called before: (plant, old number)."""
        data = self.cleaned_data
        location = chosen_location(data)
        done = []
        for plant in [self.plant, *data.get("others", [])]:
            was = plant.number
            plant.transfer(data["to"], user=user, location=location, note=clean_text(data["note"]))
            done.append((plant, was))
        return done


class MoveForm(forms.Form):
    """Moving a plant to another accession of its name, or to a new one, with any of its
    accession that go too. The rules are in merging.py."""

    NEW = "new"

    to = forms.ChoiceField(label="Move to")
    others = forms.ModelMultipleChoiceField(
        Plant.objects.none(), label="Also move", required=False, widget=forms.CheckboxSelectMultiple,
        help_text="The other plants of this accession that belong with it.",
    )

    def __init__(self, *args, plant, **kwargs):
        super().__init__(*args, **kwargs)
        self.plant = plant
        accession = plant.accession
        together = accession.plants.exclude(pk=plant.pk).select_related("location__parent")
        self.fields["others"].queryset = together
        self.fields["others"].label_from_instance = lambda other: " · ".join(filter(None, [
            other.number,
            f"old number {other.legacy_number}" if other.legacy_number else "",
            other.location.path if other.location else "",
            "" if other.in_collection else other.get_status_display().lower(),
        ]))
        self.accessions = {
            str(other.pk): other for other in
            Accession.objects.filter(taxon=accession.taxon_id).exclude(pk=accession.pk)
            .select_related("source").annotate(plant_count=Count("plants")).order_by("year", "serial")
        }
        offered = [("", "Choose…")]
        if together.exists():
            # Alone in its accession, a plant would only be renumbered by a new one.
            offered.append((self.NEW, f"A new accession, copied from {accession.number}"))
            self.fields["to"].help_text = (
                f"A new accession starts as a copy of {accession.number}, with its date, source and notes, "
                f"under the next free number of {accession.year}. What differs is corrected afterwards, "
                "on the plant's page."
            )
        else:
            del self.fields["others"]
        offered += [(pk, self.described(other)) for pk, other in self.accessions.items()]
        self.fields["to"].choices = offered
        self.anywhere = len(offered) > 1

    @staticmethod
    def described(accession):
        """An accession in a line, for choosing it: its number, date, source and plants."""
        count = accession.plant_count
        return " · ".join(filter(None, [
            accession.number,
            f"acquired {date_format(accession.date_acquired)}" if accession.date_acquired else "no date acquired",
            f"from {accession.source}" if accession.source else "",
            f"{count} plant{'' if count == 1 else 's'}",
        ]))

    def clean(self):
        data = super().clean()
        if data.get("to") == self.NEW and len(data.get("others", [])) == len(self.fields["others"].queryset):
            number = self.plant.accession.number
            self.add_error("others", (
                f"That is every plant of {number}, and a new accession for all of them would only give "
                "them new numbers. Leave at least one behind, or choose an accession to move them to."
            ))
        return data

    def save(self, user=None):
        """Move the plants. Returns them with what each was called before, (plant, old
        number), and the accession they are in now."""
        data = self.cleaned_data
        return merging.move_plants(
            [self.plant, *data.get("others", [])], to=self.accessions.get(data["to"]), user=user,
        )


def moved_note(was, now):
    """The history line for a plant whose recorded location was changed."""
    if was is None:
        return f"Placed in {now.path}."
    if now is None:
        return f"Location cleared; was {was.path}."
    return f"Moved from {was.path} to {now.path}."
