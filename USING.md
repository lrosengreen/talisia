# Using Talisia

How to run Talisia and what each part of it does, for whoever looks after a collection
with it. What Talisia is, in brief, is in [README.md](README.md). Putting it on a server
is in [DEPLOY.md](DEPLOY.md). Why it is built the way it is, is in [DESIGN.md](DESIGN.md).

## Setting it up on a Mac

    python3.13 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python manage.py migrate

## Running it

All commands are run from the project's folder.

    .venv/bin/python manage.py runserver

Then open <http://localhost:8000/collection/login/> and log in, which leads to the plant
list. Without a login, <http://localhost:8000/collection/> is the public index of the
plants (see *The public index*), and the bare address is the public front page; each has
a small *Log in*. Wherever you are
once logged in, the name *Talisia* at the top of a page leads back to the plant list.
Stop the server with Ctrl-C.

On a phone the top bar shows *Plants*, *Add plant* and *Check*; the other pages open
from *More*.

The first time, create your own login (an administrator, which can do everything,
including adding other people's logins):

    .venv/bin/python manage.py createsuperuser

## Importing a spreadsheet

Save the spreadsheet as CSV, then look at what the import would do without saving anything:

    .venv/bin/python manage.py import_csv "path/to/file.csv" --dry-run

The report lists the batches it would group into accessions and anything it could not read.
When it looks right, run the same command without `--dry-run`.

| Option | Effect |
|---|---|
| `--dry-run` | Show the result, save nothing |
| `--replace` | Delete every collection record first, then import. Logins are kept |
| `--add` | Put the file's plants beside the ones already there, which are left as they are |
| `--subcollection GH` | The letters of the subcollection the plants belong to. It must exist already |
| `--place "12=Greenhouse > Room 12"` | Where the plants with location code `12` in the file are. Repeat for each code |
| `--no-batches` | One accession per row; no grouping |
| `--year 2027` | Year used in the numbers of plants with no acquisition date and no year in their old number. Without it, the year of the import. To change it afterwards, before labels are printed: `manage.py set_year 2027 --subcollection LR` says what would change, and the same command with `--save` makes the change |

Importing into a database that already holds plants is refused unless `--replace` or
`--add` is given, because importing the same file twice would create duplicates. Updating
existing plants from a re-imported file is not built yet.

`--add` is for a second spreadsheet: the plants of another part of the collection, which
go in beside the first (see "Subcollections" below). Either everything in the file is
saved or nothing is. Numbers are never shared between the two: where an old number such
as `2019-65` is already in use, that plant gets the next free number in 2019, and the
report lists every such change.

## Adding plants

**Add plant** in the top bar is the way to enter a new plant. Type the scientific name,
with any cultivar, and choose *Check name*. Talisia looks the name up in Kew's World
Checklist of Vascular Plants and fills in the author, family, group and native range; all
of them can be changed. When Kew accepts the name and nothing about it is in doubt, *The
name* is folded to one line, which says whether there is a common name; *Show the
boxes* opens it. Saving creates whatever is needed: the family, the name, the source
and the accession, with as many plants as you asked for (`LR2026-42/A`, `LR2026-42/B`, …).

If the new plant wants something doing, such as repotting, write it in **To do**, above
*Notes*. It goes on the To do list (see *To do*, below); with several plants, each gets
the job.

If plants of that name are here already, the latest are listed under the name, each with
its date, source and place. A new plant with the same name and the same date acquired or
old number as one of them is not saved at once: Talisia shows the plant it may be. So is
one added within a day of another of its name, when neither has a date or an old number.
Open the plant shown, or choose *Add it as another plant*.

### More plants for an accession

When more plants of an accession turn up, or one is divided, open any plant of that
accession and choose **Add plants to this accession**. The new plants take the next
letters (`/C`, `/D`, …). The form asks whether they arrived with the others or are
divisions or cuttings of that plant. Old numbers can be given for each, with commas
between: `665, 666`.

### Names without a species

Not every plant has a full species name. For `Medinilla sp. 'Gregori Hambali'`, `Hoya
'Mathilde'` or `Paphiopedilum Maudiae`, Talisia looks up the genus alone and fills in the
family and group; the author and native range are left for you, because the genus's own
do not describe the plant. "species" or "sp" typed after a genus is written `sp.`, and
`spp.`, `hybrid` and `unknown` are understood the same way. On labels the genus is the
part in italics.

Some genera are themselves hybrids, and Kew writes those with the sign in front:
*× Brassocattleya*, *× Fatshedera*. Talisia keeps the sign before a species, so
`Fatshedera lizei` comes back from *Check name* as `× Fatshedera lizei`. With no species
it leaves the sign off, as growers and the orchid register do: `× Brassocattleya Maikai
'Mayumi'` is recorded as `Brassocattleya Maikai 'Mayumi'`, whether or not you type the
sign. An `x` and a space in front of the genus is read as the sign.

### Location and photos while adding

The Location field starts as the place you put the last plant you added, for two hours
after adding it, and says so underneath. Saving a plant with no location shows a reminder.
**Add photos of the plant** in the same form takes pictures that are saved with the plant;
when several plants are added at once they go on the first.

### Plant numbers

A number such as `LR2026-42/A` has four parts: letters for the collection (or the part of
it the plant belongs to, see "Subcollections"), the year the
plant was acquired, a serial within that year, and after the slash a letter for each plant
of the accession. Everything before the slash is the accession number. Search finds a
plant however the number is typed: with or without the prefix, with or without the slash.

Two lines in `talisia.env` control numbering:

    TALISIA_NUMBER_PREFIX=LR
    TALISIA_NUMBERS_MAY_CHANGE=yes

The first is the prefix given to new accessions. The second is for the period when a
collection is first being entered: while it is there, correcting an accession's
acquisition date to another year gives it a new number in that year. The old number still
finds the plant and is noted in its history. Remove that line when the collection is
entered, and numbers never change again.

### Subcollections

A collection can have parts that belong to different owners, each with letters of its
own: `LR2024-12/A` and `GH2024-13/A`. Add the second part under *Edit records →
Subcollections*, with a name and its letters. From then on Add plant asks which part a new
plant is for, the plant list can be narrowed to one part, and the Value page says what
each is worth. With only one subcollection none of this is shown.

All parts share one run of numbers, so that a plant can change hands and keep the rest of
its number. **Transfer**, on a plant's page, passes it to another part: `LR2024-12/A`
becomes `GH2024-12/A`. Its history, photos and QR code stay; it needs a new label, since
the number is printed on it; and the old number still finds it. The same step can record
where the plant has gone, and take other plants of its accession along. To undo a
transfer, transfer the plant back.

### Reading a label from a photo

Add plant can also start from a photo of a nursery tag or pot label. The photo is sent to
Anthropic's Claude, which reads the name and anything else on the label (common name,
family, where native, nursery, price, date, an old number); the name then goes through the
same Kew check. If the label's number matches a plant already recorded, the page says so
and links to it. The photo is not kept. Each reading costs about a cent.

