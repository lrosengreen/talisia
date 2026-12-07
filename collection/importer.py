"""Import a collection spreadsheet (CSV) into Talisia. See DESIGN.md section 8.

The work is done in four steps:
    1. read the file, whatever its encoding, and tidy each row
    2. group rows that arrived together into batches (one batch = one accession)
    3. give every batch a new-format accession number
    4. create the records
"""

import csv
import datetime
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from . import choices
from .models import Accession, Event, Family, Location, Plant, Source, Taxon, number_prefix
from .names import clean_range, clean_text, parse_name

# Spreadsheet header (lower case, letters only) -> what it holds. None means "ignore".
HEADERS = {
    "accession": "legacy_number",
    "acession": "legacy_number",
    "scientificname": "name",
    "commonname": "common_name",
    "family": "family",
    "group": "group",
    "wherenative": "native_range",
    "dateacquired": "date_acquired",
    "acquiredfrom": "source",
    "value": "value",
    "notes": "notes",
    "status": "status",
    "loc": "loc",
    "location": "loc",
    "conservationstatus": "conservation_status",
    "california": "california",
    "serial": None,  # only there so Excel can sort
}

DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y")
LEGACY_WITH_YEAR = re.compile(r"^(\d{4})-(\d{1,4})$")
GROUPS = {key for key, _ in choices.GROUPS}
TRUE_WORDS = {"yes", "y", "true", "x", "1", "native"}
FALSE_WORDS = {"no", "n", "false", "0"}
_TELLTALE = set("‘’“”×–—°áàâäéèêëíìîïóòôöúùûüñç")


class ImportProblem(Exception):
    """The import cannot go ahead."""


@dataclass
class Report:
    encoding: str = ""
    rows: int = 0
    accessions: int = 0
    plants: int = 0
    taxa: int = 0
    families: int = 0
    sources: int = 0
    locations: int = 0
    ignored_columns: list = field(default_factory=list)
    extra_columns: list = field(default_factory=list)
    batches: list = field(default_factory=list)    # (number, name, [legacy numbers])
    warnings: list = field(default_factory=list)

    def warn(self, line, message):
        self.warnings.append(f"row {line}: {message}" if line else message)

    def lines(self):
        yield f"Read {self.rows} rows ({self.encoding})."
        yield (
            f"{self.plants} plants in {self.accessions} accessions, {self.taxa} names, "
            f"{self.families} families, {self.sources} sources, {self.locations} locations."
        )
        if self.ignored_columns:
            yield "Columns ignored: " + ", ".join(self.ignored_columns)
        if self.extra_columns:
            yield "Columns kept in 'extra' (no field yet): " + ", ".join(self.extra_columns)
        if self.batches:
            grouped = sum(len(legacy) for _, _, legacy in self.batches)
            yield ""
            yield f"{len(self.batches)} batches group {grouped} plants:"
            for number, name, legacy in self.batches:
                yield f"  {number}  {len(legacy):2d} x {name}  (was {', '.join(legacy)})"
        if self.warnings:
            yield ""
            yield f"{len(self.warnings)} things to look at:"
            for warning in self.warnings:
                yield "  " + warning


# ---------------------------------------------------------------- 1. reading

def decode(raw):
    """Turn file bytes into text, guessing the encoding when it is not UTF-8."""
    try:
        return raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        pass
    best = max(
        ("mac_roman", "cp1252"),
        key=lambda enc: sum(ch in _TELLTALE for ch in raw.decode(enc, errors="replace")),
    )
    label = {"mac_roman": "Mac Roman", "cp1252": "Windows-1252"}[best]
    return raw.decode(best, errors="replace"), label


def parse_date(text):
    for fmt in DATE_FORMATS:
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_status(text):
    """Return (status, location hint, understood?). Blank means alive."""
    low = text.lower()
    if not low:
        return "alive", "", True
    hint = ""
    at = re.search(r"@\s*([\w -]+)", text)
    if at:
        hint = at.group(1).strip()
        low = low[: low.index("@")].strip(" (")
    for key, label in choices.STATUSES:
        if low in (key, label.lower()):
            return key, hint, True
    if low in ("", "living"):
        return "alive", hint, True
    return "alive", "", False


def read_rows(path, report):
    """Read the CSV into a list of tidy dicts, one per plant."""
    with open(path, "rb") as handle:
        text, report.encoding = decode(handle.read())
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except StopIteration:
        raise ImportProblem("The file is empty.")

    columns = []
    for title in header:
        key = re.sub(r"[^a-z]", "", title.lower())
        if key in HEADERS:
            columns.append(HEADERS[key])
            if HEADERS[key] is None:
                report.ignored_columns.append(title)
        else:
            columns.append("extra:" + title.strip())
            report.extra_columns.append(title.strip())
    if "name" not in columns:
        raise ImportProblem("No 'Scientific Name' column found.")

    rows = []
    for line, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        raw = {"extra": {}}
        for column, cell in zip(columns, cells):
            if column is None:
                continue
            if column.startswith("extra:"):
                if cell.strip():
                    raw["extra"][column[6:]] = cell.strip()
            else:
                raw[column] = cell
        rows.append(tidy_row(line, raw, report))
    report.rows = len(rows)
    return rows


