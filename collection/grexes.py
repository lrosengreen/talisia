"""Looking orchid hybrids up in a list of grexes.

Kew's checklist knows an orchid hybrid only by its genus. The name of the cross itself,
the grex (Lake Tahoe in Cattleya Lake Tahoe 'Blue Sky'), is registered with the Royal
Horticultural Society, which offers no file of its register. So this reads a list that
whoever runs Talisia has put together themselves, as a CSV file with one grex to a row.

`manage.py build_grexes` turns that file into a lookup file, grexes.sqlite3, in the data
folder beside Kew's. Everything here only reads it. Without it, grexes are simply not
looked up. The list gives a name's spelling and nothing else: no parents, no dates.
"""

import csv
import difflib
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

from .names import clean_text, split_grex

COLUMNS = ("botanical_name", "cultivar")  # the genus and the grex, as Talisia names those parts


def path():
    return Path(settings.DATA_DIR) / "grexes.sqlite3"


def available():
    return path().exists()


def key(text):
    """A name reduced to what is compared: lower case, no hybrid sign, single spaces."""
    return " ".join(clean_text(text).replace("×", " ").lower().split())


@dataclass
class Grex:
    genus: str
    grex: str
    rest: str = ""  # what was typed after the grex: the clone's name in quotes, an award

    @property
    def name(self):
        return f"{self.genus} {self.grex}"

    @property
    def full(self):
        """The name to check next: the list's genus and grex, and the rest as typed."""
        return " ".join(part for part in (self.genus, self.grex, self.rest) if part)


@dataclass
class Check:
    """What the list says about the grex in a name.

    kind is one of:
      listed     the grex is in the list under this genus, written as it was typed
      written    it is there, written another way: other capitals, Memoria for Mem., the
                 genus in full where an abbreviation was typed. `names` holds how
      elsewhere  the grex is not there under this genus but under others, in `names`
      similar    the grex is not in the list; `names` holds the closest in this genus
      none       nothing like it was found
    """

    kind: str
    genus: str
    grex: str
    names: list = field(default_factory=list)


def _connect():
    return sqlite3.connect(f"file:{path()}?mode=ro", uri=True)


def _fits(short, genus):
    """Whether an abbreviation can stand for a genus: its letters are letters of the genus,
    in the same order and starting with the first. Blc. fits Brassolaeliocattleya."""
    letters = iter(genus)
    return genus[:1] == short[:1] and all(letter in letters for letter in short)


def _genera(db, genus):
    """The list's genera that a typed genus may be: itself, or every one that an
    abbreviation, which ends in a full stop, can stand for."""
    known = db.execute("SELECT name FROM genera WHERE key = ?", (genus.lower(),)).fetchone()
    if known:
        return [known[0]]
    short = genus.rstrip(".").lower()
    if not genus.endswith(".") or not short:
        return []
    same_letter = db.execute("SELECT key, name FROM genera WHERE key >= ? AND key < ?", (short[0], short[0] + "￿"))
    return [name for candidate, name in same_letter if _fits(short, candidate)]


def check(genus, cultivar):
    """Look up the grex in what follows a genus. None when the name gives no grex, when
    the genus is not one the list has, or when there is no list."""
    grex, rest = split_grex(cultivar)
    if not genus or not grex or not available():
        return None
    wanted = key(grex)
    with closing(_connect()) as db:
        genera = _genera(db, genus)
        if not genera:
            return None
        found = [Grex(*row, rest) for row in db.execute(
            "SELECT genus, grex FROM grexes WHERE grex_key = ? ORDER BY genus", (wanted,)
        )]
        here = [one for one in found if one.genus in genera]
        if here:
            as_typed = len(here) == 1 and here[0].full == clean_text(f"{genus} {cultivar}")
            return Check("listed" if as_typed else "written", genus, grex, here)
        if found:
            return Check("elsewhere", genus, grex, found[:6])
        # A spelling slip: the nearest grexes in the genus, by the same measure as Kew's names.
        nearby = {}
        for name in genera:
            start = name.lower() + " "
            for row in db.execute(
                "SELECT grex_key, genus, grex FROM grexes WHERE key >= ? AND key < ?", (start, start + "￿")
            ):
                nearby.setdefault(row[0], []).append(Grex(*row[1:], rest))
        close = difflib.get_close_matches(wanted, nearby, n=5, cutoff=0.82)
        similar = [one for match in close for one in nearby[match]][:5]
        return Check("similar" if similar else "none", genus, grex, similar)


def typed_small(latin, cultivar):
    """The grex in a name that was typed without its capitals, which then reads as a
    species: Cattleya lake tahoe. For a name Kew does not know. Only a grex the list has
    in exactly those words counts, so a misspelled species is not taken for a grex."""
    genus, _, words = latin.partition(" ")
    found = check(genus, f"{words[:1].upper()}{words[1:]} {cultivar}") if words else None
    return found if found and found.kind == "written" else None


def complete(prefix, limit=12):
    """Grexes starting with what has been typed so far, once the genus is typed whole."""
    wanted = key(prefix)
    if " " not in wanted or not available():
        return []
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT genus, grex FROM grexes WHERE key >= ? AND key < ? ORDER BY key LIMIT ?",
            (wanted, wanted + "￿", limit),
        )
        return [f"{genus} {grex}" for genus, grex in rows]


def version():
    """A line describing the lookup file, for the page footer and the build report."""
    if not available():
        return ""
    with closing(_connect()) as db:
        facts = dict(db.execute("SELECT name, value FROM about"))
    return f"{int(facts['names']):,} grexes, built {facts['built']}"


def build(source, built_on, target=None):
    """Make the lookup file from a CSV file of grexes. Returns the number kept.

    The file needs a column `botanical_name` holding the genus and a column `cultivar`
    holding the grex; any other column is ignored. A row is skipped when either is blank
    or the genus is more than one word, and a grex listed twice is kept once.
    """
    target = Path(target or path())
    names = {}
    with open(source, newline="", encoding="utf-8-sig") as file:
        rows = csv.DictReader(file)
        missing = [column for column in COLUMNS if column not in (rows.fieldnames or ())]
        if missing:
            raise ValueError(f"{Path(source).name} has no column named {' or '.join(missing)}.")
        for row in rows:
            genus, grex = clean_text(row["botanical_name"]), clean_text(row["cultivar"])
            if genus and grex and " " not in genus:
                names.setdefault(key(f"{genus} {grex}"), (key(grex), genus, grex))

    working = target.with_suffix(".building")
    working.unlink(missing_ok=True)
    with closing(sqlite3.connect(working)) as db:
        db.executescript(
            "PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;"
            "CREATE TABLE grexes (key TEXT PRIMARY KEY, grex_key TEXT, genus TEXT, grex TEXT) WITHOUT ROWID;"
            "CREATE TABLE genera (key TEXT PRIMARY KEY, name TEXT) WITHOUT ROWID;"
            "CREATE TABLE about (name TEXT PRIMARY KEY, value TEXT);"
        )
        db.executemany("INSERT INTO grexes VALUES (?, ?, ?, ?)", ((name, *parts) for name, parts in names.items()))
        db.executemany(
            "INSERT OR IGNORE INTO genera VALUES (?, ?)", ((genus.lower(), genus) for _, genus, _ in names.values())
        )
        db.execute("CREATE INDEX grexes_grex ON grexes (grex_key)")
        db.executemany("INSERT INTO about VALUES (?, ?)", [("names", str(len(names))), ("built", built_on)])
        db.commit()
    working.replace(target)
    return len(names)
