# Talisia — Design Document

**Status:** draft 15, 2026-12-04. Phases 1 and 3, most of phase 2, and photos are built; see §10. Working document; everything here is open to change.

Talisia is a living plant collection inventory system for small collections: a greenhouse
of around 1,000 plants in 150 families, plus selected plants growing outdoors in a garden
or across a site.

It is an independent personal project, not affiliated with any institution. Development
and testing use the author's own plant collection.

## 1. Goals and principles

1. **Simple.** The collection is small. Prefer the plainest thing that works: few tables, few
   dependencies, one process, one database file.
2. **Flexible.** The design will change as we explore. Schema changes must be cheap, and data
   that has no home yet must still be storable.
3. **Local first.** Runs entirely on a Mac during development. No VPS or paid service until
   we choose to go public.
4. **Data is portable.** Everything can be imported from and exported to CSV at any time.
5. **Not a large-garden system.** One collection per installation. No multi-institution support, no herbarium module, no
   exchange/index seminum workflows unless a real need appears.

## 2. Decisions so far

| Topic | Decision |
|---|---|
| Existing data | Lives in spreadsheets; first import is built around them |
| Record structure | Accession → individual plants (see §4) |
| Users | Staff and student workers with logins; the public read-only, later |
| First-version jobs | Catalogue and search, inventory checks, labels with QR codes |
| Plant identity | Every plant gets a permanent UUID plus a readable accession number |
| New number format | `LR2026-42` for the accession, `LR2026-42/A`, `LR2026-42/B`, … for each plant: a prefix per collection, no leading zeros, a slash before the plant's letters |
| Old numbers | Kept as a searchable legacy field, never discarded |
| Taxonomy | Names checked against a local copy of Kew's World Checklist of Vascular Plants; every suggestion can be overridden |
| Adding plants | One Add plant screen checks the name and creates the family, name, source and accession as needed |
| Locations | Nested named places; outdoor plants carry GPS points |
| Mapping | Map of outdoor plants and GPS capture from a phone, from the start |
| Greenhouse floor plan | Not planned; greenhouse plants are located by named room and bench |
| Connectivity | Good everywhere, so no offline sync is required |
| Public side | Plant page from QR, browsable catalogue, photos — designed for, built later |
| Phone app | Native Swift, after the web system is stable |
| Hosting | Local macOS now; Linode or similar later, at talisia.org |
| Addresses | The working pages live under `/collection/`; the QR link `/p/<uuid>` stays at the top level; the bare domain redirects to `/collection/` until it gets a page of its own |
| Value | Optional, one current figure per plant (purchase price or assessed), no history; collection totals are a first-version report |
| Dead plants | Kept on record, marked dead, hidden by default; never deleted except to remove mistakes |
| Batches | The import groups same-name, same-date, same-source rows into one accession, subject to review |
| Propagation | Cuttings and divisions stay in the parent's accession; seed-grown plants get a new accession |
| Blank status | Blank in the spreadsheets means alive |
| Greenhouse locations | `Loc` is a greenhouse room; finer positions within some rooms to be worked out later |
| California natives | Recorded per taxon |
| Collections | One collection per installation. No "which collection" field anywhere |
| Renumbering | Every existing plant gets a new-format number at import; old labels keep working through legacy-number search |
| Undated plants | Numbered with the year they enter Talisia; acquisition date stays blank |
| Statuses | alive, dead, donated, removed, on loan. No "missing" status |
| Worker permissions | Workers add and edit, mark plants dead, move plants, export labels; only managers delete, import, manage users and see values |
| Labels | Printed on a Brother label printer via P-touch software from a CSV that Talisia exports; Talisia does not draw labels or QR codes |
| Sensitive plants | Public by default; a manager can hide individual plants or whole taxa |
| Outdoor plants | Garden and grounds plants may have no existing records; they are entered fresh, on site, from a phone |
| Label content | Scientific name, common name, where native, accession number, QR code; one template for all plants |
| Loans | A plant on loan records a borrower (required) and a return date (optional) |
| Provenance | No dedicated fields for now; wild-origin and collector detail goes in notes. To be revisited |
| Groups | Ten: bryophyte, lycophyte, fern, conifer, cycad, ginkgophyte, gnetophyte, magnoliid, monocot, eudicot |

## 3. Users and roles

| Role | Can do |
|---|---|
| Manager | Everything, including imports, user accounts, deleting records and seeing values |
| Worker (staff, students) | Add and edit plants, record inventory checks, move plants, mark plants dead, export labels. Cannot delete, import, manage users or see values |
| Public (later) | Read-only plant pages and catalogue, no login |

Start with Django's built-in users and two groups. Add finer permissions only when needed.

## 4. Data model