This needs an Anthropic API key, from <https://platform.claude.com>, in a file named
`talisia.env` beside `manage.py`:

    ANTHROPIC_API_KEY=your-key-here

Git ignores that file. Never put the key anywhere else in the project. Without a key the
option to photograph a label is simply not shown, no conservation status is looked up,
and the button that proofreads a description is not there.

To use OpenAI's GPT for all of these instead of Claude, install its package once:

    .venv/bin/pip install "openai>=3,<4"

and put these two lines in `talisia.env`, with a key from <https://platform.openai.com>:

    TALISIA_AI_SERVICE=openai
    OPENAI_API_KEY=your-key-here

Then stop Talisia and start it again. To go back to Claude, put a `#` in front of the
first of the two lines. The pages say which service is in use.

## Checking names against Kew

Add plant and Edit suggest names from Kew's list as you type, after three letters, and
look a name up when you choose *Check name*. That needs a lookup file that is built once,
and again whenever you want Kew's latest names. It downloads about 85 MB from Kew and
takes a minute or two:

    .venv/bin/python manage.py build_names

Without that file Add plant still works; the details are simply typed by hand.

Names that came in from a spreadsheet were never typed into Add plant, so they have never
been checked. To check every name in the collection at once:

    .venv/bin/python manage.py check_names

That only reports: how many names Kew accepts, how many are synonyms, how many it does not
know, and how many are in a different family from Kew's. Nothing is changed until it is
run with `--save`, which records each name's status and fills in what a name lacks and Kew
has (author, Kew ID, native range, family). It never replaces what is recorded and never
changes a name. The plants to look at afterwards are in the plant list, under
*Missing… → Name is a synonym* and *Name not found at Kew*. A plant's number there opens
its page at the name. Choose *Check name*: for a synonym the page offers *Use the
accepted name*, and for a name Kew does not know it lists similar ones under *Did you
mean*. Nothing changes until you choose Save. A name you mean to keep as it
is leaves those lists when its *Name status* is set to *Set by hand* in *Edit records →
Taxa*; `check_names` leaves such a name alone from then on.

Kew's list knows an orchid hybrid only by its genus. For an orchid named by genus and
grex (*Cattleya Lake Tahoe 'Blue Sky'*), the *Name* line under *Also recorded* on its page
has *Look up in the orchid register*, which opens the Royal Horticultural Society's
register in a new tab, searched for the grex. The search leaves the genus out, because
the register files many a grex under a newer genus than the one on the label, so the list
it shows can hold the same grex name in several genera. Talisia takes nothing from it:
what you find there is yours to type in.

### A list of orchid grexes

The register cannot be downloaded, and Talisia comes with no list of grexes: each
collection brings its own. If you have such a list as a spreadsheet, Talisia can suggest
and check orchid hybrids from it. *Making a list of grexes*, below, says how to put one
together; a short one, of the hybrids you grow, is enough to start. Save the list as a
CSV file with a column `botanical_name` holding the genus and a column `cultivar`
holding the grex, one grex to a row; any other columns are ignored. Then build the
lookup file from it, giving the file's place:

    .venv/bin/python manage.py build_grexes ~/Desktop/orchid-grex.csv

That takes a second, and is run again whenever the list has changed. The foot of Add
plant then says how many grexes there are. The CSV is yours alone: it is not part of
Talisia and cannot be fetched again as Kew's list can, so keep it with your backups.

With the list built, Add plant and Edit suggest grexes once the genus is typed. Type
the grex with its capital, *Cattleya B*, and grexes come first; small, *Cattleya b*,
and Kew's species do. *Check name* then adds a line of its own under Kew's:

- *is in the orchid grex list*: the name is spelled as the list has it.
- *The orchid grex list has this grex as*: the list writes it another way. That is
  usually an abbreviated genus, which it spells out (*Den.* as Dendrobium, *Blc.* as
  Brassolaeliocattleya), or *Mem.* for *Memoria*. With the genus spelled out, Kew
  finds it and fills in the family. Such a name is often too long for a label; the
  short form can go in *Name for labels*.
- *is not in the orchid grex list under* that genus, with the genera it is under. A
  grex moves when its genus is renamed, and one name can belong to unrelated crosses
  in several genera, so see which is yours.
- *Did you mean*, with the nearest spellings in the genus.
- *is not in the orchid grex list, which does not hold every grex*. Older grexes in
  particular may be missing; the orchid register itself is the place to look.

