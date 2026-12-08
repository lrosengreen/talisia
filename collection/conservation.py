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
as what the spreadsheet said, the name is looked up like any other (and before the others),
and the Conservation page sets the two side by side.

This needs an Anthropic API key in the environment, as ANTHROPIC_API_KEY, like reading
labels does. Without a key nothing is looked up.
"""

import logging
import os
import re
import threading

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

Rules:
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
        "The category in the authority's own words, for example Endangered, Vulnerable or "
        "Least Concern. Empty if no authority has assessed or listed the species, or if "
        "the pages found do not clearly say."
    ))
    authority: str = Field(description=(
        "Who lists it so: IUCN Red List, US Endangered Species Act, or the name of another "
        "official list. Empty if the status is empty."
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

    # A cultivar shares the listing of its species, and so does the species under another
    # of the collection's names for it. One answer serves them all.
    same = (
        Taxon.objects.filter(botanical_name__iexact=taxon.botanical_name, conservation_checked__isnull=False)
        .exclude(pk=taxon.pk).first()
    )
    if same:
        found = Finding(
            status=same.conservation_status, authority=same.conservation_authority,
            source_url=same.conservation_source, note=same.conservation_note,
        )
    else:
        found = look_up(taxon.botanical_name, taxon.family.name if taxon.family else "")

    status = " ".join(found.status.split())[:100]
    authority = " ".join(found.authority.split())[:200] if status else ""
    source = found.source_url.strip()
    if not status or not source.startswith(("https://", "http://")) or len(source) > 500:
        source = ""
    if not _save(taxon, status=status, authority=authority, source=source, note=" ".join(found.note.split())[:300]):
        return f"{taxon.full_name}: set by someone in the meantime, so left as it is."
    if not status:
        return f"{taxon.full_name}: no listing found."
    return f"{taxon.full_name}: {status} ({authority})."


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


def work(taxon_ids):
    """Look up the names with these ids that have not been looked up yet, one by one."""
    try:
        with _one_at_a_time:
            for pk in taxon_ids:
                taxon = Taxon.objects.select_related("family").filter(pk=pk, conservation_checked__isnull=True).first()
                if taxon is None:
                    continue
                try:
                    log.info("Conservation: %s", record(taxon))
                except LookupFailed as problem:
                    # Left as not looked up; the Conservation page offers it again.
                    log.warning("Conservation status of %s not looked up: %s", taxon.full_name, problem)
    except Exception:
        log.exception("Conservation lookups stopped unexpectedly.")


def _in_background(taxon_ids):
    try:
        work(taxon_ids)
    finally:
        connections.close_all()  # this thread's own connection to the database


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
