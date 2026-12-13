"""Reading a photographed plant label with an AI service.

A photo of a nursery tag or pot label goes to the AI service (Anthropic's Claude unless
another is chosen; see ai.py), which returns what is written on it as a few named fields.
Add plant uses those to fill in its form. The photo is not stored by Talisia.

This needs the service's API key, which on a server is one line in talisia.env. Without
a key the feature is simply not offered.
"""

import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from . import ai

LONGEST_SIDE = 1568      # pixels; larger photos are shrunk before sending
MAX_UPLOAD = 20_000_000  # bytes

INSTRUCTIONS = """\
You read plant labels for a living plant collection database: printed nursery tags, pot \
labels and handwritten stakes. From the photo, report what the label says.

Report only what is written on the label. Do not add facts you know about the plant: a \
common name, a native range or a nursery that is not on the label must be left out. Where \
handwriting is ambiguous, prefer the reading that is a real plant name. Leave a field as an \
empty string when the label does not show it. If the photo shows no plant label, leave \
every field empty."""


class LabelReading(BaseModel):
    """What a plant label says."""

    scientific_name: str = Field(description=(
        "The scientific name as written, with any cultivar or grex name after it. Put a "
        "cultivar name in single quotes, for example: Hoya carnosa 'Krimson Queen'. "
        "Empty if the label has no scientific name."
    ))
    common_name: str = Field(description="The common name, if the label gives one.")
    family: str = Field(description="The plant family, if written on the label: a single word ending in -aceae.")
    native_range: str = Field(description="Where the plant is native, if the label says: countries or regions, as written.")
    source: str = Field(description="The nursery, grower or garden named on the label, if any.")
    price: str = Field(description="The price as a plain number such as 14.95, without a currency sign.")
    date: str = Field(description="A date written on the label, as YYYY-MM-DD. Empty if absent or incomplete.")
    number: str = Field(description="An accession, catalogue or item number written on the label, exactly as written.")
    other_text: str = Field(description="Any other words on the label not reported above, such as care notes or codes, in one line.")

    @property
    def value(self):
        """The price as a Decimal, or None if there is none that can be used."""
        try:
            amount = Decimal(re.sub(r"[^\d.]", "", self.price))
        except InvalidOperation:
            return None
        return amount if 0 <= amount < 100_000_000 else None

    @property
    def acquired(self):
        """The date as a date, or None if there is none that can be used."""
        try:
            found = date.fromisoformat(self.date.strip())
        except ValueError:
            return None
        return found if 1900 <= found.year <= date.today().year else None


class LabelError(Exception):
    """The label could not be read. The message is written for the person at the screen."""


# What the person at the screen is told when the service gives no answer (see ai.Failed).
PROBLEMS = {
    "key": "Reading labels is not working: the API key was not accepted. Tell the administrator.",
    "permission": "Reading labels is not working: the API account is not allowed to do this. Tell the administrator.",
    "busy": "The label reader is busy. Wait a moment and try again.",
    "slow": "Reading the label took too long. Try again, or type the name.",
    "unreachable": "The label reader could not be reached. Try again, or type the name.",
    "other": "The label could not be read just now. Try again, or type the name.",
    "nothing": "The label could not be read from that photo. Try again, or type the name.",
}


def available():
    return ai.available()


def prepare(photo):
    """An uploaded photo as JPEG bytes: upright, and no larger than it needs to be."""
    try:
        image = Image.open(photo)
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        raise LabelError("That file could not be opened as a photo. Try taking the picture again.")
    image.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def read(photo):
    """What the label in an uploaded photo says, as a LabelReading."""
    if not available():
        raise LabelError("Reading labels is not set up on this computer.")
    if getattr(photo, "size", 0) > MAX_UPLOAD:
        raise LabelError("That photo is too large. Try again with a smaller one.")
    jpeg = prepare(photo)
    try:
        return ai.read_photo(INSTRUCTIONS, "Read this plant label.", jpeg, LabelReading)
    except ai.Failed as problem:
        raise LabelError(PROBLEMS[problem.why])