A name offered is a link: choose it to check that name, with the clone's name as you
typed it. Nothing is changed unless you do. An abbreviation has to end in a full stop
to be recognised, and a single letter (*C.*, *V.*) is not. Only a name new to Talisia
is looked up; one already recorded is left as it is.

### Making a list of grexes

Talisia's code is free to copy, but a list of grexes cannot come with it. The names are
registered with the Royal Horticultural Society, whose register can be searched one name
at a time and not downloaded, and a list drawn from what the RHS publishes is the RHS's
work, not Talisia's to hand on. So whoever runs Talisia makes their own list, keeps it
with their backups, and keeps it out of any public copy of the code. Git, as set up
here, passes over every `.csv` file.

**The file** is a spreadsheet saved as CSV in UTF-8, with the names of its columns in
the first row:

    botanical_name,cultivar,source
    Cattleya,Bow Bells,register
    Paphiopedilum,Maudiae,register
    Rhyncholaeliocattleya,Tainan Gold,my own label

- `botanical_name` is the genus, in full and as one word: `Rhyncholaeliocattleya`, not
  `Rlc.`. Talisia works out the abbreviations from the full names.
- `cultivar` is the grex as it is registered, with its capitals and accents and
  without quotation marks. *Memoria* is written in full.
- Any other column is ignored. One that says where each name came from is worth
  having on the day a name is doubted.
- A row with no genus or no grex is passed over, and so is one whose genus is more
  than one word. A name that is there twice counts once.

**It need not be long.** A list of the hybrids you grow, typed from their labels and
checked in the register, already gives suggestions and a spelling check for those. Add
rows whenever you like and build the lookup file again; that takes a second. Talisia
asks the list only about a genus the list has, so a short list says nothing, right or
wrong, about a hybrid in any other genus.

**Where the names come from.**

- *One at a time,* from the register itself, at
  <https://apps.rhs.org.uk/horticulturaldatabase/orchidregister/orchidregister.asp>.
  That is enough for a short list.
- *Many at once,* from the supplements the RHS publishes: several a year from
  2000 to 2022 and one a year since, as PDF files, under *Orchid hybrid registers and
  supplements* at
  <https://www.rhs.org.uk/plants/horticulture-hub/plant-registration/orchid-hybrid-registration>.
  In a supplement each genus has a table of the grexes registered in that time: the
  name, its parentage, and who registered it. The names are the new grexes. The
  parentage names older grexes, and that is the only way these supplements reach back
  before 2000.

The list Talisia was first used with was read from the supplements for 2000 to 2026:
about 75,000 names from the tables of registrations, 16,000 older ones that are named
only as a parent, and a few looked up in the register, 91,000 in all. A grex
registered before 2000 and not bred from since is not in it.

**Reading the supplements** by hand is not practical: there are some ninety files. A
script or an AI assistant can pull the tables out into a spreadsheet. Whatever does
the reading makes the same few kinds of mistake, so look for them before building:

- a heading stuck to the name below it (`NAME PARENTAGE REGISTERED BYPompei`,
  `CYMBIDIUMAtropos`);
- a footnote's number left on the end of a name (`Rolita 4`, `Handbell1`). A few
  grexes do end in a number, so check before removing one;
- a long name split over two lines of the table, so that its first half stands as a
  name of its own and its second half is joined to the next name;
- a note that is not a name: `unreg`, `misapplied`, `reserved`;
- one grex in a genus in two spellings (`K S Amber` and `KS Amber`), often once from
  a table and once from a parentage;
- a letter that only looks right, such as an apostrophe or an accented letter from
  another alphabet. Nothing typed on a keyboard will match it.

Sorting the names, and searching for a digit at the end of a name, a capital in the
middle of a word, a word all in capitals, and names that are the same once spaces and
marks are left out, finds most of them. In the list of 91,000 names, 176 rows needed
changing.

**Checking a name in the register** can be done by its address, with `+` for each
space:

    https://apps.rhs.org.uk/horticulturaldatabase/orchidregister/orchidresults.asp?grex=Tainan+Gold&wild=on

With `&wild=on` at the end the register shows that grex, exactly so spelled, in every
genus that has it. Without it, it shows every grex with that text in it, *Tainan Golden
Bay* as well. Four things to know before calling a name wrong:

- It shows twenty names to a page.
- A grex that was registered twice has a year or a registrant after it in brackets,
  as in *Taida Sweet (1996)* and *Firetail (Roper)*. Asked for the exact name, the
  register then finds nothing, though the name is right. Ask again without `&wild=on`.
- It holds no letters beyond the western European ones and shows `?` for any other,
  and it writes *and* where a name has *&*.
- It files a grex under the genus used now, which may not be the one on your label.
  Both were right in their day. The list can hold the grex under each, and *Check
  name* says which genera it has it under.

Ask it for names one after another and not thousands at once; it is the RHS's own
website. What was found wrong in that first list, and how it was checked, is in
`DESIGN.md` under *A list of orchid grexes*.

**Then build it,** with `build_grexes` as above, and again after every change to the
file. On a server the file is copied over first: see *Everyday commands* in
`DEPLOY.md`. The lookup file is not in a backup, since it can be built again. The CSV
cannot be fetched again, so that is the file to keep safe.

## Photos of plants

**Add photos** on a plant's page takes pictures from the phone's camera, its photo library
or files, up to twelve at once. They are reduced to a sensible size, turned upright and listed on
the plant's page; tap one to see it large, to give it a caption or correct its date, or
to mark it *Private*. A Manager can delete it there too. Where a picture was taken is not
kept. A photo is also shown on the plant's public page, to anyone who scans its label,
unless it is marked *Private* (see *The public page*). Nowhere else is a photo shown to
someone who is not logged in.

