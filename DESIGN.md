# Talisia — Design Document

**Status:** checked against the code on 2026-12-20, ahead of version 0.4. Phases 1 to 3, photos and the public plant page are built and in daily use at talisia.org; a public index of the plants was added on 2026-12-21; see §10 for what exists and what does not, and `CHANGES.md` for what changed in each version. Working document; everything here is open to change.

Sections 1 to 9 describe the design. Where the design and the built system differ, the section says so, and §10 lists it.

Talisia is a living plant collection inventory system for small collections: a greenhouse
of around 1,000 plants in 150 families, plus selected plants growing outdoors in a garden
or across a site. It is made first for university greenhouse collections, the kind its
author knows (§10, 2026-12-13).

It is an independent personal project, not affiliated with any institution. Development
and testing use the author's own plant collection.

## 1. Goals and principles

The pillars behind the whole design are in `PRINCIPLES.md` (written 2026-12-13): phone
forward, small and nimble, security and privacy. The working goals below sit under them.

1. **Simple.** The collection is small. Prefer the plainest thing that works: few tables, few
   dependencies, one process, one database file.
2. **Flexible.** The design will change as we explore. Schema changes must be cheap, and data
   that has no home yet must still be storable.
3. **Local first.** Runs entirely on a Mac for development, with no outside service needed.
   The working copy is on one small server (§9); it would run the same on a laptop.
4. **Data is portable.** Everything can be imported from and exported to CSV at any time.
   So far: every plant downloads as one CSV, and a spreadsheet is imported by a command
   (§8). History, photos and to-do jobs are in a backup, not in the CSV.
5. **Not a large-garden system.** One collection per installation. No multi-institution support, no herbarium module, no
   exchange/index seminum workflows unless a real need appears.

## 2. Decisions so far

| Topic | Decision |
|---|---|
| Who it is for | University greenhouse collections first, because that is what the author knows (2026-12-13). Other small collections can use it; choices are made for this kind |
| Existing data | Lives in spreadsheets; first import is built around them |
| Record structure | Accession → individual plants (see §4) |
| Users | Staff and student workers with logins. The public reads without one: a plant's page from its label, and since 2026-12-21 an index of the living plants |
| First-version jobs | Catalogue and search, inventory checks, labels with QR codes |
| Plant identity | Every plant gets a permanent UUID plus a readable accession number |
| New number format | `LR2026-42` for the accession, `LR2026-42/A`, `LR2026-42/B`, … for each plant: a prefix per collection, no leading zeros, a slash before the plant's letters |
| Old numbers | Kept as a searchable legacy field, never discarded |
| Taxonomy | Names checked against a local copy of Kew's World Checklist of Vascular Plants; every suggestion can be overridden |
| Adding plants | One Add plant screen checks the name and creates the family, name, source and accession as needed |
| Locations | Nested named places, created by typing them where they are needed |
| Mapping | No coordinates are recorded, for plants or for locations. Capturing a plant's position from a phone was built on 2026-12-07 and taken out on 2026-12-11 (§10, *Positions*). There is no map |
| Greenhouse floor plan | Not planned; greenhouse plants are located by named room and bench |
| Connectivity | Good everywhere, so no offline sync is required |
| Public side | A plant page from its QR code, for anyone not logged in (§10), the front page, and since 2026-12-21 an index of the living plants at `/collection/`, by family or from A to Z, which says where each plant is (§10, *The public index, and locations in public*). Every other page needs a login. For a few weeks from 2026-12-11 a visitor can also add a photo from a plant's page (§10, temporary), and from 2026-12-15 those given its address can tick jobs off the To do checklist (§10) |
| Photos | Kept per plant, added from a phone or computer. A photo is shown on the plant's public page unless it is marked private; nowhere else is one shown to someone not logged in (§10) |
| Phone app | None for the foreseeable future (2026-12-13). The web pages, laid out for phones first, are what a phone uses. A native Swift app was the plan before (§10) |
| Hosting | A small Linode server at talisia.org, set up as in `DEPLOY.md`; development on a Mac |
| Addresses | The working pages live under `/collection/`, and `/collection/` itself is the plant list for someone logged in and the public index for anyone else (2026-12-21); the QR link `/p/<uuid>` and the shared To do checklist `/todo/<secret>/` stay at the top level; the bare domain is a public page with a picture, which never redirects, so a visitor is not led to the login screen unasked. Since 2026-12-12 it has a small *Log in* (§10, *A way in from the front page, and the name as the way back*), which since 2026-12-21 leads to `/collection/login/`: an address that asks for a login and goes on to the plant list |
| Value | Optional, one current figure per plant (purchase price or assessed), no history; collection totals are a first-version report |
| Dead plants | Kept on record, marked dead, hidden by default; never deleted except to remove mistakes |
| Batches | The import groups same-name, same-date, same-source rows into one accession, subject to review |
| Propagation | Cuttings and divisions stay in the parent's accession; seed-grown plants get a new accession |
| Blank status | Blank in the spreadsheets means alive |
| Greenhouse locations | `Loc` is a greenhouse room; finer positions within some rooms to be worked out later |
| California natives | Recorded per taxon |
| Collections | One collection per installation, so no "which collection" field. A collection can have parts with letters of their own (Subcollections, below) |
| Renumbering | Every existing plant gets a new-format number at import; old labels keep working through legacy-number search |
| Undated plants | Numbered with the year they enter Talisia; acquisition date stays blank |
| Permanence of numbers | A plant's number changes in four cases only: a transfer to another subcollection (the letters in front), merging accessions, moving a plant to another accession, and, while a collection is first being entered, a corrected acquisition year (§5). Each keeps the old number searchable, writes a line in the history and asks for a new label |
| Statuses | alive, unknown, dead, donated, removed. No "missing" status: a plant looked for and not found is a check result. Unknown (added 2026-12-09) is a plant on the books that nobody has yet seen |
| Worker permissions | Workers add and edit, add locations and photos, record that a plant died or left, move plants, pass them between subcollections, export labels; only managers delete, merge, move a plant to another accession, use Spring cleaning, clear the To do list and see values. Logins are made, and forgotten passwords set, by an administrator (§3). A spreadsheet is imported by a command on the server |
| Labels | Printed on a Brother label printer via P-touch software from a CSV that Talisia exports; Talisia does not draw labels or QR codes |
| Sensitive plants | Public by default; anyone who may edit can hide a plant, a name with all its plants, or (2026-12-21) a place with every plant in it, in the editing screens. A hidden plant has no public page and is not on the public index |
| Outdoor plants | Garden and grounds plants may have no existing records; they are entered fresh, on site, from a phone |
| Label content | The scientific name (the shorter name for labels where the full one is too long), the common name, the plant number and the QR code, as the author gave it on 2026-12-20. Where native and family are in the file and may be added to the label later; the file also carries date acquired, source, location and old number. One template for all plants |
| Subcollections | One collection can have parts with letters of their own (`LR`, `GH`). All parts share one run of numbers, so a plant passed from one to another changes only its letters (§10) |
| Loans | Not recorded. Built at first and removed on 2026-12-04: too little use for the complexity |
| Passwords | Repeated wrong passwords make that login, or that internet address, wait (§10) |
| Email | None, by decision (2026-12-20). Talisia sends no mail and nothing for mail is added to it. A forgotten password is set anew by an administrator (§10, *No email*) |
| Provenance | No dedicated fields for now; wild-origin and collector detail goes in notes. To be revisited |
| Groups | Ten: bryophyte, lycophyte, fern, conifer, cycad, ginkgophyte, gnetophyte, magnoliid, monocot, eudicot |

## 3. Users and roles

