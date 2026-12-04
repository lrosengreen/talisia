"""Looking plant names up in the World Checklist of Vascular Plants (WCVP).

The checklist is published by the Royal Botanic Gardens, Kew. It gives, for about
1.4 million names, the authors, the family, whether the name is accepted or a synonym
of another, and for accepted names a short statement of the native range.

It is far too large for the main database, so `manage.py build_names` turns Kew's
file into a separate lookup file, names.sqlite3, in the data folder. Everything here
only reads that file. Without it, name checking is simply switched off.
"""

import csv
import difflib
import io
import sqlite3
import zipfile
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .names import clean_name

DOWNLOAD_URL = "https://sftp.kew.org/pub/data-repositories/WCVP/wcvp.zip"
NAMES_FILE = "wcvp_names.csv"

# Statuses under which a name stands on its own, best first.
STANDS = ("Accepted", "Artificial Hybrid", "Local Biotype")
_PREFERENCE = {status: order for order, status in enumerate(
    STANDS + ("Synonym", "Orthographic", "Illegitimate", "Invalid", "Misapplied", "Unplaced")
)}
_COLUMNS = "id, name, authors, rank, status, family, native_range, accepted_id, powo_id"


def path():
    return Path(settings.DATA_DIR) / "names.sqlite3"


def available():
    return path().exists()


def key(name):
    """A name reduced to what is compared: lower case, no hybrid sign, single spaces."""
    return " ".join(clean_name(name).replace("×", " ").lower().split())


@dataclass
class Name:
    id: int
    name: str
    authors: str
    rank: str
    status: str
    family: str
    native_range: str
    accepted_id: int | None
    powo_id: str

    @property
    def stands(self):
        return self.status in STANDS

    @property
    def powo_url(self):
        if not self.powo_id:
            return ""
        return f"https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:{self.powo_id}"


@dataclass
class Check:
    """What the checklist says about a name.

    kind is one of:
      accepted    the name stands as written
      synonym     the name is known, and `accepted` is the name it belongs under
      unresolved  the name is known but Kew has not placed it
      similar     the name is not known; `similar` holds the closest names
      none        nothing like it was found
    """

    kind: str
    match: Name | None = None
    accepted: Name | None = None
    similar: list = field(default_factory=list)

    @property
    def source(self):
        """The record to take family and native range from."""
        return self.accepted or self.match


def _connect():
    return sqlite3.connect(f"file:{path()}?mode=ro", uri=True)


def _best(rows):
    """One Name per distinct name, preferring the row with the strongest status."""
    chosen = {}
    for row in rows:
        name = Name(*row)
        rival = chosen.get(name.name)
        if rival is None or _PREFERENCE.get(name.status, 99) < _PREFERENCE.get(rival.status, 99):
            chosen[name.name] = name
    return sorted(chosen.values(), key=lambda n: (_PREFERENCE.get(n.status, 99), n.name))


def _exact(db, wanted):
    return _best(db.execute(f"SELECT {_COLUMNS} FROM names WHERE key = ?", (wanted,)))


def _in_genus(db, genus):
    """Every name in a genus. The index on `key` makes this a quick range read."""
    return db.execute(
        f"SELECT key, {_COLUMNS} FROM names WHERE key >= ? AND key < ?", (genus + " ", genus + "!")
    ).fetchall()


def _similar(db, wanted, limit=5):
    genus, _, rest = wanted.partition(" ")
    genera = [genus]
    if not db.execute("SELECT 1 FROM genera WHERE key = ?", (genus,)).fetchone():
        known = [row[0] for row in db.execute("SELECT key FROM genera")]
        genera = difflib.get_close_matches(genus, known, n=3, cutoff=0.8)
    found = []
    for candidate in genera:
        rows = _in_genus(db, candidate)
        target = f"{candidate} {rest}".strip()
        close = set(difflib.get_close_matches(target, {row[0] for row in rows}, n=limit, cutoff=0.82))
        found += _best(row[1:] for row in rows if row[0] in close)
        if not rest:
            found += _exact(db, candidate)
    return found[:limit]