*Edit records → Photos* lists every photo, small, with its plant beside it, and fits a
phone. To change several at once, tick the box at the left of each, choose **Make selected
photos public**, **Make selected photos private** or **Delete selected photos** in the
*Action* box above the list, and press *Go*. Deleting asks first, and is for managers.

The files are stored in a folder named `photos` beside the database. `backup_database`
copies the database only, so back that folder up as well. For Talisia on a server,
`deploy/pull_from_server.sh --save` saves both in one file; see *Backups* in `DEPLOY.md`.

## Finding a plant

**Plants** in the top bar lists the plants in the collection, fifty to a page. Search
looks in the number, the name, the common name, the family and where the plant is
native, and finds an old number typed whole. Several words narrow the search. The menus
beside it narrow the list by status, subcollection, location, group, family and the
result of the last check, and *Clear filters* shows everything again. A column's heading
sorts the list by that column. A plant's number opens its page.

The list starts with the living plants. To see those that have died or left, or that
have not been found yet (*Unknown*), choose that status in the first menu, or *All,
including dead*.

## Finding plants with something missing

The **Plants** list has a *Missing…* filter: no location, no value, no date acquired, no
source, no family, no common name, no native range, or no photo. It also finds the plants
whose name is a synonym or was not found at Kew, once `check_names` has been run (see
*Checking names against Kew*), and those whose name is too long for a label. It combines
with the search box and the other filters. The Value page links straight to the plants
that have no value. On a phone this and the other filters are folded away under
*Filters*, beside Search, until one of them is in use.

Some plants have no date to find: there is no record of when they came and nobody to ask.
For those, tick *There is no record of the date* under the date on the plant's Edit page.
The date stays blank and the plant leaves the *no date acquired* list. If a date turns up
later, type it in and the tick goes. For a plant whose source nobody knows, a source named
*Unknown* does the same for *no source*.

## Checking plants

**Check** in the top bar is for inventory. Open a location and tick off its plants one by
one, with *Here* or *Not found*. A wrong tap is fixed by tapping the other. For a plant
that has died or stands somewhere else, tap its number and change its status or its
location on its page; both go into its history. A plant's own page has no check on it.

Pressing the same button twice for a plant on the same day adds only one entry to its
history. A different answer is always recorded.

The Check page counts the plants checked since a date, thirty days ago unless you set
another with *Count checks made since*: set it to the day a round began. For each
location it says how many plants are checked and how many were not found at their last
check; that number, and *All plants not found at their last check* at the foot of the
page, list them. In a location, *Show only plants still to check* hides the ones already
done. *Find*, at the top, goes straight to a plant by its number, old number or name.
Only living plants are on these lists.

### The first inventory

This is temporary, and will be taken out when the first pass through a collection is
done. *First inventory: find plants by their old number*, on the Check page, is for the
first walk through a collection that came from a spreadsheet, whose plants still carry
tags with their old numbers.

Before you start, the page offers to set every plant that has never been checked to
*Unknown*: on the books, but not yet seen. Then choose where you are, type the old
number from a plant's tag and choose *Found*. The plant is recorded as alive and present
there, and put down as needing a new label. Digits are enough: `2019142` finds
`2019-142`. *abc* brings up the letter keys, for a tag with letters in its number.
*Undo* takes an entry back, and the plant just found has a box for a To do.

A name typed in the box opens Add plant for it. Where an earlier list of old numbers has
been put beside the database, a number or name on that list is offered with what the
list says of it, and can be added as a new plant at one press, with *Take a photo* for a
picture of it straight away.

Labels are made only for plants that are alive, so they are made for the plants that
were found. Plants still *Unknown* are off the Plants list until you choose that status
there.

## To do

A plant's page has a **To do** box, under *This plant*: a line saying what wants doing for
that plant, such as *remove pot weeds and trim dead branches*. Save it empty to take the
job away. Add plant has the same box, for a job seen as the plant is entered.

**To do** in the top bar lists every job, place by place. *Open the checklist* shows the
same jobs on a page made for phones: tap a job when it is finished, and tap it again to
take that back. Finished jobs then appear under *Done* on the To do list, with when each
was ticked, and a manager wipes them with *Clear the … done*. They are not kept anywhere.

**People without a login** can use the checklist too, from an address that the To do list
shows to managers (it has to be set up first: see *Everyday commands* in `DEPLOY.md`).
Anyone who has the address can read the jobs and where the plants are, and tick jobs off,
so give it only to those who do the work. Values, sources, notes and history are never on
it. The job itself is shown as you wrote it, so leave anything private out.

**To work from a document instead**, *Copy the list* copies the jobs still to be done, ready
to paste. Each plant's number is a link there: it opens the plant's working page for
someone logged in to Talisia, and its public page for anyone else. To have boxes to tick in
Google Docs, select the pasted lines and choose *Format → Bullets & numbering → Checklist*.
Once the list is in the document, a manager chooses *Clear these …*, which wipes the jobs that
were shown, so copy first.

## Editing a plant

A plant has one page, headed *Edit*, and everything about the plant is on it. A plant's
number on the **Plants** list opens it, and so does a scanned label, for someone who is
logged in. From top to bottom it has:

- the links to *Add plants to this accession*, *Transfer*, *Move to another accession*,
  the *Public page*, which shows what a visitor sees, and *Remove or merge*;
- *Add photos*, and the plant's photos;
- the boxes, with *Save* always at the foot of the screen: first *This plant* (where it
  is, its old number, its status, its value if your login may see values, a job to do,
  notes), then *The name*, then *The acquisition*;
- *Also recorded*: what there is no box for, such as when it was last checked and whether
  its label has been made, with *Needs a new label*;
