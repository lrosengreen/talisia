# Changes

What changed in each version of Talisia, for someone who uses it. The newest is first.
How to use each thing is in [USING.md](USING.md), and the reasons behind it are in
[DESIGN.md](DESIGN.md).

## 0.5 · 24 December 2026

- **Orchid hybrids can be suggested and checked from a list of grexes.** This needs a
  list to have been built on the computer that runs Talisia (see *A list of orchid
  grexes* in USING.md); the foot of Add plant says when there is one. No list comes
  with Talisia: *Making a list of grexes* in USING.md says how to make your own, and a
  short one is enough to start. Then, once the
  genus is typed, Add plant and Edit suggest grexes as well as species: type the grex
  with its capital and grexes come first. *Check name* says whether the grex is in the
  list. If you typed an abbreviated genus (*Den.*, *Blc.*) or spelled the grex another
  way, it offers the name as the list has it; if the list has the grex only under
  other genera, it offers those; if nothing matches, the nearest spellings. Choose an
  offered name to use it. Nothing is changed unless you do.
- **A public index of the plants.** Anyone who opens `/collection/` without logging in
  now sees the living plants that are not hidden, where the login screen used to be.
  *By family* arranges the names by group and family, and *A to Z* lists them under
  their first letters. Tap a name for its plants, each with its number and where it is,
  and tap a plant for its public page. The front page leads there with *Browse the
  collection*. Logged in, the same address is the plant list, as before.
- **A plant's public page says where the plant is,** in a line *Location*, while the
  plant is alive. Places were not shown in public before, so name a place as you would
  to a stranger. The value, source, notes and history are still never shown.
- **Fixed: a name under a hybrid genus lost its genus.** Check name used to put Kew's
  hybrid sign in front of a genus that is itself a hybrid (*× Brassocattleya*), and a
  name saved that way had no Latin part: no italics, and a link to the orchid register
  that searched for the wrong word. Now an orchid grex or a cultivar on such a genus
  is written without the sign, as the register writes it, whether you type the sign
  or not. A species of a hybrid genus keeps it (*× Fatshedera lizei*). Names already
  saved with the sign in front are put right when Talisia is updated. A label already
  printed for one still shows the sign.
- **A place can be hidden from the public.** Untick *is public* on a location, under
  *Edit records → Locations*, and every plant in it, or in a place inside it, is off the
  public index and has no public page. People who are logged in see no difference.
- **Log in has moved a little.** It is at the foot of the public index and, as before,
  on the front page. A bookmark to `/collection/` still works: logged out, it shows the
  index, with *Log in* at the foot.
- **A job to do can be written as a plant is added.** Add plant has a *To do* box, above
  *Notes*. What is typed there goes on the To do list for the new plant, and for each of
  them when several are added at once. Before, the plant had to be added first and the
  job written on its page.
- **Remove or merge, on a plant's page.** A new link under the plant's number opens one
  page for a plant that should no longer be among the living ones. *It has left the
  collection*: say whether it died, was given away or was thrown out, with a note of who
  it went to or why; the plant leaves the lists, and its record and history are kept.
  *It is a second record of a plant*: choose the other record from the plants of its
  name and keep one of the two, which takes the other's job to do, photos, history and
  notes. Before, two records could only be put together when *Spring cleaning* listed
  them. *It should never have been entered*: Delete, which used to be in small type at
  the foot of the page. Merging and deleting are for a Manager.
- **On Edit, the name is as large as the number.** In the page's heading the plant's
  name used to be a good deal smaller than its number, which looked odd on a laptop.
- **36 characters of a name now fit on a label,** up from 35. A name of exactly 36 is
  no longer asked for a shorter one, and is no longer held back from a label file. If
  `talisia.env` sets `TALISIA_LABEL_NAME_LENGTH`, that number still counts until the
  line is changed or removed.
