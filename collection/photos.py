"""Photos of plants.

An uploaded picture is turned upright, reduced to a sensible size and saved as a JPEG,
with a small copy for lists. Saving it afresh also drops whatever the camera wrote into
the file, including where the picture was taken. The files live in the data folder,
under photos/, and are handed out by Talisia itself: a photo marked private only to
people who are logged in, any other on its plant's public page as well.
"""

import io
from datetime import date, datetime

from django.core.files.base import ContentFile
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Photo

LONGEST_SIDE = 2000      # pixels; plenty for a screen, about half a megabyte
SMALL_SIDE = 480
MAX_UPLOAD = 40_000_000  # bytes
MOST_AT_ONCE = 12


class PhotoError(Exception):
    """A picture could not be used. The message is written for the person at the screen."""


def sensible(day):
    """A date that a photo of a living plant could have: not in the future, not ancient."""
    return day if day and date(1990, 1, 1) <= day <= timezone.localdate() else None


def date_taken(image):
    """The day the camera says the picture was taken, or None."""
    try:
        exif = image.getexif()
        written = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)  # taken, else last changed
        return sensible(datetime.strptime(str(written)[:10], "%Y:%m:%d").date())
    except Exception:  # cameras write all sorts of things here; none of it matters enough to fail
        return None


def reduced(image, longest):
    copy = image.copy()
    copy.thumbnail((longest, longest))
    return copy


def jpeg(image, quality):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return ContentFile(out.getvalue())


def add(plant, upload, user=None, taken=None):
    """Save an uploaded picture as a Photo of this plant.

    `taken` is the day the browser believes the picture is from, used when the file
    itself does not say.
    """
    if getattr(upload, "size", 0) > MAX_UPLOAD:
        raise PhotoError("That picture is too large.")
    try:
        image = Image.open(upload)
        day = date_taken(image) or sensible(taken) or timezone.localdate()
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise PhotoError("That file could not be opened as a picture.")
    large = reduced(image, LONGEST_SIDE)
    photo = Photo(plant=plant, added_by=user, date=day, width=large.width, height=large.height)
    photo.image.save("photo.jpg", jpeg(large, 85), save=False)
    photo.small.save("small.jpg", jpeg(reduced(large, SMALL_SIDE), 80), save=False)
    photo.save()
    return photo


@receiver(post_delete, sender=Photo)
def remove_files(sender, instance, **kwargs):
    """Deleting a photo, or the plant it belongs to, deletes its files too."""
    for field in (instance.image, instance.small):
        if field:
            field.storage.delete(field.name)