- the other plants of its accession, and its history.

Opened from a list, the button reads *Save and go back to the list*, and does; otherwise
*Save* stays on the page. Adding photos
loads the page afresh, so save what you have typed first; the page asks if you have not.
Someone whose login may not edit plants sees the same things to read, with no boxes.

Dates are typed month/day/year, and the slashes are put in as you type the digits. A
date in the future, or before 2000, is asked about before it is saved.

If a box holds something that cannot be saved, nothing is saved, and the page comes back
with *Not saved* at its top. The line names the box and says what is wrong with it; tap
the box's name there to go to it. Add plant does the same, with *Not added*.

To give a plant a different name, type it and choose Check name; the page then asks whether
only this accession is meant or every plant of the old name. To work through what plants
lack, choose it under *Missing…* on the Plants list: there a plant's number opens the page
at the box for what is lacking, and for *No photo* at the top, where photos are added. The
list also says how many accessions and families its plants make up. The rarely needed
fields are under *Edit records*, on the **Utilities** page.

### What came from a source

Open a source under *Edit records → Sources* and its page lists every accession that came
from it, with its name, date acquired and plants. An accession's number opens it in Edit
records; a plant's number opens the plant's page. A plant that is not alive says so in
brackets. The search box of *Edit records → Accessions* also finds accessions by the name
of their source.

### Merging records that are really one

A source typed two ways (*Andy's Orchids* and *Andy' Orchids*) makes two sources. Under
*Edit records → Sources*, tick both, choose **Merge selected sources** in the *Action* box
and press Go. The next page asks which one to keep; the accessions of the other become its
own and the other is removed.

Plants entered as separate accessions that in fact arrived together are merged the same
way under *Edit records → Accessions*. The accession you keep keeps its number, and its
plants keep theirs. The plants of the others take that number with the next free letters,
so they need new labels; their old numbers still find them, and their history says what
happened. A date, source or other detail that the kept accession lacks is taken from the
others, and notes are joined. Accessions with different names are not merged: correct the
name first, on a plant's page.

A merge cannot be undone, and since it removes records it is for a Manager, not a Worker.

### Moving a plant to another accession

The other way round: plants entered as one accession that did not arrive together. Open
one of the plants that belongs elsewhere and choose **Move to another accession**. The
page lists the other accessions of the same name, with their dates, sources and plants,
and *A new accession*. Tick any other plants of the accession that go with it, and press
Move.

The plant takes the number of the accession it joins, with the next free letters, so it
needs a new label; its old number still finds it, and its history says where it came
from. Everything else about the plant stays: history, photos, location, value, QR code.

A new accession starts as a copy of the old one, with its date, source, notes and
description, under the next free number of the same year. Correct what differs
afterwards, on the plant's page. To split one accession into several, move
each group in turn; the plant list, searched for the name, is the quickest way from one
plant to the next.

To undo a move, move the plant back: it gets its old number again. An accession left with
no plants is kept; if it is not wanted, remove it as below.
Only accessions of the same name are offered, and like merging this is for a Manager.

### A plant that has left, was recorded twice, or was entered by mistake

Open the plant and choose **Remove or merge**, the last of the links under its number.
The page has three parts.

**It has left the collection.** Choose what happened: *Dead* (it died), *Donated* (it was
given away) or *Removed* (it was thrown out, or left some other way). Say in *Note* who it
went to, or why, and press *Remove from the collection*. The plant leaves the lists and
the counts. Its record, photos and history are kept, and the history says what happened,
with your note. This is how a plant is de-accessioned, and anyone who may edit plants can
do it. To bring a plant back, set *Status* to Alive on its page. The plant list shows the
plants that left when you choose their status in its filter.

**It is a second record of a plant.** The other plants of its name are listed. Beside the
one that is this same plant, choose *The same plant as …*. A page asks which record to
keep: the one whose label is on the plant. Where that record has a blank, the blank is
filled from the other (old number, place, value, a job to do), and the other's photos,
history and notes become its own. The other record is then removed, and its number still
finds the plant. This cannot be undone, and it is for a Manager. If the two records have
different names, correct the name on one of them first; they are then listed.

**It should never have been entered.** *Delete* opens a page that says what is deleted with
the plant, and lists the other plants of that name, before anything is done. The accession
goes too if it has no other plant. This cannot be undone, and it is for a Manager. Do not
delete a plant that was entered twice: merge it, as above, and nothing it says is lost.

### Spring cleaning

*Utilities → Spring cleaning* looks through the whole collection, each time it is opened,
for three things. It changes nothing until you choose something, and each choice opens a
page that says what will happen before it does. It is for a Manager.

**Plants that may be recorded twice** are plants of one name, in different accessions, with
the same date acquired or the same old number. Each group is shown side by side, with what
differs in bold. Look at the plants, then:

- **One plant, recorded twice: keep one record.** Choose the record to keep: the one whose
  label is on the plant. Where it has a blank, the blank is filled from the other record.
  The other's photos, history and notes become its own, and an old number of the other is
  written in its notes. The other record is then removed, and its number still finds the
  plant. Throw away a label made for the removed record: its code no longer works.
- **Separate plants that arrived together: make one accession.** This is the merging of
  accessions described above; afterwards you are back on Spring cleaning.
- **Different plants:** do nothing. They are listed again next time.

Plants not yet found (*Unknown*) are left out, since nobody can say yet whether they are
second records. Two records of one plant that are not listed here can still be put
together, from the page of either: see *Remove or merge*, above.

**Names and sources spelled nearly alike** differ by a letter or two, or only by capitals,
spaces and punctuation. If a pair is one name, choose *Call them all …* for the right
spelling: *Edit* opens with the name filled in for every plant of the other spelling;
check it and save. If a pair is one source, choose *One source: merge* and say which to
keep. If they are two, leave them.