- **An orchid hybrid links to the orchid register.** On the page of an orchid named by
  its genus and grex, such as *Cattleya Lake Tahoe 'Blue Sky'*, the *Name* line under
  *Also recorded* has *Look up in the orchid register*. It opens the Royal Horticultural
  Society's register in a new tab, searched for the grex, where the registered spelling,
  the parents and the genus it is filed under today can be read. Nothing is copied into
  Talisia.

## 0.4 · 21 December 2026

- **One top bar on every page.** Edit records now has the same bar as the other pages,
  in place of its own line of *Welcome*, *View site*, *Change password* and *Log out*.
- **Utilities**, last in the top bar, is the way to *Edit records*, *Download all plants
  as CSV* and *Change password*.
- **The CSV download is always every plant,** including those that have died or left the
  collection. The Plants list no longer has a download of its own.
- **Spring cleaning**, on Utilities for a Manager, looks through the whole collection for
  plants that may be recorded twice, names and sources spelled nearly alike, and records
  with no plants. Two records of one plant can be made one, keeping the old numbers,
  photos and history of both. Plants not yet found are left out.
- **Conservation status in plain English.** A newly looked-up status and its *Listed by*
  are short, always in English, and worded for readers who are not botanists: *South
  Africa Red List*, *Mexico endangered species law*, *Rare (1B.2)*. Names already looked
  up keep the wording they have.
- **Edit and Look up again on the Conservation page.** Under each name, *Edit* opens a
  plant of that name to change its status by hand, and *Look up again* has it searched
  for afresh. The name keeps what it says until the new answer arrives.
- **A description proofread for you.** On Edit, *Proofread* under the description box
  has the AI service correct spelling, grammar and clumsy sentences, and lists what it
  changed. Nothing is saved until you choose Save.
- **The description box counts its characters as you type,** against the 500 or so that
  a card holds at full size, and grows to show the whole description.
- **A plant has one page.** Edit now holds everything about a plant: *Add photos* and
  its photos at the top, then the boxes, then what else is recorded, the other plants of
  its accession and its history. A scanned label and a plant's number anywhere open it.
  Adding photos asks first if something typed in the boxes is not saved yet.
- **On Edit, the plant's own boxes come first.** *This plant* (location, status, To do,
  notes) is now above *The name* and *The acquisition*, so that after scanning a label,
  where a plant stands and how it is doing can be changed without scrolling past its
  name.
- **A save that fails says so at the top.** When a box on Add plant or Edit holds
  something that cannot be saved, the page now says *Not added* or *Not saved* at its
  top, names the box and what is wrong, and leads to it. Before, the only sign was
  beside the box, which on a phone could be three screens down.
- **A phone no longer corrects scientific names.** The boxes where a name is typed or
  searched for ask the phone not to autocorrect or spell-check them.
- **Lists fit a smaller phone.** On a phone 375 points wide the Plants list, a check
  list, Value and Conservation no longer have to be slid sideways. On a phone, Value
  leaves off its *Valued* column, and Conservation shows who lists a status under the
  status.
- **A plant's number is easier to tap** on a phone, in the Plants list, a check list and
  To do. The number takes a tap a little above or below it. The tables look as they did;
  the lines of To do stand a little further apart.
- **First inventory's number box is large on a phone,** as it already was at a desk.
- **A plant that has died or left no longer asks visitors for a photo** on its public
  page.
- **Removed: the *Check, photos and history* page, and the inventory check on it.** A
  check is made from **Check**, on the list of a location. For a plant that has died or
  stands somewhere else, change its status or its location on its page.
- **Removed: *Label file for these*** on the Plants list. Label files are made on the
  Labels page. To print a plant's label again, choose *Needs a new label* on its page.

## 0.3 · 19 December 2026

- **Save is always in reach.** On Add plant and Edit the button stays at the foot of the
  screen.
- **Add plant is quicker at the plant.** It asks first for how many plants and where, and
  folds the name to one line once Kew's checklist has confirmed it.
- **A plant's number on the Plants list opens Edit,** and saving returns to the list.
  From a *Missing…* list it opens at the box to fill in.
