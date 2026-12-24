"""The Talisia data model. See DESIGN.md section 4.

    Family --< Taxon --< Accession --< Plant >-- Location
                            |            |
                         Source          +--< Event
                                         +--< Photo
                                         +--> Subcollection
"""

import hashlib
import re
import string
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from . import choices
from .names import grex_of


def this_year():
    return timezone.localdate().year


def number_prefix():
    """The letters in front of new numbers unless a subcollection is chosen. See settings.py."""
    return settings.NUMBER_PREFIX


# Letters that a spreadsheet would turn into a date when they stand in front of a number.
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "SEPT", "OCT", "NOV", "DEC")

# A plant number Talisia gave: letters, a year, a serial, and the plant's own letters.
NUMBER = re.compile(r"^[A-Za-z]*(\d{4})-(\d+)(?:/|$)")


def numbers_given():
    """Every (year, serial) that is in use or ever was, whatever letters stood in front.

    A number that was ever given is not given again, so those that plants have since
    lost through renumbering count too.
    """
    given = set(Accession.objects.values_list("year", "serial"))
    for former in Plant.objects.exclude(former_numbers="").values_list("former_numbers", flat=True):
        for number in former.split():
            match = NUMBER.match(number)
            if match:
                given.add((int(match.group(1)), int(match.group(2))))
    return given


# Letters for the plants within an accession. I and O are left out because they
# are too easily read as 1 and 0 after the digits of the accession number.
PLANT_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"


def plant_letters(position):
    """1 -> A, 2 -> B, ... 24 -> Z, 25 -> AA, 26 -> AB, ..."""
    letters = ""
    while position > 0:
        position, index = divmod(position - 1, len(PLANT_LETTERS))
        letters = PLANT_LETTERS[index] + letters
    return letters


def plant_position(letters):
    """The other way round: A -> 1, Z -> 24, AA -> 25. None for anything that is not such letters."""
    position = 0
    for letter in letters:
        if letter not in PLANT_LETTERS:
            return None
        position = position * len(PLANT_LETTERS) + PLANT_LETTERS.index(letter) + 1
    return position or None


