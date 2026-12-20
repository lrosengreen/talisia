"""Looking up a plant's conservation status with an AI service.

Whether a species is endangered is not in the Kew checklist, and no single list covers it:
the IUCN Red List is global, the US Endangered Species Act is a law, and states keep lists
of their own. So Talisia asks an AI service (Anthropic's Claude unless another is chosen;
see ai.py), which searches the web for the species' current listing and reports the most
serious one, with the page it was found on.

The answer is saved without anyone checking it first, and shown on the plant's public
page. Staff can correct it on the Edit page; the page it came from is kept so that they
can see why it says what it does.

A lookup takes up to a minute and costs a few cents, so it is done once per name: in the
background when a name is first added, and for names already in the collection from the
Conservation page or with the look_up_conservation command. It is done again only when
someone asks, with "Look up again" beside a name on the Conservation page.

A status that comes in with a spreadsheet is not taken on trust. It is kept beside the name
as what the spreadsheet said, for anyone who wants to compare, and the name is looked up
like any other, before the others.

This needs the service's API key, like reading labels does. Without a key nothing is
looked up.
"""

import fcntl
import logging
import re
import threading
import time

from django.conf import settings
from django.db import connections, transaction
from django.db.models import Case, IntegerField, When
from django.utils import timezone
from pydantic import BaseModel, Field

from . import ai
from .models import Taxon

log = logging.getLogger(__name__)

SEARCHES = 5  # the most web searches for one name
# Seconds between one name's search and the next in a batch, so that a long batch asks
# little of the sites it reads: with the search itself, about one name a minute.
PAUSE = 30
# A status and its authority are shown on one line beside the plant, to people who are
# mostly not botanists. The lookup is asked for each in plain English and this short, and
# an explanation in brackets is left off one that is longer.
BRIEF = 40

INSTRUCTIONS = """\
You look up the conservation status of plant species for the records of a living plant \
collection. The result is shown to the public next to the plant, so it must be right.

Search the web for the species' current listing. Check, in this order:
1. the IUCN Red List of Threatened Species (iucnredlist.org): the global category;
2. the US Endangered Species Act (ecos.fws.gov): Endangered or Threatened;
3. if neither lists it, an official national or state list where the plant is native, \
such as the California Rare Plant Ranks or NatureServe.

Report the single most serious current listing. Where two authorities are equally \
serious, prefer the IUCN Red List.

Write the status and the authority for a college student who is not studying biology, and \
for visitors. The two are printed on one line beside the plant. So they are short, they \
are in plain words, and every word of them is English, whatever language the authority \
writes in.

- The status is the category alone, in at most 30 characters. Where the authority's \
category is in English words, use them: Critically Endangered, Endangered, Vulnerable, \
Near Threatened, Least Concern, Threatened, Rare, and so on. Where it is in another \
language, translate it: "Endangered" for "En Peligro de Extinción", "Vulnerable" for \
"Vulnerável", "Special Protection" for "Sujeta a protección especial". Do not explain \
what a category means: "Endangered", not "Endangered (very high risk of extinction in the \
wild)". Where the authority ranks with a code, give the meaning first, in a word or two, \
and the code after it in brackets, never the code alone: "Imperiled (G2)" and "Secure \
(G5)" for NatureServe global ranks, "Rare (1B.2)" and "Watch List (4.2)" for California \
Rare Plant Ranks. Give an old IUCN category under its present name: "Near Threatened" for \
"Lower Risk/near threatened".
- The authority says who lists it so, in at most 40 characters. For these lists use \
exactly these names: "IUCN Red List", "US Endangered Species Act", "NatureServe", \
"California Rare Plant Rank", "California Endangered Species Act". Name any other list by \
the country, state or region it covers, in English, and then what it is: "Red List" for a \
list, book or classification of threatened species, whatever it calls itself, and \
"endangered species law" for an act or a regulation, or a list kept under one. So: "South \
Africa Red List", "Brazil Red List", "New Zealand Red List", "Mexico endangered species \
law", "Queensland endangered species law".
- Never put in the authority a law's number or year, an abbreviation other than IUCN and \
US, who publishes the list, where you read it, or a web address. Not \
"NOM-059-SEMARNAT-2010", not "EPBC Act 1999", not "Red List of South African Plants \
(SANBI)", not "CNCFlora", not "Lista Vermelha da Flora Brasileira".
- Where the name you give a list is not its official name, or the status is not the \
authority's own word for it, give the official ones in the note.

Rules:
- Write the note in English too.
- The name may be a synonym. Report the listing of the species it belongs to today.
- A listing must be of this species itself, not of its genus, a relative or a subspecies \
you were not asked about.
- CITES appendices control trade and are not a conservation status. Never report one as \
the status; you may mention it in the note.
- Do not report from memory alone. If the pages you find do not clearly state the category \
for this species, leave the status and authority empty and say so in the note.
- If no authority has assessed or listed the species, leave the status and authority \
empty. That is a common and correct answer."""