**Records with no plants** are accessions that no plant belongs to, and names and sources
that no plant has. A plant that died or has not been found still counts as a plant. Those
with notes start unticked. Untick any you want to keep, choose *Delete the ticked*, and a
page lists them before they are deleted.

### Clearing out records nothing uses

Spring cleaning, above, does this for accessions, names and sources. For families and
locations, and to look at one list on its own: in *Edit records*, the lists of accessions,
sources, names (*Taxa*), families and locations have a filter, **By use → Not in use**.
Tick the records to remove, choose *Delete selected* above the list and press *Go*; a page
asks before they are deleted. Do the accessions first: a source or a name counts as used
while an accession has it, even one with no plants.

Deleting is for a Manager.

## The public page

Someone who scans a label without being logged in sees a public page
for that plant: its name with the author, its common name, a special conservation status
if it has one, its photos (the twelve newest), a description if you have written one,
its family, where it is native, whether it is native or endemic to California, its
number, and where it is. A plant that has died or left says that it is no longer in the
collection, and its place is not given. The page never
shows the value, source, notes or history, and it has no login link. *Public
page* on a plant's page shows what a visitor would see. To keep a photo off it, open the
photo and tick *Private*. To hide a plant, or every
plant of a name, untick *is public* on it under *Edit records*. To hide every plant in a
place, untick *is public* on the place (see *Locations*). *California native* and
*California endemic* are ticked on the name, under *Edit records → Taxa*.

**For now, a visitor can add a photo.** This is temporary, so that helpers can add photos
without a login. The public page has *Add a photo of this plant*, which takes a picture
from the phone's camera or library. Such a photo is saved like any other, shows on the
plant's page at once, and is private until someone who is logged in has looked at it.
A plant that has died or left the collection does not ask for photos.
The plant list says how many are waiting and links to them: tick the box at the left of
the good ones, choose *Make selected photos public* and press *Go*; then tick the others
and choose *Delete selected photos*. Later they can all be found under *Edit records →
Photos*, added by *visitor*.
A visitor can send five at a time. At most ten are taken for one plant in a day and three
hundred in all. To stop it, see `DEPLOY.md`.

### Description

A short paragraph about the plant for visitors, written in the
*Description* box under *The acquisition* on Edit, or *This acquisition* on Add plant. It
belongs to the accession, so every plant of the accession shows it on its public page.

Put `*asterisks*` around a botanical name to set it in italics: `*Vitis vinifera*`. A
blank line starts a new paragraph. Nothing else is special.

The same text is printed on the accession's card; see *Cards* below. Two accessions of
one species each have their own copy of a description, so a change to one has to be
made on the other as well.

On Edit, **Proofread** under the box has the description checked by the same AI service
that reads labels. It corrects spelling, grammar and clumsy sentences and nothing else:
it adds no facts and cuts nothing. Each change is listed under the box, and the
corrected text is only put in the box. Look it over, change what you like, and choose
Save to keep it; Cancel leaves the description as it was. A press takes a few seconds
and costs about a cent. Without an API key the button is not there. Talisia does not
write a description for you.

On Edit, the line under the box counts the characters as you type, against the 500 or so
that a card holds at full size, and turns orange when the description is longer than that.

Saving a description that has changed, whether you typed the change or the button made
it, puts the accession's card back on the *Cards* list to be printed again.

## The public index

Anyone who opens `/collection/` without being logged in sees the public index: every
living plant that is not hidden, under its name. The front page leads to it with *Browse
the collection*.

- ***By family*** arranges the names by group and family. Tap a family to open it.
- ***A to Z*** lists every name under its first letter, with the letters at the top to
  jump by.
- **Tap a name** to see its plants, each with its number and where it is. A name acquired
  more than once is still one line, with all its plants under it. Tap a plant to open its
  public page.

Only living plants are listed. One from an old spreadsheet that no check has found yet
is not, and nor is one that has died or left. Places are shown here and on each
plant's public page, so name a place as you would to a stranger. The value, source, notes
and history are never shown. To keep a plant, every plant of a name, or every plant in a place off the index, untick
*is public* on the plant, the name or the place under *Edit records*; that takes away
the public pages of those plants too.

Logged in, the same address is the plant list. To see the index as a visitor does, add
`?view=public` to it: `/collection/?view=public`. *Log in*, at the foot of the index, is
the way from it to the plant list.

## Conservation status

Talisia looks up whether a species is endangered, threatened or
rare by asking Claude (or the AI service chosen instead), which searches the web (the IUCN Red List, the US Endangered
Species Act, then national and state lists) and reports the most serious listing with the
page it found it on. This happens by itself, in the background, when a name new to the
collection is added, and the answer is saved as found. A special status is shown on the
plant's public page with the authority that lists it: in red for anything endangered or
extinct in the wild, or ranked 1A, 1B.1 or 1B.2 among California's rare plants; in
yellow for threatened, vulnerable, rare and the like. *Least Concern* and similar are
recorded but not shown. Hybrids and names without a species are not looked up.

The status and who lists it are asked for in short, plain English, for readers who are
not botanists: *Endangered · IUCN Red List*, *Rare (1B.2) · California Rare Plant Rank*,
*Threatened · Mexico endangered species law*. A list other than the best known is named by
its place and what it is, and its official name is kept in the note on the name's record.
A name is looked up once, so one looked up before this was asked for (19 December 2026)
keeps the wording it got then, until it is corrected on Edit or looked up again.

