"""Looking up a plant's conservation status with Claude.

Whether a species is endangered is not in the Kew checklist, and no single list covers it:
the IUCN Red List is global, the US Endangered Species Act is a law, and states keep lists
of their own. So Talisia asks Claude, which searches the web for the species' current
listing and reports the most serious one, with the page it was found on.

The answer is saved without anyone checking it first, and shown on the plant's public
page. Staff can correct it on the Edit page; the page it came from is kept so that they
can see why it says what it does.

A lookup takes up to a minute and costs a few cents, so it is done once per name: in the
background when a name is first added, and for names already in the collection from the
Conservation page or with the look_up_conservation command.

A status that comes in with a spreadsheet is not taken on trust. It is kept beside the name
as what the spreadsheet said, for anyone who wants to compare, and the name is looked up
like any other, before the others.

This needs an Anthropic API key in the environment, as ANTHROPIC_API_KEY, like reading
labels does. Without a key nothing is looked up.
"""

import fcntl
import logging
import os
import re
import threading
import time

import anthropic
from django.conf import settings
from django.db import connections, transaction
from django.db.models import Case, IntegerField, When
from django.utils import timezone
from pydantic import BaseModel, Field

from .models import Taxon

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
SEARCHES = 5       # the most web searches for one name
CONTINUATIONS = 3  # how often a long search may be picked up again
# Seconds between one name's search and the next in a batch, so that a long batch asks
# little of the sites it reads: with the search itself, about one name a minute.
PAUSE = 30
# A status and its authority are shown on one line beside the plant. The lookup is asked
# to keep each this short, and an explanation in brackets is left off one that is longer.
BRIEF = 40

INSTRUCTIONS = """\
You look up the conservation status of plant species for the records of a living plant \
collection. The result is shown to the public next to the plant, so it must be right.

Search the web for the species' current listing. Check, in this order:
1. the IUCN Red List of Threatened Species (iucnredlist.org): the global category;
2. the US Endangered Species Act (ecos.fws.gov): Endangered or Threatened;
3. if neither lists it, an official national or state list where the plant is native, \
such as the California Rare Plant Ranks or NatureServe.

Report the single most serious current listing. Give the category in the authority's own \
words: Critically Endangered, Endangered, Vulnerable, Near Threatened, Least Concern, \
Threatened, Rare, and so on. Where two authorities are equally serious, prefer the IUCN \
Red List.

Keep the status and the authority short. They are printed on one line beside the plant.
- The status is the category alone, in at most 30 characters, with no explanation of what \
it means: "Endangered", not "Endangered (very high risk of extinction in the wild)". For a \
ranking system give the rank as the authority writes it: "1B.2" for a California Rare \
Plant Rank, "Imperiled (G2)" for a NatureServe global rank. If a rank needs explaining, \
explain it in the note.
- The authority is the short name of the list, in at most 40 characters: "IUCN Red List", \
"US Endangered Species Act", "California Rare Plant Rank", "NatureServe", "Red List of \
South African Plants". Leave out who publishes it, where you read it, and any web address.

Rules:
- Answer in English: the students, staff and visitors who read this mostly read \
English. Where the authority writes in another language, give the category and the name of the list in English: "Vulnerable" and "Red List of the Flora of \
Brazil", not "Vulnerável" and "Lista Vermelha da Flora Brasileira". Write the note in \
English too.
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
        "The category alone, in the authority's own words and at most 30 characters, for "
        "example Endangered, Vulnerable, Least Concern or 1B.2. No explanation of what it "
        "means. Empty if no authority has assessed or listed the species, or if the pages "
        "found do not clearly say."
    ))
    authority: str = Field(description=(
        "Who lists it so, as the short name of the list in at most 40 characters: IUCN Red "
        "List, US Endangered Species Act, California Rare Plant Rank. Empty if the status "
        "is empty."
    ))
    source_url: str = Field(description=(
        "The address of the page that states the category. Empty if the status is empty."
    ))
    note: str = Field(description=(
        "One short sentence for the collection's staff: the year of the assessment, other "
        "listings worth knowing about, or why nothing is reported. At most 250 characters."
    ))


class LookupFailed(Exception):
    """The lookup could not be done. The message is written for the person at the screen."""


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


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


def ask(name, family=""):
    """Ask Claude about one species and return the whole response."""
    client = anthropic.Anthropic(timeout=240.0, max_retries=2)
    question = f"What is the conservation status of {name}" + (f" ({family})" if family else "") + "?"
    messages = [{"role": "user", "content": question}]
    for _ in range(CONTINUATIONS + 1):
        response = client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            # If Claude's safety filters wrongly decline a request, retry it on the model
            # Anthropic recommends, within the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium"},
            system=INSTRUCTIONS,
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": SEARCHES}],
            messages=messages,
            output_format=Finding,
        )
        if response.stop_reason != "pause_turn":
            break
        # A long search stops part-way. Sending it back as it is makes the server go on.
        messages = [messages[0], {"role": "assistant", "content": response.content}]
    return response


def look_up(name, family=""):
    """The conservation status of a species, as a Finding."""
    if not available():
        raise LookupFailed("Looking up conservation status is not set up on this computer.")
    try:
        response = ask(name, family)
    except anthropic.AuthenticationError:
        log.error("Conservation lookup: the Anthropic API key was rejected.")
        raise LookupFailed("The API key was not accepted. Tell the administrator.")
    except anthropic.PermissionDeniedError as problem:
        log.error("Conservation lookup: permission denied: %s", problem.message)
        raise LookupFailed("The API account is not allowed to do this. Tell the administrator.")
    except anthropic.RateLimitError:
        raise LookupFailed("The service is busy. Try again in a while.")
    except anthropic.APITimeoutError:
        raise LookupFailed("The lookup took too long. Try again.")
    except anthropic.APIConnectionError:
        raise LookupFailed("The service could not be reached. Try again.")
    except anthropic.APIStatusError as problem:
        log.error("Conservation lookup failed (%s): %s", problem.status_code, problem.message)
        raise LookupFailed("The lookup did not work just now. Try again.")

    if response.stop_reason != "end_turn" or response.parsed_output is None:
        log.warning("Conservation lookup of %s: no result (stop reason %s).", name, response.stop_reason)
        raise LookupFailed("No answer came back. Try again.")
    usage = response.usage
    log.info(
        "Conservation status of %s looked up with %s: %s tokens in, %s out.",
        name, response.model, usage.input_tokens, usage.output_tokens,
    )
    return response.parsed_output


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