class Record(models.Model):
    """Shared by every table: a UUID key and timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Family(Record):
    name = models.CharField(max_length=100, unique=True)
    group = models.CharField(max_length=20, choices=choices.GROUPS, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "families"

    def __str__(self):
        return self.name


# Statuses that are recorded but are no cause for concern, so nothing is made of them.
NOT_SPECIAL = (
    "least concern", "not evaluated", "not assessed", "data deficient", "not listed", "not threatened",
    "not endangered", "delisted", "recovered", "secure", "none",
)


# California Rare Plant Ranks that count as endangered: 1A, presumed extinct in California,
# and 1B.1 and 1B.2, rare, threatened or endangered in California and elsewhere and
# seriously or moderately threatened here. A rank is a number with no such word in it, so
# these are known by the number: "1A", "1B.2", "CNPS 1B.1".
SERIOUS_RANK = re.compile(r"\b(1a|1b\.[12])\b")


def conservation_level(status):
    """How a conservation status is shown, going by its words.

    "danger" (in red) for anything endangered or extinct in the wild, and for a California
    Rare Plant Rank of 1A, 1B.1 or 1B.2; "watch" (in yellow) for any other special status, such
    as threatened, vulnerable, rare or another rank; "" for none. The status is free text,
    because every authority has categories of its own.
    """
    words = " ".join(status.lower().split())
    if not words or any(phrase in words for phrase in NOT_SPECIAL):
        return ""
    serious = "endangered" in words or "extinct" in words or SERIOUS_RANK.search(words)
    return "danger" if serious else "watch"


# A status written with who lists it so in brackets after it: Endangered (IUCN Red List).
LISTING = re.compile(r"^(.+?)\s*\(([^()]+)\)$")
# Authorities under the names the lookups give them, so that one is not listed two ways.
AUTHORITIES = {"us esa": "US Endangered Species Act", "esa": "US Endangered Species Act", "iucn": "IUCN Red List"}


def split_listing(status, authority=""):
    """A conservation status and its authority, each in its own place.

    Spreadsheets keep the two in one cell: "Endangered (IUCN Red List)". Where no
    authority is given separately, one in brackets after the status is taken out of it.
    """
    status, authority = " ".join(status.split()), " ".join(authority.split())
    match = LISTING.match(status)
    if match and not authority:
        status, authority = match.group(1), match.group(2).strip()
    return status, AUTHORITIES.get(authority.lower(), authority)


# Where the RHS's International Orchid Register answers a search for a grex.
ORCHID_REGISTER = "https://apps.rhs.org.uk/horticulturaldatabase/orchidregister/orchidresults.asp"


class Taxon(Record):
    """One distinct name as used in the collection."""

    full_name = models.CharField(
        max_length=200, unique=True, help_text="The complete name as displayed."
    )
    botanical_name = models.CharField(
        max_length=200, blank=True,
        help_text="The Latin part, checked against the Kew checklist and set in italics.",
    )
    cultivar = models.CharField(
        max_length=200, blank=True, help_text="Cultivar, grex or trade name."
    )
    is_hybrid = models.BooleanField(default=False)
    family = models.ForeignKey(
        Family, null=True, blank=True, on_delete=models.PROTECT, related_name="taxa"
    )
    author = models.CharField(max_length=200, blank=True)
    rank = models.CharField(max_length=30, blank=True)
    common_name = models.CharField(max_length=200, blank=True)
    label_name = models.CharField(
        "name for labels", max_length=100, blank=True,
        help_text="A shorter name to print on labels, for a name too long to fit. Blank prints the name in full.",
    )
    native_range = models.CharField("where native", max_length=300, blank=True)
    california_native = models.BooleanField(
        null=True, blank=True, help_text="Unknown if left blank. Shown on the public page when ticked."
    )
    california_endemic = models.BooleanField(
        default=False,
        help_text="Native to California and to nowhere else. An endemic plant is a native one too.",
    )
    conservation_status = models.CharField(
        max_length=100, blank=True,
        help_text="As the listing authority words it: Endangered, Vulnerable, Least Concern.",
    )
    conservation_authority = models.CharField(
        "listed by", max_length=200, blank=True,
        help_text="Who lists it so: IUCN Red List, US Endangered Species Act.",
    )
    conservation_source = models.URLField(
        "where found", max_length=500, blank=True, help_text="The page that states the status.",
    )
    conservation_note = models.CharField(
        max_length=300, blank=True, help_text="For staff: the year of the assessment, other listings, or why nothing is recorded.",
    )
    conservation_checked = models.DateField(
        "status looked up", null=True, blank=True,
        help_text="When the status was looked up or set. Blank means it has not been looked up yet.",
    )
    conservation_claimed = models.CharField(
        "status in the spreadsheet", max_length=300, blank=True,
        help_text=(
            "What an imported spreadsheet gave as the status. It is not taken as the status, "
            "and not shown to the public: the name is looked up, and this is kept to compare."
        ),
    )
    care_notes = models.TextField(blank=True)
    is_public = models.BooleanField(
        default=True, help_text="Untick to hide every plant of this name from public pages."
    )
    powo_id = models.CharField(
        "Kew ID", max_length=30, blank=True,
        help_text="The name's identifier in Kew's Plants of the World Online.",
    )
    name_status = models.CharField(
        max_length=20, choices=choices.NAME_STATUSES, default="unchecked"
    )
    accepted_taxon = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="synonyms"
    )

    class Meta:
        ordering = ["full_name"]
        verbose_name_plural = "taxa"

    @property
    def conservation_level(self):
        """How the status is shown: "danger", "watch", or "" for nothing special."""
        return conservation_level(self.conservation_status)

    def save(self, *args, **kwargs):
        if self.california_endemic:
            self.california_native = True  # found nowhere else, so certainly found here
        super().save(*args, **kwargs)

    @property
    def powo_url(self):
        """This name's page at Kew's Plants of the World Online, if it is known there."""
        if not self.powo_id:
            return ""
        return f"https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:{self.powo_id}"

    @property
    def orchid_register_url(self):
        """A search of the RHS's International Orchid Register for this name's grex.

        Only for an orchid named by a genus and a grex. The search is for the grex alone,
        spelled exactly: the register answers only to the genus it files a grex under
        today, which is often not the one on the label (Blc., or Cattleya for what is
        now Cattlianthe).
        """
        if not self.family_id or self.family.name != "Orchidaceae":
            return ""
        if not self.botanical_name or " " in self.botanical_name:
            return ""
        grex = grex_of(self.cultivar)
        if not grex:
            return ""
        return f"{ORCHID_REGISTER}?{urlencode({'grex': grex, 'wild': 'on'})}"

    def __str__(self):
        return self.full_name


class Source(Record):
    """Who a plant came from."""

    name = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=20, choices=choices.SOURCE_KINDS, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Location(Record):
    """A named place, nested through `parent`: Greenhouse > Room 2 > Bench C."""

    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    kind = models.CharField(max_length=20, choices=choices.LOCATION_KINDS, blank=True)
    is_public = models.BooleanField(
        default=True,
        help_text="Untick to hide this place, and every plant in it or in a place inside it, from public pages.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["parent", "name"], name="unique_location_in_parent")
        ]

    def __str__(self):
        return self.path

    @property
    def on_public_view(self):
        """Whether a visitor may be shown this place and the plants in it: not when it,
        or any place it is inside, is hidden."""
        node, seen = self, set()
        while node is not None and node.pk not in seen:
            if not node.is_public:
                return False
            seen.add(node.pk)
            node = node.parent
        return True

    @property
    def path(self):
        parts, node, seen = [], self, set()
        while node is not None and node.pk not in seen:
            seen.add(node.pk)
            parts.append(node.name)
            node = node.parent
        return " > ".join(reversed(parts))

    def clean(self):
        node = self.parent
        while node is not None:
            if node.pk == self.pk:
                raise ValidationError("A location cannot be inside itself.")
            node = node.parent

    @staticmethod
    def names_in(text):
        """A typed location as a list of names, outermost first: "A > B" is ["A", "B"]."""
        names = [" ".join(part.split()) for part in (text or "").split(">")]
        names = [name for name in names if name]
        if len(names) > 6:
            raise ValidationError("That is too many places inside one another.")
        if any(len(name) > 100 for name in names):
            raise ValidationError("That location name is too long.")
        return names

    @staticmethod
    def named(text):
        """The location with this typed name, made now if it does not exist yet.

        "Bench 3" is a place on its own. "Greenhouse > Bench 3" is Bench 3 inside
        Greenhouse, and whichever of the two is missing is created. Capitals are ignored
        when looking for a place that is already there. Returns None for an empty name.
        """
        names = Location.names_in(text)
        if not names:
            return None
        place = None
        with transaction.atomic():
            for name in names:
                found = Location.objects.filter(parent=place, name__iexact=name).first()
                place = found or Location.objects.create(parent=place, name=name)
        return place


class Subcollection(Record):
    """A part of the collection with letters of its own in front of its plants' numbers.

    The letters say whose plant it is. The rest of a number never changes: every part of
    the collection draws its numbers from the same run, so a plant can pass from one part
    to another and only the letters in front change. LR2024-12/A becomes XY2024-12/A.
    """

    name = models.CharField(max_length=100, help_text="What this part of the collection is called.")
    prefix = models.CharField(
        "letters", max_length=8, blank=True, unique=True,
        help_text="The letters in front of its plants' numbers, for example LR.",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def label(self):
        """For a list to choose from: the letters, and the name if it says more."""
        if not self.prefix or self.name == self.prefix:
            return self.name
        return f"{self.prefix} · {self.name}"

    def clean(self):
        self.prefix = (self.prefix or "").strip().upper()
        if self.prefix and not (self.prefix.isascii() and self.prefix.isalpha()):
            raise ValidationError({"prefix": "Letters only, for example LR."})
        if self.prefix in MONTHS:
            raise ValidationError({"prefix": "Spreadsheets would read that as a month. Choose other letters."})

    @staticmethod
    def with_prefix(prefix):
        """The subcollection with these letters, made now if there is none yet."""
        found = Subcollection.objects.filter(prefix=prefix).first()
        return found or Subcollection.objects.create(prefix=prefix, name=prefix or "Collection")

    @staticmethod
    def default():
        """Where a new plant goes when nothing else is said: this computer's own letters."""
        return Subcollection.with_prefix(number_prefix())