- **Easier on a phone.** The Plants list's filters fold away under *Filters*, the links on
  a plant's page have room for a finger, and *Add photos* stays above the pictures.
- **To do jobs are ticked off on a checklist** made for phones. Helpers without a login
  can use it through a link with a secret part.
- **Plants added twice are caught.** Add plant shows the plants of that name already
  here, and asks before adding a likely duplicate. A plant entered by mistake can be
  deleted from its Edit page.
- **Move a plant to another accession** from its page, for plants entered together that
  did not arrive together.
- **Each batch of labels is a file of its own,** so labels made earlier in the day are not
  printed twice. Any of the day's files can be downloaded again or undone.
- **Names too long for a label.** The page says which name is too long, and shows when
  the shorter one fits.
- **First inventory.** A number or name on a list of old numbers is added as a new plant
  at one press, and a photo of it can be taken straight away.
- **Photos in Edit records** fit a phone, and ticked photos can be made public or private
  together.
- **Backups include the photos,** and a backup can be put back on the server.
  [HANDOVER.md](HANDOVER.md) explains how someone else could take Talisia over.
- **A choice of AI service.** OpenAI's GPT can read labels and look up conservation
  status in place of Claude.
- **Cards** say to print from Chrome or Firefox, because Safari cuts them off.

## 0.2 · 12 December 2026

- **Description cards.** A new Cards page prints an accession's description on a card of
  6 by 4 inches, to stand beside its plants. A botanical name in a description can be set
  in italics.
- **To do.** A plant's page has a box for a job that wants doing, and the To do page
  lists the jobs place by place.
- **First inventory,** for the first pass through the greenhouses. Type the old number
  from a plant's tag and the plant is recorded as found, where you are, and needing a
  label. Plants not found yet have a new status, *Unknown*. Tags from an earlier list
  can be looked up as well, and a plant added by name.
- **Every name checked against Kew.** Names that came in from a spreadsheet can be
  checked, and *Missing…* finds the plants whose name is a synonym or was not found.
- **Merging.** Two sources, or two accessions, that turned out to be one are merged from
  their lists in Edit records. A source's page lists what came from it, and eBay and
  Etsy are new kinds of source.
- **No record of the date.** A plant whose date acquired nobody knows can be marked so,
  and leaves the list of plants with no date.
- **Labels wait for a date.** A plant with no date acquired is left out of a label file
  until it has one, unless you choose to include it. 35 characters of a name now fit on
  a label, up from 32.
- **Photos from visitors.** A helper without a login can add a photo from a plant's
  public page. It stays private until someone logged in accepts it.
- **One look throughout.** The login page and Edit records look like the rest of Talisia.
- **Log in from the front page.** The name *Talisia* at the top of any page leads back to
  the Plants list.
- **Removed: positions.** Talisia no longer asks a phone where a plant stands, and the
  coordinates recorded so far were deleted.

## 0.1 · 8 December 2026

The first version. What it could do:

- **Keep the collection's records:** plants, accessions, names, families, sources and
  locations, brought in from a spreadsheet, with a list to search and filter that
  downloads as CSV.
- **Add a plant,** with its name checked against Kew's checklist or read from a photo of
  its label, and add more plants to an accession later.
- **Number plants** in the form `LR2026-42/A`.
- **Take inventory from a phone,** by scanning a plant's QR code or going through a
  place.
- **Make label files** for a Brother P-touch printer, with a shorter name for labels
  where the whole name is too long.
- **Keep photos** of each plant, taken from the phone.
- **Edit a plant on one screen,** and find the plants that lack something with
  *Missing…*.
- **Show a public page** to a visitor who scans a label, and a front page at the bare
  address.
- **Record a description and a conservation status,** which can be looked up for many
  names at a time.
- **Keep a collection in parts,** each with letters of its own in its plants' numbers,
  and pass plants between them.
- **Report what the collection is worth,** to those allowed to see values.
- **Give several people logins,** as Workers or Managers, and make password guessers
  wait.
- **Record where a plant stands,** from the phone of whoever is at it. This was taken out
  in 0.2.