The answer comes from an AI reading web pages and can be wrong. To correct one, change
*Conservation status* and *Listed by* in *The name* on the plant's Edit page; what you set
is not looked up over unless you ask. The **Conservation** page lists the names in the
collection that have a special status, with who lists each, a link to the page it was
found on, and how many plants have the name. Under each name:

- **Edit** opens the Edit page of a plant of that name, and saving comes back to the list.
- **Look up again** has the status searched for afresh, in the background: about a
  minute, and a few cents. Until the answer arrives the name says what it did, and its
  row says *In the queue*. Load the page again to see it. Other names of the same species,
  such as a cultivar, are looked up again with it. If the lookup fails, nothing is lost:
  the name waits among those not looked up. The new answer replaces what was there,
  including a status you set by hand; the message says what it was. A hybrid has nothing
  to look up, so it has Edit alone.

Below the list are the names not looked up yet, with a button to
look up the next 10, 25 or 100. They are looked up one at a time in the background, with
half a minute between one search and the next, so 100 take about two hours; only one such
batch runs at a time. Each lookup uses a few cents of API credit.
A status that comes in with an imported spreadsheet is not taken on trust: it is kept as
what the spreadsheet said, and the name is looked up before the others.
It needs the same API key as reading labels (see *Reading a label from a
photo*); without one nothing is looked up.

## Locations

