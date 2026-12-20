"""Writing a plant's description, or proofreading one, with an AI service.

On a plant's Edit page a button beside the description asks the AI service (Anthropic's
Claude unless another is chosen; see ai.py) for a paragraph about the plant, short enough
for its card. If the box already has words in it, the same button has them proofread
instead: spelling, grammar and awkward sentences, and nothing else. Either way the answer
goes into the box, and is saved only when the person chooses Save.

The service answers from what it knows, without searching the web, so that the person
waits seconds and not minutes. It can be wrong, which is why nothing is saved unread.

This needs the service's API key, as reading a label does. Without one the button is
simply not there.
"""

from difflib import SequenceMatcher

from pydantic import BaseModel, Field

from . import ai

# The most characters a written description may have. A card is 6 inches by 4 and sets the
# description in 13 point type, making the type smaller only when the words would not fit.
# Measured in Chrome on 2026-12-20: under a name of one line a card holds about 640
# characters at that size, and about 510 when the name has a conservation status printed
# under it, or runs to two lines. 500 fits all of those. A name of two lines with a status
# as well leaves room for about 440, so 500 is then printed at 11.5 point, which still
# reads easily. The descriptions written by hand before this were 588 characters at the
# longest (half of them over 480), and every one of them fits its card.
LONGEST = 500

WRITE = f"""\
You write the short paragraph that stands on a card beside a plant in a teaching \
greenhouse, and on the plant's public web page. Your reader is a college student who is \
not studying biology, or a visitor: curious and intelligent, with no botanical training.

Write one paragraph about the plant you are given. Cover these three things, as far as \
there is something true and worth telling about each:
- Its botany: what kind of plant it is, where and how it grows in the wild, and what is \
remarkable about its form, its flowers, its pollination or its way of life.
- Its cultural uses: its place in food, medicine, ritual, craft or story, and among \
which peoples.
- Its economic uses: what is made from it or traded, and how much that matters today.
Give the most room to what is most remarkable about this plant. A plant with no use \
worth telling gets more botany.

The length is a hard limit, because the paragraph is printed on a 4 by 6 inch card. \
Write 65 to 80 words, and never more than {LONGEST} characters, counting spaces and \
punctuation. Count before you answer, and cut it down if it is over.

Rules:
- Say only what you are confident is true of this plant. If you know little about the \
species, say what holds for its genus or its family, and make plain that this is what \
you are doing. Never invent a use, a number or a story.
- Write plain English in full sentences, to be read standing up: one paragraph with no \
lists, headings, line breaks, citations or web addresses. Explain a technical term in a \
few words, or do without it.
- The card prints the plant's common and scientific names and its conservation status \
above your paragraph. Begin with what the plant is, as in "This small tree", and not \
with its name. Leave its conservation status to the card.
- Put asterisks around any botanical name you do write, which sets it in italics: \
*Theobroma cacao*. Use no other formatting.
- For a cultivar or a hybrid, write about the species or the cross it belongs to, and \
add what sets this one apart only if you know it.
- If the name is not a plant you know, answer with an empty text."""

PROOFREAD = """\
You proofread the short paragraph that stands on a card beside a plant in a teaching \
greenhouse. Someone at the greenhouse wrote it and it is theirs. Your job is a light \
proofreading and nothing more.

Correct:
- spelling, including the spelling of plant names;
- grammar and punctuation;
- a sentence that is hard to follow or clumsily built, with the smallest change that \
mends it.

Leave everything else exactly as it is written: the facts, the meaning, the order, the \
tone, the choice of words and the length. Add nothing and cut nothing. Do not make a \
correct sentence better. Do not check the facts: a statement that looks wrong to you \
stays as it is. Keep the writer's spelling, British or American, whichever the text \
uses. Keep every asterisk where it is: a pair of them around a name sets it in italics, \
as in *Theobroma cacao*, and they are not mistakes. Keep the paragraph breaks.

Answer with the whole text, corrected. If nothing needs correcting, answer with it \
exactly as it came."""


class Words(BaseModel):
    """A description, written or proofread."""

    text: str = Field(description="The paragraph, and nothing else: no heading, no remark before or after it.")


class DescribeError(Exception):
    """Nothing was written. The message is for the person at the screen."""


# What the person at the screen is told when the service gives no answer (see ai.Failed).
PROBLEMS = {
    "key": "This is not working: the API key was not accepted. Tell the administrator.",
    "permission": "This is not working: the API account is not allowed to do this. Tell the administrator.",
    "busy": "The service is busy. Wait a moment and try again.",
    "slow": "That took too long. Try again.",
    "unreachable": "The service could not be reached. Try again.",
    "other": "That did not work just now. Try again.",
    "nothing": "No answer came back. Try again.",
}


def available():
    return ai.available()


def _ask(instructions, request):
    if not available():
        raise DescribeError("Writing descriptions is not set up on this computer.")
    try:
        return ai.write(instructions, request, Words).text.strip()
    except ai.Failed as problem:
        raise DescribeError(PROBLEMS[problem.why])


def write(name, common_name="", family="", native_range=""):
    """A paragraph about the plant of this name, for its card and its public page."""
    known = [("Common name", common_name), ("Family", family), ("Native to", native_range)]
    request = "\n".join([f"Write the description for {name}.", *(f"{what}: {value}" for what, value in known if value)])
    text = " ".join(_ask(WRITE, request).split())  # one paragraph, whatever came back
    if not text:
        raise DescribeError(f"{ai.name()} does not know a plant called {name} well enough to write about it.")
    return text


def proofread(text):
    """The text with its spelling, grammar and clumsy sentences put right, and a list of
    what was changed, worked out here and not taken on the service's word.

    A proofreading that comes back as something else, rewritten or cut short, is refused.
    """
    text = text.strip()
    corrected = _ask(PROOFREAD, text)
    before, after = text.split(), corrected.split()
    compared = SequenceMatcher(None, before, after, autojunk=False)
    if compared.ratio() < 0.5 or abs(len(after) - len(before)) > max(3, len(before) // 5):
        raise DescribeError("The proofreading came back as a rewrite, so the description is left as you wrote it. Try again.")
    changes = []
    for kind, start, end, new_start, new_end in compared.get_opcodes():
        was, now = " ".join(before[start:end]), " ".join(after[new_start:new_end])
        if kind == "replace":
            changes.append(f"“{was}” to “{now}”")
        elif kind == "delete":
            changes.append(f"took out “{was}”")
        elif kind == "insert":
            changes.append(f"added “{now}”")
    return corrected, changes