class Finding(BaseModel):
    """What was found about one species' conservation status."""

    status: str = Field(description=(
        "The category alone, in plain English words and at most 30 characters, for example "
        "Endangered, Vulnerable, Least Concern or Rare (1B.2). Always in English. No "
        "explanation of what it means, and never a code alone. Empty if no authority has "
        "assessed or listed the species, or if the pages found do not clearly say."
    ))
    authority: str = Field(description=(
        "Who lists it so, in plain English and at most 40 characters: IUCN Red List, US "
        "Endangered Species Act, NatureServe, California Rare Plant Rank, or the place and "
        "what the list is, as in South Africa Red List or Mexico endangered species law. "
        "Always in English, with no law number, year or abbreviation. Empty if the status "
        "is empty."
    ))
    source_url: str = Field(description=(
        "The address of the page that states the category. Empty if the status is empty."
    ))
    note: str = Field(description=(
        "One short sentence in English for the collection's staff: the year of the "
        "assessment, the official name of the list or category where a plainer one was "
        "given, other listings worth knowing about, or why nothing is reported. At most "
        "250 characters."
    ))


class LookupFailed(Exception):
    """The lookup could not be done. The message is written for the person at the screen."""


# What the person at the screen is told when the service gives no answer (see ai.Failed).
PROBLEMS = {
    "key": "The API key was not accepted. Tell the administrator.",
    "permission": "The API account is not allowed to do this. Tell the administrator.",
    "busy": "The service is busy. Try again in a while.",
    "slow": "The lookup took too long. Try again.",
    "unreachable": "The service could not be reached. Try again.",
    "other": "The lookup did not work just now. Try again.",
    "nothing": "No answer came back. Try again.",
}


def available():
    return ai.available()


def in_turn(names):
    """Names in the order they are looked up: first those that an imported spreadsheet
    gave a status, which is waiting to be checked, and then by name."""
    first = Case(When(conservation_claimed="", then=1), default=0, output_field=IntegerField())
    return names.annotate(claimed_first=first).order_by("claimed_first", "full_name")


def has_species(taxon):
    """Whether a name is of a species that could be on a list at all.

    A garden hybrid or cultivar group, a cross, and a plant known only to its genus
    (Hoya 'Mathilde', Paphiopedilum sp.) are never assessed, so nothing is asked.
    """
    latin = taxon.botanical_name.split()
    return (
        len(latin) >= 2 and not taxon.is_hybrid and "×" not in taxon.botanical_name
        and re.fullmatch(r"[a-z][a-z-]+", latin[1]) is not None
    )


def look_up(name, family=""):
    """The conservation status of a species, as a Finding."""
    if not available():
        raise LookupFailed("Looking up conservation status is not set up on this computer.")
    question = f"What is the conservation status of {name}" + (f" ({family})" if family else "") + "?"
    try:
        return ai.search(INSTRUCTIONS, question, Finding, SEARCHES)
    except ai.Failed as problem:
        raise LookupFailed(PROBLEMS[problem.why])


def record(taxon):
    """Look up one name's status and save it. Returns a line saying what was found.

    Every outcome but a failure marks the name as looked up, so it is not asked again.
    """
    if not has_species(taxon):
        _save(taxon, note="Not looked up: a hybrid, or a name without a species.")
        return f"{taxon.full_name}: not a species, so nothing to look up."

    same = _twin(taxon)
    if same:
        found = Finding(
            status=same.conservation_status, authority=same.conservation_authority,
            source_url=same.conservation_source, note=same.conservation_note,
        )
    else:
        found = look_up(taxon.botanical_name, taxon.family.name if taxon.family else "")

    status = _brief(found.status)[:100]
    authority = _brief(found.authority)[:200] if status else ""
    source = found.source_url.strip()
    if not status or not source.startswith(("https://", "http://")) or len(source) > 500:
        source = ""
    if not _save(taxon, status=status, authority=authority, source=source, note=" ".join(found.note.split())[:300]):
        return f"{taxon.full_name}: set by someone in the meantime, so left as it is."
    if not status:
        return f"{taxon.full_name}: no listing found."
    return f"{taxon.full_name}: {status} ({authority})."


def _brief(text):
    """A status or an authority on one line. Now and then a lookup explains one in brackets,
    as in "1B.2 (Rare, Threatened or Endangered in California and Elsewhere; ...)"; a long
    one loses the explanation whole, rather than being cut off part-way through it."""
    text = " ".join(text.split())
    if len(text) > BRIEF and " (" in text:
        text = text.split(" (")[0]
    return text