Locations are added where they are needed: at the foot of the Check page, in Add
plant, and in *Or a new location* on a plant's page. Type the name; `Greenhouse >
Bench 3` makes Bench 3 inside Greenhouse, creating whichever of the two is missing. Renaming
and removing locations is done under *Edit records → Locations*.

**To hide a place from the public,** open it under *Edit records → Locations* and untick
*is public*. Every plant in it, and in any place inside it, is then left off the public
index and has no public page: a visitor who scans its label is told there is nothing to
show. A plant moved out of the place is on view again, and one moved into it is hidden.
Nothing changes for someone who is logged in. The To do checklist still names the place,
as the people doing the jobs need it. The list of locations shows which are hidden.

## Labels

**Labels** in the top bar makes a CSV file for the plants that still need a label. In Brother P-touch
Editor, connect that file as the database for a label template and place its columns on
the label; give the `qr_url` column to a QR code object. The first row of the file holds
the column names, and they never change, so a template keeps working. Besides the name,
number and QR address, each row has the common name, where native, the family, the date
acquired (as month/day/year), source, location and old number; `botanical_name` and
`cultivar` are the name in two parts. A label need not use them all: the one made for
this collection prints `label_name`, `common_name`, `plant_number` and the QR code. If
accented letters or the × sign come out wrong
in P-touch, try another *Text encoding*, at the foot of the Labels page.

About 36 characters of a name fit on a label four inches long. For a longer name, Add plant and Edit ask
for a **name for labels**: a shorter one that you choose, because what to leave out (the
cultivar, the species, all but the initial of the genus) depends on the plant. The
`label_name` column of the file holds it, or the whole name where none was needed, so
that is the column to put on the label. `scientific_name` is always the whole name, which
is also on the plant's public page. A doubt about the name, such as `(cf.)`, is printed
after it and counts towards the 36.

Making a label file is the last check. A plant whose name would not fit is left out of the
file and stays on the list of plants needing a label, unless you tick the box to include
those too. *Missing… → Name too long for a label* on the Plants list finds the plants in
question. To change the 36, set `TALISIA_LABEL_NAME_LENGTH` in `talisia.env`. After raising it,
`manage.py fit_label_names` lists the names that now fit and no longer need a shorter one.
Run it again with `--save` and they print in full; their plants that already have a
label go back among those needing one.

A plant with no date acquired is held back in the same way on the **Labels** page. The
year in its number comes from that date, so while a collection is still being entered
(`TALISIA_NUMBERS_MAY_CHANGE`, above) filling in the date can give the plant a new number,
and its label would have to be printed a second time. So it is left out of the
file and stays on the list until it has a date, unless you tick the box to include those
too. *Missing… → No date acquired* on the Plants list finds them. A plant marked *There is
no record of the date* is not held back, since its date is not going to change.

**Labels** takes the plants that have never had a label, everywhere, in one location, or
with no location yet, and remembers that they were exported. In a collection with
subcollections, *Labels for* at the top chooses one of them, so that its labels come out
as a file of their own, or *All subcollections*.

Each press of *Make a label file* makes a new file, holding only the plants of that
press. Labels made later the same day are never added to a file made earlier, so merging
the new file prints no label a second time. Under **Label files** the page lists every
file made today, with the time it was made and its number of plants, and the last one
made before today. The newest is first and is marked *newest*. Any of them can be
downloaded again, and *Undo* puts that file's plants, and only those, back among the
plants needing a label. Every file downloads as `talisia-labels.csv`,
so a layout linked to a file of that name picks up the new one without being changed.
On a server set up for it (see `DEPLOY.md`), the label file asked for last is also saved
there, and the Labels page gives the `scp` command that fetches it. To print a plant's
label again, choose *Needs a new label* on the plant's page; it then joins the plants
needing a label.

## Cards

A card is the description on paper, to stand beside the plants: the common name, the
botanical name, a special conservation status, the description, and the accession number
in small type at the foot. A card is 6 inches wide and 4 high, and there is one for an
accession however many plants it has. The heading is green and the status red or
yellow, as on the plant's page, so a colour printer is the one to use.

**Cards** in the top bar lists the cards that need printing: those never printed, and
those whose description, names, status or number have changed since. Only an accession
with a description and a plant in the collection has a card.

1. Choose *Show these cards for printing*. The cards open one under another, as they
   will print, one to a page.
2. Choose *Print*, in Chrome or Firefox. In the print window pick paper of 4 by 6
   inches (landscape, 6 wide), margins *None* and scale 100%, with headers and footers
   off, and one-sided. To make a file instead, pick *Save as PDF* as the printer.

   Print from Chrome or Firefox. Safari cuts off the top of every card and leaves the foot blank,
   whatever the paper's margins are set to; the page of cards says so too.
3. When the cards have printed, choose *Mark as printed*. They leave the list until
   something on them changes.

A long description is set in smaller type so that it fits its card. About 500
characters fit at full size, or about 640 where the name is one line with no
conservation status under it. To print one card
again, open the plant's page and follow *The card* under *Also recorded*; *show all*
on the Cards page shows every card.

Descriptions written outside Talisia, many at once, are put in with the command
`import_descriptions`; see `DEPLOY.md`.

## Value

**Value** in the top bar is there only for a login that may see values, which a Manager
may and a Worker may not. It gives the value of the living plants, how many of them have
a value, and a link to those that have none. Below are the totals by subcollection, group,
location and family, and the recorded value of plants no longer in the collection. On
a phone the tables leave off how many of each row's plants have a value, so that the
value itself fits the screen. A plant's value and what it rests on (*Purchase price* or
*Assessed*) are set under *This plant* on its page.

## Utilities

**Utilities**, last in the top bar, holds what is needed now and then. On a phone it is
under *More*.

- **Edit records** lists every kind of record: sources, locations, families, names,
  photos and logins, and the rarely needed details of a plant. Wherever this guide says
  *Edit records → Sources*, this is the way in. The top bar is the same there as
  everywhere else, with *Utilities* marked.
- **Download all plants as CSV** is a spreadsheet of every plant, including those that
  have died or left the collection; its *Status* column says which is which. It has
  values only if your login may see them.
- **Spring cleaning** looks for plants recorded twice, names and sources spelled two
  ways, and records with no plants. See *Spring cleaning* under *Editing a plant*. Only
  a Manager sees it.
- **Change password** changes the password of the login you are using.

## Logins for other people

    .venv/bin/python manage.py setup_roles

creates two groups, **Worker** and **Manager**. Add people under *Edit records → Users*, tick
*Staff status*, and put each person in one group. Only an administrator, such as the
login made with `createsuperuser`, sees *Users*: a Manager cannot add a login or set a
forgotten password. Workers can add and edit but cannot delete,
and never see plant values. Run the command again after an update that adds a new kind of
record (photos, for instance), so that the groups are allowed to use it; on a server the
update script does that by itself.

After five wrong passwords for a login name, or twenty from one internet address, within 15
minutes, further tries are refused until the oldest is 15 minutes old. Managers can see the
list under *Edit records → Wrong passwords*; deleting rows there ends a wait early.

## Where things are

| Path | What it is |
|---|---|
| `talisia.sqlite3` | The whole database, one file. Back it up with `manage.py backup_database` |
| `config/settings.py` | Settings, including what changes on a server |
| `deploy/` | Configuration files for running on a server |
| `collection/models.py` | The tables and their fields |
| `collection/choices.py` | Every drop-down list (statuses, groups, event kinds…) |
| `collection/importer.py` | Spreadsheet import |
| `collection/names.py` | Tidying and splitting scientific names |
| `collection/checklist.py` | Looking names up in the Kew checklist |
| `collection/review.py` | Checking every name already recorded against Kew, behind `check_names` |
| `collection/family_groups.py` | Which group each plant family belongs to |
| `collection/forms.py` | The forms of the plant pages: Add plant, Edit, Add plants to this accession, Transfer and Move |
| `collection/label_reader.py` | Reading a photographed label |
| `collection/conservation.py` | Looking up conservation status |
| `collection/describer.py` | Proofreading a description |
| `collection/ai.py` | The calls to the AI service that reads labels, looks up conservation status and proofreads descriptions: Claude, or OpenAI's GPT |
| `collection/templatetags/descriptions.py` | Showing a description: its italics and paragraphs |
| `collection/photos.py` | Saving photos of plants |
| `collection/visitor_photos.py` | Temporary: a photo added from a plant's public page, with no login |
| `collection/first_inventory.py` | Temporary: the first inventory, finding plants by their old number |
| `photos/` | The photo files themselves. Never in git |
| `deploy/pull_from_server.sh` | Brings the server's database and photos to this computer, as a backup to keep or for trying things out on real data. See `DEPLOY.md` |
| `deploy/restore.sh` | Puts a backup back on the server. See `DEPLOY.md` |
| `HANDOVER.md` | For whoever has to take over Talisia without knowing it |
| `CHANGES.md` | What changed in each version, for someone who uses it |
| `collection/logins.py` | Making password guessers wait |
| `talisia.env` | Settings and secrets for this computer, such as the API key of the AI service. Never in git |
| `names.sqlite3` | The name lookup file made by `build_names`. Not backed up; it can be rebuilt |
| `grexes.sqlite3` | The orchid grex lookup file made by `build_grexes`, if there is one. Not backed up; it is rebuilt from your own CSV file of grexes, which is not kept here |
| `collection/admin.py` | The editing screens |
| `collection/views.py`, `collection/templates/` | Every page but the editing screens and Spring cleaning: the plant list, a plant's page, Add plant, Check, Labels, Cards, Value, Conservation, To do |
| `collection/templates/collection/_header.html`, `_header.css` | The top bar of every page, Edit records included, and its styles |
| `collection/spring_cleaning.py` | Spring cleaning: what it looks for, and its pages |
| `collection/merging.py` | The rules for merging sources and accessions, moving plants, and keeping one record of a plant recorded twice |
| `collection/tests.py` | Automated checks |

## After changing the data model

    .venv/bin/python manage.py makemigrations
    .venv/bin/python manage.py migrate
    .venv/bin/python manage.py test