| Role | Can do |
|---|---|
| Administrator (a login with Django's *Superuser status*) | Everything a manager can, and the logins: making them, setting a forgotten password, deleting them. The login made with `createsuperuser` is one |
| Manager | Everything in the collection's records, including deleting, merging, Spring cleaning, clearing the To do list and seeing values. Not logins: a Manager cannot open *Edit records → Users* |
| Worker (staff, students) | Add and edit plants, add locations and photos, record inventory checks, move plants, pass them between subcollections, record that a plant died or left, export labels. Cannot delete, merge, clear the To do list or see values |
| Public | A plant's page from its QR code, the front page, and the index of the living plants with where each one is, with no login |

Built with Django's own users and two groups, created by `manage.py setup_roles`, which
gives each group rights over the collection's records only. Two rights of Talisia's own
go with the Manager group: to see values, and to clear the To do list. A spreadsheet is
imported by a command on the server, not by any role. Finer permissions only when needed.

## 4. Data model

Nine small tables hold the collection. All use a UUID primary key so records can later be
created on a phone and referenced from QR codes without renumbering, and each row records
when it was made and last changed (`created`, `updated`). A tenth table, the list
of wrong passwords (§10), has nothing to do with plants.

```
Family ──< Taxon ──< Accession ──< Plant >── Location (nested)
                        │            │
                     Source          ├──< Event
                                     ├──< Photo
                                     └──> Subcollection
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
- `botanical_name` — the Latin part, which is what is checked against the Kew checklist, e.g.
  `Alocasia baginda`. Only the genus for a name with no species, such as `Hoya 'Mathilde'`
  or `Medinilla sp. 'Gregori Hambali'`
- `cultivar` — everything after the Latin part: a cultivar, grex or trade name such as
  `'Dragon Scale'`, or `sp. 'Gregori Hambali'`
- `is_hybrid`
- `family` (link), `author`, `rank` (the field exists but nothing fills it yet)
- `common_name`
- `label_name` — a shorter name to print on labels, for a name too long to fit; blank
  prints the name in full (§10, *Long names on labels*)
- `is_public` — on by default; off hides every plant of this name from public pages
- `native_range` — free text, e.g. "Venezuela, Guyana, Brazil"
- `california_native` — yes / no / unknown; `california_endemic` — native to California
  and nowhere else; ticking it sets native as well
- `conservation_status` — free text, short and in plain English, e.g. "Endangered",
  "Rare (1B.2)", with `conservation_authority` (who lists it, e.g. "IUCN Red List"), `conservation_source` (the page that says
  so), `conservation_note` (for staff) and `conservation_checked` (when it was looked up or
  set; blank means not yet). See §10
- `conservation_claimed` — what an imported spreadsheet gave as the status; kept to
  compare, never taken as the status or shown to the public (§10)
- `care_notes` — culture advice that applies to every plant of this name
- `powo_id` (Kew's identifier for the name), `name_status` (not yet checked, matched, genus
  matched with no species given, synonym, no match found, set by hand)
- `accepted_taxon` (link to another Taxon when this one is a synonym; the field exists but
  nothing fills it yet)

### Accession
One acquisition: a plant or batch that arrived together from one source.

- `prefix`, `year`, `serial` — the three parts of the number. The serial restarts each year,
  and a year and serial belong to one accession whatever its letters. The prefix is that of
  the subcollection the plants were first entered in, and stays
- `number` — the three together, e.g. `LR2026-42`; stored, so it can be searched
- `taxon`
- `id_qualifier` — doubt about the identification, e.g. `?`, `cf.`, `aff.`
- `date_acquired`
- `date_unknown` — ticked when there is no record of the date and nobody to ask (§10)
- `source` (link to Source)
- `received_as` — plant, seed, cutting, division, flask, bare root
- `parentage` — cross or seed-parent details, e.g. `'Rogue Elephant' x self`
- `notes` — also holds wild-origin and collector detail for now
- `description` — a short paragraph for visitors, on the public page and on the card (§10)
- `card_printed` — a mark of what the description card said when it was last printed (§10)
- `extra` (JSON) — imported spreadsheet columns that have no field of their own; shown in
  the editing screens only when it holds something

The year in a number is the year of the date acquired. A plant with no date is numbered
in the year it is entered, so a garden tree entered in 2027 with no record of its
planting is `2027-` and a serial, however old it is (§5).

### Source
Who a plant came from: a nursery, garden, person, or the collection itself.

- `name`, `kind` (nursery, garden, individual, eBay, Etsy, own propagation, wild), `notes`
- eBay and Etsy were added as kinds on 2026-12-12, for plants bought through them: a
  seller there is neither quite a nursery nor an individual one knows. The kind is seen
  and chosen only in Edit records → Sources; no page counts or filters plants by it.

A lookup table rather than free text so that a misspelling is fixed once. The sample has 112
sources with variants such as "Top Tropicals" and "TopTropicals".

### Plant
One individual pot, tree or clump. This is the thing a label is attached to.

- `id` — UUID, permanent, encoded in the QR code
- `accession`, `suffix` — displayed together as `LR2026-42/A`; the suffix is stored as a
  position (1, 2, 3 …) and shown as a letter
- `number` — the subcollection's letters, the accession's year and serial, a slash and
  the plant's letters, e.g. `LR2026-42/A`; stored, so it can be searched; no two plants
  share one
- `subcollection` — the part of the collection the plant belongs to now (a name and its
  letters). Its letters start the plant's number, so a plant that has been passed to
  another part reads `GH2026-42/A` while its accession is still `LR2026-42`
- `former_numbers` — numbers the plant had in Talisia before a renumbering; still searchable
- `legacy_number` — the old serial or `2019-042` style number
- `propagated_from` — link to the parent plant, for divisions and cuttings; blank for plants
  that simply arrived together
- `location`
- `status` — alive, unknown, dead, donated, removed. Only alive counts as in the collection.
  Unknown is a plant recorded from an old spreadsheet and not yet seen; a check that
  finds it makes it alive
- `is_public` — on by default; off takes away the plant's public page and its line on the public index. Its job, if it
  has one, is still listed on the shared To do checklist, without a link (§10, *To do*)
- `label_exported_on` — the moment the label file holding its current label was made (a
  date and a time since 2026-12-14; §10, *A label file for each making*); blank means it
  needs a label
- `value` — optional; one current dollar figure for this plant, overwritten when reassessed;
  seen only by those with the right to see values (managers), never shown publicly
- `value_basis` — purchase price or assessed
- `last_checked` — date of the most recent inventory check
- `last_check_result` — what that check found (present, not found, dead, wrong location);
  kept on the plant so lists can be filtered by it without reading the history
- `todo` — a job that wants doing for this plant, one line of at most 500 characters;
  `todo_done` — when it was ticked off on the checklist, blank while it is still to do
  (§10, *To do*)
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

- `name`, `parent`, `kind` (site, building, greenhouse, room, bench, garden, bed, area)
- `is_public` — on by default; off hides the place, and every plant in it or in a place
  inside it, from public pages (§10, *The public index, and locations in public*)

A location is made by typing its name where one is needed: `Greenhouse > Bench 3` makes
Bench 3 inside Greenhouse, creating whichever is missing. Typing a name that exists already,
in any capitals, uses the existing place. The kind is optional and set in the editing screens.
Places go at most six deep, and a name has at most 100 characters.

### Subcollection
A part of the collection with letters of its own (§10, *Subcollections and transfers*).

- `name` — what the part is called
- `prefix` — its letters, up to eight, e.g. `LR`; no two parts share them. They cannot be
  changed in the editing screens once the part has plants

A collection all of a piece has one, made by itself from `TALISIA_NUMBER_PREFIX`. Pages
offer a choice only when there are two or more.

### Event
One dated thing that happened to a plant. A single generic table rather than one table per
kind of event, so new kinds can be added without schema changes.

- `plant`, `date`, `user`, `kind`, `result` (for checks), `note`
- Kinds now: `check` (inventory check), `moved`, `relabelled`, `renumbered`,
  `transferred`, `died`, `note`, `test`, `repotted`, `flowered`
- Possible later kinds: `propagated`, `pest`, `treatment`

Talisia itself writes `check`; `renumbered` (a number changed, also by merging accessions
or moving a plant to another accession); `transferred` (passed to another subcollection);
`moved` and `died` (a new location, or the status set to dead, on Edit); and `note` (any
other change of status on Edit, or a second record of the plant folded into this one).
`relabelled`, `test`, `repotted` and `flowered` are entered by hand in the editing
screens.

An inventory check is an Event of kind `check` with a result (present, not found, dead,
wrong location). The same answer given twice for a plant on one day is recorded once.
The history on a plant's page is this table. Since 2026-12-20 the pages offer only
*present* and *not found*, on the list of a location; a death or a move is recorded from
Edit, as a `died` or `moved` event (§10, *One page for a plant*). The First inventory,
while it lasts, also records a plant found somewhere else.

There is no "missing" status. A plant that is not found stays `alive` with a `not found`
check on record; a list of plants whose latest check was `not found` lets a manager decide
later whether each is dead, removed or simply misplaced.

### Photo
`plant`, image file, a small copy of it, the image's `width` and `height`, `date`,
`caption`, `is_public`, who added it.
See "Photos and login protection as built" in §10.

### Rules kept by the database

What a rebuild would need to keep, beyond the fields above:

- **No two the same:** a family's name; a name's `full_name`; a source's name; a
  subcollection's letters; an accession's `number`, and its year and serial together; a
  plant's `number`, and its accession and position together; a location's name among
  those inside the same place.
- **Deleting:** a family, name, source, location, subcollection or accession that is in
  use cannot be deleted. Deleting a plant deletes its history and photos. Deleting a
  parent plant, or a login, leaves the cutting or the history line, with the link blank.
- **Order:** families, names, sources and locations by name; accessions and plants by
  year, serial and position; history and photos newest first.

### Flexibility measures

- **`extra` JSON field** on Accession and Plant holds spreadsheet columns that do not have a
  proper field yet. Nothing is lost at import; a column can be promoted to a real field later.
- **Choice lists** (status, group, event kind, location kind and the rest) live in one Python
  file, `collection/choices.py`, and are easy to extend.
- **Migrations** (built into Django) make adding, renaming or removing fields routine.
- **Change history** on Accession and Plant (who changed what, when), using
  `django-simple-history`, so edits by many hands can be reviewed and undone. *Not built
  yet.* The editing screens keep Django's own log of who saved what.

### Collection value

Knowing what the collection is worth is a practical tool for arguing for maintenance and
support, so value is a first-class part of the model rather than an afterthought.

- Each plant carries its own `value` and whether that figure is a purchase price or an
  assessment by the manager.
- A **value report** totals living plants only, with breakdowns by location, family and group,
  and states how many plants have no value yet ("812 of 1,004 plants valued") so the total is
  never mistaken for complete.
- Dead and removed plants keep their value on record, which also allows a "value lost this
  year" figure.
- Values are seen only by those with the right to see values (managers), and never appear
  on public pages or labels.

## 5. Identifiers and labels

Each plant has three identifiers with different jobs:

| Identifier | Example | Used for |
|---|---|---|
| Plant number | `LR2026-42/A` | Humans: printed on the label, typed into search |
| UUID | `0193a7c2-5d1e-…` | Machines: QR code, links; never typed |
| Legacy number | `2019-042`, `1187` | Finding plants by their old label |

**QR code content:** `https://talisia.org/p/<uuid>`. This address sits at the top level of
the site, apart from the working pages under `/collection/`, so that it stays short and
never has to change. A phone's camera opens it like any link. Someone logged in who may
edit plants is taken to the plant's working page, which since 2026-12-20 is its Edit
page; a login that may not edit gets the same things to read; anyone not logged in sees
the plant's public page (§10).

**Why letters, and no zeros.** An accession number is a label, not a quantity, so it is
written without padding: `2026-42`, not `2026-0042`. The plants within an accession take
letters because a numeric suffix invites misreading: `.1` and `.10` look like the same
decimal. The letters I and O are skipped, since after digits they read as 1 and 0, and
after Z the sequence continues AA, AB, … Letters that a plant took with it to another
accession are not given to another plant (§10, moving a plant). Lists sort by year, serial and position, never by
the number as text, so `2026-9/A` comes before `2026-10/A`.

**Why a prefix.** A bare `2024-12` is read as a date (December 2024) by spreadsheets, and
only for serials 1 to 12, so the damage is easy to miss. A few letters in front end that,
and say whose plant it is when collections meet. The prefix is one line in `talisia.env`
(`TALISIA_NUMBER_PREFIX=LR`, up to eight letters); nothing about any institution is in the code. Each accession
stores the prefix it was given, so a number survives a change of setting. Serials do not
count separately for each prefix: a collection with several sets of letters shares one
run of numbers (§10, subcollections). A prefix that spells a month
(`MAR`, `DEC`) is refused, because it would bring the date problem back.

**Why a slash.** Everything before it is the accession number and everything after it is
the plant, with no exceptions: `LR2026-42` is an accession, `LR2026-42/A` is a plant, and
`LR2026-42/AA` stays readable where `LR2026-42AA` would not. Talisia never puts a number
in a file name or a web address, where a slash would be awkward. Search accepts a number
typed without the prefix or without the slash.

**Numbers do not change, except while a collection is being entered.** In normal use a
number is permanent, and the editing screens lock its parts. Three things still change a
number, each on purpose: passing the plant to another subcollection changes the letters
in front, and merging accessions or moving a plant to another accession (managers only)
gives it the number of the accession it joins (§10). During the first entry of a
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

**Labels.** Labels are printed on a Brother label printer, on tape about 1 inch wide (the
label in use is four inches long: §10, *Long names on labels*), using Brother's P-touch
software, which merges a CSV into a label template and draws the
QR code itself from a text field. Talisia therefore only has to export the right CSV:

| Column | Example | On the label |
|---|---|---|
| `scientific_name` | `Alocasia baginda 'Dragon Scale'` | The full name as one field, with any doubt about the identification after it, e.g. `Coryanthes bruchmuelleri (?)` |
| `botanical_name` | `Alocasia baginda` | Alternative: the part to italicise |
| `cultivar` | `'Dragon Scale'` | Alternative: the part to leave upright |
| `common_name` | `dragon scale alocasia` | Yes |
| `native_range` | `Borneo` | Not now; may be added |
| `plant_number` | `LR2027-1/B` | Yes |
| `qr_url` | `https://talisia.org/p/0193a7c2-…` | Yes, turned into the QR code by P-touch |
| `family` | `Araceae` | Not now; may be added |
| `date_acquired` | `10/29/2020` | Not now. Written month/day/year, as on the labels already in use when the file was designed |
| `source` | `California Carnivores` | If wanted |
| `location` | `Greenhouse > Bench 3` | No; for sorting the printed labels |
| `old_number` | `663` | No; for finding the pot a new label belongs to |
| `label_name` | `Alocasia baginda 'Dragon Scale'` | Yes: the name to print, a shorter one where the full name is too long (§10). Added later, so last |

The first row of the file holds the column names. New columns are only ever added at the
end, and none is renamed, so a template keeps working.

The last column of the table is the label in use, as the author gave it on 2026-12-20:
it prints the name (`label_name`), the common name, the plant number and the QR code.
Where native and family may be added to it later.

One template serves every plant. The full name is exported both whole and split, so the
template can use either: the single field for simplicity, or the two parts if italics for the
botanical name are wanted. A file is made on the Labels page for the **plants that need a
label** (alive, and `label_exported_on` blank): all of them, those of one location, or
those with no location; where there are subcollections, for one at a time. A plant whose
name is too long for a label, or that has no date acquired yet, is left out unless a box
is ticked (§10). Since every plant is renumbered at import, that
list starts as the whole collection and shrinks as rooms are relabelled.

The file is UTF-8 by default, and the Labels page can switch it to UTF-16, Windows Western
or Mac Roman if P-touch shows accents or the × sign wrongly.

Confirmed on 2026-12-04: P-touch Editor reads the UTF-8 file, with its header row, into a
label layout. Confirmed by the author on 2026-12-20: the QR code on a printed label
scans, and works well.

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
- A name with no species (`Medinilla sp. 'Gregori Hambali'`, `Hoya 'Mathilde'`, an orchid
  grex) is looked up by its genus. The family and group are filled in; the author and
  native range are not, because the genus's own do not describe the plant. An orchid
  grex has a link to the orchid register in place of the link to Kew (§10, *A link to
  the orchid register*), and where a list of grexes has been built its grex is looked up
  there as well (§10, *A list of orchid grexes*).
- A hybrid genus, which Kew writes with the sign in front, keeps the sign before a
  species (`× Fatshedera lizei`) and is written without it when no species follows, as
  a grex or a cultivar on the genus is (§10, *A hybrid sign in front of a genus*).
- Names the checklist cannot know at all (mosses and liverworts, informal names) are
  allowed and marked as having no match.
- Only names actually in the collection are stored in Talisia, a few hundred to a thousand rows.

**Checking every name already recorded** (2026-12-08, on trial). A name imported from a
spreadsheet was never typed into Add plant, so most names had never been checked: 749 of
819 in the collection that day. `manage.py check_names` runs the same check over them all.
It reports and changes nothing; with `--save` it records each name's status and fills in
what a name lacks and Kew has (author, Kew's identifier, native range, family). It never
replaces what is recorded and never renames. There is no review screen: the plant list's
*Missing…* filter finds the plants whose name is a synonym or was not found, and the Edit
page's *Check name* does the rest. A name kept on purpose is set to *Set by hand* in Edit
records, and is left alone from then on. A family that differs from Kew's is listed by
the command and otherwise left to the person. The parts are `collection/review.py`, the
command, and two lines in the list's filter, so that the whole can be taken out again.

## 7. Locations and mapping

*Built: named, nested locations. Nothing about coordinates or the map is built. Capturing a
plant's position from a phone was built and taken out again on 2026-12-11 (§10,
*Positions*), and neither plants nor locations have coordinate fields. What follows about GPS points and the
map is the plan as first written, kept for the record.*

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

**Known catch:** phone browsers only give GPS access to pages served over HTTPS. The site at
talisia.org has it. Testing from a phone against the Mac would need a local HTTPS setup; on
the Mac itself, `localhost` works without one.

## 8. CSV import and export

*Built: every plant downloads as CSV from the Utilities page (until 2026-12-19 the plant
list had the link, and the file followed its search and filters; see *One top bar, and a
Utilities page* in §10), and
`manage.py import_csv` imports a spreadsheet into an empty collection, in place of the one
there (`--replace`) or beside it (`--add`), with a dry run. The
points below are the fuller design; §10 lists what is still missing.*

- **Export:** any list view (plants, accessions, taxa, locations, events) downloads as CSV,
  UTF-8, with the UUID and accession number in every row.
- **Import:** upload a CSV, map its columns to Talisia fields, see a dry-run preview with
  row-by-row errors, then confirm. Unmapped columns go into `extra`.
- **Re-import updates rather than duplicates:** rows are matched on UUID, then accession
  number, then legacy number. This allows export → edit in Excel → re-import.
- **First import** is a one-off script fitted to the existing spreadsheet, then generalised.
- **A second spreadsheet beside the first** (built, §10): `--add` imports a file as the
  plants of one subcollection and leaves the plants already there alone.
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
| `Notes` | 23% | Plant `notes`, verbatim; see below | Mixes several kinds of information |
| `Status` | 12% | Plant `status` and `location` | Mixes condition and place: `alive`, `alive (@Place)`, a bare place name, `donated`; blank on 605 rows, and blank means alive. A bare place name is not understood: the plant comes in alive with a warning, and the text is kept in `extra` |

**Batches become accessions.** Rows with the same name, date and source are one acquisition.
Grouping them turns 684 rows into 602 accessions; 121 plants sit in 39 multi-plant
accessions, the largest with 15. The dry run lists these groupings for review; a real run
applies them, unless `--no-batches` turns them all down.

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
| Orchid grex / abbreviated genus | ~26 | `Blc. Tainan Gold` | No backbone match expected; `check_names` marks it *No match found*, and a person sets it to *Set by hand* |
| Infraspecific | 6 | `Cattleya maxima var. coerulea` | Match including rank |
| `sp.`, `cf.`, `aff.`, `(?)` | ~6 | `Coryanthes bruchmuelleri(?)` | `cf.`, `aff.` and `(?)` move to Accession `id_qualifier`. `sp.` stays in the name, as the start of its cultivar part (§4) |
| Trailing codes | ~15 | `NFS`, `PP`, `RG`, `X sib`, `type` | Left in the name; tidied by hand |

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
| `Loc` (or `Location`) | Plant `location` | A greenhouse room code. Each code becomes a Location of kind `room`, unless `--place CODE=LOCATION` says where that code's plants are; finer positions inside a room come later as child locations |
| `Serial` | Dropped | A helper column that exists only so Excel can sort; Talisia sorts accession numbers itself |
| `Accession` | Plant `legacy_number` | Plain serials and `2019-31` style numbers may be mixed in one column |
| `Conservation Status`, `Listed By` | Taxon `conservation_claimed` | Kept as what the file says, not taken as the status; the name is looked up like any other (§10) |
| `California` | Taxon `california_native` | Whether the plant is native to California. The word `endemic` also sets `california_endemic` |
| *(no `Status` column)* | Plant `status` | Every imported plant is `alive`, consistent with blank meaning alive |

What this layout requires of the import:

- **Encoding differs between files.** One export may be UTF-8 with a byte-order mark and the
  next Mac Roman. Detecting the encoding per file is necessary, not a nicety.
- **Serials that look like years.** A plain serial such as `1994` is a serial number, not a
  year, and can sit in the same column as `2019-31` style numbers. Legacy numbers are
  therefore stored exactly as written and never interpreted; new-format numbers are assigned
  separately.
- **Legacy numbers sort naturally** (not built: no list sorts by old number). `2019-31` sorts before `2019-142` and `999` before `1994`
  by comparing the numeric parts, which is what a `Serial` column works around.
- **Vocabulary drift.** Group may be `Eudicots` in one file and `Eudicot` in another. The
  import maps variants onto the one list held in the Family table.
- **Sparse rows.** Older records may have only a location, number, name, family and group.
  Nothing in the model may be required beyond a name and a location.
- **Names that need a person.** Informal names, misspellings and cultivars sitting in the
  common-name column will not match a backbone automatically. The matching step therefore
  needs a **review queue** (not built as a screen: §6 says what there is instead): unmatched names listed with the closest suggestions, resolved one
  name at a time, with every plant of that name updated together.
- **Batches without dates.** Rows with consecutive serials, the same name and the same
  location, but no date or source, are probably one acquisition. Batch detection uses this as
  a second signal. The dry run lists these groupings too.

Collection data files are working inputs, not part of the project, and are excluded from
version control.

## 9. Technology

| Part | Choice | Why |
|---|---|---|
| Language | Python 3.12 or newer | In use: 3.13 on the Mac, 3.14 on the server |
| Framework | Django 5.2 (the current LTS release) | Models, migrations, logins and an admin interface out of the box |
| Database | SQLite | One file, no server, ample for this scale; Django can move to PostgreSQL later without rewriting |
| Staff interface | Talisia's own pages for the daily jobs; Django's admin, as *Edit records*, for everything else | The admin came first, as the fastest path to usable data entry; the pages followed where it was awkward |
| Pages | Server-rendered Django templates, laid out for phones first | No separate front-end build; a few lines of script where they help |
| Name lookup | A separate SQLite file built from Kew's checklist | Rebuilt at will; never mixed with the collection's own data |
| Photos | Pillow; files in a folder beside the database | Reduced on arrival, so storage stays small |
| AI service | Anthropic's API, optional; OpenAI's can be chosen instead (2026-12-12) | Reads label photos, looks up conservation status and proofreads descriptions. The only outside service used while Talisia runs; none of the three is offered unless a key is set |
| Maps | Leaflet + OpenStreetMap (planned) | Free, no account, no GIS server |
| Labels and QR codes | CSV export only | Brother P-touch software lays out the label and draws the QR code |
| API | Not built | It was to come with the Swift app, which is set aside (2026-12-13) |

**Running locally:** one command (`python manage.py runserver`), data in a single
`talisia.sqlite3` file. `manage.py backup_database` saves a safe copy of it.

**Online:** the same code runs at talisia.org on a small Linode server (Ubuntu 26.04) behind
Caddy (automatic HTTPS) with gunicorn; WhiteNoise serves the stylesheets. SQLite remains a
reasonable choice there at this scale, with a nightly copy made by `manage.py
backup_database`. Settings that differ between the Mac and the server are a few lines in
`talisia.env`. The steps are in `DEPLOY.md`; `deploy/update.sh` brings the server up to date.

**No phone app.** Until 2026-12-13 the plan was a native Swift app talking to a JSON API:
a thin online client to scan a QR code, show the plant, record a check and take a photo.
All of that is done by the web pages in the phone's browser, and the app is set aside
(§10). UUID keys keep the option of an app, or of offline support, open without
committing to it.

## 10. Phases

| Phase | Delivers | State |
|---|---|---|
| 0 | This document; spreadsheet column mapping | Done |
| 1 | Django project, core models, admin, import of the existing spreadsheet, search and lists, CSV export, value report | Built |
| 2 | Name checking against Kew's World Checklist of Vascular Plants | Built. The link from a synonym to its accepted name is not |
| 3 | Label CSV export for P-touch, mobile plant page, inventory check workflow | Built |
| 4 | Outdoor map, GPS capture and adding outdoor plants from the phone | Not built. Position capture was built and taken out again on 2026-12-11; adding plants from the phone is the ordinary Add plant screen |
| 5 | Public plant pages and catalogue, photos, hosting at talisia.org | Photos and hosting done early; the public plant page is built, and since 2026-12-21 a public index of the plants. A catalogue with search and pictures is not |
| 6 | Swift iPhone app | Set aside on 2026-12-13 for the foreseeable future; see *Principles, who it is for, and no phone app* |

Phases 1 to 3 are in use at talisia.org, where plants are entered through Add plant, and
a part brought in from a spreadsheet is being found by the First inventory. The notes below record each piece as it was built; a summary of
what is still missing closes the section.

### Phase 1 as built (2026-12-02)

Done: the eight tables, the editing screens, CSV import with dry run, the plant list with
search, filters and CSV export, the plant page, the value report, Worker and Manager groups,
and automated tests. How to run it is in `USING.md`.

Differences from the design above, to be picked up later:

- **Change history is not yet recorded.** `django-simple-history` was left out while the
  tables are still changing shape; add it before several people start editing.
- **Re-import does not update.** Importing into a database that already holds plants is
  refused unless the collection is cleared first. Matching rows to existing plants comes
  with the general import screen. (Since 2026-12-08 `--add` puts a second spreadsheet
  beside the plants already there: *Subcollections and transfers*.)
- **Import is a command, not a screen.** Column mapping is automatic from the known headers;
  there is no upload page or manual mapping yet.
- **Batch review is the dry run.** The proposed groupings are listed by the dry run and
  accepted or rejected as a whole (`--no-batches`), not one by one.
- **Notes are not parsed.** They are imported verbatim, as designed. `received_as`,
  `parentage` and `propagated_from` exist but start empty.
- **`rank` and `author`** exist on Taxon but are filled only by name checking (phase 2).
  (As it turned out, name checking fills `author`, and nothing fills `rank`.)

### Phase 2 as built (2026-12-03)

- **Name lookup** against the Kew checklist, as described in §6.
- **Add plant**, one screen. Type a name and choose *Check name*; the form appears with
  author, family, group and native range filled in, all editable. Saving creates the
  family, the name, the source, the accession and as many plants as were asked for.
- **Names already in the collection** are reused, and gaps in them (an imported name with
  no author, say) are filled from Kew the next time a plant of that name is added.
- **Divisions and cuttings** are added from the parent plant's page and join its accession
  (now *Add plants to this accession*; see the refinements below). Seed-grown plants go
  through Add plant and get an accession of their own.
- **Label photos.** Add plant can start from a photo of a nursery tag or pot label. The
  photo is shrunk in the browser, sent to Anthropic's Claude (`claude-opus-5-5`) and read
  into a few fields: name, common name, family, native range, source, price, date and old
  number. The name goes through the Kew check like a typed one; the label's family and range
  are used only where the check found none. The old number is stored on the plant, and if a
  plant with that number is already recorded the page points to it. The person reviews
  everything before saving.
  The photo is not stored. This is the one feature that depends on an outside service at
  the moment of use; it needs an API key in `talisia.env`, costs about a cent a label, and
  is not offered when no key is set. (No longer the one: the same service has looked up
  conservation status since 2026-12-06 and proofread descriptions since 2026-12-20, and
  since 2026-12-12 it can be OpenAI's GPT. See *A choice of AI service*.)

Not built: the review screen for names already in the collection (§6), and the
`accepted_taxon` link from a synonym to its accepted name. (The review came on 2026-12-08,
as a command and two filters with no screen: §6. The link is still not built.)

### Phase 3 as built (2026-12-03)

Built ahead of phase 2, because checking and labelling are needed day to day and name
matching can run at any time afterwards.

- **Checking one plant.** The plant page, reached by scanning the QR code or finding the
  plant by number, has large buttons: *Here*, *Not found*, *It is somewhere else* (which
  moves it) and *It has died*. Each writes a `check` event and updates the plant. (Taken
  off the plant's page on 2026-12-20: see *One page for a plant*.)
- **Walking a location.** The Check page lists locations with how many plants have been
  checked since a chosen date. Opening one lists its plants with *Here* and *Not found*
  buttons on every row, and can show only those still to do.
- **No undo button.** A wrong tap is corrected by checking again: a plant marked dead and
  then marked *Here* is alive again, and both checks stay in its history. (Since
  2026-12-20 no page marks a plant dead in a check, and a location's list holds living
  plants only. A plant recorded as dead is brought back with the Status box on Edit, or,
  while it lasts, by the First inventory.)
- **Following up.** The plant list can be filtered to plants not found at their last
  check, or never checked.
- **Labels.** The Labels page makes a file for the plants that need a label, everywhere or
  in one location, and marks them as exported that day. Each day's export can be
  downloaded again or undone. Any filtered plant list can also be downloaded as a label
  file without marking anything. (That was taken out on 2026-12-19: see *One top bar, and
  a Utilities page*. Since 2026-12-14 each making is a file of its own, not each day: see
  *A label file for each making*.)
- **Permissions.** Recording a check needs permission to add events; labels need
  permission to change plants. The Worker group has both.
- **Repeated presses.** The same answer for a plant on the same day, with no note, is
  recorded once; pressing *Here* three times leaves one entry in its history.
- **New locations** are typed where they are needed: on the Check page, in Add plant, and
  when moving a plant during a check. `Greenhouse > Bench 3` creates a place inside
  another. The Check page lists every location, with or without plants. (Since 2026-12-20
  no plant is moved during a check; a new location is typed on Edit instead.)

Not built: a deliberate *move* outside an inventory check still goes through the editing
screens and leaves no event; the walk-through reloads the page after each tap. (Since
2026-12-05 a new location saved on Edit writes a `moved` event: *Editing, the front page
and colours as built*.)

### Add plant refinements as built (2026-12-04)

- **More plants for an accession.** *Add plants to this accession* on a plant's page adds
  plants to the accession it belongs to, taking the next letters. The form asks whether
  they arrived with the others and were found or counted later, or are divisions or
  cuttings of this plant; only the second records a parent. In the editing screens, a
  row added with *Add another Plant* becomes a plant even when nothing is typed in it.
- **An old number for each plant.** Where several plants are added at once, old numbers
  are given with commas between and go to the plants in order.
- **Names with no species.** A word that stands in for a species (`sp.`, `species`,
  `spec`, `spp.`, `hybrid`, `hybrids`, `unknown`, `unidentified`, `indet.`) ends the Latin part of a name, so `Medinilla sp.
  'Gregori Hambali'` has `Medinilla` as its Latin part and the rest after it. When only
  the genus is found in the checklist and the name says more than the genus, as also for
  `Hoya 'Mathilde'`, the family and group are filled in, the name's status is *Genus
  matched, no species given*, and author and native range are left blank rather than
  taken from the genus. "species" is written `sp.`. Names recorded before this were split
  again by a migration.
- **The location carries over.** Add plant offers the location of the plant this person
  added last, for two hours, with a line saying where it came from. It is remembered in
  the login session, so it is per person and per device. Saving without a location shows
  a reminder pointing to *It is somewhere else*. (That panel was taken out on
  2026-12-20, with the check on a plant's page: *One page for a plant*. The reminder now
  points to *This plant* on Edit.)
- **Photos in the form.** Pictures chosen in Add plant are reduced in the browser and
  saved with the plant when the form is saved; with several plants they go on the first.

### Number format as built (2026-12-04)

Numbers changed from `2026-42A` to `LR2026-42/A`, for the reasons in §5. Existing plants
were rewritten once, by a migration, keeping year, serial and letter; that rewrite is not
recorded as a renumbering because no label carried the old form. `manage.py set_prefix LR`
gives a prefix to a collection that was entered before it had one.

### Photos and login protection as built (2026-12-04)

Photos were planned for phase 5 and brought forward; public display of them still waits
for the public pages. (It came two days later: *The public plant page*.)

- **Adding.** *Add photos* on a plant's page takes pictures from the camera, the photo
  library or files, several at a time (at most twelve). Each is made smaller in the browser, then on the
  server turned upright, reduced to at most 2000 pixels on its longer side and saved as a
  JPEG of roughly half a megabyte, with a 480-pixel copy for the plant page.
- **What is kept.** The date the picture was taken, read from the file or told by the
  browser; otherwise the day it was added. Nothing else the camera wrote is kept, in
  particular not where the picture was taken.
- **Where.** Files are in the data folder under `photos/plants/<plant>/`, beside the
  database, and one row per photo is in the database. The nightly database copy does not
  include the files; whatever backs up the server's disk does. (Since 2026-12-16 a backup
  saved from the Mac holds the database and the photos in one file: *Saving a backup and
  restoring it*.)
- **Public unless marked private.** Pictures are handed out by Talisia itself. A plant's
  public page shows its photos (see *The public plant page* below); one ticked as private
  is given only to people who are logged in.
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

### Smaller changes (2026-12-04)

- **Label file.** Family, date acquired, source, location and old number were added to the
  columns, and the number's column was named `plant_number` (§5). A label layout has been
  made in P-touch against this file, so the column names are now fixed.
- **Loans removed.** The *on loan* status, the borrower and return date, and the *loaned*
  and *returned* event kinds are gone. The migration turns a plant on loan back to alive
  with a note of who had it, and turns loan events into notes, so nothing recorded is lost.
- **The Extra box.** Saving a record in the editing screens with its `extra` box emptied
  failed with a server error. An empty box now means nothing, and the box is shown only
  for records that have something in it.
- **Finding gaps.** The plant list filters on what a plant lacks: location, value, date
  acquired, source, family, common name, native range or photo. Only people who may see
  values are offered the value filter.
- **The QR address** accepts a code in capitals or with a slash on the end. A code that
  belongs to no plant here gets a page that shows the code and says why that happens,
  most often a label printed from another copy of the collection, with a box to find
  the plant by its number instead. Other missing pages get a plain "does not exist" page.
- **Phones.** The header is two lines on a narrow screen, with the current page marked.
  The second line holds the pages used on foot (Plants, Add plant, Check); the pages
  used at a desk open as a list from *More*, which is marked when one of them is the
  current page (2026-12-08; before that Conservation was left off a phone altogether).
  Form fields use text large enough that iPhones do not zoom in, and date fields stay
  inside their box. The pages are checked in the iOS simulator as they are built.

### Editing, the front page and colours as built (2026-12-05)

- **One screen to edit a plant.** A plant's details live in three records, and each had
  its own editing screen. *Edit* on a plant's page now shows all three together: the
  name, the acquisition and the plant itself, with one Save. (Since 2026-12-20 Edit is
  the plant's one page, with the plant's own boxes first: *One page for a plant* and *The
  plant's own boxes first on Edit*.) Each part says who else it
  belongs to ("shared by the 5 plants called…", "shared with LR2024-6/B"), because a
  change to a name or an acquisition is a change for every plant that has it.
  - *A changed name* is looked up before it is saved, in the same way as on Add plant, so
    that the details saved with it are its own. Saving then moves the accession to the
    new name rather than renaming the old one for everybody. When other accessions have
    the old name, the page asks which is meant: this plant was misidentified (only this
    accession), or the old name was a mistake (all of them). A name left with no plants
    is removed. The plants' labels are marked as needing printing again.
  - *Check name* on a name as it stands fills the gaps in its details from Kew.
  - *A move or a change of status* made here adds a line to the plant's history, so
    moving a plant no longer needs an inventory check to leave a trace.
  - A blank box clears what was there. Values are shown only to those who may see them.
    The editing screens remain for the rarely needed fields.
- **Filling gaps from the list.** A filtered list had a box in each row for the missing
  detail, with one Save for the page. It served for the first pass through the
  collection and was then removed; see *The list made plainer* below.
- **The front page.** The bare domain shows a photo of *Talisia princeps*, the name and a
  tag line: "Every plant named, numbered and accounted for" since 2026-12-08, in place of
  "Living plant collection management for teaching and research". It never redirects, so
  a visitor is not shown the login screen unasked. Until 2026-12-12 it linked nowhere
  within Talisia and people who work in the collection had to bookmark `/collection/`;
  since then a small *Log in* leads there (see *A way in from the front page* below).
  Its other link is from the version to the code on GitHub (2026-12-10), added when the
  repository was made public. The address is written in the template, since there is
  one Talisia and one repository. Where git gives no version there is no link either. Since
  2026-12-21 a third link, *Browse the collection*, leads to the public index.
  The leaf sits beside the name, as it does at the top of the other pages. What the
  picture shows is said in small words along the picture's bottom edge, as its caption.
  Under the tag line the page gives the version, the day of the latest change and
  whose work it is (2026-12-08). The version is what `git describe` says: the latest
  version tag, and how far the code has come since. The commit tagged `v0.1` reads
  "0.1"; three commits later it reads "0.1-3-g18a916a", ending in the short name of the
  latest commit. So a new version is made by tagging a commit (`git tag -a v0.2 -m
  "Talisia 0.2"`, then `git push origin v0.2`) and nothing in the code holds the number.
  The day is asked of git the same way. Both follow each update without anyone's help,
  and either is left out if git cannot say. The update script fetches tags for this.
  For search engines and for the card shown when the address is pasted into a message,
  the page gives a one-sentence description, its one address (the first of
  `TALISIA_HOSTS`), and a picture cut from the photo for the purpose,
  `talisia-princeps-card.jpg` (2026-12-09). It says only what is so, and has no keyword list, which nothing reads. It said nothing
  about open source while the code was private; the code has been public since
  2026-12-10, and the page still makes no such claim in words, only the link above.
- **Colours.** The editing screens and the login page use the green of the plant pages
  and the pink of the leaf in place of Django's blue and gold. The small icons are
  recoloured copies kept in `collection/static/collection/admin-icons/` and put in
  place by `admin.css`; they need a look when Django is upgraded. Since 2026-12-12 these
  screens follow the plant pages in more than colour; see *One look for every page* below.

### Keeping one's place, and dates (2026-12-06)

- **Back to the list.** Working through a filtered list (say, plants with no value) used
  to mean searching again after every edit. Editing a plant reached from a list now
  returns to the same list on saving or cancelling, filters and page included. A
  plant's own page also leads back to the list it was reached from; the list last
  looked at is remembered for the login session.
- **The date acquired is never guessed.** Add plant used to start with today's date in
  the box, which was saved unless someone cleared it, and then looked like a known date.
  It now starts blank, so a plant whose date is not known can be found under
  *Missing… → No date acquired* and given its real date later. The number still takes the
  current year when no date is given (§5).
- **Dates saved before that change** were found with a filter for plants whose date
  acquired was the very day their record was made, and put right or blanked. With that
  done the filter was removed.
- **The date acquired is typed** (2026-12-08), month/day/year as on the labels:
  10/29/2020. The browser's own calendar was dropped for this one box, on Add plant and
  Edit. Many plants are entered years after they arrived, and on an iPhone the calendar
  hides the days once the year is changed, until its heading is tapped again; it also
  fills in today's date as soon as the box is touched. A phone shows its number keys and
  the page puts the slashes in. The date a photo was taken and the date on the Check
  page are recent dates, and still use the calendar.
- **An unlikely date is asked about.** A typed year is easy to get wrong, and the year
  sets the plant's number. Saving a date in the future, or one before 2000, first asks
  "Save it anyway?". It is a question and not a rule, since a plant may well date from
  1987, and it is asked by the page, so it is not asked where scripts are off. A date
  that was already in the box when the page opened is not asked about again.

### The list made plainer (2026-12-06)

With the first pass through the collection done, the list lost what that pass needed.

- **No boxes in the rows, and no Edit link.** On a list filtered by *Missing…*, a plant's
  number opens the Edit page, and saving or cancelling there returns to the list. On
  any other list, and on the list of plants with no photo (photos are added on a
  plant's page), the number opens the plant's page as before. Someone who may not edit
  plants always gets the plant's page. This may change again as the collection is used.
  (It did: since 2026-12-17 the number opens the Edit page on every list but the one of
  plants with no photo, and since 2026-12-20 on that one too. See *The list opens the
  Edit page* and *One page for a plant*, below.)
- **A summary.** Beside the number of plants the list gives the number of accessions
  and of families among them. Both follow the filters; a plant whose name has no
  family adds nothing to the count of families.

### The public plant page (2026-12-06)

Built before the first real labels were printed, so that a visitor who scans one is shown
the plant and not the login screen.

- **Who sees what.** `/p/<uuid>` takes someone who is logged in to the plant's working page,
  as before. Anyone else gets a public page: the scientific name with its author, the
  common name, the family, where the plant is native and its number. *Public page* on a
  plant's working page shows staff the same thing.
- **Never shown:** the value, the source, the location, notes, history, photo captions, or
  anything about the other plants of the accession. The page has no login link and does
  not lead to the working pages, like the front page. It asks search engines not to
  list it. (The front page has had a small *Log in* since 2026-12-12; a plant's public page
  still has none. Since 2026-12-21 the page does say where a living plant is: *The public
  index, and locations in public*.)
- **Pictures.** A plant's photos are shown, at most twelve. The newest is shown large; the
  others are a row of small pictures under it, and tapping one shows it large in its
  place. A photo is public unless it is ticked as *Private* on its own page. Photos added
  before this page existed had all been recorded as not public, because nothing used the
  setting; a migration made them public. The public address of a picture works only for
  a public photo of a plant on public view, and browsers keep their copy for a day at
  most.
- **Hiding.** (Since 2026-12-21 a place can be hidden too, with every plant in it: *The
  public index, and locations in public*.) Unticking *is public* on a plant, or on a name for every plant of that name,
  in the editing screens takes it off public view. A hidden plant and a code that belongs
  to no plant get the same page, which says only that there is nothing to show.
- **A plant no longer in the collection** keeps its page, with a line saying so, because
  its label may still be out there.

### Long names on labels (2026-12-06)

The label is four inches long with one line for the name, and about 32 characters fit on
it (35, as printing showed on 2026-12-10, and 36 from 2026-12-23: see *From 32 to 35* and *From 35 to 36* below). (The first figure used was 27; at that length roughly one name in five in a collection
with many cultivars was too long.)

- **A rule was tried and dropped.** Leaving off the cultivar and then reducing the genus
  to an initial made nearly every name fit, but printed 27 different irises as *Iris ×
  germanica*, and no other order of steps suited every kind of name. What to leave out
  depends on the plant, so a person decides.
- **A name for labels.** Each name can have a shorter one for labels, at most as long as
  fits. Add plant and Edit ask for it when the name is too long, counting the characters
  as it is typed. It belongs to the name, so it is given once for every plant of that
  name. Changing it marks those plants' labels as needing printing again.
- **What is said beside the box** (2026-12-17). The request used to read *This name is 39
  characters*, beside a box that was empty, and stayed there in orange after a short
  enough name had been typed. It now says which name it means: *the scientific name
  above*, or *this name for labels* when that is the one too long. While what is in the
  box fits, the request and any refusal from the last save go away, and a green line with
  a tick says that it fits and how many characters it has. The words and the tick say it
  as well as the colour. Emptying the box, or typing too much, brings the request back.
  It is the page's own script that does this; what a save accepts is unchanged.
- **The label file** has a `label_name` column: the shorter name where one was given,
  otherwise the whole name, with any doubt (`cf.`, `?`) after it. `scientific_name`,
  `botanical_name` and `cultivar` always hold the name in full. The column was added at
  the end, so a layout made earlier still finds the others.
- **What counts as too long** is the name as it would be printed: the name for labels if
  there is one, otherwise the whole name, and after it any doubt about the identification.
  So a name that fits can still be too long on the one plant whose label adds `(cf.)`.
- **The last check is when a file is made.** On the Labels page, plants whose name would
  not fit are left out of the file and stay on the list of plants needing a label; the
  page says how many, and a tick lets them through on purpose. (Until 2026-12-19 the plant
  list had *Label file for these*, which made no file if any name was too long: it showed
  the list again, saying how many, with a link to them and another to make the file
  anyway. That link is gone; see *One top bar, and a Utilities page*.)
- **Finding the ones still to do.** *Missing… → Name too long for a label* on the plant
  list, where a plant's number opens Edit and saving returns to the list. The plant's own
  page says so too.
- Nothing is cut by the system. The number of characters is `TALISIA_LABEL_NAME_LENGTH`,
  36 unless set (32 until 2026-12-10, 35 until 2026-12-23). Only the name is checked; a
  long common name is not.
- **From 32 to 35** (2026-12-10). Printing showed that the label holds 35 characters of
  a name, and the built-in number was raised. Names of 33 to 35 characters had by then
  been given a shorter name for labels that they no longer needed. `manage.py
  fit_label_names` is for that, and for any later raising of the number: where the
  whole name now fits, for every accession of it and with any doubt printed after it,
  the name for labels is emptied and each plant of the name that has had a label made
  goes back among those needing one, so that its next label carries the whole name.
  Plants that have left the collection are not relabelled. A name still too long keeps
  its name for labels and its labels. It reports only, unless `--save` is given.
- It is a command and not a step of the update because the number can be set in
  `talisia.env`, and was on the server: an automatic step would have run against the
  old 32, done nothing, and never run again. The command says which number it is
  going by.
- **From 35 to 36** (2026-12-23). Labels printed since showed that 36 characters fit
  just as well, so the built-in number was raised by one. Nothing else changed: a
  server whose `talisia.env` sets the number keeps its own until that line is changed
  or removed, and `fit_label_names` finds the names of exactly 36 characters that were
  given a shorter one in the meantime.

### Descriptions and conservation status (2026-12-06)

- **Description.** An accession has a `description`: a short paragraph for visitors,
  written by staff on Edit or Add plant. Every plant of the accession shows it on its
  public page. The accession's `notes` stay private.
- **Conservation status is looked up by Claude.** No single list says whether a species is
  endangered, and the Kew checklist does not. Claude is asked, with web search, for the
  most serious current listing: the IUCN Red List first, then the US Endangered Species
  Act, then a national or state list. CITES appendices are about trade and are not
  reported as a status. It answers with the status, the authority, the page that says so
  and a sentence for staff. (By GPT instead where `TALISIA_AI_SERVICE` says so, since
  2026-12-12.)
- **Saved without review, corrected by hand.** The answer is saved as found and shown
  publicly; that was chosen over asking a person to confirm each one. So the source page
  and the note are kept beside it, and the status and authority can be changed on the Edit
  page. A status set by a person, or imported from a spreadsheet, counts as looked up and
  is never replaced. (Two later changes. Since 2026-12-08 a status in an imported
  spreadsheet is kept only as what the file says, and the name is looked up. Since
  2026-12-19 *Look up again* on the Conservation page replaces a status, one set by hand
  included.)
- **When.** Once per name: in the background when a name new to the collection is saved
  (a thread of the web server, so nobody waits; if it is interrupted the name simply
  stays unlooked-up), from the Conservation page a few at a time, or with the
  `look_up_conservation` command for everything. A cultivar takes the listing of its
  species without another lookup. Hybrids and names without a species are marked as
  looked up with nothing asked. A failed lookup leaves the name to be tried again.
- **Shown** on the public page under the name, with the authority, only when the status
  is a special one: red when its words include *endangered* or *extinct*, or when it is
  a California Rare Plant Rank of 1A, 1B.1 or 1B.2 (2026-12-08); yellow for any other
  (threatened, vulnerable, rare, another rank). *Least Concern*, *Not Evaluated* and the
  like are recorded and not shown. The colour goes by the words, because every authority
  has its own categories.
- **The Conservation page** (staff) lists the names with a special status and their
  plants, links each to its source, and counts the names still to look up.
- **Cost and care.** A lookup takes about fifteen seconds to a minute and a few cents of
  API credit. Tests never call the service. The answer is an AI's reading of web pages:
  it can be wrong or out of date, which is why the source is kept.
- **Plant numbers** in lists are set on the left, like the names they are, not on the
  right like amounts.
- **Label files** (2026-12-07). The Labels page offers the latest file and the one before
  it, no more; older ones had no use. (Which files are offered changed on 2026-12-14: see
  *A label file for each making*. The one name stays.) A plant keeps the date its label
  was exported either way. Every file is downloaded as `talisia-labels.csv`, without a date, so that a
  P-touch layout linked to that name needs no change for a new file.
  Where `TALISIA_LABEL_FILE_FOLDER` names a folder, the file asked for last is also saved
  there, so that it can be fetched with `scp` straight into the folder the layout reads.
- **The plant list's columns** (2026-12-07) are number, name, family, location and date
  acquired, which the list can be sorted by. The old number and the status were dropped
  as columns: the old number still finds a plant in the search box, and a plant that is
  not alive says so beside its name when such plants are listed.

### A login deleted by accident, and what was changed (2026-12-07)

On 7 December the administrator's own login was deleted from the live collection. The
nightly backups and the server's request log showed how: on a plant's page in Edit
records, each line of the history had a box for choosing who made it, and Django puts a
red cross beside every such box. The cross does not clear the box or remove the line; it
deletes the record chosen in it, here the login, after one small question. No data was
lost: the history lines stayed, without the name. What was changed:

- **No cross beside any box.** In every editing screen and every table of rows, the cross
  is gone; the pencil and the plus stay. A record is deleted from its own page, or from
  its list.
- **Who made a history line is not editable.** It is shown, and a line added in Edit
  records is marked as made by the person adding it.
- **Logins are protected.** Edit records refuses to delete the login in use, by any
  route, and refuses to delete the last active administrator.
- **Backups reach further back.** Thirty nightly copies are kept, not fourteen, and the
  copy the update script makes goes in a folder of its own with the last ten. During a
  week of many updates the fourteen copies had come to cover only three days.

What made the cause findable is worth keeping: copies of the database that can be compared
with one another, and a request log with the time and address of every change.

### Positions (built 2026-12-07, taken out 2026-12-11)

For four days Talisia kept where each plant was, as a phone found it: on a phone where
someone had tapped *Record positions*, marking a plant *Here*, moving it or adding it sent
the phone's latitude, longitude and how far out they might be, and the plant kept the most
exact fix. The plant's page showed it to staff with a link to a map, the CSV download had
it, and *Missing… → No position* found the plants not yet done.

It was taken out on 2026-12-11 because positions were not being used. Recording stopped
and the coordinates were removed from the database:

- **No page asks a phone where it is.** The script, the *Record positions* line on the
  check pages and on Add plant, the *Position* line on a plant's page, the *Map position*
  part of Edit records, the *No position* filter and the three position columns of the CSV
  download are gone. A form sent from a page that was loaded before the change may still
  carry a position; it is ignored and the check is recorded as usual.
- **The plant's fields are removed**, not left empty: `latitude`, `longitude`,
  `gps_accuracy_m` and `position_recorded` (migration `0023_no_positions`). The positions
  recorded in those four days are deleted from the database by that migration. They remain
  only in backups made before it ran, until those are cleared out.
- **A location's own `latitude` and `longitude` are removed too**, by the same migration.
  They were meant as a centre point for plants with no point of their own, were never
  part of the recording, and no page ever filled them in or read them.
- A plant is found by its named location (§7). A map, if one is wanted later, starts
  again from here.

### Subcollections and transfers (2026-12-08)

The collection is kept in two parts that belong to different owners, and plants pass
between them often, in both directions. Each part needs letters of its own on its labels.

- **The idea.** A subcollection is a name and its letters. A plant belongs to one, and its
  letters start the plant's number. Everything after the letters is the plant's for good:
  `LR2024-12/A` passed to the other part is `GH2024-12/A`, and passed back is
  `LR2024-12/A` again. An earlier plan gave a transferred plant a new accession and a new
  number each time; that was dropped, because it left the question of which year the new
  number should take and what a plant should be called when it came back.
- **One run of numbers.** For that to work a year and serial must mean one accession in
  the whole collection, so every part draws from the same run: `LR2026-17`, then
  `GH2026-18`. Each part's own numbers therefore have gaps, which costs nothing. The
  database enforces it, and a number once given is not given again under other letters.
- **The accession keeps its own letters**, those of the part its plants were first entered
  in, so `LR2024-12` can have the plants `LR2024-12/A` and `GH2024-12/B`. Searching for
  the accession's number finds all of them.
- **A transfer** is made on the plant's page. It changes the letters, can move the plant
  to a new location in the same step, can take other plants of the accession with it, and
  writes one line in the history: from where to where, the number before and after, and
  who did it. The plant goes back on the list of plants needing a label, since the number
  is printed there; its QR code is its UUID and goes on working. The old number still
  finds the plant. A mistaken transfer is undone by transferring the plant back.
- **Everyone sees every part.** The plant list can be narrowed to one, its CSV says which
  part each plant is in, the value report has a table by subcollection, and Add plant
  asks which part a new plant is for, starting from the one chosen last. (The CSV has
  been downloaded from Utilities since 2026-12-19, always of every plant.)
- **Labels are made a part at a time**, because each part has labels of its own colour.
  The Labels page is about one subcollection or about all of them, and remembers which;
  two parts' labels made on the same day are two files (and since 2026-12-14, so are two
  makings for one part). Within a part, labels can be made
  for one location, or for the plants that have no location yet.
- **Nothing shows until there are two.** A collection with one subcollection is not asked
  about parts anywhere. The second is added under *Edit records → Subcollections*; its
  letters cannot be changed there once it has plants.
- **Bringing in the second part's spreadsheet.** `import_csv --add --subcollection GH`
  adds a file's plants beside those already there, all or nothing, after a dry run. An old
  number that names a year keeps its year, and its serial too if that is free; if the
  serial is taken the plant gets the next free number in that year, and the report lists
  each such change. A plain old number takes the year of the acquisition date, or of a
  date that is only a year, or else the year given with `--year`. `--place CODE=LOCATION`
  says where the plants with each location code of the file are. Plants nobody has named
  are never grouped into one accession. A name already in the collection is shared, and
  only its blanks are filled.
- **A year for plants that have none** (2026-12-09). Left without `--year`, an import
  numbers undated plants in the year it is run, which says nothing about them: 510
  accessions of the second spreadsheet carried the year of their import. `set_year YEAR
  --subcollection LETTERS` moves such accessions to a year chosen for them, from the
  next free number in it and in their old order. It touches only an imported accession
  with no date acquired whose year is not that of its old number or of a year standing
  alone in the spreadsheet's date column. Like `set_prefix` it is for setting up: it
  rewrites numbers without recording a renumbering, reports first and changes nothing
  without `--save`, and leaves out an accession with a label already made.
- **Native and endemic.** A name can be marked as native to California, and now also as
  endemic (native there and nowhere else); the spreadsheet's word "endemic" sets both.
  Either is shown on the plant's public page, and nothing is said of a plant that is not
  native or not known to be. Set under *Edit records → Taxa*.
- **A status from a spreadsheet is a claim, not the status.** The second spreadsheet had
  a conservation column, and its values were at first taken as they stood. They are no
  longer: what a file says is kept beside the name (`conservation_claimed`), the name
  waits to be looked up like any other, and nothing unchecked reaches a public page.
  Those names are looked up before the rest; a status found wrong is corrected on the
  Edit page as before. For a few days the Conservation page set the two side by side;
  once the first spreadsheet's names had been checked the table was taken away again, and
  what a file said stays on the name's record under *Edit records → Taxa*. On the staff
  pages a status is a solid red or yellow mark, by the same rule as the public page's red
  and yellow, because as text colours on a light page the two were too alike to tell
  apart. The update takes back the statuses already taken
  from the spreadsheet, which it can tell by their form: "Endangered (IUCN Red List)" in
  the one box and nothing else recorded. The plant list's CSV gained a *Listed By* column.
- **The update** that brought this in puts every plant in a subcollection made from the
  letters its number already had, and changes no number.
- Not built: limiting a login to one part, and transferring a whole filtered list at once.

### Looking up many names at once (2026-12-08)

With a second spreadsheet's names waiting, 25 at a press was too few. The Conservation
page now takes up to 100. A batch goes one name at a time in the background and waits 30
seconds after one search before the next, so that hours of searching ask little of the
sites being read; a name that needs no search (a hybrid, a cultivar of a species already
looked up) costs no wait. Only one batch runs at a time on a computer, whichever of the
site's processes or a terminal started it: the page says when one is running and offers
no button until it is done. Restarting the site ends a batch, and the names not reached
are simply still waiting. `look_up_conservation` has the same pause, as `--pause`.

**Short answers.** Some lookups explained the category at length, and the text was cut
off at the field's 100 characters: "1B.2 (Rare, Threatened or Endangered in California
and Elsewhere; Moderately threatened in Californi". The lookup is now asked for the
category alone and the list's short name ("1B.2", "California Rare Plant Rank"), with
any explaining left to the note. Should an answer still run past 40 characters, an
explanation in brackets is left off it whole. The update that brought this in applied
the same rule once to what was already saved, and changed nothing else about a name.
The lookup is also asked to answer in English, translating a category or a list's name
that the authority gives in another language, since one answer came back in Spanish.
(Since 2026-12-19 it is asked for more than that: see *Plain English for a status and who
lists it*, below.)

### The public pages checked for accessibility (2026-12-08)

The pages a visitor sees without logging in (the front page, a plant's page, the pages
for a label or an address that leads nowhere) were checked against WCAG 2.1 level AA, the
standard the ADA rule for public institutions names. They pass on what matters most:
every image has alternative text, all text has enough contrast in light and dark, the
photos can be gone through from the keyboard, nothing scrolls sideways on a narrow
screen, and zooming is not blocked. No screen reader was run.

- **Fixed:** each public page now marks its main part, with the link home in a header
  and the footer after it, so a screen reader can go straight to the plant. (The footer
  held only the tag line, and was taken out later the same day: the tag line is for the
  front page.)
- **Fixed, and not about accessibility:** a mistyped address showed a visitor the staff
  "not found" page, whose links led to the login. A visitor now gets a public page that
  leads only to the front page; someone logged in still gets the way back to the list.
- **Left for later, by choice,** to keep Talisia simple: a description of its own for
  each photo (every photo's text is "Photo of" and the name); saying aloud which photo
  is showing when another is chosen; a bolder outline on whatever has the keyboard's
  attention; and tying the front page's caption to its photo. (The last was done the
  same day after all: the picture and its words are a figure and its caption.)

### The first inventory, by old number (2026-12-09, temporary)

The plants that came in from the second spreadsheet carry tags with their old numbers,
and nobody knew which were still alive. Printing a label for each would have made
hundreds for plants long gone. So, for this one pass through the greenhouses:

- **Start.** The spreadsheet's plants came in as alive, on its word alone. The status
  of every plant of the subcollection that has never been checked is set to *Unknown*.
  Such a plant is not counted as in the collection: it is out of the plant list unless
  asked for, out of the value report's total, and never given a label. Pressing the
  button again later touches only plants still alive and never checked, so it cannot
  undo the work below.
- **Walk.** *Check → First inventory* on a phone: choose the place once, type the number
  off a tag, press Found. The plant becomes alive and is recorded as present there (put
  there if it had no place, moved there if it was down as somewhere else). Being alive
  with no label made, it is among the plants that need one. The number keys stay up for
  the next tag.
- **Digits are enough.** A phone's number keys have no hyphen, so 2019142 finds
  2019-142. An old number on several plants asks which; one on none says so.
- **Undo** on any of the last 30 entries puts the plant back exactly as it was and takes
  the line out of its history.
- **A job for the plant** can be written in the box under the plant just found; it goes
  on the To do list (see *To do* below). The count of plants found sits below the
  entries, so that this box is near the number box and clear of the phone's own controls.

**Tags from an earlier list, and names (2026-12-10).** Some plants carry a tag from a
list that Talisia was never given: they came from a private collection, whose own list
recorded when each was acquired, from whom and for how much, and they were then written
into the second spreadsheet under a new number and without those details. Such a tag
has letters before its number. Three things were decided:

- **The earlier list is a file beside the database, not records.** A spreadsheet named
  `old-numbers-` and the tags' letters (`old-numbers-AB.csv` for AB1, AB2 …), in the data
  folder, with the columns of a spreadsheet that could be imported and the bare number
  in its number column. It is read as it stands and read again when it changes. Bringing
  its rows in as plants would have made a second record of plants already here under
  another number; a table for it would have been machinery to take out again.
- **A number with letters is looked for more widely.** First on the plants of the part
  being counted, as before. Then on the plants of every other part, since a tag with
  letters is not this part's own numbering; digits alone are never another part's. Then
  in the list. A number found only there shows what the list says and asks which plant
  of that name (same first two words) it is, since the plant is probably recorded here
  under some other number. Choosing one records it as found in the usual way.
- **The list's details are offered, never written.** A plant matched to a list row gets
  a link that opens *Edit* with the list's date, source and price in the plant's blanks,
  to be checked and saved there; what is already recorded is left alone. The list's
  number becomes the plant's old number if it has none, and otherwise goes in its notes.
  If no plant of that name is here, it is added from the row (since 2026-12-16 at one
  press; see below). Writing the details of a plant already here straight from the inventory page was turned down for now: a changed
  acquisition year can change a plant's number, which is better seen on *Edit*, and Undo
  would have had to take all of it back. Undo does not take back what *Edit* saved.
- **A name typed in the box opens *Add a plant*** for that name, in the place and the
  part of the collection being walked. Anything with no digit and three letters or more
  is taken for a name.
- The number keys have no letters, so an **abc** button beside the box changes the keys
  to letters and back. The number keys stay the ones the page opens with.
- **Left out at first, added the next day:** offering the list's details for a plant
  found by its *other* number, on the strength of the name alone. See below.

**The list is also looked in by name (2026-12-11).** After a day of use the name alone
turned out to be worth offering: a plant of a species that is on the earlier list is
almost always the plant of that row, and its tag usually carries only the later number.

- **A plant found by its own number is offered the rows of its species**, when its date,
  source or value is missing. Each row is shown with what it says and a link that opens
  *Edit* filled in from it, as before. It stays an offer: some plants were here before
  the list began, and the walker is the one who can tell. About a third of the plants of
  the larger part get such an offer.
- **A name typed to add a plant is asked about first** when the list has rows of its
  species: add it as one of those rows, at one press, or add it without. A
  name the list does not have opens *Add a plant* at once, as before.
- **Same species means the same first two words**, and when no row has them, the species
  spelled nearest, if it is only a letter or two off: the two lists were typed by hand
  and disagree in about fifteen names, and a name typed on a phone is often a letter
  out. The row's own name is always shown, so a wrong near-match can be seen and passed
  over. A genus by itself is not looked for. When rows have the whole name, cultivar and
  all, only those are offered; at most six are shown.
- **A row is offered until a plant carries its number**, as its old number or in the
  note *Also carried the old number …* that filling in from a row leaves. That is the
  only record of a row having been used, and it needed nothing new to keep.

**Added from the list at one press (2026-12-16).** Opening *Add a plant* for every tag on
the list broke the walk, so a row is now added without leaving the page.

- **One press adds the plant** with everything the row says, its notes included, in the
  place and the part being walked, and records it as found there. It goes through the same
  form as *Add a plant*, so the name is checked against Kew and nothing is recorded
  differently. A row that form would refuse opens it instead.
- **The name is taken as the list has it.** When Kew calls it a synonym or does not know
  it (about one row in seven), the entry says so and the plant is added all the same. It
  can be put right with *Edit* on the entry, or later from the plant list's *Name is a
  synonym* and *Name not found at Kew*.
- **Undo deletes the plant**, with its accession, and its name if that was new. Once it has
  a photo, a label, another check or a second plant in its accession, it is kept, and the
  entry says so.
- **The question of which plant it is still comes first**, since adding is now so easy.
  It offers plants of the name in the part being walked, spelled a letter or two off or not,
  and ahead of them any of the name acquired on the same day in any part. A row chosen by
  name asks it only when there is one of the same day.
- A plant already here still takes a row's details through *Edit*, as before.

**A photo of the plant just added (2026-12-18).** A plant added at one press has no
photo, and the way to give it one led off the page: *Edit*, then the plant's own page,
then back.

- **Its entry has *Take a photo*,** under the box for its job, for as long as it is the
  latest entry. Only for a plant this page added, and only for someone who may add
  photos. A plant that was found keeps the entry it had: it may well have photos
  already, and every found plant would otherwise carry one more button.
- **The button opens the camera,** not the choice of camera, library or files that the
  plant's own page gives: the person is standing at the plant. It takes one photo; a
  second press takes another.
- **The photo is sent as soon as it is taken,** made smaller in the browser first, and
  the page is not left. It is saved by the same code as a photo added on the plant's
  page, in the name of whoever took it. The entry then says how many photos have been
  added, or why one could not be used.
- **Undo then keeps the plant,** as it has since one press could add one: a plant with a
  photo is not deleted by Undo, and the entry says so.
- A plant added by typing its name goes through *Add a plant*, whose form already has
  *Add photos of the plant*, so nothing was changed there.

It is meant to be taken out when the first inventory is done. The parts are
`collection/first_inventory.py`, its two templates, the address `check/first/`, the link
on the Check page, the lines marked TEMPORARY in `views.py` (`edit_plant`, `add_plant`),
`add_plant.html` and `_name_found.html`, and `FirstInventoryTests`. The *Unknown* status
is not part of it and stays: plants never found keep it until someone decides what
became of them.

### Plants added twice (2026-12-16)

The same plant was now and then entered twice: the same name, date, source and place, one
number after the other. The times showed why. The two were made seconds apart, the first
without its photo: *Add to the collection* had been pressed again while a photo was on its
way. The second press cut the first sending short, and the server saved a plant from the
part that had arrived, which is everything but the photo.

- **The form is sent once,** however often its button is pressed. The button says *Adding…*
  meanwhile. It works again after a minute, in case the sending was stopped.
- **Shown early.** When the name checked on *Add a plant* is already here, its five latest
  plants are listed with their date, source and place, and not only counted.
- **Asked about on saving.** Nothing is saved at first when a plant of the same name, in any
  part of the collection, has the same date acquired or the same old number; or when neither
  has a date or an old number and the other was added within the last day. The page shows the
  plant it may be, and the button becomes *Add it as another plant*. It asks once.
- **Not on the name alone.** The same plant is often bought again. Tried on the 110 plants
  entered by hand so far, the name alone would mostly have stopped real second purchases,
  while the same name and date found the three that look to have been entered twice.
- **A plant saved from a sending cut short** some other way, as when the signal drops, is
  found by the same question when the form is sent again. The check and the saving are one
  step, so two sent together cannot both pass it.
- **It asks and never refuses**, and nothing is merged or removed by it. Photos chosen on
  the form have to be chosen again after the question, as a browser does not give them back;
  the page says so.
- **Left out:** a search for pairs already in the collection (since 2026-12-19 that is
  *Spring cleaning*, below), and the same question on *Add plants to this accession*, where
  more plants of the same name and date are the point.

### Deleting a plant, and records nothing uses (2026-12-16)

- **Delete is at the foot of *Edit*,** and opens a page that asks first. Until now it was only
  in Edit records, and left the plant's accession behind with nothing in it. It is not among
  the links at the top of a plant's page, which are many already on a phone and are for
  everyday use. (Since 2026-12-22 it is reached from *Remove or merge*, which is among
  those links; see *Remove or merge, on a plant's page* below.)
- **The page says what goes and what stays:** the photos, history, notes and job that are
  deleted with the plant, and the other plants of its name, so that of two the right one is
  deleted. If a label was made it says to throw it away, since a deleted number can be given
  again.
- **The accession goes with its last plant.** One left empty by a *move* is still kept, since
  a move can be undone by moving back and a deletion cannot.
- **It is for mistakes only.** A plant that died or was given away is kept, with its status
  changed; the page says so. That is how a plant leaves the collection.
- **Managers only,** by the rights to delete a plant and an accession. Who deleted what is
  listed in Edit records, as for anything deleted there.
- **Records nothing uses** are found with a filter, *By use: Not in use*, on the lists of
  accessions, sources, names, families and locations in Edit records, and deleted there with
  *Delete selected*, which asks first. There were five such records when this was made, so a
  page of its own, or removing them automatically, was not worth having. An empty place or a
  source with notes may also be wanted, which only a person can tell. (Since 2026-12-19
  accessions, names and sources with no plants are also listed on *Spring cleaning*, below.
  The filter stays, and is still the way for families and locations.)

### To do (2026-12-09)

Walking the collection turns up jobs: weeds in a pot, dead branches, a plant that wants
repotting. At first the people who do them worked from a shared document, and Talisia only
gathered the jobs. Since 2026-12-15 jobs are ticked off in Talisia (*The checklist*, below).

- **One line on a plant.** *To do* on a plant's page, and since 2026-12-17 on its Edit
  page (the only place since 2026-12-20, when Edit became the plant's page, until Add
  plant got the box too on 2026-12-21: see below), holds a job
  for that plant, as one line of text. It has no date and no owner; saving it empty takes it away. It is not part
  of the plant's history.
- **The To do list** (*To do* in the top bar) shows the jobs by place, and by plant
  number within each place, as `number (name): job`. *Copy the list* puts it on the
  clipboard with its headings and italics, to be pasted into the document.
- **Names as on the labels (2026-12-16).** Here, in what is copied and on the checklist, a
  plant has the name its label has: the shorter name for labels where there is one, and
  any doubt about the identification. Whoever does the job is looking for that label. A
  shortened name is not in italics, because which part of it is Latin is not recorded.
- **The copied links (2026-12-15).** The list was first copied without its links. They
  are now kept, because the document is a checklist for student workers and a link helps
  them find the plant. Each plant's number links to the address on its label
  (`/p/<uuid>`), not to the working page the same number opens in Talisia: someone logged
  in is taken on to the working page, and anyone else gets the public page rather than
  the login screen. The plain lines, for pasting without formatting, have no links. The
  tick boxes are made in the document, by turning its bullets into a checklist: no
  documented way was found to have Google Docs make them from what is pasted.
- **Clearing.** *Clear these* wipes the jobs the page showed, after asking. A job
  written or reworded since the page was opened stays. Cleared jobs are kept nowhere.
  Clearing needs a permission of its own, which managers
  have and workers do not, so workers can write jobs but not wipe the list.
- While the first inventory lasts, the plant just found there has a box for its job.
- **Written as the plant is added (2026-12-21).** Add plant has the same *To do* box.
  A new plant often arrives with a job (repot it, stake it, find it a place), and that
  job could only be written after the plant was added, on the Edit page that opens next:
  a scroll to the box and a second Save. Now it is saved with the plant.
  - *With several plants, each gets the job,* as each gets the notes, and the box says
    so. Photos go on the first plant because a picture is of one plant; a job such as
    repotting is wanted for every plant that arrived. Each is then ticked off by itself.
  - *It stands between description and notes,* full width, so that To do and notes are
    together as on Edit, and the boxes above them are where they were on 2026-12-13
    (*A fresh look at the interface*). Putting it among the boxes filled in on the spot,
    after the old number, was considered: a job is seen standing at the plant, but it
    would have moved date acquired and acquired from, filled in for most plants, a line
    further down for a box that most plants leave empty.
  - *The box says who can read the job,* as the one on Edit does, when the checklist has
    an address for people without a login. The two boxes are one field (`TodoField`) and
    take their words from one place (`todo_help`), so they cannot come to differ.
  - Anyone who may add a plant may write its job there. *Add plants to this accession*
    has no such box: it was not asked for, and the plant's page opens after it.

#### The checklist (2026-12-15)

The list as a page for phones, where a tap crosses a job out. It replaces copying the list
into a document and clearing it by hand. Every job given to the students is about a
particular plant, so nothing the document held is lost.

- **Without a login, for now.** For at least two months the people doing the work have no
  logins. They are given an address with a long random part, `/todo/<secret>/`, as a
  document is shared with anyone who has the link. The secret is `TALISIA_TODO_LINK` in
  `talisia.env`: changing it shuts out the old address, and without it there is no such
  page. The To do list shows the address to managers, to hand out.
- **With a login** the same page is at `/collection/todo/checklist/`, for those who may
  change plants. When the students have logins, only the shared address need go.
- **What a stranger with the address could do** is read the list, and tick or untick jobs.
  They cannot write, reword or wipe one. Ticks are therefore not limited in number.
- **Locations are shown, and a value never is.** Public pages did not then say where a
  plant is; since 2026-12-21 they do (*The public index, and locations in public*).
  This one has to, being arranged by place, and that was judged acceptable because the
  greenhouse is in a very secure place. The page is handed only the place, number, name,
  job and whether it is done, not the plant itself, so a value, source, note or history
  cannot be shown by a slip in the template; a test checks it. The words of a job are
  shown as written, and the box they are typed in says who can read them.
- **A plant hidden from the public** is listed, because its job still wants doing, but
  without a link, since its public page says there is nothing to show. So is a plant in
  a hidden place (2026-12-21), and the place is still named here: whoever does the job
  has to find it.
- **Done is a moment on the plant** (`todo_done`), the first time the job was ticked. Two
  people ticking one job leave it ticked. A tick for a job reworded or cleared since the
  page was opened does nothing, and the page says so. Rewording a job makes it one to do.
- **Clearing the done ones.** Finished jobs move to *Done* on the To do list, with when
  each was ticked, and *Clear the … done* wipes those and no others. One unticked since the
  page was opened stays. Ticking never wipes a job, so a false tick can be seen and undone.
- **Poor signal.** Each tick is sent by itself, without opening the page afresh, and the
  page says so when one did not get through. Without scripts a tick is an ordinary form.

Not done, on purpose: names of who did a job, until there are logins; notes or new jobs
from the checklist; a limit on ticks. *Copy the list* and *Clear these* stay as a way back
to the document until the checklist has proved itself.

### Photos from visitors (2026-12-11, temporary)

For a few weeks the people helping with the collection are to add photos without each
being given a login. They scan a plant's label, which opens its public page, and that
page now has *Add a photo of this plant*. Logins for each of them were turned down for
now as more to look after than the weeks are worth.

The address on a label is not a secret. It is printed on the label and nowhere else, and
search engines are asked not to list it, but once someone has it (a photo of a label, a
shared link, a browser's history) it works from anywhere with no label in hand. So what
arrives this way is treated as coming from a stranger, and each decision below is the
smallest one that holds up under that:

- **A visitor's photo waits.** It is saved as private, so it is on the plant's working
  page at once and not on the public page until someone logged in has looked at it and
  unticked *Private*. Showing it at once was turned down: the public page is the one
  place a stranger's picture could be put in front of other visitors under the
  collection's name. One line in `visitor_photos.py` (`SHOWN_AT_ONCE`) changes this.
- **Recorded as added by "visitor"**, a login made for the purpose that nobody can log
  in with: no password, and marked inactive. "Added by nobody" could not be used to tell
  such photos apart, because most photos from the first days have nobody recorded; a
  new field on Photo would have needed a migration to add and another to take out.
- **Found and dealt with in one place.** The plant list says how many are waiting, to
  anyone who may edit photos, and links to *Edit records → Photos* narrowed to them.
  That list shows each photo small, and several can be ticked and made public, or
  ticked and deleted (managers only, as before). Until 2026-12-18 the *is public* box
  was in the list itself, with one Save for all; see "Going through photos on a phone".
  Afterwards, all of them, accepted or not, are *Photos → added by visitor*.
  A visitor's photo that is kept but left private goes on being counted as waiting.
- **Only pictures, of a usual kind and size.** JPEG, PNG and WebP, at most 15 megabytes
  and 60 megapixels each, checked before the file is opened in full. Whatever arrives is
  then saved afresh by the same code as any other photo (upright, 2000 pixels at most, a
  small copy), so nothing is ever stored or handed out as it arrived, and nothing the
  camera wrote in the file is kept, in particular not where the picture was taken. The
  page also makes the picture small in the browser before sending, as the working pages
  do, so on most phones the place never leaves the phone.
- **Only so many.** Five in one go, ten for one plant in a day, three hundred in all in
  a day (about 170 megabytes at the very most), counted from the photos themselves so
  that nothing new is kept. Past that the page asks the visitor to try again tomorrow.
  The limits are not per person: the visitor's internet address is not recorded.
- **Only where the public page is.** A hidden plant, or a code that belongs to none,
  takes no photos. Nor does a plant that has died or left the collection (2026-12-20):
  its page says it is gone, and does not show the form. The form carries the usual token against being sent from another
  site, which sets one cookie on the public page that it did not set before.
- **A visitor can add and nothing else:** cannot see what is waiting, cannot caption,
  replace or remove a photo, and still sees no link to the login or the working pages.
- **Within reach of anyone since 2026-12-21.** The public index links to every living
  plant's page, so the form no longer needs a label's address. Nothing here was changed
  for that: each decision above was already made for a stranger.
- **Switching it off.** `TALISIA_VISITOR_PHOTOS=off` in `talisia.env` and a restart
  takes the form off every public page and makes its address answer "not found".
  Without the line it is on, so that the update that brings it switches it on.

Not done, on purpose: asking for a name or a caption, a code word shared with the
helpers (it would be on a whiteboard within a day, and the label is already the thing
one must have seen), limits per visitor, and a page of our own for looking through what
came in.

It is meant to be taken out when the helpers have logins or the photographing is done.
The parts are `collection/visitor_photos.py`, `_visitor_photo.html`, the address
`p/<code>/photos/add` in `config/urls.py`, `VISITOR_PHOTOS` in `config/settings.py` with
its lines in `deploy/talisia.env.example` and `DEPLOY.md`, the lines marked TEMPORARY in
`views.py` (`plant_by_qr`, `plant_list`), `public_plant.html`, `plant_list.html`,
`admin.py` (`PhotoAdmin`) and `tests.py` (`PublicPageTests`), `VisitorPhotoTests`, the
paragraph in `USING.md`, and this section. In `PhotoAdmin` only the *added by* choice is
temporary: the list's layout and its actions for ticked photos are for all photos, and
stay. The photos stay; the "visitor" login can be deleted afterwards, which
leaves its photos with nobody recorded.

### A date nobody has a record of (2026-12-11)

The inventory turned up plants that have been here for years with no record of when they
came and nobody left to ask. A blank date had meant two things, "not filled in yet" and
"there is nothing to fill in", and *Missing… → No date acquired* could not tell them
apart, so such plants would have stayed on that list for good.

- **A tick box on the accession**, *There is no record of the date*, under the date on
  Edit and in the editing screens. The date stays blank. A ticked plant is off the list
  of plants with no date acquired, its page says *no record of the date* where a blank
  one says *date unknown* (since 2026-12-20 only on the page of someone who may not edit:
  Edit shows the tick box itself), and the first inventory no longer offers it an earlier
  list's rows on account of its date.
- **A date that turns up is the record:** saving a date clears the tick. Unticking with
  no date puts the plant back on the list.
- **Turned down: a made-up date** such as the first day of 1900. It looks like a date
  everywhere a date is shown, sorted or downloaded; the date acquired is never guessed
  (see above); and while numbers may still change, a date in another year would move the
  plant's number. **Also turned down: a word in the notes** that the list would look for, which
  breaks the first time it is worded differently, and **dates known only roughly**
  ("before 2014"), which is the fuller answer and far more to build; what is known
  roughly goes in the notes.
- It is a new field, which is usually turned down. No field already there could say
  that something is known to be unknown.
- The CSV download and the label file still show a blank for such a plant. Add plant
  does not have the box; a plant is added first and marked on Edit.
- **A source nobody knows** needed nothing: a source named *Unknown* takes a plant off
  *No source*.

### One look for every page (2026-12-12)

The login page and the editing screens (*Edit records*) are Django's own. They had been
given Talisia's green, but as Django uses colour: a solid green band across the top with
the name in pink, green bars over every list, grey shading, small capitals, Django's own
type. Beside the plant pages they looked like another site.

- **They now use the plant pages' look:** the off-white page with white panels, the same
  type and sizes of heading, the leaf and the name in dark letters on a white strip at
  the top, column names small and grey, plain headings where the green bars were, the
  same green buttons with the same corners, and the same red for what went wrong. The login page is one white panel with the leaf, the name and a green
  button. The small recoloured icons stay as they were.
- **It is done in one stylesheet,** `collection/static/collection/admin.css`, and nothing
  of Django's layout is changed, so an upgrade of Django cannot break a screen, only
  return a detail to Django's look. The plant pages' nine colours are written out there
  under the same names as in `collection/base.html`, and handed on to Django under the
  names its stylesheets use. They are in two places: a colour changed in one has to be
  changed in the other. `admin/base_site.html` loads the stylesheet after all of
  Django's, so that its rules win.
- **Light or dark follows the device,** as on the plant pages. Django's button for
  choosing one or the other on these screens alone is gone, with the script behind it:
  with it the two halves of Talisia could disagree.
- **Left as it was: the links at the top of the editing screens** (*View site*, *Change
  password*, *Log out*, after the name of whoever is logged in). The plant pages' own
  menu is not repeated there. It would be one more thing to keep in step, and *Change
  password* has no other home. (Changed on 2026-12-19, when both objections were met:
  see *One top bar, and a Utilities page*.)

### Labels wait for a date acquired (2026-12-12)

A label prints the date acquired. A plant whose date is still to be filled in would get a
label that has to be printed again when the date arrives, and during the inventory there
are many such plants for a while.

(On 2026-12-20 the author gave what the label in use prints: the name, the common name,
the number and the QR code. The date acquired is not among them. The rule stays, by
his decision the same day, and the reason is the number, which the label does print:
the year in it comes from the date acquired, so while numbers may change (§5) a date
filled in later can give the plant a new number, and its label would be printed twice,
which is waste. The Labels page and `USING.md` now give that reason. The rule is to be
looked at again once every plant is in Talisia, with a good date wherever one can be
had.)

- **Making a label file on the Labels page leaves these plants out,** and they stay on
  the list of plants needing a label until they have a date. The page says how many
  there are and links to *Missing… → No date acquired*. A tick box, *Include the N with
  no date acquired*, lets them through. It is the rule already used for a name too long
  for a label, and works the same way.
- **A plant marked as having no record of the date is not held back.** Its date is not
  going to change, so its label, with the date blank, is as good as it will get. This is
  the same line that *No date acquired* draws (see *A date nobody has a record of*).
- **Not checked: *Label file for these* on the plant list.** That file is for exactly the
  plants shown and changes nothing about who needs a label; a file cannot leave plants
  out and say so, and stopping to ask, as is done for long names, seemed more than the
  need. (The link was removed on 2026-12-19.)
- **Not built: marking a label as needing printing again when a date is filled in.** A
  date in another year can change the plant's number, which does that already; a date in
  the same year does not. Holding the label back until there is a date makes it
  unnecessary for the plants this is about.

### Merging sources and accessions (2026-12-12)

Two records sometimes turn out to be one: a source typed two ways (*Andy's Orchids* and
*Andy' Orchids*), or plants entered as separate accessions that arrived together. Putting
them right by hand meant opening every accession of the misspelt source, and for
accessions was not possible at all once numbers are locked.

- **Where.** *Merge selected* in the *Action* box of the Sources and Accessions lists in
  Edit records: two or more are ticked, and a page shows them side by side and asks which
  to keep. The one that most hangs on (accessions of a source, plants of an accession) is
  offered. It is rare work for a desk, so it has no page of its own among the plant
  pages. The rules are in `collection/merging.py`, apart from the screens.
- **Nothing recorded is thrown away.** The record kept stands as it is; what it leaves
  blank is taken from the others, and notes are joined. Where both say something
  different, the one kept wins, which is why the page shows them before asking.
- **Sources.** The accessions of the others become the kept source's own, and the others
  are removed.
- **Accessions.** The one kept keeps its number and its plants keep theirs, labels and
  all. The plants of the others take its number with the next free letters, in the order
  they had. That is a change of number, so the usual things follow: the old number still
  finds the plant, it needs a new label, and a *Renumbered* line in its history says
  which accession was merged into which and by whom. Each plant stays in its own
  subcollection, with that one's letters. The accessions left empty are removed. Their
  numbers are not given out again, since the plants remember them.
- **Merging is allowed when numbers are otherwise locked.** Like a transfer between
  subcollections it is a deliberate act with its own page, not a slip in an editing
  screen. And merging never renumbers the accession kept, even while
  `TALISIA_NUMBERS_MAY_CHANGE` is set and the date it gains is in another year.
- **Not filled from the others: the doubt about the name** (`cf.`, `?`). A blank there
  says there is no doubt.
- **Accessions with different names are refused.** The plants of an accession share one
  name. If they are the same plant under two names, the name is corrected first, on Edit,
  which already knows how to move an accession to another name.
- **Managers only.** Merging removes records, and a Worker never deletes, so it takes the
  right to delete as well as to change.
- **It cannot be undone,** and the page says so. Splitting an accession again would mean
  knowing which plants came from where; the history lines say it, for doing by hand
  (since 2026-12-14 with *Move to another accession*, below).
- **Not built: merging names, families or locations.** A changed name is handled on Edit;
  the others have not been asked for. (Since 2026-12-19 *Spring cleaning*, below, lists
  names spelled nearly alike and sends each pair to Edit.)
- The list of sources now shows how many accessions each has, which is what tells a stray
  spelling from the real one.

### What came from a source (2026-12-12)

There was no way from a source to what came from it, short of searching the accessions
for its name.

- **A source's page in Edit records lists its accessions:** number, name, date acquired
  and plants. The accession's number opens it in Edit records, and a plant's number opens
  the plant's own page (Edit, since 2026-12-20), since that is where one usually wants to
  go next. A plant that
  is not alive has its status after it in brackets, so that a source whose plants have
  all died does not look like a living one. The list is only to read: nothing is edited
  there.
- **It is on the source's own page** because that was where it was looked for, and it
  needed no new page or filter. A source with a few hundred accessions makes a long page,
  which is accepted.
- **Not built: a search by source on the plant list.** The search box there looks at
  numbers, names, families and ranges, not sources. The Accessions list in Edit records
  already finds accessions by the name of their source.

### A way in from the front page, and the name as the way back (2026-12-12)

- **The front page has a small *Log in*,** under the version and the author's name, in
  the same small grey letters. It leads to the plant list, which sends anyone not logged
  in to the login screen and brings them back afterwards; someone already logged in
  lands on the plant list at once. (Since 2026-12-21 the link leads to
  `/collection/login/`, which does the same; the plant list's own address now shows a
  visitor the public index.)
- **Why the login screen is no longer kept out of sight.** It had been reachable only by
  knowing the address, on the thought that this spared it attention. It spared little:
  the address follows from `/collection/`, the code is public, and scanners try such
  addresses whether or not anything links to them. What protects the logins is the limit
  on wrong passwords and good passwords, and a link changes neither. Against that,
  people who work in the collection had no way in from the address they remember.
- **A link, not a button.** The front page is the public face and most who see it do not
  work in the collection. Search engines are told not to follow the link, and the login
  screen already tells them not to list it.
- **The front page is still the same for everyone** and still never redirects. It does
  not look at who is asking, so the link reads *Log in* even for someone who is.
- **Known and left: a login name can be kept waiting by a stranger** who sends five wrong
  passwords for it every quarter of an hour. That was so before the link. A login name
  that is not simply a first name is the cheap defence.
- **The name *Talisia* at the top of a page leads to the plant list for anyone logged
  in,** wherever they are. It already did on the plant pages. In Edit records it led to
  the first page of Edit records, and on a public plant page (which someone logged in
  opens with *Public page* on a plant's page) to the front page; from either there was no quick way
  back to work. The first page of Edit records is still one step away, under *Home* in
  the line below the name. For a visitor the name leads to the front page, as before,
  and on the login screen it now does too.

### Description cards, and italics in descriptions (2026-12-12)

- **A card for each described accession.** The collection has long had laminated index
  cards standing beside some plants, kept as Word files. Their text is now the
  accession's description, and Talisia prints the card: the common name as the heading,
  the botanical name in italics, a special conservation status with its authority, the
  description, and the accession number in small type at the foot. The number is there
  so that a card can be matched to its plants; the place is not on the card, since a
  card is public and places are not. A name with no common name is headed by its
  botanical name.
- **The card says what the public page says,** from the same fields, so the two cannot
  drift apart. Only a special status is printed, as on the public page.
- **In colour.** The cards are printed on a colour printer. The heading is the green of
  the public page's heading. The status is white on red for anything endangered or
  extinct, and dark on yellow for any other special status, the same rule and the same
  solid shapes as on a plant's page; as coloured letters the two are hard to tell apart,
  and yellow letters cannot be read on white card. Browsers leave background colours
  out of a printout unless told otherwise, so the page tells them to keep these.
- **Italics are the only markup.** `*Asterisks*` around a botanical name set it in
  italics, and a blank line starts a new paragraph. Full Markdown was considered and
  turned down: italics are all the cards ever needed, a whole syntax would mean a
  library and a description that can go wrong in ways nobody expects, and whatever is
  allowed has to be drawn the same on the public page and on the card. An asterisk with
  a space beside it, as in `2 * 3`, is left as it is. Everything else in a description
  is shown as typed, never as HTML.
- **A card is a page the browser prints,** not a file Talisia makes. *Cards* shows the
  cards one to a page of 6 by 4 inches, the size of the index cards in use (first
  built as 7 by 5, which was a mistake about the cards), and the browser's print window
  sends them to the printer or, with *Save as PDF*, to a file. A PDF or Word file made on the server was
  considered: either needs another library and its own fonts for letters such as ō and
  ʻ, and a second description of the layout to keep in step with the first. The browser
  already sets type well and already has the fonts. A description too long for its card
  is set in smaller type until it fits; nothing is cut off. That fitting is the one
  thing here that needs JavaScript.
- **Known and left: Safari cuts the top off every card, so cards are printed from
  Chrome or Firefox** (found 2026-12-12, on the first cards printed). The page asks for a page with
  no margins, which is what lets a card fill its paper. Chrome and Firefox place it correctly.
  Safari's print window pushed every card about 0.56 inches up, cutting off the heading
  and leaving the foot blank. WebKit's print path, run outside Safari, does the same
  when the paper has margins of its own: it takes the left and right margins from the
  page but puts the paper's top and bottom margins back, and places the full-height page
  that far up. There, a paper with margins of 0 is placed correctly; in Safari itself it
  was not, so Safari adds something more that could not be seen from here. Nothing was
  found that the page can say to make Safari place it properly, and a guess could only
  be tried on the printer, a card at a time. So the page of cards says *Print from
  Chrome or Firefox*, and so does `USING.md`. Printing the cards on letter paper with crop marks,
  to be cut down, was the alternative offered and was not needed.
- **Which cards need printing** follows the labels' idea, by another means. A label
  records the day it was exported and is put back by hand when something on it changes.
  A card records a mark (a hash) of everything it says: the accession number, both
  names, the qualifier, the special status and the description. A card is due when the
  mark it was printed with is not the mark it would have now. So a change to any of
  those, wherever it is made (the Edit page, the editing screens, a merge, a command),
  brings the card back with nothing having to remember to ask for it, and a change put
  back before printing takes it off the list again.
- **Showing a card is not printing it.** The page of cards has *Mark as printed*, which
  is chosen once the cards have come out of the printer. It sends the marks the page
  showed, and a card changed since the page was opened stays on the list, as on To do.
- **Only an accession with a plant in the collection has a card** on the Cards page; a
  description waits on an accession whose plants are not yet found or are gone, and its
  card can still be shown from the plant's page. Cards are for those who may change
  accessions, as descriptions are.
- **One card for each accession, not each name and not each plant.** An accession of
  twenty plants has one card. Two accessions of one species each get
  a card, the same but for the number. That is what was asked for; where one card
  serves several plants standing together, *Mark as printed* settles the rest with it.
- **Descriptions are copied, not shared.** A description written for a species is put on
  each of its accessions and each copy is then its own: changing one changes nothing on
  the others. A description on the name was considered. It was turned down because some
  texts suit one plant and not its namesakes (a text about a table grape on one vine and
  about a wine grape on another of the same species), and because the field was already
  on the accession.
- **`import_descriptions`** puts descriptions written elsewhere on accessions, from a CSV
  file with the columns `name`, `accession`, `common_name` and `description`. A row with
  a name gives its text to every accession of that name, whatever has become of the
  plants, so a plant found later already has it. A row with an accession number gives it
  to that one alone. A row with a name may also give a common name, which the name then
  takes, so that card and text call the plant the same thing. A description already
  there is left alone unless `--replace` is given. It reports only, unless `--save` is
  given, like the other commands that change many records. It was built for the first
  load from the Word files and stays for the next batch written outside Talisia.

### A choice of AI service (2026-12-12)

Reading a label photo and looking up a conservation status were written for Anthropic's
Claude alone. Someone else running Talisia may have an account with another company, so
the service can now be chosen.

- **One setting.** `TALISIA_AI_SERVICE` in `talisia.env` is `anthropic` or `openai`.
  Without the line it is `anthropic`, so a computer set up before this, the server
  included, goes on as it was with nothing changed. Each service has its own key line,
  `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`, and only the key of the service chosen counts:
  with `openai` chosen and no OpenAI key, neither feature is offered, even if an
  Anthropic key is there. One service does both jobs; choosing one per job was not
  wanted and would be a second setting.
- **Where the code is.** `collection/ai.py` holds the calls, three for each service: show
  it a photo, have it search the web, and, since 2026-12-20, have it answer in a few
  lines, which proofreads a description. It turns each service's errors into one small
  set of
  reasons (`key`, `permission`, `busy`, `slow`, `unreachable`, `other`, `nothing`).
  `label_reader.py` and `conservation.py` keep the instructions, the fields of the answer
  and the words shown to people, and no longer know which service answers. Both services
  get the same instructions and the same fields, so what is saved has the same shape
  whichever is used.
- **Models.** Claude is `claude-opus-5-5`, as before, with its call unchanged. OpenAI is
  `gpt-6.3-astra`, the one its documentation says to start with, through its Responses
  API with its own web search. The model is a constant in `ai.py`, not a setting: it
  changes with the code that calls it.
- **The pages say which.** Add plant says where the photo is sent, and the Conservation
  page who looks a status up, by the name of the service in use.
- **OpenAI's package is not in `requirements.txt`.** It is installed by hand where it is
  used, so the server, which stays with Claude, does not carry it. Choosing `openai`
  without the package stops Talisia at start-up with a message saying what to install.
- **Tests** run as with Anthropic whatever the computer's `talisia.env` says, and with
  its keys blanked, so they cannot call either service. (Before the keys were blanked, a
  new test did make a real OpenAI lookup on a Mac that had a key: the reason for the rule.) The test that uses OpenAI's own error classes is skipped where its
  package is not installed.
- **Google's Gemini: not built.** It was asked about as a possibility. Its API was
  replaced this year (the *Interactions* API), there was no key to try it with, and a
  service that has never once been run would be a guess. It would be one more entry in
  `SERVICES` and two more functions in `ai.py` (three, since 2026-12-20); its errors are named differently from the
  other two, so they would need their own translation there.
- **Tried against OpenAI itself** the same day, on a development Mac, outside the
  database: a made-up label was read correctly in about four seconds, and three lookups
  (*Wollemia nobilis*, *Dudleya stolonifera*, *Hoya kerrii*) each gave a sensible answer
  in six to twelve seconds, the last correctly reporting no listing. Each used one to
  three of its five allowed tool calls, so the limit that suits Claude suits it too.
  What a lookup costs there was not measured; it read ten to twenty thousand tokens each.

### Principles, who it is for, and no phone app (2026-12-13)

Nothing was built. Three things about direction were written down, and one job was named
for later.

- **`PRINCIPLES.md` holds the pillars.** Three, in the author's words: *Phone Forward*
  (made to be easy on a phone and checked there, usable on larger screens), *Small and
  Nimble* (small, readable code, few dependencies, easy to change, able to run on a small
  virtual server) and *Security and Privacy* (good practice against break-ins and loss of
  data; as little personal information kept as possible, and that protected). They are
  what a change is weighed against. The goals in §1 are older and more particular, and
  stay as the working list under them.
- **University greenhouse collections are the main focus,** because that is the kind of
  collection the author knows. Until now the documents said only "small collections".
  This says whose needs decide a question; it takes nothing out, and a small collection
  of another kind can still use Talisia.
- **No Swift phone app for the foreseeable future.** It was phase 6: a native app, with
  a JSON API, once the web system was stable. The reason for setting it aside is how
  easily the web application can be changed, which is worth a great deal while what the
  collection needs is still being found out. The API was only ever for the app, so it is
  set aside with it. Phones are served as the first pillar says: every page is laid out
  for a phone first and checked in the iOS simulator. The app is put off, not ruled out.
- **For later: a fresh look at the interface as a whole,** to see that the pages are not
  becoming cluttered and that the core jobs are well supported. It was taken the same
  day; see *A fresh look at the interface* below.

### A fresh look at the interface (2026-12-13)

The look asked for under *Principles* above was taken the same day. Every page was opened
at phone size in the iOS simulator and at desktop size, and for each core job the taps
and the scrolling from the top bar to the job were counted.

(Since 2026-12-20 those who may edit no longer see a plant's own page: Edit is the
plant's one page, the check is made from a location's list only, and the plant's own
boxes come first on Edit. That overtakes four things below: the check *by QR code*, *Edit
keeps its own order*, the links on a plant's page and the plant's page reordered. See
*One page for a plant* and *The plant's own boxes first on Edit*.)

- **The core jobs,** as the author counts them: finding a plant, adding a plant, the
  inventory check (by QR code or by place), adding photos, making labels, editing a plant
  and filling in what plants lack, to-do jobs, and printing description cards. Labels and
  cards are made at a desk, on a larger screen; the other six are judged on a phone first.
- **What it found.** The pages are not cluttered. Checking, photos, labels and cards
  needed nothing. What stood in the way on a phone was the length of the two forms, Add
  plant and Edit (22 and 23 boxes, more than three screens each, with the button at the
  very end), and a few controls that were small or badly placed.
- **Ten changes were proposed and seven chosen.** They are listed below as they were
  built, each as a commit of its own so that any one can be taken back. Nothing was
  removed: every change is to where a thing is put or how it is shown. Left for later:
  a To do box that wraps a long job, the name as a link beside the number in lists, and
  moving *Count checks made since* to the foot of the Check page.
- **Save stays within reach.** On Add plant and Edit the row with the button (*Add to
  the collection*, *Save*) sticks to the foot of the screen for as long as the form is
  on it (`.savebar` in `base.html`). Before, saving meant scrolling to the end of the
  form: about 2,400 pixels down on a phone. It is the same at every width, since the
  forms are longer than a laptop's screen too. Safari's own toolbar sits below it, not
  over it (checked in the simulator), and while the keyboard is up the row is behind
  the keyboard, where it is out of the way of typing.

- **Edit opens at the box that is lacking.** On a list of plants that lack something
  (*Missing…* on the Plants list) a plant's number already opened Edit, but at the top,
  with the box wanted up to two screens further down. The link now ends with the name of
  that box (`#id_source` for *No source*), so the page opens there, and the box is
  outlined. `EDIT_AT` in `views.py` says which box belongs to which list; *Name is a
  synonym* and *Name not found at Kew* open at the scientific name. Nothing is focused,
  because on a phone that would put the keyboard up before the page had been read.
  With the Save row in reach, a plant on such a list is now a tap, the typing, and a tap.

- **Add plant asks first for what is known on the spot.** The boxes of *This
  acquisition* now come in this order: subcollection, how many plants, location, a new
  location, old number; then date acquired and acquired from; then doubt about the
  name, received as, value, value basis, description and notes. Before, how many and
  where came sixth and seventh, after two boxes that are seldom filled in standing at a
  plant. Subcollection stays first because it decides the number. No box was added or
  taken away, and Edit keeps its own order, since it is laid out by record. (Since
  2026-12-21 a *To do* box stands between description and notes: *To do*, above.)

- **The links on a plant's page have room for a finger.** *Edit*, *Add plants to this
  accession*, *Transfer* and *Public page* were a run of words with dots between, 18
  pixels high, and *Edit*, the way into a core job, was 26 wide. On a phone they now get
  a line of their own under the number, apart from one another, each 44 pixels high.
  With all four they take two lines, which moves the check panel down by about 60
  pixels; *Here* is still on the first screen. At desk width nothing has changed.

- **The plant list's filters fold away on a phone.** The six menus (seven with
  subcollections) took five lines between the search box and the list, on the page that
  is opened most. On a phone they are now behind *Filters*, on one line with Search, and
  the list starts 170 pixels higher. They are out already when a filter is in use
  (`FILTERS` in `views.py`), so nothing in force is ever hidden on arrival, and a folded
  menu is still sent with the form. It works as *More* does in the top bar: a script
  folds them, so without scripts, and at desk width, they all show as before. Choosing
  from a menu still needs Search; a menu that searched by itself was left alone, as a
  change to how the page behaves and not to how it is laid out.

- **The name folds to one line in Add plant when the check has settled it.** After
  Check name, seven boxes that Kew had already filled in stood between the name and the
  first box anyone had to fill in. When the check finds the name as one Kew accepts, and
  the author, family and native range are filled in, *The name* is now a line (the name,
  its author, the family, the common name or *no common name*) with *Show the boxes*.
  The boxes are still in the page and are saved as before. They stay out whenever there
  is something to look at: a synonym, a name Kew does not know or has not placed, a
  genus with no species, a name too long for a label, a form sent back with a mistake,
  and details read from a label or taken from a list of old numbers (the first
  inventory), which are there to be checked. `_name_settled` in `views.py` decides. A
  missing common name does not keep the boxes out, because Kew never supplies one and
  the fold would then never close for a new name; the line says so instead, and
  *Missing… → No common name* finds such plants later. With this and the new order of
  boxes, how many and where are on a phone's first screen after Check name. Edit is not
  folded: there the name's boxes are what one came for.

- **The plant's page, reordered.** Two things moved, and nothing else. *Add photos* is
  now above the pictures and not below them, so it stays in one place, on a phone's
  first screen, however many pictures a plant has; before, each row of pictures pushed it
  further down. And in the list of facts, the subcollection, location, old number and
  acquisition now follow *Where native*, ahead of the lines about the name (the name
  for labels, its standing at Kew, California, conservation). The conservation note can
  run to eight lines on a phone, and where the plant is used to come after it.

### Moving a plant to another accession (2026-12-14)

Plants were sometimes entered as one accession that did not arrive together: several
plants of one name, grouped under one number, that really came at three or four
different times. Merging (above) puts accessions together; there was no way to take one
apart, or to put a single plant where it belongs, short of editing the parts of its
number by hand while numbers may still change.

- **Where.** *Move to another accession* on the plant's page. Its page lists the other
  accessions of the same name, each with its date, source and number of plants, and *A
  new accession*. Tick boxes take other plants of the accession along in the same step,
  as on Transfer, so splitting one accession into four is three moves. There is no page
  for an accession among the plant pages to put it on, and the plant list, searched for
  the name, is the way from one plant to the next.
- **The number** follows the rules merging already had. The plant takes the number of
  the accession it joins with the next free letters; its own subcollection's letters
  stay in front. The old number still finds it, it needs a new label, and a *Renumbered*
  line in its history says from which accession to which and by whom. All of that is
  what any change of number does, so nothing new was needed to keep the old number.
- **What goes and what stays.** The plant's own record goes with it: history, photos,
  location, value, old number, notes, QR code. What an accession says about an arrival
  (date, source, notes and the rest) stays with the accession: neither the one left nor
  the one joined is changed.
- **A new accession starts as a copy** of the one the plants leave, date, source, notes
  and description included, under the next free number of the same year. The page asks
  nothing about it; what differs is corrected afterwards on Edit, and the message after
  the move says so. Asking for the date and source on the move page, and numbering the
  new accession in the year of that date, was offered and turned down: fewer boxes for
  each move, and Edit already has them. The record of its card having been printed is
  not copied, since the card carries the accession's number.
- **A new accession for every plant of the old one is refused,** and a plant alone in
  its accession is not offered one: it would only renumber them.
- **An accession left with no plants is kept,** as it is, and the message says where to
  remove it (Edit records → Accessions). Folding it into the one its plants went to, as
  a merge would, and removing it outright were both offered and turned down: nothing is
  deleted by a move, so a move back finds everything as it was.
- **Undo is moving the plant back,** and it gets its old number again. For that, and
  because the old label may still be on the pot, the letters a plant took away with it
  are not given to another plant of the accession: the next letter is counted from the
  highest ever given there, read from the former numbers that plants keep
  (`Accession.next_position`). Before this the question could not arise, since a plant
  never left an accession that went on existing.
- **Only between accessions of the same name,** as with merging. A plant that has the
  wrong name as well is moved to a new accession and its name corrected there on Edit,
  which changes the name of one accession.
- **Managers only,** by the same rights as merging (to change, and to delete an
  accession), though a move deletes nothing. It is the same kind of correction to the
  records, made by someone who knows how the plants arrived, and using merging's rights
  meant no new permission to set up on the server.
- **Allowed when numbers are otherwise locked,** like a transfer and a merge: a
  deliberate act with its own page.
- **The boxes come before the explanation** on the move page. With the explanation
  first, as on Transfer, the boxes started below a phone's first screen; now the choice,
  the tick boxes and the button are all on it, and each tick box's line is the height
  of a finger. Tried in the iOS simulator and at desk width on a copy of the data.
- The rule is `move_plants` in `collection/merging.py`, beside the merging it undoes.
- **Not built:** moving a whole list of plants at once, a move page reached from Edit
  records, and telling the two accessions of the move in their own notes (offered and
  turned down; the plants' histories say it).

### A label file for each making (2026-12-14)

A plant recorded the day its label was exported, and a label file was the plants of one
day. So labels made later in a day were added to the file already made that day, and
whoever merged that file into P-touch again, not paying attention, printed the earlier
labels a second time. The owner asked for new labels to be a new file, never added to
"today's file".

- **Each press of *Make a label file* makes a file of its own,** holding only the plants
  of that press. A file made earlier the same day is another file and is not touched.
  The copy saved on the server (`TALISIA_LABEL_FILE_FOLDER`) is likewise of the new
  plants only.
- **Told apart by the time it was made, not by its name.** The Labels page lists each
  file with its day, its time and its number of plants, the newest first and marked
  *newest*. Every file still downloads, and is saved on the server, as
  `talisia-labels.csv`: the P-touch layout and the `scp` command go by that one name
  (2026-12-07), and a time in the name would mean pointing the layout at a new file each
  time. A running number was the other way to tell files apart; it would have needed a
  new field, and says less than a time does.
- **No new field.** `label_exported_on` was a date and is now a date and a time, cut to
  the second: the plants of one file share the moment, and that moment is the file. A
  link or form on the page names a file by it, in seconds. Two makings for one part
  within the same second would be one file; nothing guards against it, since it takes two
  people pressing at once.
- **Which files are offered:** every file made today, and the last one made before
  today. The rule had been the latest file and the one before it, when a file was a day.
  Kept as two files, a third making before printing would have pushed the first off the
  page, with its plants marked as labelled and only to be put back one by one; a day's
  single file used to cover that. Each file can be downloaded again or undone, and Undo
  puts back only that file's plants.
- **Files from before the change stay as they were.** The update turns each recorded day
  into the start of that day, here (migration `0026`), so a day's plants are still one
  file. Such a file shows its day and no time, and leaves the page as newer ones are
  made. No plant's record of having a label changes and nothing needs printing again.
- A plant's page still says only the day its label was exported.
- **Not built:** saying on the page which location a file was made for (it is not
  recorded, and the time and the number of plants were thought enough), and a time in
  the file's name.

### Saving a backup and restoring it (2026-12-16)

An auditor asked for an easy way to keep a local backup of the database and the photos,
and to restore one on the server. Bringing both to the Mac existed, in
`deploy/pull_from_server.sh`, but it was made for trying things out: it replaced the Mac's
database and threw the file it had fetched away. Nothing put a backup back on the server.
The instructions for a first database, followed on a running server, could have damaged it.

- **Saving is an option of the script that was there,** `--save FOLDER`. It keeps the file
  already being fetched, under a dated name, and leaves the Mac's own data alone. The file
  is read through to the end before it is called saved.
- **Restoring is a script on the server,** `deploy/restore.sh`, not a page. It needs to
  stop Talisia, which the site cannot do to itself; and a page that replaces every record
  and login is not something to have on the web.
- **It also takes the nightly copies.** Undoing a mistake with last night's database is
  likelier than losing the server, and is the same work.
- **Everything that can fail comes before the question.** The backup is unpacked in the
  data folder, its database is checked, and the migrations and `setup_roles` are run on
  it there. Only then does the script say what the backup holds and ask, so a damaged or
  wrong file changes nothing.
- **Talisia is stopped while the database is replaced.** SQLite keeps the latest changes
  in a file beside the database, ending in `-wal`. Replacing the database while that file
  is there, or is in use, can damage the new one. If the script fails or is interrupted
  after the stop, it starts Talisia again.
- **The old database is kept, by renaming it.** It is not copied with `backup_database`,
  because a database too damaged to read is one of the reasons to restore. It is named
  `before-restore-…`, which the clearing away of nightly copies does not match.
- **Photos are added and never deleted.** So a restore can be undone without losing a
  photo taken since. The files left over take up room and are not shown anywhere.
- **`talisia.env` is not in a backup.** It holds the API key, and a backup is a file that
  gets carried about. `DEPLOY.md` says to keep those settings apart. The secret key is
  left out too: a new server makes its own, and everyone logs in again.
- **Tried on a copy of the data** with Talisia running and stand-ins for `sudo` and the
  service: a full restore and undoing it, a nightly copy, an old backup, damaged files, a
  failure and an interruption halfway, an unreadable database and an empty new server.
  The owner then ran it on the server itself the same day, and it worked.
- **Not built:** saving backups by a schedule (off-site backups stay by hand: `DEPLOY.md`), encrypting the file, and an automated test of the two scripts.

### If someone else has to take over (2026-12-16)

The more the records and photos are worth, the more it matters that they do not depend on
one person being there. The owner asked whether somebody else could work out how to save
and restore them. With his access they could; starting from nothing they could not.

- **`HANDOVER.md` is written for someone who has never heard of Talisia.** It begins with
  what can be done without a terminal (the spreadsheet) and with the bills, since an
  unpaid one is what would end the site. The domain name comes first among them: every
  printed label has it in its QR code.
- **A backup can be opened on a Mac with no server.** `pull_from_server.sh --from` already
  did this; nothing but a comment in the script said so. It is now a part of that page.
- **Every backup carries `READ-ME-FIRST.txt`,** since a backup may be all that is found. It
  says what the file is and points to the page, and says how to read the records without
  Talisia should the page be gone. It comes from the server's copy of the code; a server
  that does not have it yet makes the backup without it.
- **Accounts are not in the project,** which is public. They go on a sheet the owner keeps,
  which says where passwords are kept and not what they are. The page says to look for it.
- **The steps were followed as written** in a clean folder with its own Python, from a
  backup to the list of plants. This found that a Manager cannot make logins: whoever is
  to take over needs to be an administrator.
- `DEPLOY.md` still had the server fetch the code with a key, from when the repository was
  private. It is public, and needs none.
- **Not built:** the program's code inside each backup. It is on GitHub, on the server and
  on the owner's computer, and the records can be read without it.

### The list opens the Edit page (2026-12-17)

(Three days later the plant's own page was folded into Edit, which changes the two
exceptions, the links, the To do box on the plant's page and *what is as before*, all
below: for anyone who may edit, every one of them now opens Edit, and the only To do box
is the one there. See *One page for a plant*.)

The plant list is the application's main page, and what is mostly wanted of a plant found
there is to read or change what is recorded about it. Its number opened the plant's own
page, which begins with the inventory check, a job that is started from *Check* or from
the QR code on the label.

- **A plant's number on the list opens its Edit page,** whatever the list is filtered by.
  Saving or cancelling returns to the list as it was. The line above a *Missing…* list
  that explained this is gone, since it is now so everywhere.
- **Two exceptions.** On *Missing… → No photo* the number opens the plant's own page,
  because that is where photos are added. Someone who may not edit plants always gets
  that page.
- **Edit leads to the plant's other two pages** by links under its heading: *Check, photos
  and history*, which is the plant's own page, and *Public page*. The first is named for
  what is there, because it is now the way to all of it from the list, and the bare
  number that linked to it before did not say so.
- **Edit always has a *To do* box,** whether or not there is a job, in *This plant* above
  the notes. It works as the box on the plant's page does, which stays: the same words
  again leave a ticked job ticked, other words make it one to do, and an empty box takes
  it away. The line under it says when the job was done, and who can read it.
- **What is as before:** a scanned label, *Find* on the Check page, and plant numbers on
  other pages (To do, a location being checked, the rest of an accession) open the
  plant's own page.

### Going through photos on a phone (2026-12-18)

Visitors' photos are looked at on a phone, in *Edit records → Photos*. That list was a
table of six columns (plant, picture, date, caption, is public, added by), about 620
points wide where a phone has 345, and the *is public* box, the one thing to press, was
off the right-hand edge.

- **Three columns, on every screen:** the tick box at the left, the photo small, and one
  cell of words: the plant's number, its name, then the date, *private* or *on the public
  page*, and who added it, with the caption under them if there is one. The words are
  those of the photo's own page. The name is new to the list; with the picture beside
  it, it is what says whether the photo is of the right plant. One layout for phone and
  desk was chosen over hiding columns on a narrow screen, as one thing to keep right.
- **Ticked, then acted on.** The *Action* box above the list has *Make selected photos
  public* and *Make selected photos private*, beside *Delete selected photos*, which was
  there already and asks before it deletes. Only the photos that change are counted in
  what the page then says, and each change is noted in the photo's history in Edit
  records. Making public or private takes the right to change photos, so workers can;
  deleting is for managers, as before. On the list of waiting photos, the ones made
  public leave it.
- **The *is public* box in the list is gone, and its Save with it.** Two ways to do one
  thing were one too many, and the Save was at the foot of the list, a long way down on
  a phone. One photo is still made private or public on its own page.
- **The picture is shown whole,** at most 128 points wide and 96 high, never cut to a
  square: it is there to be judged. Pressing it opens the photo's own page, as before.
- **The number opens the photo's record** in Edit records, as the plant column did.
  Saving there returns to the whole list of photos, not to the narrowed one it was
  opened from; the link is made by Talisia now and does not carry the narrowing.

Left out: sorting by date, caption or who added a photo from the column headings. The
list is newest first, the dates above it and the choices beside it narrow it, and the
*Plant* heading sorts it by number.

### One top bar, and a Utilities page (2026-12-19)

Edit records had a top line of its own, Django's: *Welcome, name. View site / Change
password / Log out*, where every other page has the menu of pages. It read as another
site, and the way back to a page such as Labels was through the plant list. It had been
left on 2026-12-12 (*One look for every page*) for two reasons, and both are now met.

- **One top bar on every page.** `collection/_header.html` is the bar. The plant pages
  (`collection/base.html`) and the editing screens (`admin/base_site.html`, in place of
  Django's `header` block) both include it, so there is one copy and nothing to keep in
  step. Its styles are one copy too: `collection/_header.css`, a template that both put
  into a `<style>` in their head. It states its own type size, line height and link
  colours, because the rest of an editing screen has Django's. Measured in the browser,
  the bar is the same height and colours on both. The login page and the page shown
  after logging out keep Django's header, which is the name alone.
- **Utilities** is the last page in the bar, where *Edit records* was, and on a phone it
  is under *More*. It holds three things, each with a line saying what it is: *Edit
  records*, *Download all plants as CSV* and *Change password*, which is the home that
  link lacked. (A fourth, *Spring cleaning*, came the same day: see below.) It is a page and not a menu that drops down: a page needs no script, is
  the same on a phone, and has room for the line of explanation. It is called Utilities
  and not Admin, because Admin reads as not for Workers, and they change passwords too.
  While someone is in Edit records, *Utilities* is the page marked in the bar.
- **The cost accepted:** Edit records is one press further away. The links that lead
  straight into it from other pages (Edit, the locations on Check, the photos from
  visitors) are as they were, and so is every *Edit records → …* in the documents.
- **Log out stays in the bar,** on every page: a greenhouse computer may be shared.
- **Gone: *Welcome, name* and *View site*.** Who is logged in is said on the Utilities
  page, beside *Change password*. `admin.site.site_url`, which only *View site* used, is
  no longer set. *Change password* is not offered to a login that has no password.
- **The line above the plant list** now has the counts and *Clear filters*, nothing else.
- **Download as CSV moved to Utilities, and is always every plant,** those that died or
  left included; the *Status* column says which. A download of a searched or filtered
  list is no longer offered. The author did not think he had ever used it, and a
  spreadsheet filters as well. The address still follows a search or filter if
  `format=csv` is added to it by hand, which is how it is built and how the tests read a
  file, not something the pages rely on.
- ***Label file for these* is removed,** as too rarely used to keep on the page opened
  most. With it went `format=labels` on the plant list and the panel that stopped a file
  with names too long for a label. Label files are made on the Labels page only. A label
  is printed again by *Needs a new label* on the plant's page, or *Undo* beside a label
  file. Not built: a way to say that many plants at once need a new label.
- **Checked** at desk width and at a phone's width in the browser, on the plant pages
  and in Edit records. Not checked in the iOS simulator, which was not set up on the
  day.

### A list of changes for each version (2026-12-19)

`CHANGES.md` says what changed in each tagged version, the newest first, as a list of
short points for someone who uses Talisia. It leaves out what only a developer would
want: this document has the reasons, and the commits have the detail.

- **Written, not generated.** The points for 0.1, 0.2 and 0.3 were written from the
  commits between the tags. A list made from commit subjects by a script would be a
  developer's list, and one a user can read has to be worded for them.
- **How it is kept.** A change that someone using Talisia would notice adds a point under
  the first heading, *Since X.Y*, in the same commit as the change. When a version is
  tagged, that heading becomes the version and its date, and the next change starts a
  new *Since* heading. A change nobody using it would notice (tests, a tidier file, the
  server's scripts) adds nothing.
- **What a point says:** what a person can now do or will see, in the words on the pages,
  with what was removed said plainly as *Removed*. No file names, settings or commands,
  except where the person running Talisia has to act on one.
- **Not built:** a page of changes inside Talisia, or a link to the file from the front
  page, whose version already leads to the code where the file is.

### Spring cleaning (2026-12-19)

Plants were still turning up recorded twice, and the ways to put that right (merging,
deleting, the *Not in use* filter) each had to be gone to with the pair already in mind.
Nothing looked through the whole collection. *Utilities → Spring cleaning* does. It looks
afresh each time it is opened, lists what it finds, and changes nothing by itself.
`collection/spring_cleaning.py` holds the rules and the pages.

**Plants that may be recorded twice.** Plants of one name, in different accessions, with
the same date acquired or the same old number (compared without spaces, hyphens and
capitals). Accessions that share one are one group, shown side by side with what differs
in bold.

- **What the collection said.** On a copy of it that day the rule found seven groups among
  the plants that have been found, every one a pair with the same source. Most did not
  look like a plant typed twice. They looked like one plant, or two that arrived together,
  taken into Talisia from two old lists under two old numbers. So a group has two answers,
  and a third.
- **One plant, recorded twice: keep one record.** New. A page asks which record to keep,
  and with more than two which of the others are the same plant. None is offered: which
  label is on the plant is for a person to say. The record kept stands as it is, number
  and label and all. Its blanks are filled from the other (old number, place, value, the
  plant it was propagated from, a job to do), the later inventory check is the one it
  shows, and notes are joined. An old number of the other that it does not carry is
  written in its notes as *Also carried the old number …*, the words the first inventory
  uses, so that number is still known as carried. Photos and history move to it, with a
  line saying what was done. The other record is then removed; the number it had still
  finds the plant and is not given out again. If that empties its accession, the kept
  accession takes what it lacks from that one, and it is removed too. The rule is
  `fold_plants` in `merging.py`. Deleting the second record instead, which was already
  possible, would have thrown away the old number that only it had.
  (Since 2026-12-22 the same page is reached from either plant's own page, for any two
  records of one name, whether or not they are listed here; see *Remove or merge, on a
  plant's page* below.)
- **The cost of folding, said on the page:** a label made for the removed record no longer
  works, because the code on a label is the record's own address. Hence *keep the one
  whose label is on the plant*. Making the old code lead to the kept record would need a
  table of removed records, which is not worth it for a handful.
- **Separate plants that arrived together: make one accession.** Not new: the page sends
  the group, ticked, to *Merge selected accessions* in Edit records, whose page asks which
  to keep. That page now takes the address it was sent from and returns there, when the
  merge is done or given up. It only ever returns to a page of this site.
- **Different plants: leave them.** There is no button for it, and nothing is remembered.
  The group is listed again next time. Remembering would take a table of pairs to pass
  over; the author chose to do without it for now.
- **Plants not yet found are left out.** A plant that is *Unknown* is on the books but has
  not been seen, and until the inventory finds it nobody can say whether it is a second
  record. The page says how many were left out, and under a group how many plants of its
  accessions are not shown. When the first inventory is over this rule wants looking at
  again. Plants that died or left the collection are not left out.
- **Not flagged, on purpose.** The name alone: the same plant is often bought again (see
  *Plants added twice*). The same old number under different names: there were 24 such
  pairs, none of one genus, which is tags used twice in the old lists, and the inventory
  settles those. Plants of one accession, which arrived together by definition.

**Names and sources spelled nearly alike.** Two spellings of one name keep its plants
under two names, which hides them from the list above.

- **The rule.** Names: the same but for capitals, spaces and punctuation, or the same but
  for one word that is one or two letters apart. Sources: the same, on the whole name.
  Words under five letters are not compared letter by letter (*alba* is not *alta*
  misspelled), and neither are words whose figures differ (*Sale 2019*, *Sale 2020*). Two
  letters catches a doubled or swapped letter. It will now and then pair two real
  species, which costs a line on the page.
- **What is offered.** For names, *Call them all …* for each spelling: Edit on a plant of
  the other spelling, with the name filled in and *All plants called …* chosen, which is
  how a name was already corrected. For sources, the *Merge selected sources* of Edit
  records, returned from as above. So nothing new merges names.

**Records with no plants.** Accessions that no plant belongs to, and names and sources that
no plant has, even where an empty accession still has them. A plant that died, left or
has not been found still counts as a plant.

- **Ticked, then asked.** Each is ticked unless it has notes, which somebody wrote. *Delete
  the ticked* opens a page that lists them and says it cannot be undone. Accessions are
  deleted first; a name or source that an accession still has is kept, and the page says
  so. What was deleted is listed in Edit records, as for anything deleted there.
- **Families and locations are not here.** They were not asked for, an empty place may be
  wanted, and the *Not in use* filter still finds them.

**For Managers only,** by the rights to delete plants, accessions, names and sources and to
change accessions and sources: the same rights the merging and deleting behind it need.
Others do not see it on Utilities. It is a desk job, but nothing on it is wider than a
phone: the tables slide sideways in their own boxes.

**Checked** with made-up records on a copy of the collection, at desk width and a phone's
width: keeping one record of three, merging accessions and sources and coming back,
correcting a name, and deleting records with no plants.

### Plain English for a status and who lists it (2026-12-19)

The Conservation page still had a status in Spanish, lists named in Portuguese, and lists
named so that only a specialist could read them: "Mexico NOM-059-SEMARNAT-2010", "CNCFlora",
"Australia EPBC Act 1999", a 75-character name of a government department. One list also
went under several names (four for Brazil's, three for Singapore's). The lookup had been
asked for English and for "the short name of the list", and a law's number *is* its short
name. The status and the name of who lists it are read by college students who are not
studying biology, and by visitors,
so the lookup's instructions (`INSTRUCTIONS` and the field descriptions in
`conservation.py`) now say who reads them and give a form to follow, not a quality to aim
for.

- **Every word in English,** whatever language the authority writes in. A category is
  translated ("Special Protection" for *Sujeta a protección especial*), and so is a list.
- **The status** is the authority's category where that is in English words. A rank that
  is a code has its meaning first and the code after it in brackets, never the code
  alone: "Rare (1B.2)", "Watch List (4.2)", "Imperiled (G2)". This changes what was asked
  for on 2026-12-08, the bare "1B.2", which says nothing to someone who does not know the
  ranks. The red and yellow marks go by the same words and codes as before, so they are
  not changed by it. An IUCN category from before 2001 is given under its present name
  ("Near Threatened" for "Lower Risk/near threatened").
- **Who lists it** is one of five names used exactly (IUCN Red List, US Endangered Species
  Act, NatureServe, California Rare Plant Rank, California Endangered Species Act), which
  cover four in five of the listings so far. Any other is the place and what the list is:
  "South Africa Red List" for a list, book or classification of threatened species,
  whatever it calls itself, and "Mexico endangered species law" for an act or regulation.
  No law's number or year, no abbreviation but IUCN and US, no publisher. A fixed form
  was chosen over "a plain short name" because it is what makes two lookups of one list
  come back alike.
- **What is lost goes in the note:** the list's official name, and the authority's own
  word for the category, where a plainer one was given. The page it was found on is kept
  as before, so the listing can still be checked.
- **Still at most 30 and 40 characters,** and an explanation in brackets is still left
  off an answer that runs longer.
- **It is asked for, not enforced.** Nothing in the code can tell English from Spanish, or
  a clear name from an obscure one, so an odd answer may still arrive now and then. It is
  put right on Edit, as before, and what is set there is never looked up over.
- **Names already looked up are not changed.** A name is looked up once, and every name in
  the collection had been. Of 439 with a status on a copy of the collection that day,
  about 90 had a list named in another form than this, half of them "Red List of South
  African Plants (SANBI)". Bringing those into line, by renaming or by looking them up
  again, was left for the author to decide. He chose to do it name by name: see the next
  section.
- **Not tried against the service,** which costs credit: the wording was checked by
  reading it, and a test holds its main points and the length of its examples.

### Edit and Look up again on the Conservation page (2026-12-19)

A status that read badly could only be put right by finding a plant of the name, opening
Edit and coming back, and a name could never be looked up a second time. Each name on the
Conservation page now has two things under it.

- **Edit** opens Edit on a plant of the name: the first, by number, that is in the
  collection. A name's status is changed there, under *The name*, and has no page of its
  own. Saving returns to the Conservation page.
- **Look up again** has the name searched for afresh. The author's word was *regenerate*;
  the page's own word for what the AI service does is *look up*, so the button says that.
  The name goes back among those not looked up and is looked up at once, in the
  background, as a name just added is. `conservation.again` does it.
- **What it says stays until the new answer arrives.** Only the date it was looked up is
  blanked, which is what makes a name wait. If the service gives no answer, nothing is
  lost: the name still says what it did, on the public page too, and it waits with the
  names not looked up for the page's own button. Meanwhile its row says *In the queue*
  where the button was.
- **Every name of the species goes back with it.** A cultivar shares its species'
  listing, and a name that needs looking up takes the answer of another of its species
  that has one (`_twin`). Left as looked up, a cultivar would hand the old answer
  straight back to the species, with no search at all. One search still serves them all.
- **A new answer replaces one set by hand,** because it was asked for. That is the one
  case where what was set by hand is looked up over. The message after the press says
  what the name said before, so it can be put back with Edit.
- **Not for a hybrid or a name without a species,** which have nothing to look up: the
  lookup would only clear what someone set. Their rows have Edit alone. Nor where there
  is no API key, since nothing could be looked up.
- **No page asking first.** A press costs a few cents and can be undone by hand, and the
  point is to go down the list quickly.
- **Under the name, not in a column of their own.** A last column was tried: on a phone it
  was off the side of the screen, behind the sideways slide of the table.
- **Small and grey, not green.** At first they were the green of every link, the same as
  the name above them and the list beside it, and the row had too many green things in
  it. They are now small and grey like the common name, with a dot between, and turn
  green when pointed at, so the name is what stands out. On a phone they keep the height
  of a finger and stand apart without the dot, as the links under a plant's name do.
  Two other looks were offered and turned down. Under the date at the end of the row:
  a phone hides that column. A *Fix entries* switch above the list, with the links
  shown only while it is on: more machinery than the page needs yet, and it can be added
  if the links still get in the way of reading.
- **For those who may change names,** like the page's other button; Edit also needs the
  right to change a plant.
- **Only names with a special status are on the page,** so only those can be looked up
  again from it. A name of no special concern is never shown to the public, so how its
  list is worded matters little; it can still be changed on Edit.
- **Checked** on a copy of the collection with made-up names, at desk width and a phone's,
  with a key that cannot be used, so the lookup itself was refused: the name went back
  among those waiting and kept what it said. A real second lookup was not run.

### Proofreading a description (2026-12-20)

Descriptions are written by hand, or outside Talisia and imported. The author asked for a
button beside the description box that has the AI service write a description where the
box is empty, and gently proofread the one there where it is not. Both were built. He
tried them on the server the same day, kept the proofreading, which he found good, and
had the writing taken out; the last point below says what it was.

- **Proofread, a button under the description on Edit.** It has the service correct what
  is in the box. It is on Edit, where a description is written and put right, and not on
  Add plant.
- **Nothing is saved by the button.** It works as *Check name* does: the whole form comes
  back with everything typed still in it, the corrected text in the box, and a line
  under the box saying what was done. Save keeps it and Cancel does not. The page comes
  back at the box, marked as a box arrived at from the plant list is, and the box grows
  to show the whole description so that it can be read over.
- **With the box empty there is nothing to proofread,** and the line under the box says
  so. The service is not asked.
- **Proofreading is held to proofreading.** The instructions, in
  `collection/describer.py`, allow spelling, grammar, punctuation and a clumsy sentence,
  and forbid new facts, cuts, better wording and fact checking; asterisks and paragraphs
  stay. The code then checks it: an answer that differs from the original by more than
  half its words, or is longer or shorter by more than a fifth, counted in words (three
  words either way are always allowed), is refused as a rewrite and the box is left as
  it was.
- **What changed is listed, and worked out by Talisia,** word by word from the two
  texts, not taken from the service's own account of what it did: *"it's" to "its"*.
  With nothing changed the line says nothing needed correcting; where only spaces or
  line breaks differ, that only the spacing was changed.
- **One call, with no searching,** as quick as reading a label, so the person waits
  seconds. Only the words in the box are sent, not the plant's name.
- **The same key and the same choice of service** as reading a label; `ai.write` is the
  third call in `ai.py`, for Claude and for GPT. Without a key the button is not there.
  It is for those who may change an acquisition, who are the ones with a description
  box. A press costs about a cent.
- **A count of characters as the description is typed,** asked for the same day: a line
  under the box, *431 characters. A card holds about 500 at full size.* Over 500 it
  turns to the warning colour and says the card may be printed in smaller type; *may*,
  because a card with a short name and no status holds more. It counts what is in the
  box, asterisks included. It is there with or without an API key, and it is the page's
  script that keeps it, so without scripts there is none.
- **About 500 characters fit a card at full size** (`CARD_HOLDS` in `models.py`). The
  author did not know what a card holds, so it was measured in Chrome on a copy of the
  collection. A card sets the description in 13 point and makes it smaller only when it
  would not fit. Under a one-line name it holds about 640 characters at 13 point; with a
  conservation status under the name, or a name of two lines, about 510; with both,
  about 440. So 500 prints at full size in all but the last case, where it prints at
  11.5 point. The 37 cards the collection had agree: descriptions ran to 588 characters,
  half of them over 480, and all fit: 26 at 13 point, and the other 11, each of which has a
  status, at 12.5 point.
- **A saved change puts the card back on the Cards list,** which the author asked to have
  checked. Nothing had to be built. A card is due when what it says differs from what it
  said when it was marked as printed, and that is worked out from the description as it
  stands, whoever or whatever changed it. A description proofread and not yet saved
  changes nothing; saved, it makes the card *changed*; a proofreading that found nothing
  to correct leaves the card as it was. Tests go through Edit to hold this, and it was
  followed in the browser from the button to the Cards list.
- **Checked** with tests, and in the browser on a copy of the collection with a stand-in
  for the service, so no credit was spent. The author then used the proofreading on the
  server with the real service.
- **Writing a description: built, tried and taken out.** With the box empty the button
  said *Write a description*. It asked the service for one paragraph on the plant's
  botany, its cultural uses and its economic uses, for a college student who is not
  studying biology, in at most 500 characters. The service wrote from what it knew,
  without searching, and was told to say only what was surely true and never to invent a
  use; the paragraph went into the box unsaved, with its length. The author tried it on
  the server and found that a description written from nothing fell short, and had it
  removed "for now", keeping the button for proofreading. He did not say more, and
  nothing here should be read as his reason. The code is in commit 4117133 and was taken
  out in the commit after 73d82fb. If it is asked for again, letting the service search
  the web, which was left out for speed, is the first thing to weigh; that is a
  suggestion made while building it, not something the author decided.

### One page for a plant (2026-12-20)

A plant had two working pages: its own page, with the inventory check, photos, a To do
box, the facts and the history, and Edit, with the boxes. Since the list began opening
Edit, the plant's own page was reached from Edit by a link named for what was on it, *Check,
photos and history*. The author found it had always sat oddly: it dates from when
checking plants one at a time mattered more, and checking is done from the Check page.
He asked for what was on it to be put on Edit, without the inventory check. He called
this a first step, with more to follow depending on how it goes, so what was left as it
was is listed at the end.

- **Edit is the plant's page** for anyone who may edit plants. From the top: the way
  back; the heading; the links; *Add photos* and the photos; the boxes, with *Save*
  staying at the foot of the screen; *Also recorded*; the other plants of the accession;
  the history. The page is still headed *Edit* and is still the same address.
- **The plant's own address leads there.** `/collection/plants/<id>/` sends anyone who
  may edit on to Edit (`plant_detail` in `views.py`). So a scanned label, a search that
  finds one plant, and a plant's number on To do, a location being checked, Cards,
  Spring cleaning and the rest all open Edit, with nothing changed in those pages. The
  part of the address after `#` survives being sent on, so a photo's page still returns
  to the photos.
- **No inventory check on a plant's page.** The panel with *Here*, *Not found*, *It is
  somewhere else*, *It has died* and a note is gone, and is not on Edit. A check is made
  on the list of a location, with *Here* and *Not found*. What this gives up: checking a
  plant by scanning its label; a note with a check; a move or a death counting as a
  check; and *Alive and here* for a plant recorded as dead or of unknown status. A plant
  that has died or stands elsewhere, or one found alive after all, is put right in the
  *Status* and *Location* boxes, which write a `died`, `note` or `moved` event and leave
  *Last checked* alone. The Check page and the location's list say so in their own words.
- **Photos are above the boxes,** as they were above the facts: *Add photos* stays on a
  phone's first screen, and a plant with many photos pushes the boxes down. On *Missing…
  → No photo* a number now opens Edit like any other, at the top.
- **Adding photos loads the page afresh,** which would lose anything typed in the boxes
  and not saved. So when photos are chosen and a box differs from how it arrived, or
  the page is showing something not saved (a name just looked up, a proofread
  description, a mistake sent back: `data-unsaved` on the form), the page asks first.
  Answering no sends nothing. The photos come back to the page as it was, with its way
  back to a list (`next`, in `_photos.html`).
- **One To do box.** The plant's page had a box of its own, with its own Save; Edit
  already had one in *This plant*, and that is now the only one. The address that the
  old box wrote to (`plant_todo`) is gone.
- **The links** under the heading are those the plant's page had: *Add plants to this
  accession*, *Transfer*, *Move to another accession* and *Public page*, each offered to
  those who may use it. *Edit* is no longer among them.
- **Also recorded** lists what Edit has no box for (`_more_facts.html`): the
  subcollection, the name's standing at Kew with the link there, California native, the
  conservation status as a visitor sees it with the page it was found on, the card,
  what it was propagated from, when it was last checked and what was found, the label
  with *Needs a new label*, the accession's notes, care notes and anything imported
  that has no field. What has a box is not repeated.
- **Where Edit goes afterwards.** Opened from a list, *Save* and *Cancel* return to the
  list, as before. Otherwise *Save* stays on the page, saved, where it used to go to the
  plant's own page; *Cancel* and the link at the top go to the plant list as it was last
  seen, as the link on the plant's page did.
- **Someone who may not edit plants** still gets a page at the plant's own address
  (`plant_detail.html`), with the same things to read: photos, a job if there is one,
  the facts, the rest of the accession and the history. It has no check either. Its
  photos, history and *Also recorded* rows are the same pieces of page that Edit uses,
  so the two cannot drift apart. Neither of the two roles is such a login; it is kept
  because taking it out would leave a login with nothing to open a plant with.

Left as it was, for whatever follows:

- **The order of the boxes.** *This plant* (location, status, To do, notes) was still the
  last of the three panels, about three screens down on a phone, now that a scanned
  label opens this page. It was moved to the top later the same day; see *The plant's
  own boxes first on Edit* below.
- **The address that records a check** (`plant_check`) still takes *wrong location*, a
  new place, *dead* and a note, which no page sends now. So does `Plant.record_check`,
  which the first inventory uses.
- **Find on the Check page** still opens a plant's page, where there is no longer a
  check to make.
- **The page is still called Edit.**

### No email (2026-12-20)

Nothing was built. *Password reset by email* had stood under *Not built yet* since the
first logins. The author took it off, in these words: "I don't want to add any
email-related deps to the project. Keep it small, simple, and secure."

- **Talisia sends no mail, and is not meant to.** No setting names a mail server, no
  package for mail is installed, and no page offers a reset by mail. Sending mail would
  take either a mail server to run or an account with a mail service, with a key to keep
  secret, and a link sent by mail would be one more way into a login.
- **A forgotten password is set anew by an administrator,** in *Edit records → Users*.
  A Manager cannot open *Users* (§3). Everyone can change their own password under
  *Utilities → Change password*. When no login works at all, the command
  `changepassword NAME` on the server does it (`DEPLOY.md`). (This entry first said *by a
  manager*, which was wrong, and was corrected on the day it was written.)
- **The email box on a login** is Django's own and can be left empty. Nothing reads it.
- This is not to be put back on a list of things to build. If mail is ever wanted, it is
  a new decision.

### The plant's own boxes first on Edit (2026-12-20)

The step after *One page for a plant*, and the first thing on its list of what was left.
A scanned label now opens Edit, and the check that a plant's page used to have is gone.
So the boxes under *This plant* (location, a new location, old number, status, value,
value basis, To do, notes) are where a move, a death, a job or a note is recorded by
someone standing at the plant. They were the last of the three panels, after the nine
boxes of the name and the seven of the acquisition. The author was shown the order and
what moving it would cost, and chose to move it.

- **The order is now *This plant*, *The name*, *The acquisition*.** No box was added,
  taken away or changed, and *Save* is where it was. Only `edit_plant.html` changed. On a
  phone (375 by 812 points) *Location* is on the first screen, with or without photos;
  *Status* is at the foot of the first screen for a plant with no photos and just under
  it for a plant with a row of them; *To do* is a short scroll down. At desk width (1024
  by 768) the whole panel fits on the first screen.
- **Why.** Edit was laid out by record, from the name down to the single plant. That
  suited a page opened to correct a record at a desk. What is under *This plant* is what
  changes during a plant's life, and it changes at the plant; the name and the
  acquisition are mostly settled on the day it is added.
- **What it costs.** Someone who opens Edit to put a name right scrolls past eight more
  boxes, about one screen on a phone. The *Missing…* lists are not affected: they open
  Edit at the box that is lacking, wherever it is.
- **What a name check found stays above all the boxes:** *Saving changes the name*, and
  what Kew says of the name, are where they were, at the head of the form. So they are
  seen as before after *Check name*, and after *Save* with a name not yet checked. The
  name's own boxes, which they say to check "below", are now under *This plant*, one
  screen further from them on a phone. Putting them beside *The name* was considered and
  left: after *Save* with a name not yet checked the page would come back with nothing
  on its first screen to say that it had not been saved.
- **Add plant is as it was.** It has no *This plant* panel; its order was settled on
  2026-12-13, with how many and where first.

Still left from *One page for a plant*: the parts of `plant_check` that no page sends,
*Find* on the Check page, and the page's heading, *Edit*.

### The documents checked against the code (2026-12-20)

Before version 0.4 the author asked for the documents to be gone through and made to say
what Talisia is now. Each one was read against the code, statement by statement. No code
was changed.

- **What was wrong was mostly what had been true.** A page, a link or a rule had changed,
  and a sentence written before the change still stood: the plant's own page, *Label
  file for these*, the plant list's CSV, photos "shown to logged-in people only", a
  front page that "does not link" to the collection.
- **One mistake was new.** *No email*, written the same day, said a manager sets a
  forgotten password. Only an administrator can: the Worker and Manager groups have
  rights over the collection's records and none over logins. It is corrected here, in
  §2, §3, `DEPLOY.md` and `USING.md`. The message of the commit that brought it in still
  says *manager* and cannot be changed.
- **In this document,** §1 to §9 were brought up to date in place, because they describe
  the design as it stands: the roles (§3), the tables and their fields, with
  Subcollection and the rules the database keeps (§4), what changes a number and how a
  label file is made (§5), what the import does with a name, a note and a status (§8),
  and the status line at the top. The entries of §10 are a record of what was decided
  when, so they were left as written, and a sentence that no longer holds was given a
  short pointer in brackets to the entry that overtook it.
- **`USING.md`** gained what had been built and never described: finding a plant, the
  count of checks, the first inventory, the value report and the fuller public page.
  **`DEPLOY.md`** and **`HANDOVER.md`** were corrected where a step would have failed
  or misled: a login needs *Staff status* to log in at all; a spreadsheet is copied to
  `/tmp`, where Talisia's own account can read it; a server started empty needs
  `setup_roles`; the domain name must point at a new server before its certificate can
  be had; of two lines for one setting in `talisia.env` the first counts.
- **Two things the documents could not settle were asked of the author,** who answered
  the same day. The QR code on a printed label scans, "and it works well". And the label
  in use prints the scientific name (the name for labels where the full one is too
  long), the common name, the plant number and the QR code; where a plant is native and
  its family may be added and are not there now. §2 and §5 say so now. One thing followed
  from the second answer: the date acquired is not on the label, which was the reason
  given for *Labels wait for a date acquired*. The author kept the rule, for the sake of
  the number; a note there says why, and when it is to be looked at again.
- **Found in the code along the way, and put right the same day** at the author's word
  ("Fix them"), each a matter of words and none of behaviour:
  - the message after Add plant with no location pointed to the panel *It is somewhere
    else*, which is gone; it now points to *This plant*, and a test holds it there;
  - the Cards page said a card's link is "beside the description"; it is under *Also
    recorded*;
  - moving a plant to a new accession said "with Edit on the plant's page", which is the
    page itself now;
  - `deploy/talisia.env.example` said a name may be 32 characters without the line (it
    is 35), and named two jobs for the API key where there are three;
  - the message for a missing OpenAI package gave the install command without the
    versions `requirements.txt` asks for;
  - the first inventory's part of two links in `_name_found.html` had no TEMPORARY mark;
  - comments in `settings.py`, `photos.py`, `models.py`, `base.html`, `front.html` and
    `public_base.html` described an earlier state.
- **Found and left as it is, for the author to decide:** a location's filter, check list
  and label file take the places directly inside it and none deeper; the value report
  adds together places of the same name; a Worker can hide a plant from the public in
  the editing screens. The help text of an accession's year, "The year the plant entered
  the records", is also left: changing it would take a migration.

### The pages tried on a phone (2026-12-20)

Most of Talisia's jobs are done on a phone, standing at a plant. Until now each page had
been tried on one as it was built. Before version 0.4 the author asked for all of them to
be gone over together. Every page was measured at widths of 320, 375, 430 and 812 points,
in light and dark, and the jobs were then done by touch in Safari on a simulated iPhone
17 (402 points wide), as an administrator and as a Worker, on a copy of the data. Nothing
was lost or broken anywhere. Sixteen things were reported, and the author chose six to
put right.

- **A save that fails says so at the top of the page.** After a save with a mistake in
  it, Add plant and Edit came back at their top, and the only word of the mistake was
  beside its box: nearly two screens down on Add plant, more than three on Edit. A good
  save says *Saved* at the top, so a failed one looked like a tap that had not taken.
  Now a line where *Saved* would be says *Not saved* (or *Not added*) and names each box
  at fault with what is wrong with it. Each name leads to its box (`_not_saved.html`).
  The words beside the box stay. The shorter forms (Transfer, Move, Add plants to this
  accession) fit a screen and are as they were.
- **A phone is asked not to correct a scientific name.** Safari took the boxes for
  English: it marked *variegata* as a mistake and offered *variegate*. The name box on
  Add plant, the search box on Plants, *Find*, and the boxes for the scientific name, the
  author, the family, the name for labels and the parentage now say `autocorrect="off"`
  and `spellcheck="false"`, as First inventory's box already did (`leave_latin_alone` in
  `forms.py`). The phone still capitalises the first letter, which suits a genus. The
  common name, the source and the notes are English and are left to the phone.
- **The lists fit a phone 375 points wide.** Four tables were wider than the screen and
  had to be slid sideways to reach their last column. On a phone a table's cells now
  have 6 points at each side, not 10, and the two buttons of a check list are 4 points
  narrower. That is enough for the Plants list, whose *Location* was cut off, and for a
  check list, whose *Not found* was. Value leaves its *Valued* column off a phone, as
  Plants leaves off *Family* and *Acquired*, so that the value itself is on the screen;
  how many plants have a value in all is still at the head of the page. Conservation
  shows who lists a status as a line under the status, in place of a column
  (`_listed_by.html`). On the author's data all four fit from 375 points up. At 360
  points, the width of many Android phones, the Plants list, a check list and
  Conservation are still 7 to 11 points too wide, and slide as before; closing that gap
  would take cells too tight to read. Nothing is changed at desk width.
- **A plant's number has the height of a finger.** The number is what is tapped to open
  a plant from the Plants list, a check list and To do, and the link was the height of
  its text, 18 points. On a phone it now reaches 11 points above and below the text and
  6 to each side, 44 points high in all. It is done with padding and a margin that takes
  the same amount back, so in a table no row is taller and nothing has moved. A table row
  with a one-line name is about 36 points high, so there the reach of one number meets
  that of the next in the space between them. Making such rows taller was left: it would
  show fewer plants on a screen.
- **The lines of To do stand a little further apart on a phone.** They were 26 points
  apart, closer than the rows of a table. With the longer reach, two one-line jobs in a
  row had the lower number's reach lying over the foot of the number above, so that a
  tap there opened the wrong plant. This was found while the change was being checked.
  On a phone each line of that list, and of the *Not saved* message, now has 4 points
  more above and below (`.taprow`), which keeps what is reached around one number clear
  of the next. At 375, 402 and 430 points wide a tap anywhere on a number opens that
  plant. What *Copy the list* copies is unchanged; it now leaves out class names as well
  as styles.
- **First inventory's number box is large on a phone.** It was meant to be 22 points and
  was, at a desk. On a phone the rule that sets the text of every box to 16 points, so
  that an iPhone does not zoom in, is marked important and won. The box's own size is
  now marked important too.
- **A plant that is gone does not ask visitors for a photo.** The public page of a plant
  that has died or left said so, and then offered *Add a photo of this plant*. The form
  is not shown for such a plant, and its address answers "not found".

Reported and left, for the author to decide: after a suggested name is picked on Add
plant, the first tap on *Check name* only closes Safari's list of suggestions; Safari
offers *AutoFill Contact* above boxes whose name has "name" in it; a phone held sideways
is wider than 700 points and gets the desk layout, whose boxes Safari zooms into; the
pages for "forbidden" and "logged out" are Django's own; other links are small (paging,
*Back*, *Undo*, the column headings, the tick boxes); the history table on Edit is
narrow; four notices stack above the form after a label is photographed; Safari offers
to translate the Plants list; the filters on Plants wait for *Search*; and Edit records
is cramped. Not tried: a real phone and its camera, Android, larger text sizes, and a
Manager's login.

### The README brought up to date (2026-12-21)

After trying the phone changes on his own phone, the author found the README a little
behind and asked for it to be gone over. It was read against the code, statement by
statement.

- **What was behind.** It said that Talisia keeps everything in a single file; the
  records are in one file, and the photos are files in a folder beside it. A label was
  said to carry the name, the number and a QR code; the labels made for this collection
  print the common name as well. Inventory was "ticking off what is there"; a check list
  has *Here* and *Not found*. The list of what is not built was said to be at the end of
  this document; it is under *Not built yet*, before the open questions. The table of
  documents described USING.md and DEPLOY.md by what they held some weeks ago.
- **What was missing.** Catching a plant added twice, Spring cleaning, and the download
  of every plant as a CSV file are now under *What it does*. *Trying it* now says that
  checking names needs Kew's list and how to build it: the steps given there leave a new
  copy without one.
- **Either AI service.** The README named Claude for the three optional features and
  added that GPT "can be chosen for them instead". The author asked for it to say what
  is so: Talisia works with either, given a key for the one chosen. It now names both
  side by side, calls GPT the models behind ChatGPT, the name most readers know, and
  points to where USING.md sets up each. Which one a copy uses without being told is a
  detail for USING.md, not for the first page.
- **The version.** The README says 0.4, and CHANGES.md is headed *0.4 · 21 December
  2026* in place of *Since 0.3*. Both were done just before the tag.
- **Left as it was.** The paragraphs about the author are his own words.

### The public index, and locations in public (2026-12-21)

Until now someone without a login could see one plant at a time, by scanning its label.
The author asked for a way to see them all, for two kinds of reader: the people who work
in the greenhouse without a login of their own, who need to find a plant, and faculty and
researchers, who need to know what the collection holds and where it is.

- **At `/collection/`.** The address shows the plant list to someone who is logged in, as
  before, and the index to anyone else, where it used to send them to the login screen.
  Both are the collection's plants, for two kinds of reader, and it is the address people
  already have. `?view=public` shows the index to someone logged in, as it shows a
  plant's public page; the links on it then keep to the public pages.
- **Two arrangements,** chosen at the top. *By family* has the groups in their usual
  order, each family under its group and each name under its family. *A to Z* has every
  name under its first letter, with the letters at the top to jump by. Capitals, and a
  hybrid sign in front of a name, make no difference to where it is put.
- **A name is one line, however many times it was acquired.** It opens to its plants in
  number order, each with its number and where it is, and each line leads to that
  plant's public page. A name with more than one plant says how many. Several accessions
  of one species are therefore several lines under its name, and nothing more. A public
  page for each name, gathering the photos and descriptions of all its plants, was
  considered and not built: the plants' own pages exist already, and this way needs no
  new kind of page.
- **Families are folded shut** in *By family*, each with its number of names, so that the
  page is a list of families a thumb can get through and not a thousand lines. Names are
  folded too. Both are the browser's own folding lines (`details`), so the page has no
  script.
- **Which plants.** Those that are alive, not hidden, and of a name that is not hidden:
  what the rest of Talisia counts as in the collection. A plant not yet found by the
  first inventory is left out until a check finds it, so while that inventory goes on the
  index is shorter than the books. Every name is listed as it is recorded, "NO ID" and a
  genus with no species included; choosing among them would be one more rule to explain.
  A family with no group comes after the groups, under *Other families*, and names with
  no family come last, under *Family not recorded*.
- **Locations are now shown in public,** on the index and on a plant's public page (a
  line *Location* under the plant number, for a plant that is alive). This reverses the
  rule of 2026-12-06 that a public page never says where a plant is. The author's reasons
  are the two readers above, neither of whom can use the index without it, and that the
  greenhouse is in a restricted area, not open to the public: the same judgement as for
  the To do checklist on 2026-12-15. It is a judgement about this collection. One whose
  plants stand where anyone can walk, outdoor plants above all (§11, question 5), should
  think again before following it.
- **No setting for it.** A switch to keep every location off the public pages was
  considered and not built, as nobody yet needs one. Every place on public view is shown
  under the name it was given, so the name of a place is now something a stranger reads.
- **A place can be hidden,** and with it every plant in it or in a place inside it. The
  author asked for this the same day, for places that are not in the restricted area.
  *is public* on a location, under *Edit records → Locations*, is the same box a plant
  and a name already have, and unticking it means the same thing: those plants have no
  public page, are not on the index, their photos are not handed out and they take none
  from visitors. Hiding only the name of the place, and leaving its plants on view with
  no place given, was not what was asked and would have been a second meaning of hidden.
  A plant moved out of a hidden place comes back on view, and one moved in goes off it,
  with nothing more to do; ticking many plants at once could not do that, which is why
  the box is on the place. The To do checklist still names a hidden place, because it is
  for the people who do the work there. The list of locations in Edit records has a
  column for it and can be narrowed to the hidden ones.
- **Not said to staff:** why a plant has no public page. *Public page* on a hidden
  plant shows the same "nothing to show" as a visitor gets, whichever of the three boxes
  hides it.
- **Still never shown:** the value, the source, the notes, the history and photo
  captions. A test checks it.
- **Kept out of search engines,** as a plant's page is. The index is for people who are
  given its address or come by the front page; a list of what a collection holds, and
  where, does not need to be found by searching.
- **The way in for those who work here.** `/collection/` used to be it, since it asked
  for a login. Now the index has a small *Log in* at its foot, and the front page's *Log
  in* leads to the same address, `/collection/login/`, which asks anyone not logged in to
  log in and then goes on to the plant list. The links do not go straight to the login
  screen, because that screen sends someone who is already logged in to Edit records and
  not to the plant list. The front page has a third link, *Browse the collection*, to
  the index.
- **Photos from visitors** (above, temporary) are now within reach of anyone who finds
  the index, not only of someone with a label's address. Nothing was changed for it: such
  a photo waits to be looked at, the limits on their number hold, and
  `TALISIA_VISITOR_PHOTOS=off` takes the form away.
- **Made for a phone** (`PRINCIPLES.md`). Every line that can be tapped is at least 44
  pixels high: the two choices at the top, the letters (set out as a grid, a single
  letter being too small a thing to hit), the lines that open, and the plants. A plant's
  whole line is the link, not its number alone. The parts of a line that opens are laid
  out in a `span` inside the `summary`, because older iPhones do not lay out a `summary`
  itself. Tried at 320 and 375 pixels wide, in dark colours, and in the iPhone simulator,
  where going back from a plant's page returns to the index with the same lines open.
- **One page, made from one question to the database.** There is no paging, so the
  browser's own Find reaches every name in *A to Z*. With some 1,250 plants listed the
  page is about 400 KB, which the web server compresses to under 60 KB, and it takes
  under a tenth of a second to make.
- **Not done:** a search box; pictures on the index; a page for each name; a link to the
  index from the working pages (`?view=public` is the way) or from a plant's public page
  (the name *Talisia* there leads to the front page, which leads to it).

The parts are `views.py` (`public_index`, `log_in`, `plant_list`, `_on_public_view`),
`public_index.html`, `_public_name.html`, the *Location* line in `public_plant.html`, the
links in `front.html`, `Location.is_public` and `on_public_view` in `models.py` with
migration 0028, `LocationAdmin` in `admin.py`, and `tests.py` (`PublicIndexTests`,
`PublicPageTests`, `PageTests`).

### The name as large as the number on Edit (2026-12-21)

Edit's heading is *Edit*, the plant's number and its name. The number was in the size
of a page's heading, 22 pixels, and the name after it in 15, as an aside. The author
found that the number looked huge beside the name, on a laptop at least, and asked for
the two to be the same size.

- **The name is now 22 pixels too,** on every width of screen. It keeps its lighter
  weight and its grey, which were not complained of and still tell the name from the
  number; the italics of a botanical name are as before.
- **The number was not made smaller,** because every page's heading is 22 pixels.
- **On a phone** a name of ordinary length takes the lines it took before. The longest
  name in the collection that day, 52 characters, takes three lines where it took two,
  which moves the page down by 32 pixels; *Add photos* is still on the first screen,
  about halfway down, and nothing runs off the side at 375 points. So one size serves
  every width, and there is no rule for laptops alone.
- The page of someone who may not edit (`plant_detail.html`) is left: its heading is the
  name itself, with the author small beside it.

### Remove or merge, on a plant's page (2026-12-22)

In the first inventory of two collections the author wrote that there "does not seem to
be a way to easily delete (or de-accession) plants", and that merging two records of one
plant "was a little maddening". Both could be done. A plant that left was given the
status Dead, Donated or Removed in the *Status* box; Delete was a line of small grey type
under the history; and keeping one record of two was on *Spring cleaning*. None of the
three was where he looked, which is the plant's own page. And the third was out of reach
for a pair like his, one plant recorded once in each subcollection: *Spring cleaning*
lists only plants of one name that share a date acquired or an old number, and none that
is still *Unknown*. (His second record was not in the copy of the collection looked at,
so which of those kept the pair off the list is not known.)

- **One link, *Remove or merge*,** last of the links under the heading of *Edit*, for
  anyone who may edit plants. It opens one page (`remove_plant` in `views.py`,
  `remove_plant.html`) that says the three things that can be true of a plant which
  should no longer be among the living ones, and what each keeps.
- **It has left the collection.** *Dead: it died*, *Donated: it was given away*, or
  *Removed: it was thrown out, or left some other way*, and a note: who it went to, or
  why. The plant gets that status and a line in its history, *Status changed from alive
  to donated.* followed by the note. It is the line Edit writes, so a plant leaves the
  same way from either page (`status_changed` in `forms.py`). The record, photos and
  history are kept, as decided in §4; this is de-accessioning, and the page calls it
  removing from the collection. Undone with the *Status* box.
- **Nothing new is stored.** No date of leaving, reason or recipient as fields of their
  own: the history line has the day, who recorded it and the note. No new status either:
  a plant that was thrown out is *Removed*, which the page now says in so many words.
- **A plant that is *Unknown* can be recorded as gone,** since the inventory is where
  it turns out that a plant on the old lists died years ago. One that has left already
  is not asked about again; the page says what it is recorded as and points to *Status*.
- **It is a second record of a plant.** The other plants of its name are listed, each
  with *The same plant as …*, which opens the page that asks which record to keep
  (*Spring cleaning*, above) with the two of them. That page and its rule (`fold_plants`)
  are unchanged: the record kept takes the other's job to do, photos, history, notes
  and old number. Opened this way it returns to the plant, and ends on the record kept.
  Every plant of the name is listed, whatever its status: the name with the most had
  21 plants in the copy looked at.
- **A record under another name is not offered.** Folding refuses two names, as before,
  and the page says to correct the name first.
- **It should never have been entered.** A link to Delete, which is as it was. The line
  at the foot of Edit is gone, and so is its advice to delete a plant entered twice:
  deleting throws away what only the second record says, a job to do among it. Delete's
  own page now sends such a plant here.
- **Who may.** Recording that a plant has left is for anyone who may edit plants, as the
  *Status* box always was. Merging and deleting are shown to those who have the rights
  for them (Managers), and others are told so in a line.
- **Among the links after all.** On 2026-12-16 Delete was kept out of those links as
  rare, and because they are many on a phone. It is rare; but a week later the person
  who had it put at the foot wrote that there seemed to be no easy way to delete a
  plant. One link serves all three, so the cost is one link. On a phone it sits on the
  second line of links for a Worker. For a Manager, who also has *Move to another
  accession*, it takes a third line, 44 points, and *Add photos* is still on the first
  screen, about halfway down.
- ***Spring cleaning* says so,** in a sentence under *Plants that may be recorded
  twice*: a pair it does not list is put together from the page of either.
- **Left out:** removing several plants at once from a list; a way to merge records
  under two names in one step; and making Spring cleaning's rule wider, which would
  list more pairs that are simply two plants.

**Checked** with made-up records on a copy of the collection, at desk width and at a
phone's: two records with nothing in common but their name, merged from the page of one,
kept the job to do and the old number of the record removed; a Worker's page offered
only the first of the three, and recorded a plant as donated with its note.

### A link to the orchid register (2026-12-23, on trial)

Many of the plants being added are orchid hybrids, and Kew's checklist knows only their
genus. The question was whether a list like Kew's exists for hybrids and cultivars, to
download and check names against.

- **There is no such list to download.** Orchid hybrids have one authority, the
  International Orchid Register kept by the Royal Horticultural Society, which holds
  every registered grex with its parents, who registered it and when. It can be searched
  on the RHS's website and is not offered as a file; no licence to copy it was found.
  The RHS publishes each year's new registrations as PDF files, from 2000 on, which
  would leave out every older grex. Kew's file already holds the hybrid genera
  (about 2,500 orchid names marked *Artificial Hybrid*, × Rhyncholaeliocattleya among
  them), which is why a grex under its full genus gets its family. For cultivars of other
  plants there is no single list at all: each genus or group has its own registrar, and
  the broad lists are sold (Naktuinbouw's) or may not be downloaded without paying
  (UPOV's PLUTO).
- **So Talisia links to the register and copies nothing.** A name in Orchidaceae whose
  Latin part is a genus alone, followed by a grex, has *Look up in the orchid register*
  in its *Name* line, where a species has *Plants of the World Online*: under *Also
  recorded* on Edit, and on the plant's page for someone who may not edit. It opens the register's search in a new tab. Nothing is stored and nothing is
  fetched by Talisia, so there is nothing to keep up to date. The parts are `grex_of` in
  `collection/names.py`, `orchid_register_url` on `Taxon`, and one line of
  `_more_facts.html`, so that the whole can be taken out again.
- **The grex** is what follows the genus, up to the clone's name in quotes: *Lake
  Tahoe* in `Cattleya Lake Tahoe 'Blue Sky'`. A grex is often written in quotes
  itself (`Cattleya 'Lake Tahoe'`), so when nothing stands before the quotes, what is
  in them is searched for. `sp.`, `hybrid` and anything else without a capital is no
  grex, and such a name has no link.
- **The search is for the grex alone, spelled exactly.** Tried against the register that
  day: it answers only to the genus it files a grex under now. *Brassolaeliocattleya
  Tainan Gold* and *Blc. Tainan Gold* find nothing, while *Tainan Gold* alone finds it
  under Rhyncholaeliocattleya; and a grex labelled Cattleya turned out to be under
  Cattlianthe. Labels carry old and abbreviated genera, so the genus is left out.
  Without *Exact match* the register lists every grex containing the words (100 for
  *Twinkle*); with it, the nine genera that have a *Twinkle*. `Mem.` is spelled out as
  *Memoria*, as the register has it, since an exact search for `Mem.` finds nothing. An
  apostrophe is sent as typed: the register's own note says to leave it out, but the
  grex tried was found with its apostrophe and not without.
- **Left out:** the same link on Add plant, where the family of an abbreviated genus is
  not yet known; spelling out the abbreviations (`Blc.`, `Onc.`), for which the RHS
  publishes a list; recording a grex's parents or its number in the register; and
  anything for cultivars of other plants. (The list of grexes built the next day, under
  the next heading, speaks up on Add plant and spells out abbreviations.)
- **What it depends on:** the address of the register's search and its two fields. If
  the RHS changes either, the link leads to an error page or an empty search and
  nothing else in Talisia is affected.

**Checked** on a copy of the collection: 28 of its 168 orchid names have the link. Four
of the links were followed, among them a grex written with `Mem.`, one in quotes and one
after a hybrid sign; each opened a list that included the plant's own genus or the one
it is filed under now.

A name with no Latin part has no link, since 2026-12-24. Before, a name saved with a
hybrid sign in front of its genus, which Talisia then could not read (*A hybrid sign in
front of a genus*, below), had a link that searched for its genus as if it were the grex.

### A list of orchid grexes (2026-12-24, on trial)

The day after the link, a list did turn up: a CSV file of 91,239 orchid grexes, put
together outside Talisia from what the RHS publishes. 75,095 of its names are from the
lists of new registrations for 2000 to 2026, 16,077 are older grexes named as a parent
in those lists, and 67 were looked up in the register itself. The wish was to have it
suggest names on Add plant as Kew's list does, with a rule for when a name goes to
which list.

- **What the file is worth** was looked at first. Of 26 names drawn at random, all 26
  are in the register: 22 under the same genus and 4 under the genus the register files
  them under now (a Doritaenopsis under Phalaenopsis, an Ascocenda under Vanda). Of 44
  well-known grexes tried, most of them registered before 2000, 43 are in it, because
  a grex still bred from is named as a parent; *Calanthe Veitchii* of 1856 is not.
  About ten rows were seen to be slips of the reading: four with a
  column heading stuck to the name, a few placeholders (*unreg*, *misapplied*). They
  were left in at first, since nothing typed can match them, and taken out when the
  file was cleaned (next point). Kew's file knows 575 of its 603 genera,
  nearly all in Orchidaceae, so the two lists fit together: Kew gives the family of a
  genus and this list the spelling of a grex.
- **The file was cleaned the same day**, at its owner's asking, before it went to the
  server. It was searched for the marks a misreading leaves: a heading, a number or a
  registrant's name stuck to a grex, a capital inside a word, a word written small, a
  grex in one genus in two spellings, a letter from another alphabet. Each of some
  1,100 doubtful names was then looked up in the register, and the register's spelling
  taken. 176 rows were changed and 91,163 names are left:
  - 66 lost a footnote's number (*Rolita 4*, *Handbell1*);
  - 55 were in the list twice in one genus (*K S Amber* and *KS Amber*), and the
    spelling the register lacks was folded into the one it has;
  - 25 took the register's spelling (*Hold That tiger*, *C.T.L. Beauty*), and 4 its
    *and* for *&*;
  - 11 had a look-alike letter put right: an apostrophe from another alphabet in seven
    names, and *ű*, *ă* and a Greek *ό* where *ü*, *ã* and *ó* were meant. The register
    cannot bear these four out, as it holds none of those letters;
  - 6 were notes and no names (*unreg*, *misapplied*, *reserved*) and were removed;
  - 5 had a heading stuck on, 2 were one name split over two lines of the list
    (*Memoria Robert* and *G. SummersMisty Eyes*, for *Memoria Robert G. Summers* and
    *Misty Eyes*), 1 had a registrant's name on its end and 1 a genus that is none
    (*Clowenochescv*, for *Clowenoches*).

  Where two rows became one, the row from a list of registrations was the one kept. The
  file as it came is kept beside the cleaned one, with a list of every change. The names
  known only as a parent were the likeliest to be wrong, so two more checks were made of
  them: all 562 that begin a longer name in their genus, and so might have been cut
  short, are real names but one, a second spelling; and 40 more drawn at random are all
  in the register. A name the register lacks was not removed for that alone: four
  were left as the RHS printed them (*Passion of the Pink Princess JO* and three
  *Pylo's* names), and so were two the register itself misspells (*PurpIe* with a
  capital I, *lsabel* with a small L). The other 90,000 names were not looked up
  one by one.
- **How to make a list is written down**, in `USING.md` under *Making a list of
  grexes*, with a pointer to it from the README, `DEPLOY.md`, `HANDOVER.md` and the
  command's own help. The list cannot come with the code, so without that a person who
  downloads Talisia would have a feature and no way to use it. It says what the file
  looks like, that a short list of one's own hybrids is enough, where the RHS publishes
  the names, what goes wrong when they are read into a spreadsheet, and how to check a
  name in the register. **Left out:** a sample file in the repository, since git passes
  over every `.csv` here on purpose and three rows in the guide do as well; a command
  that reads the RHS's files or checks a list against the register, which would be a
  second program to keep working against someone else's website; and any word on what
  the RHS allows, which is for each person to read there.
- **What the register taught**, for whoever checks a list against it again. It shows
  twenty hits to a page. A grex registered twice has a year or a registrant after it in
  brackets (*Taida Sweet (1996)*, *Firetail (Roper)*), so a search for the exact name
  finds nothing though the name is right; two names were nearly removed for that. It
  holds no letter outside the western European ones, and shows a question mark for any
  other. It can be asked by its web address, one name at a time.
- **The file is not in git and is not part of Talisia.** It is a compilation of the
  RHS's own published lists, the repository is public, and it is 17 MB of data, not
  source. As with Kew's file, a lookup file is built from it in the data folder:
  `manage.py build_grexes FILE` makes `grexes.sqlite3` (12 MB, under a second).
  Without it nothing here shows and nothing else changes. Unlike Kew's file it cannot
  be downloaded again, so the CSV itself has to be kept safe by whoever made it.
- **The file's shape** is two columns named as Talisia names the parts of a name:
  `botanical_name` for the genus alone and `cultivar` for the grex. Other columns are
  ignored. A row with either blank, or with more than a genus in the first, is passed
  over, and a grex listed twice is kept once.
- **Which list a name goes to.** Kew is asked about the Latin part exactly as before;
  for a hybrid that is the genus, which gives the family and group. The grex list is
  asked as well when the name is a genus alone followed by a grex, by the same rule as
  the register link, and the genus is one the list has. The family is not consulted:
  a Hoya with a garden name finds no Hoya in the list and nothing is said. While a
  name is typed, both lists answer, twelve names in all. A species is written small
  and a grex with a capital, so the first letter after the genus says which is meant
  and comes first, and the other list fills the room left. No grex is suggested until
  the genus is typed whole, or *Catt* would offer three thousand Cattleyas.
- **What Check name says**, in a panel under Kew's: that the grex is in the list; or
  how the list writes it, when it was typed another way (other capitals, `Mem.` for
  *Memoria*, the grex in quotes, an abbreviated genus); or the other genera that have
  that grex, when this one has not; or the nearest spellings in the genus, found as
  Kew's near spellings are; or that it is not in the list, *which does not hold every
  grex*. Each name offered is a link that checks that name with the clone as typed,
  like *Use the accepted name*. Nothing in the form is changed by the list and the
  name's status stays *Genus matched, no species given*.
- **An abbreviated genus** is one that ends in a full stop and is not itself in the
  list. It fits a genus when its letters are letters of the genus, in the same order
  and starting with the first: `Blc.` fits Brassolaeliocattleya, `Mtssa.` Miltassia.
  That needs no table of abbreviations, and since the grex has to match as well it
  seldom fits the wrong genus. A grex found that way is offered spelled out; choosing
  it lets Kew find the genus and fill in the family, which an abbreviation never got.
  The spelled-out name is often too long for a label, and the name for labels is
  where the short form then goes.
- **Old genera.** The list holds each name under the genus it was published in, so
  it has both *Brassolaeliocattleya Tainan Gold* and *Rhyncholaeliocattleya Tainan
  Gold* and cannot say which is current. The register link on the plant's page can.
- **A grex typed without capitals** reads as a species (`Cattleya bow bells`). When
  Kew has no such species and the list has a grex in exactly those words, it is
  offered. A near spelling is not, so that a misspelled species is not taken for a
  grex.
- **Only a name new to Talisia** is looked up. One already recorded was settled when
  it was added, and a panel on every further plant of it would only nag.
- **Left out:** a name status of its own for a grex found in the list; taking the
  family from the list; a grex's parents, which the file does not hold; suggestions
  while typing after an abbreviated genus, because a browser hides suggestions that
  do not contain what was typed; one-letter abbreviations (`C.`, `V.`), which Talisia
  does not read as a genus; and running the list over the names already recorded.
- **The parts**, so that the whole can be taken out again: `collection/grexes.py`,
  the command `build_grexes`, `split_grex` in `names.py`, the lines in `suggestions`
  (`forms.py`) and `name_suggestions` (`views.py`) that name `grexes`, the last block
  of `_name_found.html`, a line at the foot of `add_plant.html`, and `GrexListTests`.
- **Found on the way:** a name under a hybrid genus was being saved with no Latin
  part. The list makes that more likely to be met, since it offers names under their
  full hybrid genus. It was put right the same day: see the next heading.

**Checked** on a copy of the collection as it stood that day. Of its 27 orchid names
that are a genus and a grex, 7 are in the list as typed, 8 are there written another
way (most with the genus abbreviated), 8 are there under another genus only, and 4 are
not in it. Asked about all 766 names outside the orchids, the list says nothing. The
slowest lookup of the collection's names took 5 ms, and a near spelling in the largest
genus, Phalaenopsis with 15,000 grexes, 20 ms. On Add plant in a browser an abbreviated
name was offered spelled out, and the name chosen came back with the family from Kew
and *is in the orchid grex list*.

### A hybrid sign in front of a genus (2026-12-24)

A fault found while the grex list was tried. Kew writes a genus that is itself a hybrid
with the sign in front (*× Brassocattleya*, *× Fatshedera*), and Check name copied
Kew's spelling into the name box. A name was split by taking its first word for the
genus, so after a sign no genus was found: the name was saved with no Latin part and
the whole of it as the cultivar. It then had no italics, was looked up nowhere, and
its link to the orchid register searched for the genus as if it were the grex. Kew
marks 411 of the grex list's 603 genera as hybrids, so most orchid hybrids typed under
their full genus were heading that way. One name in the collection had been saved so.

- **A sign in front of a genus is now read**, whether typed as the sign or as an `x`
  and a space, and with or without a space after it.
- **Before a species it stays.** `× Fatshedera lizei` is the Latin part, in italics,
  and the name is marked as a hybrid. That is the botanical spelling and Kew's.
- **With no species it is left off.** `× Brassocattleya Maikai 'Mayumi'` is written
  `Brassocattleya Maikai 'Mayumi'`, and so are a cultivar on a hybrid genus, such a
  genus with `sp.`, and the genus alone. The orchid register and growers write a grex
  that way. It also keeps the genus as the first word of the name, which is what the
  register link, the grex list and the filing of names go by, and saves two characters
  on a label. Such a name is not marked as a hybrid, no more than a grex typed without
  the sign ever was. The panel still quotes the genus as Kew writes it.
- **The name box shows what will be saved.** What Check name puts there is Kew's
  spelling read by the same rule as a typed name, where it used to be Kew's spelling
  as it stood.
- **Names already recorded** with a sign in front are split again by a migration
  (`0029_hybrid_genus_sign`), in the way `0008` did for `sp.`: the parts are put right,
  and the name loses its sign where the rule says so, unless another name is already
  written that way. Then it keeps its spelling, and Spring cleaning's merge is the way
  to make the two one. A label already printed for such a plant still shows the sign;
  the plant is not put back among the labels to print.
- **Left out:** a sign typed as a small `x` before a genus also typed small
  (`x brassocattleya`), which is still not read as a name; and any record, for a name
  with no species, that its genus is a hybrid.

**Checked** on a copy of the collection: the migration changed one name of 940, which
then had its genus in italics and a register link that searched for its grex. The two
other names with no Latin part do not begin with a sign and were left alone. On Add plant, a
grex typed under a hybrid genus, with the sign or without, came back without it and
with the family from Kew; *Fatshedera lizei* came back as *× Fatshedera lizei*, and
*Citrus junos* as *Citrus × junos*, as before.

### Version 0.5 (2026-12-24)

The author asked for a version tag once the list of grexes and the fix for hybrid genera
were on the server and tried there. The README says 0.5, and CHANGES.md is headed *0.5 ·
24 December 2026* in place of *Since 0.4*. Nothing else was changed for it: the README's
account of what Talisia does was brought up to date with the public index and again with
the list of grexes, the two changes since 0.4 that a newcomer would look for there.

### Not built yet

Gathered from the notes above, roughly in the order they are likely to matter:

- **The link from a synonym to its accepted name** (§4, Taxon). The review of names already
  recorded is built, as a command and two filters.
- **Change history** of edits to accessions and plants. A move or a change of status made
  on the Edit page is in the plant's history; other edits are not recorded, and an edit
  made in the editing screens leaves only Django's own log.
- **Import as a screen**, with column mapping, and **re-import that updates** existing
  plants instead of refusing (§8). CSV export exists for plants only.
- **The map** (phase 4; no positions are recorded). Of the **public catalogue** (phase 5)
  the plant page from a QR code and the index of the plants are built; searching it,
  pictures on it and a page for each name are not. The Swift app and its API (phase 6)
  are set aside, not waiting to be built.
- **The rest of the fresh look at the interface** (2026-12-13): the three changes it
  proposed that were not chosen, listed under that heading above.
- **For photos:** a chosen picture to represent a plant in lists, and bulk import of
  existing pictures.

## 11. Open questions

1. **Positions within a room.** `Loc` is a room. Which rooms need finer positions, and what
   are they called there (bench, shelf, zone)? Deferred to a later discussion.
2. **Dead plants in the old data.** Plants already deleted from the spreadsheets are gone;
   is there any older copy worth importing to recover them, or do we start from the living?
3. **Institutional requirements.** Public pages run for an institution will likely need to
   meet accessibility standards. The public pages were checked against WCAG 2.1 level AA on
   2026-12-08 (§10), without a screen reader, and four points were left for later. Still
   open: an IT department's rules on hosting and logins (SSO).
4. **Photos.** Built for new pictures (§10). Still open: are existing photos to be imported
   in bulk, and how would each be matched to its plant?
5. **Outdoor locations.** How should outdoor places be named and nested (garden beds, building
   surrounds, lawns)? Which outdoor plants are in scope: every tree, or selected specimens?
6. **Provenance.** Kept in notes for now; revisit whether wild-origin detail needs its own fields.