def _twin(taxon):
    """A name already looked up that is of the same species: a cultivar shares the listing
    of its species, and so does the species under another of the collection's names for
    it. One answer serves them all."""
    return (
        Taxon.objects.filter(botanical_name__iexact=taxon.botanical_name, conservation_checked__isnull=False)
        .exclude(pk=taxon.pk).first()
    )


def needs_search(taxon):
    """Whether recording this name's status means searching the web for it."""
    return has_species(taxon) and _twin(taxon) is None


def _save(taxon, status="", authority="", source="", note=""):
    """Store what was found, unless the name has been looked up or set since this began.

    Only these fields are written, so a change someone made to the name in the meantime
    (a common name, say) is not undone.
    """
    return Taxon.objects.filter(pk=taxon.pk, conservation_checked__isnull=True).update(
        conservation_status=status, conservation_authority=authority, conservation_source=source,
        conservation_note=note, conservation_checked=timezone.localdate(),
    )


def again(taxon):
    """Have a name looked up afresh: put it back among those not looked up, and begin at
    once in the background. Returns whether the looking up began. If it did not (no API
    key, or lookups switched off) the name waits with the others not looked up yet.

    What the name says now stays until the new answer takes its place, so nothing is lost
    if the service gives none. Every name of the same species goes back with it: left as
    looked up, one of them would hand its old answer straight to this one (see _twin).
    """
    same = Taxon.objects.filter(botanical_name__iexact=taxon.botanical_name)
    others = list(same.exclude(pk=taxon.pk).values_list("pk", flat=True))
    same.update(conservation_checked=None)
    return start([taxon.pk, *others])


# In the background, so that nobody waits a minute for a page

_one_at_a_time = threading.Lock()


def work(taxon_ids, pause=0):
    """Look up the names with these ids that have not been looked up yet, one by one.

    `pause` is how many seconds to wait after one search before the next name. Names
    that need no search (a hybrid, a cultivar of a species already looked up) cost no wait.
    """
    try:
        with _one_at_a_time:
            searched = False
            for pk in taxon_ids:
                taxon = Taxon.objects.select_related("family").filter(pk=pk, conservation_checked__isnull=True).first()
                if taxon is None:
                    continue
                search = needs_search(taxon)
                if search and searched and pause:
                    time.sleep(pause)
                try:
                    log.info("Conservation: %s", record(taxon))
                except LookupFailed as problem:
                    # Left as not looked up; the Conservation page offers it again.
                    log.warning("Conservation status of %s not looked up: %s", taxon.full_name, problem)
                searched = searched or search
    except Exception:
        log.exception("Conservation lookups stopped unexpectedly.")


def _in_background(taxon_ids):
    try:
        work(taxon_ids)
    finally:
        connections.close_all()  # this thread's own connection to the database


# A batch: many names, one after another with a pause between, and only one batch at a time

class Busy(Exception):
    """A batch of lookups is already running on this computer."""


def take_turn():
    """Claim the one batch that may run at a time. Returns what to hand to give_up_turn()
    when the batch is done. Raises Busy if another batch has it.

    The claim is a lock on a file in the data folder, so it holds between the several
    processes that serve the site and a command run in a terminal. It lets go by itself
    if the process holding it stops, as when the site is restarted for an update.
    """
    handle = open(settings.DATA_DIR / ".conservation-batch", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise Busy()
    return handle


def give_up_turn(turn):
    turn.close()


def running():
    """Whether a batch is running now."""
    try:
        give_up_turn(take_turn())
    except Busy:
        return True
    return False


def _batch(taxon_ids, turn):
    try:
        work(taxon_ids, pause=PAUSE)
    finally:
        give_up_turn(turn)
        connections.close_all()


def start_batch(taxon_ids):
    """Begin looking up these names in the background, one after another with a pause
    between, and return at once. False if lookups are not set up or there is nothing to
    do. Raises Busy if a batch is already running."""
    taxon_ids = list(taxon_ids)
    if not (taxon_ids and settings.CONSERVATION_LOOKUPS and available()):
        return False
    turn = take_turn()
    threading.Thread(target=_batch, args=(taxon_ids, turn), daemon=True, name="conservation-batch").start()
    return True


def start(taxon_ids):
    """Begin looking up these names in the background, and return at once."""
    taxon_ids = list(taxon_ids)
    if taxon_ids and settings.CONSERVATION_LOOKUPS and available():
        threading.Thread(target=_in_background, args=(taxon_ids,), daemon=True, name="conservation").start()
        return True
    return False


def schedule(taxon):
    """Look up a name that has just been added, once it is safely saved."""
    transaction.on_commit(lambda: start([taxon.pk]))
