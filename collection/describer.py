"""Proofreading a plant's description with an AI service.

On a plant's Edit page a button under the description has the AI service (Anthropic's
Claude unless another is chosen; see ai.py) proofread what is in the box: spelling,
grammar and clumsy sentences, and nothing else. The corrected text goes into the box, and
is saved only when the person chooses Save.

For a day the button also wrote a description where the box was empty. The author tried
it and had it taken out; DESIGN.md says why. Hence the file's name.

This needs the service's API key, as reading a label does. Without one the button is
simply not there.
"""

from difflib import SequenceMatcher

from pydantic import BaseModel, Field

from . import ai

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
    """A description, proofread."""

    text: str = Field(description="The text, and nothing else: no heading, no remark before or after it.")


class DescribeError(Exception):
    """Nothing was proofread. The message is for the person at the screen."""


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


def proofread(text):
    """The text with its spelling, grammar and clumsy sentences put right, and a list of
    what was changed, worked out here and not taken on the service's word.

    A proofreading that comes back as something else, rewritten or cut short, is refused.
    """
    text = text.strip()
    if not available():
        raise DescribeError("Proofreading is not set up on this computer.")
    try:
        corrected = ai.write(PROOFREAD, text, Words).text.strip()
    except ai.Failed as problem:
        raise DescribeError(PROBLEMS[problem.why])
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
