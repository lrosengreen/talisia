"""Reading a photographed plant label with Claude.

A photo of a nursery tag or pot label goes to Anthropic's API, which returns what is
written on it as a few named fields. Add plant uses those to fill in its form. The
photo is not stored by Talisia.

This needs an Anthropic API key in the environment, as ANTHROPIC_API_KEY. On a server
that is one line in talisia.env. Without a key the feature is simply not offered.
"""

import base64
import io
import logging
import os
import re
from datetime import date
from decimal import Decimal, InvalidOperation

import anthropic
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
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


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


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


def ask(jpeg):
    """Send the photo to Claude and return the whole response."""
    client = anthropic.Anthropic(timeout=22.0, max_retries=0)
    return client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        # If Claude's safety filters wrongly decline a request, retry it on the model
        # Anthropic recommends, within the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=INSTRUCTIONS,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(jpeg).decode("ascii"),
                }},
                {"type": "text", "text": "Read this plant label."},
            ],
        }],
        output_format=LabelReading,
    )


def read(photo):
    """What the label in an uploaded photo says, as a LabelReading."""
    if not available():
        raise LabelError("Reading labels is not set up on this computer.")
    if getattr(photo, "size", 0) > MAX_UPLOAD:
        raise LabelError("That photo is too large. Try again with a smaller one.")
    jpeg = prepare(photo)
    try:
        response = ask(jpeg)
    except anthropic.AuthenticationError:
        log.error("Label reading: the Anthropic API key was rejected.")
        raise LabelError("Reading labels is not working: the API key was not accepted. Tell the administrator.")
    except anthropic.PermissionDeniedError as problem:
        log.error("Label reading: permission denied: %s", problem.message)
        raise LabelError("Reading labels is not working: the API account is not allowed to do this. Tell the administrator.")
    except anthropic.RateLimitError:
        raise LabelError("The label reader is busy. Wait a moment and try again.")
    except anthropic.APITimeoutError:
        raise LabelError("Reading the label took too long. Try again, or type the name.")
    except anthropic.APIConnectionError:
        raise LabelError("The label reader could not be reached. Try again, or type the name.")
    except anthropic.APIStatusError as problem:
        log.error("Label reading failed (%s): %s", problem.status_code, problem.message)
        raise LabelError("The label could not be read just now. Try again, or type the name.")

    if response.stop_reason == "refusal" or response.parsed_output is None:
        log.warning("Label reading: no result (stop reason %s).", response.stop_reason)
        raise LabelError("The label could not be read from that photo. Try again, or type the name.")
    usage = response.usage
    log.info("Label read with %s: %s tokens in, %s out.", response.model, usage.input_tokens, usage.output_tokens)
    return response.parsed_output