def tidy_row(line, raw, report):
    get = lambda key: clean_text(raw.get(key, ""))  # noqa: E731
    row = {"line": line, "extra": raw["extra"], **parse_name(raw.get("name", ""))}
    if not row["full_name"]:
        row["full_name"] = "Unidentified"
        report.warn(line, "no scientific name; imported as 'Unidentified'")

    row["legacy_number"] = get("legacy_number")
    row["common_name"] = get("common_name")
    row["family"] = get("family")
    row["native_range"] = clean_range(raw.get("native_range", ""))
    row["conservation_status"] = get("conservation_status")
    row["source"] = get("source")
    row["notes"] = get("notes")
    row["loc"] = get("loc")

    group = get("group").lower()
    row["group"] = group if group in GROUPS else group.rstrip("s")
    if row["group"] and row["group"] not in GROUPS:
        report.warn(line, f"unknown group '{get('group')}'")
        row["extra"]["Group"] = get("group")
        row["group"] = ""

    text = get("date_acquired")
    row["date_acquired"] = parse_date(text) if text else None
    if text and row["date_acquired"] is None:
        report.warn(line, f"could not read date '{text}'")
        row["extra"]["Date Acquired"] = text

    text = re.sub(r"[$,\s]", "", get("value"))
    try:
        row["value"] = Decimal(text) if text else None
    except InvalidOperation:
        row["value"] = None
        report.warn(line, f"could not read value '{get('value')}'")
        row["extra"]["Value"] = get("value")

    text = get("status")
    row["status"], row["status_location"], understood = parse_status(text)
    if not understood:
        report.warn(line, f"status '{text}' not recognised; imported as alive")
        row["extra"]["Status"] = text

    text = get("california").lower()
    row["california"] = True if text in TRUE_WORDS else False if text in FALSE_WORDS else None
    if text and row["california"] is None:
        report.warn(line, f"could not read California value '{get('california')}'")
        row["extra"]["California"] = get("california")
    return row


# --------------------------------------------------------------- 2. batching

def make_batches(rows, group_batches=True):
    """Group rows into batches; each batch becomes one accession.

    Rows with the same name, date and source arrived together. Rows with neither a
    date nor a source are grouped only when they sit together in the file with the
    same name, the same location and consecutive numbers.
    """
    if not group_batches:
        return [[row] for row in rows]
    batches, by_key, previous = [], {}, None
    for row in rows:
        if row["date_acquired"] or row["source"]:
            key = (row["full_name"], row["date_acquired"], row["source"].lower())
            if key not in by_key:
                by_key[key] = []
                batches.append(by_key[key])
            by_key[key].append(row)
            previous = None
            continue
        if previous is not None and _follows(previous, row):
            batches[-1].append(row)
        else:
            batches.append([row])
        previous = row
    return batches


def _follows(previous, row):
    try:
        consecutive = int(row["legacy_number"]) == int(previous["legacy_number"]) + 1
    except ValueError:
        return False
    return (
        consecutive
        and row["full_name"] == previous["full_name"]
        and row["loc"] == previous["loc"]
    )


# -------------------------------------------------------------- 3. numbering

def assign_numbers(batches, import_year, report):
    """Give each batch a (year, serial). See DESIGN.md section 5 for the rules."""
    used = {}
    for year, serial in Accession.objects.filter(prefix=number_prefix()).values_list("year", "serial"):
        used.setdefault(year, set()).add(serial)

    numbers = [None] * len(batches)
    this_year = datetime.date.today().year
    # First the legacy numbers that already carry a year: 2019-31 keeps 2019 and 31.
    for index, batch in enumerate(batches):
        match = LEGACY_WITH_YEAR.match(batch[0]["legacy_number"])
        if not match:
            continue
        year, serial = int(match.group(1)), int(match.group(2))
        if 1900 <= year <= this_year and serial > 0 and serial not in used.get(year, ()):
            used.setdefault(year, set()).add(serial)
            numbers[index] = (year, serial)
    # Then everything else, above the highest number already taken in its year.
    for index, batch in enumerate(batches):
        if numbers[index]:
            continue
        date = batch[0]["date_acquired"]
        year = date.year if date else import_year
        serial = max(used.get(year, {0})) + 1
        used.setdefault(year, set()).add(serial)
        numbers[index] = (year, serial)
    return numbers


# --------------------------------------------------------------- 4. creating

def clear_collection():
    """Delete every collection record. User accounts are left alone."""
    for model in (Event, Plant, Accession, Taxon, Family, Source):
        model.objects.all().delete()
    # Children before parents, because a location protects its parent.
    while Location.objects.exists():
        Location.objects.filter(children__isnull=True).delete()