Eight small tables. All use a UUID primary key so records can later be created on a phone and
referenced from QR codes without renumbering.

```
Family ──< Taxon ──< Accession ──< Plant >── Location (nested)
                        │            │
                     Source          ├──< Event
                                     └──< Photo
```

### Family
One row per plant family, typically 100 to 150.

- `name` — e.g. Orchidaceae
- `group` — bryophyte, lycophyte, fern, conifer, cycad, ginkgophyte, gnetophyte, magnoliid,
  monocot, eudicot (an editable list; more can be added if a plant turns up that needs one)

Group is a property of the family, not of each plant, so it is stored once here. In the
sample spreadsheet every family maps to exactly one group, which confirms this.

### Taxon
The name of a kind of plant.

One row per distinct name as it is used in the collection, so `Alocasia baginda` and
`Alocasia baginda 'Dragon Scale'` are two rows.

- `full_name` — the complete name as displayed, e.g. `Cattleya Lake Tahoe 'Blue Sky'`
- `botanical_name` — the part that can be checked against the Kew checklist, e.g. `Alocasia baginda`
  (empty for pure cultivars and orchid grexes)
- `cultivar` — cultivar, grex or trade name, e.g. `'Dragon Scale'`
- `is_hybrid`
- `family` (link), `author`, `rank`
- `common_name`
- `is_public` — on by default; off hides every plant of this name from public pages
- `native_range` — free text, e.g. "Venezuela, Guyana, Brazil"
- `california_native` — yes / no / unknown
- `conservation_status` — free text for now, e.g. "IUCN EN", "CNPS 1B.2"
- `care_notes` — culture advice that applies to every plant of this name
- `powo_id` (Kew's identifier for the name), `name_status` (matched, synonym, unmatched, manual)
- `accepted_taxon` (link to another Taxon when this one is a synonym)

### Accession
One acquisition: a plant or batch that arrived together from one source.

- `number` — year and serial, e.g. `2026-42`; the serial restarts each year
- `taxon`
- `id_qualifier` — doubt about the identification, e.g. `?`, `cf.`, `aff.`
- `date_acquired`
- `source` (link to Source)
- `received_as` — plant, seed, cutting, division, flask, bare root
- `parentage` — cross or seed-parent details, e.g. `'Rogue Elephant' x self`
- `notes` — also holds wild-origin and collector detail for now
- `extra` (JSON)

### Source
Who a plant came from: a nursery, garden, person, or the collection itself.

- `name`, `kind` (nursery, garden, individual, own propagation, wild), `notes`

A lookup table rather than free text so that a misspelling is fixed once. The sample has 112
sources with variants such as "Top Tropicals" and "TopTropicals".

The year is the year the plant entered the collection *records*, not necessarily the year it
was planted. A garden tree accessioned in 2027 is `2027-` and a serial even if it is 60 years old.

### Plant
One individual pot, tree or clump. This is the thing a label is attached to.

- `id` — UUID, permanent, encoded in the QR code
- `accession`, `suffix` — displayed together as `LR2026-42/A`; the suffix is stored as a
  position (1, 2, 3 …) and shown as a letter
- `former_numbers` — numbers the plant had in Talisia before a renumbering; still searchable
- `legacy_number` — the old serial or `2019-042` style number
- `propagated_from` — link to the parent plant, for divisions and cuttings
- `location`
- `status` — alive, dead, donated, removed, on loan
- `loan_borrower`, `loan_return_date` — borrower is required while the status is on loan; the
  return date is optional. Both are cleared when the plant comes back
- `is_public` — on by default; off hides the plant from all public pages
- `label_exported_on` — date its current label was last exported; blank means it needs a label
- `value` — optional; one current dollar figure for this plant, overwritten when reassessed;
  staff-only, never shown publicly
- `value_basis` — purchase price or assessed
- `latitude`, `longitude`, `gps_accuracy_m` — optional, mainly outdoor plants
- `last_checked` — date of the most recent inventory check
- `last_check_result` — what that check found (present, not found, dead, wrong location);
  kept on the plant so lists can be filtered by it without reading the history
- `notes`, `extra` (JSON)

**Dead plants (decided):** keep the record, marked dead, and hide it from every list, search
and count by default. Reasons:

- *Size is not a concern.* Even 20 years of losses is a few thousand small rows; the database
  stays a few megabytes. The real risk is clutter on screen, which the default filter removes.
- *Numbers are never reused.* A deleted record frees its number, and an old label or QR code
  could then point at a different plant.
- *Links stay intact.* A cutting's `propagated_from` parent, and an accession's other plants,
  still resolve after the parent dies.
- *The history is useful.* What was tried, what died and when informs future acquisitions, and
  "value lost this year" supports the case for maintenance.
- *It is reversible.* Kept records can be purged later; deleted ones cannot be recovered.

Managers can still permanently delete records that were simply mistakes (duplicates, test
entries).

### Location
A named place, nested by a `parent` link.

```
Greenhouse > Room 2 > Bench C
Grounds > Garden > Bed 4
Grounds > Courtyard
```

- `name`, `parent`, `kind` (site, building, room, bench, garden, bed, area)
- `latitude`, `longitude` — optional centre point, used when a plant has no point of its own

### Event
One dated thing that happened to a plant. A single generic table rather than one table per
kind of event, so new kinds can be added without schema changes.

- `plant`, `date`, `user`, `kind`, `note`
- Kinds to start: `check` (inventory check), `moved`, `relabelled`, `loaned`, `returned`, `died`, `note`
- Later kinds: `repotted`, `propagated`, `flowering`, `pest`, `treatment`

An inventory check is an Event of kind `check` with a result (present, not found, dead,
wrong location). Plant history, when we want it, uses the same table.

There is no "missing" status. A plant that is not found stays `alive` with a `not found`
check on record; a list of plants whose latest check was `not found` lets a manager decide
later whether each is dead, removed or simply misplaced.

### Photo
`plant`, image file, a small copy of it, `date`, `caption`, `is_public`, who added it.
See "Photos and login protection as built" in §10.

### Flexibility measures

- **`extra` JSON field** on Accession and Plant holds spreadsheet columns that do not have a
  proper field yet. Nothing is lost at import; a column can be promoted to a real field later.
- **Choice lists** (status, provenance, event kind, location kind) live in one Python file and
  are easy to extend.
- **Migrations** (built into Django) make adding, renaming or removing fields routine.
- **Change history** on Accession and Plant (who changed what, when), using
  `django-simple-history`, so edits by many hands can be reviewed and undone.

### Collection value

Knowing what the collection is worth is a practical tool for arguing for maintenance and
support, so value is a first-class part of the model rather than an afterthought.

- Each plant carries its own `value` and whether that figure is a purchase price or an
  assessment by the manager.
- A **value report** totals living plants only, with breakdowns by room, family and group,
  and states how many plants have no value yet ("812 of 1,004 plants valued") so the total is
  never mistaken for complete.
- Dead and removed plants keep their value on record, which also allows a "value lost this
  year" figure.
- Values are visible to staff only and never appear on public pages or labels.

## 5. Identifiers and labels

Each plant has two identifiers with different jobs:

| Identifier | Example | Used for |
|---|---|---|
| Accession number | `LR2026-42/A` | Humans: printed on the label, typed into search |
| UUID | `0193a7c2-5d1e-…` | Machines: QR code, links, the phone app; never typed |
| Legacy number | `2019-042`, `1187` | Finding plants by their old label |

**QR code content:** `https://talisia.org/p/<uuid>`. This address sits at the top level of
the site, apart from the working pages under `/collection/`, so that it stays short and
never has to change. Labels printed during the local phase
keep working unchanged once the site is live, because the address is already final. While
local, the app's own scanner reads the UUID out of the address.

**Why letters, and no zeros.** An accession number is a label, not a quantity, so it is
written without padding: `2026-42`, not `2026-0042`. The plants within an accession take
letters because a numeric suffix invites misreading: `.1` and `.10` look like the same
decimal. The letters I and O are skipped, since after digits they read as 1 and 0, and
after Z the sequence continues AA, AB, … Lists sort by year, serial and position, never by
the number as text, so `2026-9/A` comes before `2026-10/A`.

**Why a prefix.** A bare `2024-12` is read as a date (December 2024) by spreadsheets, and
only for serials 1 to 12, so the damage is easy to miss. A few letters in front end that,
and say whose plant it is when collections meet. The prefix is one line in `talisia.env`
(`TALISIA_NUMBER_PREFIX=LR`); nothing about any institution is in the code. Each accession
stores the prefix it was given, so a number survives a change of setting or a merging of
collections, and serials count separately for each prefix. A prefix that spells a month
(`MAR`, `DEC`) is refused, because it would bring the date problem back.

**Why a slash.** Everything before it is the accession number and everything after it is
the plant, with no exceptions: `LR2026-42` is an accession, `LR2026-42/A` is a plant, and
`LR2026-42/AA` stays readable where `LR2026-42AA` would not. Talisia never puts a number
in a file name or a web address, where a slash would be awkward. Search accepts a number
typed without the prefix or without the slash.

**Numbers do not change, except while a collection is being entered.** In normal use a
number is permanent, and the editing screens lock its parts. During the first entry of a
collection, records are still being corrected, and a plant entered as acquired in 2026
may turn out to date from 2024. While `TALISIA_NUMBERS_MAY_CHANGE=yes` is in
`talisia.env`:

- Changing an accession's acquisition date to another year moves its number to that year,
  with the next free serial there. Its plants keep their letters.
- The parts of a number (prefix, year, serial, a plant's accession and letter) can also be
  edited by hand.
- Whenever a plant's number changes, the old one is kept on the plant and still finds it,
  a *Renumbered* event goes into its history, and it is marked as needing a new label.
- A number that was ever given is not given to another accession.
- An edit that does not change the date never renumbers, so an accession that
  deliberately keeps an older year (see below) is left alone.

Remove the line when the collection is entered; from then on a corrected date changes the
date only.

**Renumbering existing plants.** Every plant gets a new-format number when it is imported, so
the collection uses one scheme from the first day. Rules:

- A legacy number that already has a year keeps it: `2019-31` becomes `LR2019-31/A`.
- A plant with a known acquisition date but a plain serial uses that date's year.
- A plant with no date uses the year it enters Talisia, and its acquisition date stays blank.
- Plants grouped into one batch share the accession number and get the letters A, B, C, …
- New numbers must not collide: if `2019-31` is already taken by a converted legacy number,
  new 2019 serials are issued above the highest existing one.

Pots keep their old labels until replaced. Searching for the old number always finds the plant.

**Labels.** Labels are printed on a Brother label printer (about 1 inch wide, up to 6 inches
long) using Brother's P-touch software, which merges a CSV into a label template and draws the
QR code itself from a text field. Talisia therefore only has to export the right CSV:

| Column | Example | On the label |
|---|---|---|
| `scientific_name` | `Alocasia baginda 'Dragon Scale'` | Yes, the full name as one field |
| `botanical_name` | `Alocasia baginda` | Alternative: the part to italicise |
| `cultivar` | `'Dragon Scale'` | Alternative: the part to leave upright |
| `common_name` | `dragon scale alocasia` | Yes |
| `native_range` | `Borneo` | Yes |
| `plant_number` | `LR2027-1/B` | Yes |
| `qr_url` | `https://talisia.org/p/0193a7c2-…` | Yes, turned into the QR code by P-touch |
| `family` | `Araceae` | Yes |
| `date_acquired` | `10/29/2020` | Yes; month/day/year, as on the labels already in use |
| `source` | `California Carnivores` | If wanted |
| `location` | `Greenhouse > Bench 3` | No; for sorting the printed labels |
| `old_number` | `663` | No; for finding the pot a new label belongs to |

The first row of the file holds the column names. New columns are only ever added at the
end, and none is renamed, so a template keeps working.

One template serves every plant. The full name is exported both whole and split, so the
template can use either: the single field for simplicity, or the two parts if italics for the
botanical name are wanted. The export can be run for selected plants, a whole room, or **all plants that
need a label** (`label_exported_on` is blank). Since every plant is renumbered at import, that
list starts as the whole collection and shrinks as rooms are relabelled.

The column order is fixed, because a P-touch template refers to columns by position. The
file is UTF-8 by default, and the Labels page can switch it to UTF-16, Windows Western or
Mac Roman if P-touch shows accents or the × sign wrongly.

Still to confirm with a real printer: which encoding P-touch reads correctly, and how
long a URL its QR code can hold at a readable size on a 1-inch label.

## 6. Taxonomy

Names are checked against the **World Checklist of Vascular Plants** (WCVP), published by
the Royal Botanic Gardens, Kew. It was chosen over World Flora Online because one file
carries everything the collection records about a name: authors, family, whether the name
is accepted or a synonym of another, and a short statement of the native range.

- `manage.py build_names` downloads Kew's file (about 85 MB) and builds a separate lookup
  file, `names.sqlite3` (about 240 MB, 1.45 million names). It stays out of the main
  database and can be rebuilt at any time to pick up Kew's latest release.
- A name is looked up exactly first, ignoring capitals and the hybrid sign, and then
  loosely for spelling errors: similar names in the same genus, or in a genus spelled
  nearly the same.
- Family, author, native range and Kew's identifier are copied into Talisia's own `Taxon`
  table as suggestions. Every one of them can be changed before saving.
- The group is suggested from the family, using a short table of the families that are not
  eudicots (`collection/family_groups.py`). A family already in the collection keeps the
  group it was given.
- Synonyms are flagged, not silently replaced. The person entering the plant decides
  whether to adopt the accepted name.
- Names the checklist cannot know (cultivars, `sp.`, unpublished hybrids, mosses and
  liverworts) are allowed and marked `unmatched`.
- Only names actually in the collection are stored in Talisia, a few hundred to a thousand rows.

Still to build: a review screen that runs the same check over every name already in the
collection. For now a name imported from a spreadsheet is checked the next time a plant
of that name is added.

## 7. Locations and mapping

- **Greenhouse plants:** located by named room and bench. No coordinates per pot.
- **Outdoor plants:** each has a GPS point (WGS84 latitude and longitude stored as plain
  decimal numbers, no GIS database extension).
- **Map page:** Leaflet with OpenStreetMap tiles. Points are clickable and open the plant
  record; filter by family, taxon or location.
- **Capturing position:** a "set location here" button on the mobile plant page uses the
  phone's GPS. Phone GPS is typically good to 3–10 m and worse under canopy, so the pin can
  be dragged on the map to correct it.

- **Entering outdoor plants.** Garden and grounds plants may have no records at all. They are
  added on site: stand at the plant, open "new plant" on the phone, enter the name, choose
  the location, capture the GPS point. They receive new-format numbers directly and have no
  legacy number. This makes a good phone "add plant" form part of the first usable version,
  not a later refinement.

**Known catch:** phone browsers only give GPS access to pages served over HTTPS. Testing from
a phone against the Mac during the local phase therefore needs a local HTTPS setup (for
example Tailscale's free HTTPS, or a local certificate). On the Mac itself, `localhost` works
without it.

## 8. CSV import and export

- **Export:** any list view (plants, accessions, taxa, locations, events) downloads as CSV,
  UTF-8, with the UUID and accession number in every row.
- **Import:** upload a CSV, map its columns to Talisia fields, see a dry-run preview with
  row-by-row errors, then confirm. Unmapped columns go into `extra`.
- **Re-import updates rather than duplicates:** rows are matched on UUID, then accession
  number, then legacy number. This allows export → edit in Excel → re-import.
- **First import** is a one-off script fitted to the existing spreadsheet, then generalised.
- **Encoding is detected, not assumed.** The sample file is Mac Roman with Windows line
  endings, not UTF-8; reading it as UTF-8 corrupts quotes and accents.

### Mapping of the current spreadsheet columns

Based on `Lars Plants CURRENT.csv` (personal collection, 684 plants). Fill rate is the share
of rows with a value.

| Column | Filled | Goes to | Notes |
|---|---|---|---|
| `Acession` | 100% | Plant `legacy_number` | Plain serial 2–1138. One duplicate (651). Notes refer to plants as `LR170`, so a collection prefix is in use informally |
| `ScientificName` | 100% | Taxon `full_name`, split into `botanical_name` + `cultivar` | 545 distinct. See name handling below |
| `CommonName` | 74% | Taxon `common_name` | A few carry plant-specific text (a cultivar, a source, a patent number) that belongs elsewhere |
| `Family` | 100% | Family `name` | 96 distinct; fully consistent per name |
| `Group` | 100% | Family `group` | 8 values; fully consistent per family |
| `WhereNative` | 81% | Taxon `native_range` | Free text; consistent per name except 2 cases |
| `DateAcquired` | 99.9% | Accession `date_acquired` | All `MM/DD/YYYY`, all valid; one blank |
| `AcquiredFrom` | 98% | Source | 112 distinct, some spelling variants; `LR` means own propagation |
| `Value` | 99% | Plant `value` | `$0.00`–`$349.95`; recorded per plant, even within a batch. Purchase price or assessed |
| `Notes` | 23% | Split, see below | Mixes several kinds of information |
| `Status` | 12% | Plant `status` and `location` | Mixes condition and place: `alive`, `alive (@Place)`, a bare place name, `donated`; blank on 605 rows, and blank means alive |

**Batches become accessions.** Rows with the same name, date and source are one acquisition.
Grouping them turns 684 rows into 602 accessions; 121 plants sit in 39 multi-plant
accessions, the largest with 15. The import proposes these groupings for review rather than
applying them silently.

**Propagation rule (decided).** A division or cutting is the same genetic individual, so it
becomes a new plant under the *same* accession with `propagated_from` pointing at its parent.
Seed-grown offspring are genetically new, so they get a *new* accession with the parent noted
in `parentage`.

**Name handling.** About two thirds of names are plain binomials and match a backbone
directly. The rest need care:

| Pattern | Distinct names | Example | Handling |
|---|---|---|---|
| Cultivar in quotes | 133 | `Alocasia baginda 'Dragon Scale'` | Match the botanical part; keep the cultivar |
| Hybrid | 46 | `Citrus x junos`, `Rhododendron laetum x zoelleri` | Flag as hybrid; match if the backbone has it |
| Orchid grex / abbreviated genus | ~26 | `Blc. Tainan Gold` | No backbone match expected; mark `manual` |
| Infraspecific | 6 | `Cattleya maxima var. coerulea` | Match including rank |
| `sp.`, `cf.`, `aff.`, `(?)` | ~6 | `Coryanthes bruchmuelleri(?)` | Qualifier moves to Accession `id_qualifier` |
| Trailing codes | ~15 | `NFS`, `PP`, `RG`, `X sib`, `type` | Moved to notes or `parentage` |

Cleanup done at import: curly quotes made straight, double-quoted cultivars normalised,
trailing and non-breaking spaces removed (10 names), and `_` restored to `×` in names (36,
e.g. `Iris _ germanica`) and to `–` in ranges (`Guatemala _ Panama`). The `_` is a character
lost in an earlier export.

**What is hiding in Notes.** The 156 notes fall into kinds that each have a proper home:

| Kind | Example | Home |
|---|---|---|
| How it was received | "from seed", "from flask", "purchased bare root" | Accession `received_as` |
| Propagation link | "division from LR170", "cutting from LR822" | Plant `propagated_from` |
| Dated happenings | "7/21/2019 negative virus test", "deflasked 5/3/2019", "repotted 12/22/2025", "1/11/2020 dead from fungal infection" | Event |
| Parentage | "'Rogue Elephant' x Self BB0423" | Accession `parentage` |
| Wild origin | "from Foothills Park" | Stays in Accession `notes` for now |
| Conservation | "CNPS 1B.2", "IUCN Red List" | Taxon `conservation_status` |
| Care advice | "needs high humidity", "no water November to March" | Taxon `care_notes` |
| Identification doubt | "might be Batemannia peruviana" | Accession `id_qualifier` + note |
| Where it is | "In front yard", "at the office" | Plant `location` |

The first import does **not** try to parse notes automatically. Notes are imported verbatim
onto the plant; the kinds above are tidied by hand over time, or by a later assisted pass.
Dated events in notes argue for adding `test`, `repotted` and `flowered` to the starting
Event kinds.

### A second spreadsheet layout

Collections kept by an institution tend to carry a few more columns than the personal file.
The import accepts these as well, with or without spaces in the headers (`Scientific Name`,
`Where Native`, …):

| Column | Goes to | Notes |
|---|---|---|
| `Loc` | Plant `location` | A greenhouse room code. Each code becomes a Location of kind `room`; finer positions inside a room come later as child locations |
| `Serial` | Dropped | A helper column that exists only so Excel can sort; Talisia sorts accession numbers itself |
| `Accession` | Plant `legacy_number` | Plain serials and `2019-31` style numbers may be mixed in one column |
| `Conservation Status` | Taxon `conservation_status` | |
| `California` | Taxon `california_native` | Whether the plant is native to California |
| *(no `Status` column)* | Plant `status` | Every imported plant is `alive`, consistent with blank meaning alive |

What this layout requires of the import:

- **Encoding differs between files.** One export may be UTF-8 with a byte-order mark and the
  next Mac Roman. Detecting the encoding per file is necessary, not a nicety.
- **Serials that look like years.** A plain serial such as `1994` is a serial number, not a
  year, and can sit in the same column as `2019-31` style numbers. Legacy numbers are
  therefore stored exactly as written and never interpreted; new-format numbers are assigned
  separately.
- **Legacy numbers sort naturally.** `2019-31` sorts before `2019-142` and `999` before `1994`
  by comparing the numeric parts, which is what a `Serial` column works around.
- **Vocabulary drift.** Group may be `Eudicots` in one file and `Eudicot` in another. The
  import maps variants onto the one list held in the Family table.
- **Sparse rows.** Older records may have only a location, number, name, family and group.
  Nothing in the model may be required beyond a name and a location.
- **Names that need a person.** Informal names, misspellings and cultivars sitting in the
  common-name column will not match a backbone automatically. The matching step therefore
  needs a **review queue**: unmatched names listed with the closest suggestions, resolved one
  name at a time, with every plant of that name updated together.
- **Batches without dates.** Rows with consecutive serials, the same name and the same
  location, but no date or source, are probably one acquisition. Batch detection uses this as
  a second signal, and still only proposes groupings.

Collection data files are working inputs, not part of the project, and are excluded from
version control.

## 9. Technology

| Part | Choice | Why |
|---|---|---|
| Language | Python 3.12 or newer | The Mac's built-in Python is 3.9.6, too old; install a current one with Homebrew |
| Framework | Django (current LTS release) | Models, migrations, logins and an admin interface out of the box |
| Database | SQLite | One file, no server, ample for this scale; Django can move to PostgreSQL later without rewriting |
| Staff interface | Django admin first, custom pages where the admin is awkward | Fastest path to usable data entry |
| Pages | Server-rendered Django templates, mobile-friendly | No separate front-end build |
| Maps | Leaflet + OpenStreetMap | Free, no account, no GIS server |
| Labels and QR codes | CSV export only | Brother P-touch software lays out the label and draws the QR code |
| API | Added when the Swift app starts | JSON over the same models; not built before it is needed |

**Running locally:** one command (`python manage.py runserver`), data in a single
`talisia.sqlite3` file. `manage.py backup_database` saves a safe copy of it.

**Going online:** the same code on a small VPS behind Caddy (automatic HTTPS) with
gunicorn; WhiteNoise serves the stylesheets. SQLite remains a reasonable choice there at
this scale, with a nightly copy made by `manage.py backup_database`. The steps are in
`DEPLOY.md`.

**Swift app:** talks to the JSON API. Since connectivity is good, it can be a thin online
client: scan QR, show plant, record a check, capture GPS, take a photo. UUID keys keep the
option of offline support open without committing to it.

## 10. Phases

| Phase | Delivers |
|---|---|
| 0 | This document; spreadsheet column mapping |
| 1 | Django project, core models, admin, import of the existing spreadsheet, search and lists, CSV export, value report |
| 2 | Name checking against Kew's World Checklist of Vascular Plants |
| 3 | Label CSV export for P-touch, mobile plant page, inventory check workflow |
| 4 | Outdoor map, GPS capture and adding outdoor plants from the phone |
| 5 | Public plant pages and catalogue, photos, hosting at talisia.org |
| 6 | Swift iPhone app |

Phases 1–4 are the first usable version and run entirely on the Mac.

### Phase 1 as built (2026-12-02)

Done: the eight tables, the editing screens, CSV import with dry run, the plant list with
search, filters and CSV export, the plant page, the value report, Worker and Manager groups,
and automated tests. How to run it is in `README.md`.

Differences from the design above, to be picked up later:

- **Change history is not yet recorded.** `django-simple-history` was left out while the
  tables are still changing shape; add it before several people start editing.
- **Re-import does not update.** Importing into a database that already holds plants is
  refused unless the collection is cleared first. Matching rows to existing plants comes
  with the general import screen.
- **Import is a command, not a screen.** Column mapping is automatic from the known headers;
  there is no upload page or manual mapping yet.
- **Batch review is the dry run.** The proposed groupings are listed by the dry run and
  accepted or rejected as a whole (`--no-batches`), not one by one.
- **Notes are not parsed.** They are imported verbatim, as designed. `received_as`,
  `parentage` and `propagated_from` exist but start empty.
- **`rank` and `author`** exist on Taxon but are filled only by name checking (phase 2).

### Phase 2 as built (2026-12-03)

- **Name lookup** against the Kew checklist, as described in §6.
- **Add plant**, one screen. Type a name and choose *Check name*; the form appears with
  author, family, group and native range filled in, all editable. Saving creates the
  family, the name, the source, the accession and as many plants as were asked for.
- **Names already in the collection** are reused, and gaps in them (an imported name with
  no author, say) are filled from Kew the next time a plant of that name is added.
- **Divisions and cuttings** are added from the parent plant's page and join its accession;
  seed-grown plants go through Add plant and get an accession of their own.
- **Label photos.** Add plant can start from a photo of a nursery tag or pot label. The
  photo is shrunk in the browser, sent to Anthropic's Claude (`claude-opus-5-5`) and read
  into a few fields: name, common name, family, native range, source, price, date and old
  number. The name goes through the Kew check like a typed one; the label's family and range
  are used only where the check found none. The old number is stored on the plant, and if a
  plant with that number is already recorded the page points to it. The person reviews
  everything before saving.
  The photo is not stored. This is the one feature that depends on an outside service at
  the moment of use; it needs an API key in `talisia.env`, costs about a cent a label, and
  is not offered when no key is set.

Not built: the review screen for names already in the collection (§6), and the
`accepted_taxon` link from a synonym to its accepted name.

### Phase 3 as built (2026-12-03)

Built ahead of phase 2, because checking and labelling are needed day to day and name
matching can run at any time afterwards.

- **Checking one plant.** The plant page, reached by scanning the QR code or finding the
  plant by number, has large buttons: *Here*, *Not found*, *It is somewhere else* (which
  moves it) and *It has died*. Each writes a `check` event and updates the plant.
- **Walking a location.** The Check page lists locations with how many plants have been
  checked since a chosen date. Opening one lists its plants with *Here* and *Not found*
  buttons on every row, and can show only those still to do.
- **No undo button.** A wrong tap is corrected by checking again: a plant marked dead and
  then marked *Here* is alive again, and both checks stay in its history.
- **Following up.** The plant list can be filtered to plants not found at their last
  check, or never checked.
- **Labels.** The Labels page makes a file for the plants that need a label, everywhere or
  in one location, and marks them as exported that day. Each day's export can be
  downloaded again or undone. Any filtered plant list can also be downloaded as a label
  file without marking anything.
- **Permissions.** Recording a check needs permission to add events; labels need
  permission to change plants. The Worker group has both.

- **Repeated presses.** The same answer for a plant on the same day, with no note, is
  recorded once; pressing *Here* three times leaves one entry in its history.
- **New locations** are typed where they are needed: on the Check page, in Add plant, and
  when moving a plant during a check. `Greenhouse > Bench 3` creates a place inside
  another. The Check page lists every location, with or without plants.

Not built: a deliberate *move* outside an inventory check still goes through the editing
screens and leaves no event; the walk-through reloads the page after each tap.

### Add plant refinements as built (2026-12-04)

- **More plants for an accession.** *Add plants to this accession* on a plant's page adds
  plants to the accession it belongs to, taking the next letters. The form asks whether
  they arrived with the others and were found or counted later, or are divisions or
  cuttings of this plant; only the second records a parent. In the editing screens, a
  row added with *Add another Plant* becomes a plant even when nothing is typed in it.
- **An old number for each plant.** Where several plants are added at once, old numbers
  are given with commas between and go to the plants in order.

- **Names with no species.** A word that stands in for a species (`sp.`, `species`,
  `spp.`, `hybrid`, `unknown`, `indet.`) ends the Latin part of a name, so `Medinilla sp.
  'Gregori Hambali'` has `Medinilla` as its Latin part and the rest after it. When only
  the genus is found in the checklist and the name says more than the genus, as also for
  `Hoya 'Mathilde'`, the family and group are filled in, the name's status is *Genus
  matched, no species given*, and author and native range are left blank rather than
  taken from the genus. "species" is written `sp.`. Names recorded before this were split
  again by a migration.
- **The location carries over.** Add plant offers the location of the plant this person
  added last, for two hours, with a line saying where it came from. It is remembered in
  the login session, so it is per person and per device. Saving without a location shows
  a reminder pointing to *It is somewhere else*.
- **Photos in the form.** Pictures chosen in Add plant are reduced in the browser and
  saved with the plant when the form is saved; with several plants they go on the first.

### Number format as built (2026-12-04)

Numbers changed from `2026-42A` to `LR2026-42/A`, for the reasons in §5. Existing plants
were rewritten once, by a migration, keeping year, serial and letter; that rewrite is not
recorded as a renumbering because no label carried the old form. `manage.py set_prefix LR`
gives a prefix to a collection that was entered before it had one.

### Photos and login protection as built (2026-12-04)

Photos were planned for phase 5 and brought forward; public display of them still waits
for the public pages.

- **Adding.** *Add photos* on a plant's page takes pictures from the camera, the photo
  library or files, several at a time. Each is made smaller in the browser, then on the
  server turned upright, reduced to at most 2000 pixels on its longer side and saved as a
  JPEG of roughly half a megabyte, with a 480-pixel copy for the plant page.
- **What is kept.** The date the picture was taken, read from the file or told by the
  browser; otherwise the day it was added. Nothing else the camera wrote is kept, in
  particular not where the picture was taken.
- **Where.** Files are in the data folder under `photos/plants/<plant>/`, beside the
  database, and one row per photo is in the database. The nightly database copy does not
  include the files; whatever backs up the server's disk does.
- **Private.** Pictures are handed out by Talisia itself, only to people who are logged
  in. `is_public` is recorded but nothing uses it yet.
- **Each photo has a page** with the picture, its date and caption, both editable.
  Workers can add photos and edit captions; only managers can delete. Deleting a photo, or
  the plant, deletes the files.
- **Login protection.** Wrong passwords are written down. Five for one login name, or
  twenty from one internet address, within 15 minutes, and further tries are refused
  without the password being looked at, until the oldest is 15 minutes old. A successful
  login clears that name's count. Managers can see the list under *Edit records → Wrong
  passwords* and delete rows to end a wait early. It is a small module of our own
  (`collection/logins.py`) rather than a package, to keep the moving parts few.

Not built: choosing which photo represents a plant in lists, and photos of a name rather
than of one plant.

## 11. Open questions

1. **Positions within a room.** `Loc` is a room. Which rooms need finer positions, and what
   are they called there (bench, shelf, zone)? Deferred to a later discussion.
2. **Dead plants in the old data.** Plants already deleted from the spreadsheets are gone;
   is there any older copy worth importing to recover them, or do we start from the living?
3. **Institutional requirements.** Public pages run for an institution will likely need to
   meet accessibility standards; its IT department may have rules on hosting and logins (SSO).
4. **Photos.** Built for new pictures (§10). Still open: are existing photos to be imported
   in bulk, and how would each be matched to its plant?
5. **Outdoor locations.** How should outdoor places be named and nested (garden beds, building
   surrounds, lawns)? Which outdoor plants are in scope: every tree, or selected specimens?
6. **Provenance.** Kept in notes for now; revisit whether wild-origin detail needs its own fields.