def check(name):
    """Look a Latin name up. Cultivar names and doubt markers should be removed first."""
    wanted = key(name)
    if not wanted or not available():
        return Check("none")
    with closing(_connect()) as db:
        exact = _exact(db, wanted)
        if exact:
            match = exact[0]
            if match.stands:
                return Check("accepted", match)
            if match.accepted_id and match.accepted_id != match.id:
                accepted = _best(db.execute(
                    f"SELECT {_COLUMNS} FROM names WHERE id = ?", (match.accepted_id,)
                ))
                if accepted:
                    return Check("synonym", match, accepted[0])
            return Check("unresolved", match)
        similar = _similar(db, wanted)
        # A variety or form the checklist lacks still belongs to a species it may have.
        words = wanted.split()
        if len(words) > 2:
            similar = _exact(db, " ".join(words[:2])) + similar
        return Check("similar" if similar else "none", similar=similar[:5])


def complete(prefix, limit=12):
    """Names starting with what has been typed so far, names that stand first."""
    wanted = key(prefix)
    if len(wanted) < 3 or not available():
        return []
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT DISTINCT name FROM names WHERE key >= ? AND key < ? AND rank != 'Genus' "
            "ORDER BY status NOT IN ('Accepted', 'Artificial Hybrid'), key LIMIT ?",
            (wanted, wanted + "￿", limit),
        )
        return [row[0] for row in rows]


def version():
    """A line describing the lookup file, for the page footer and the build report."""
    if not available():
        return ""
    with closing(_connect()) as db:
        facts = dict(db.execute("SELECT name, value FROM about"))
    return f"{int(facts['names']):,} names, built {facts['built']}"


def _records(source):
    """Rows of Kew's names file, read from the zip archive or from the unpacked CSV."""
    source = Path(source)
    if source.suffix.lower() == ".zip":
        archive = zipfile.ZipFile(source)
        raw = archive.open(NAMES_FILE)
    else:
        raw = open(source, "rb")
    with raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        yield from csv.DictReader(text, delimiter="|", quoting=csv.QUOTE_NONE)


def build(source, built_on, target=None):
    """Make the lookup file from Kew's names file. Returns the number of names kept."""
    target = Path(target or path())
    working = target.with_suffix(".building")
    working.unlink(missing_ok=True)
    count = 0
    with closing(sqlite3.connect(working)) as db:
        db.executescript(
            "PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;"
            "CREATE TABLE names (id INTEGER, key TEXT, name TEXT, authors TEXT, rank TEXT,"
            " status TEXT, family TEXT, native_range TEXT, accepted_id INTEGER, powo_id TEXT);"
            "CREATE TABLE genera (key TEXT PRIMARY KEY) WITHOUT ROWID;"
            "CREATE TABLE about (name TEXT PRIMARY KEY, value TEXT);"
        )

        def rows():
            nonlocal count
            for record in _records(source):
                name = record["taxon_name"].strip()
                if not name or not record["plant_name_id"].isdigit():
                    continue
                accepted = record["accepted_plant_name_id"]
                count += 1
                yield (
                    int(record["plant_name_id"]),
                    " ".join(name.replace("×", " ").lower().split()),
                    name, record["taxon_authors"], record["taxon_rank"], record["taxon_status"],
                    record["family"], record["geographic_area"],
                    int(accepted) if accepted.isdigit() else None, record["powo_id"],
                )

        db.executemany("INSERT INTO names VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows())
        db.executescript(
            "CREATE INDEX names_key ON names (key); CREATE INDEX names_id ON names (id);"
            "INSERT OR IGNORE INTO genera SELECT key FROM names WHERE rank = 'Genus';"
        )
        db.executemany(
            "INSERT INTO about VALUES (?, ?)", [("names", str(count)), ("built", built_on)]
        )
        db.commit()
    working.replace(target)
    return count