class _Lookup:
    """Finds or creates the shared records (families, names, sources, places)."""

    def __init__(self, report):
        self.report = report
        self.families = {f.name.lower(): f for f in Family.objects.all()}
        self.taxa = {t.full_name: t for t in Taxon.objects.all()}
        self.sources = {s.name.lower(): s for s in Source.objects.all()}
        self.locations = {(loc.parent_id, loc.name): loc for loc in Location.objects.all()}

    def family(self, row):
        if not row["family"]:
            return None
        family = self.families.get(row["family"].lower())
        if family is None:
            family = Family.objects.create(name=row["family"], group=row["group"])
            self.families[row["family"].lower()] = family
            self.report.families += 1
        elif row["group"] and not family.group:
            family.group = row["group"]
            family.save()
        elif row["group"] and family.group != row["group"]:
            self.report.warn(
                row["line"], f"{family.name} is '{family.group}' elsewhere, '{row['group']}' here"
            )
        return family

    def taxon(self, row, plant_extra):
        family = self.family(row)
        taxon = self.taxa.get(row["full_name"])
        if taxon is None:
            taxon = Taxon.objects.create(
                full_name=row["full_name"],
                botanical_name=row["botanical_name"],
                cultivar=row["cultivar"],
                is_hybrid=row["is_hybrid"],
                family=family,
                common_name=row["common_name"],
                native_range=row["native_range"],
                conservation_status=row["conservation_status"],
                # A status in the spreadsheet was set by a person, so it is not looked up again.
                conservation_checked=timezone.localdate() if row["conservation_status"] else None,
                california_native=row["california"],
            )
            self.taxa[row["full_name"]] = taxon
            self.report.taxa += 1
            return taxon
        # Seen before: fill gaps, and keep anything that disagrees on the plant itself.
        changed = False
        for attr, column in (
            ("common_name", "Common Name"),
            ("native_range", "Where Native"),
            ("conservation_status", "Conservation Status"),
        ):
            new, old = row[attr], getattr(taxon, attr)
            if new and not old:
                setattr(taxon, attr, new)
                changed = True
            elif new and new != old:
                plant_extra[column] = new
        if family and taxon.family is None:
            taxon.family, changed = family, True
        elif family and taxon.family != family:
            self.report.warn(
                row["line"],
                f"{taxon.full_name} is in {taxon.family} elsewhere, {family} here",
            )
        if row["california"] is not None and taxon.california_native is None:
            taxon.california_native, changed = row["california"], True
        if changed:
            taxon.save()
        return taxon

    def source(self, name):
        if not name:
            return None
        source = self.sources.get(name.lower())
        if source is None:
            source = Source.objects.create(name=name)
            self.sources[name.lower()] = source
            self.report.sources += 1
        return source

    def location(self, name, parent=None, kind=""):
        if not name:
            return None
        key = (parent.pk if parent else None, name)
        location = self.locations.get(key)
        if location is None:
            location = Location.objects.create(name=name, parent=parent, kind=kind)
            self.locations[key] = location
            self.report.locations += 1
        return location

    def room(self, code):
        if not code:
            return None
        greenhouse = self.location("Greenhouse", kind="site")
        return self.location(code, parent=greenhouse, kind="room")


def create_records(batches, numbers, report):
    lookup = _Lookup(report)
    seen_legacy = {}
    for batch, (year, serial) in zip(batches, numbers):
        first = batch[0]
        accession = Accession.objects.create(
            year=year,
            serial=serial,
            taxon=lookup.taxon(first, {}),
            id_qualifier=first["qualifier"],
            date_acquired=first["date_acquired"],
            source=lookup.source(first["source"]),
        )
        report.accessions += 1
        for suffix, row in enumerate(batch, start=1):
            extra = dict(row["extra"])
            if suffix > 1:
                lookup.taxon(row, extra)
            location = lookup.room(row["loc"]) or lookup.location(row["status_location"])
            Plant.objects.create(
                accession=accession,
                suffix=suffix,
                legacy_number=row["legacy_number"],
                location=location,
                status=row["status"],
                value=row["value"],
                notes=row["notes"],
                extra=extra,
            )
            report.plants += 1
            legacy = row["legacy_number"]
            if legacy and legacy in seen_legacy:
                report.warn(
                    row["line"], f"old number {legacy} is also used on row {seen_legacy[legacy]}"
                )
            elif legacy:
                seen_legacy[legacy] = row["line"]
        if len(batch) > 1:
            report.batches.append(
                (accession.number, first["full_name"], [r["legacy_number"] or "?" for r in batch])
            )


def run_import(path, *, group_batches=True, import_year=None, replace=False, dry_run=False):
    """Import the CSV at `path` and return a Report. Nothing is saved on a dry run."""
    report = Report()
    rows = read_rows(path, report)
    batches = make_batches(rows, group_batches)
    with transaction.atomic():
        if replace:
            clear_collection()
        elif Plant.objects.exists():
            raise ImportProblem(
                "The database already holds plants. Importing again would duplicate them. "
                "Use --replace to clear the collection first."
            )
        numbers = assign_numbers(batches, import_year or datetime.date.today().year, report)
        create_records(batches, numbers, report)
        if dry_run:
            transaction.set_rollback(True)
    return report