class Accession(Record):
    """One acquisition: a plant or batch that arrived together from one source."""

    year = models.PositiveSmallIntegerField(
        default=this_year,
        help_text="The year the plant entered the records. Starts as the current year.",
    )
    serial = models.PositiveIntegerField(
        null=True, blank=True, help_text="Leave blank to get the next free number for the year."
    )
    prefix = models.CharField(
        max_length=8, blank=True, default=number_prefix,
        help_text=(
            "The letters of the subcollection the plants were first entered in. A plant that "
            "has since passed to another subcollection carries that one's letters instead."
        ),
    )
    number = models.CharField(max_length=24, unique=True, editable=False)
    taxon = models.ForeignKey(Taxon, on_delete=models.PROTECT, related_name="accessions")
    id_qualifier = models.CharField(
        "ID qualifier", max_length=20, blank=True,
        help_text="Doubt about the identification: ?, cf., aff.",
    )
    date_acquired = models.DateField(null=True, blank=True)
    date_unknown = models.BooleanField(
        "no record of the date", default=False,
        help_text=(
            "Tick when there is no record of when the plant was acquired and nobody to ask. "
            "The date stays blank, and the plant is no longer listed as missing its date."
        ),
    )
    source = models.ForeignKey(
        Source, null=True, blank=True, on_delete=models.PROTECT, related_name="accessions"
    )
    received_as = models.CharField(max_length=20, choices=choices.RECEIVED_AS, blank=True)
    parentage = models.CharField(max_length=300, blank=True)
    description = models.TextField(
        blank=True,
        help_text=(
            "A short paragraph about these plants for visitors. Shown on the public page of each "
            "plant of the accession, and printed on its card. *Asterisks* around a botanical name "
            "set it in italics."
        ),
    )
    card_printed = models.CharField(
        max_length=64, blank=True, editable=False,
        help_text="A mark of what the description card said when it was last printed. A card is due when it no longer matches.",
    )
    notes = models.TextField(blank=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["year", "serial"]
        constraints = [
            # Whatever the letters: so that a plant can change subcollection and keep the
            # rest of its number, a year and serial belong to one accession only.
            models.UniqueConstraint(fields=["year", "serial"], name="unique_accession_year_serial")
        ]

    # Set by save(): the number this accession had before, if saving changed it.
    renumbered_from = None

    def __str__(self):
        return self.number

    @property
    def bare_number(self):
        """The number without its letters: 2024-12. The part that never changes."""
        return f"{self.year}-{self.serial}"

    @property
    def card_status(self):
        """The conservation status as a card and the public page give it: only a special one."""
        taxon = self.taxon
        if not taxon.conservation_level:
            return ""
        return " · ".join(part for part in (taxon.conservation_status, taxon.conservation_authority) if part)

    @property
    def card_mark(self):
        """A mark of everything the description card says: the names, the status, the
        description and the accession number. Kept when the card is printed; a card is due
        again when any of these has changed since."""
        taxon = self.taxon
        said = [self.number, taxon.common_name, taxon.full_name, self.id_qualifier, self.card_status, self.description.strip()]
        return hashlib.sha256("\n".join(said).encode()).hexdigest()

    @property
    def card_due(self):
        return bool(self.description.strip()) and self.card_printed != self.card_mark

    def positions_left(self):
        """The letters, as positions, that plants had in this accession before they were
        moved to another, each with the plant that had it: {position: plant id}."""
        left = {}
        marked = f"{self.bare_number}/"
        for plant, former in Plant.objects.filter(former_numbers__contains=marked).exclude(
            accession=self
        ).values_list("pk", "former_numbers"):
            for number in former.split():
                start, _, letters = number.partition("/")
                position = plant_position(letters)
                if position and start.lstrip(string.ascii_letters) == self.bare_number:
                    left[position] = plant
        return left

    def next_position(self):
        """The next letter for a plant of this accession, as a position. A letter that a
        plant took with it to another accession is not given to another plant: its label
        may still be on the pot, and the plant gets it back if it returns."""
        highest = self.plants.aggregate(m=models.Max("suffix"))["m"] or 0
        return max([highest, *self.positions_left()]) + 1

    @staticmethod
    def next_serial(year):
        """The next unused number for a year, across every subcollection.

        A number that was ever given is not given again.
        """
        return max((serial for given, serial in numbers_given() if given == year and serial), default=0) + 1

    def save(self, *args, **kwargs):
        if self.extra is None:
            self.extra = {}  # an emptied box in the editing screens means "nothing", not an error
        if self.date_acquired:
            self.date_unknown = False  # a date that has turned up is the record
        before = None
        if not self._state.adding:
            before = Accession.objects.filter(pk=self.pk).values(
                "date_acquired", "prefix", "year", "serial", "number"
            ).first()
        if (
            before and settings.NUMBERS_MAY_CHANGE
            and self.date_acquired and self.date_acquired != before["date_acquired"]
            and self.date_acquired.year != self.year
            and (self.prefix, self.year, self.serial) == (before["prefix"], before["year"], before["serial"])
        ):
            # The acquisition date has been corrected to another year while the collection
            # is still being entered: the number moves to that year.
            self.year, self.serial = self.date_acquired.year, None
        if self.serial is None:
            self.serial = Accession.next_serial(self.year)
        self.number = f"{self.prefix}{self.year}-{self.serial}"
        self.renumbered_from = before["number"] if before and before["number"] != self.number else None
        with transaction.atomic():
            super().save(*args, **kwargs)
            if self.renumbered_from:
                # Plants carry the accession number in their own, so keep them in step.
                for plant in self.plants.all():
                    plant.save()


# About how many characters of description a card holds at full size, for the count
# under the description box on Edit. A card is 6 inches by 4 and sets the description in
# 13 point type, making the type smaller only when the words would not fit. Measured in
# Chrome on 2026-12-20: under a name of one line a card holds about 640 characters at
# that size, and about 510 when the name has a conservation status printed under it, or
# runs to two lines. 500 fits all of those. A name of two lines with a status as well
# leaves room for about 440, so 500 is then printed at 11.5 point, which still reads
# easily. The descriptions in the collection that day were 588 characters at the longest
# (half of them over 480), and every one of them fits its card.
CARD_HOLDS = 500

# The most that a plant's to-do holds: a line or two.
TODO_LENGTH = 500


def one_line(text, limit=TODO_LENGTH):
    """Typed text as a single line: runs of spaces and line breaks become one space."""
    return " ".join((text or "").split())[:limit].strip()


# How a plant's notes say that it carried a second old number. A plant has one box for
# its old number; another one it also carried is kept in its notes, in these words.
ALSO = "Also carried the old number"


class Plant(Record):
    """One individual pot, tree or clump: the thing a label is attached to."""

    accession = models.ForeignKey(Accession, on_delete=models.PROTECT, related_name="plants")
    subcollection = models.ForeignKey(
        Subcollection, on_delete=models.PROTECT, related_name="plants", blank=True,
        help_text="The part of the collection the plant belongs to. Its letters start the plant's number.",
    )
    suffix = models.PositiveSmallIntegerField(
        "position in accession", null=True, blank=True,
        help_text="1 is plant A, 2 is plant B, and so on. Leave blank for the next free letter.",
    )
    number = models.CharField(max_length=32, unique=True, editable=False)
    legacy_number = models.CharField(
        max_length=30, blank=True, db_index=True,
        help_text="The old number, exactly as written on the old label.",
    )
    former_numbers = models.CharField(
        max_length=300, blank=True, editable=False,
        help_text="Numbers this plant had in Talisia before it was renumbered. They still find it.",
    )
    propagated_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="propagations",
        help_text="The parent plant, for divisions and cuttings.",
    )
    location = models.ForeignKey(
        Location, null=True, blank=True, on_delete=models.PROTECT, related_name="plants"
    )
    status = models.CharField(max_length=20, choices=choices.STATUSES, default="alive")
    value = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Current dollar value. Staff only.",
    )
    value_basis = models.CharField(max_length=20, choices=choices.VALUE_BASES, blank=True)
    last_checked = models.DateField(null=True, blank=True)
    last_check_result = models.CharField(
        max_length=20, choices=choices.CHECK_RESULTS, blank=True,
        help_text="What the most recent inventory check found.",
    )
    is_public = models.BooleanField(
        default=True, help_text="Untick to hide this plant from public pages."
    )
    # The moment its label file was made: the plants of one file share it to the second,
    # which is what tells that file from another made the same day.
    label_exported_on = models.DateTimeField(
        null=True, blank=True, help_text="When its label file was made. Blank means this plant still needs a label."
    )
    notes = models.TextField(blank=True)
    todo = models.CharField(
        "to do", max_length=TODO_LENGTH, blank=True,
        help_text="A job that wants doing for this plant. It goes on the To do list, and is wiped when the list is cleared.",
    )
    todo_done = models.DateTimeField(
        "to do done", null=True, blank=True, editable=False,
        help_text="When the job was ticked off on the checklist. Blank while it is still to be done.",
    )
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        # Not by `number`: as text, 2026-10/A would come before 2026-9/A.
        ordering = ["accession__year", "accession__serial", "suffix"]
        constraints = [
            models.UniqueConstraint(fields=["accession", "suffix"], name="unique_plant_suffix")
        ]
        permissions = [
            ("view_values", "Can see plant values and the value report"),
            ("clear_todos", "Can clear the To do list"),
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("plant_detail", args=[self.pk])

    @classmethod
    def write_todo(cls, pk, text):
        """Write, change or empty a plant's job. A job that now says something else is
        still to be done, whatever was ticked; the same words again change nothing."""
        cls.objects.filter(pk=pk).exclude(todo=text).update(todo=text, todo_done=None)

    @property
    def in_collection(self):
        return self.status in choices.IN_COLLECTION

    @property
    def qualified_name(self):
        """The whole name, with any doubt about the identification shown."""
        qualifier = self.accession.id_qualifier
        return self.accession.taxon.full_name + (f" ({qualifier})" if qualifier else "")

    @property
    def label_name(self):
        """The name to print on a label: the shorter one given for a name too long to fit,
        otherwise the whole name. Any doubt about the identification is shown either way."""
        taxon = self.accession.taxon
        qualifier = self.accession.id_qualifier
        return (taxon.label_name or taxon.full_name) + (f" ({qualifier})" if qualifier else "")

    @property
    def label_name_too_long(self):
        """Whether what would be printed on this plant's label is longer than fits."""
        return len(self.label_name) > settings.LABEL_NAME_LENGTH

    @property
    def qr_url(self):
        """The permanent address encoded in this plant's QR code."""
        return f"{settings.PUBLIC_URL}/p/{self.pk}"

    def record_check(self, result, user=None, note="", location=None):
        """Record an inventory check and bring the plant's record into line with it.

        `location` is where the plant was actually found, for a wrong-location check.
        A mistaken check is corrected by recording another one: a plant marked dead
        and then seen is alive again.
        """
        if result not in dict(choices.CHECK_RESULTS):
            raise ValueError(f"Unknown check result: {result}")
        today = timezone.localdate()
        if result != "wrong_location" and not note and (self.last_checked, self.last_check_result) == (today, result):
            # The same answer again on the same day, as when a button is pressed twice:
            # it is already in the history, so nothing is added.
            already = self.events.filter(kind="check", date=today, result=result).order_by("-created").first()
            if already:
                already.repeated = True
                return already
        notes = []
        if result == "wrong_location":
            if location is None or location == self.location:
                raise ValueError("Say where the plant was found.")
            was = self.location.path if self.location else "no recorded location"
            notes.append(f"Moved from {was} to {location.path}.")
            self.location = location
        if result == "dead":
            self.status = "dead"
        elif result in ("present", "wrong_location") and self.status == "dead":
            notes.append("Was recorded as dead; found alive.")
            self.status = "alive"
        elif result in ("present", "wrong_location") and self.status == "unknown":
            self.status = "alive"  # seen at last
        if note:
            notes.append(note)
        self.last_checked = timezone.localdate()
        self.last_check_result = result
        self.save()
        return self.events.create(
            date=self.last_checked, user=user, kind="check", result=result, note=" ".join(notes)
        )

    def save(self, *args, **kwargs):
        if self.extra is None:
            self.extra = {}  # an emptied box in the editing screens means "nothing", not an error
        if self.suffix is None:
            self.suffix = self.accession.next_position()
        if self.subcollection_id is None:
            # Unless told otherwise, a plant belongs where its accession was entered.
            self.subcollection = Subcollection.with_prefix(self.accession.prefix)
        was = None
        if not self._state.adding:
            was = Plant.objects.filter(pk=self.pk).values_list("number", flat=True).first()
        # The subcollection's letters, then the accession, then this plant's own letters.
        self.number = f"{self.subcollection.prefix}{self.accession.bare_number}/{plant_letters(self.suffix)}"
        renumbered = bool(was) and was != self.number
        if renumbered:
            # The numbers it had before still find it. One it has gone back to is not "before".
            former = [number for number in self.former_numbers.split() if number not in (was, self.number)]
            self.former_numbers = " ".join([*former, was])[-300:].lstrip()
            self.label_exported_on = None  # the label shows the number, so a new one is needed
        with transaction.atomic():
            super().save(*args, **kwargs)
            if renumbered and not self._transferring:
                self.events.create(date=timezone.localdate(), kind="renumbered", note=f"Was {was}.")

    # Set while transfer() saves, which writes a history line of its own.
    _transferring = False

    def transfer(self, to, user=None, location=None, note=""):
        """Pass the plant to another subcollection. Returns the line added to its history.

        Only the letters in front of its number change. Its record, its history, its
        photos and the QR code on its label stay as they are; the number printed on the
        label does not, so the plant goes back on the list of plants that need one.
        `location` is where it is from now on, if the transfer also moved it. A mistaken
        transfer is put right by transferring the plant back.
        """
        was, was_number = self.subcollection, self.number
        if to == was:
            raise ValueError(f"{self.number} is already in {to.name}.")
        notes = [f"From {was.name} to {to.name}."]
        if location is not None and location != self.location:
            before = self.location.path if self.location else "no recorded location"
            notes.append(f"Moved from {before} to {location.path}.")
            self.location = location
        self.subcollection = to
        self._transferring = True
        try:
            with transaction.atomic():
                self.save()
                notes.insert(1, f"Was {was_number}; now {self.number}.")
                if note:
                    notes.append(note)
                return self.events.create(
                    date=timezone.localdate(), user=user, kind="transferred", note=" ".join(notes)
                )
        finally:
            self._transferring = False


class Event(Record):
    """One dated thing that happened to a plant."""

    plant = models.ForeignKey(Plant, on_delete=models.CASCADE, related_name="events")
    date = models.DateField()
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    kind = models.CharField(max_length=20, choices=choices.EVENT_KINDS)
    result = models.CharField(
        max_length=20, choices=choices.CHECK_RESULTS, blank=True,
        help_text="For inventory checks only.",
    )
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-date", "-created"]

    def __str__(self):
        return f"{self.plant} {self.get_kind_display()} {self.date}"


def photo_path(photo, filename):
    return f"plants/{photo.plant_id}/{photo.id}.jpg"


def small_photo_path(photo, filename):
    return f"plants/{photo.plant_id}/{photo.id}-small.jpg"


class Photo(Record):
    """A picture of one plant. The files are kept in the data folder, beside the database."""

    plant = models.ForeignKey(Plant, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to=photo_path)
    small = models.ImageField(upload_to=small_photo_path, help_text="A reduced copy for lists of photos.")
    width = models.PositiveIntegerField(editable=False, default=0)
    height = models.PositiveIntegerField(editable=False, default=0)
    date = models.DateField(
        default=timezone.localdate,
        help_text="When the picture was taken, if the camera recorded it; otherwise when it was added.",
    )
    caption = models.CharField(max_length=200, blank=True)
    is_public = models.BooleanField(
        default=True, help_text="Untick to keep this photo off the plant's public page."
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, editable=False
    )

    class Meta:
        ordering = ["-date", "-created"]

    def __str__(self):
        return f"{self.plant} photo {self.date}"

    def get_absolute_url(self):
        return reverse("photo", args=[self.pk])


class LoginFailure(models.Model):
    """A wrong password at the login screen, counted to slow down guessing. See logins.py."""

    username = models.CharField("login name tried", max_length=150, db_index=True)
    address = models.CharField("internet address", max_length=45, blank=True, db_index=True)
    at = models.DateTimeField("when", default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-at"]
        verbose_name = "wrong password"
        verbose_name_plural = "wrong passwords"

    def __str__(self):
        return f"{self.username} from {self.address or 'unknown'}"
