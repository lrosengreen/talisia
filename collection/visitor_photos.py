"""Photos from visitors: adding a photo from a plant's public page, with no login. TEMPORARY.

For a few weeks the people helping with the collection add photos without each being
given a login: they scan a plant's label, which opens its public page, and add a photo
there. The page's address is on the label and nowhere else, but it is not a secret: once
someone has it, it works from anywhere, with no label in hand. So anything sent this way
is treated as coming from a stranger.

- A visitor's photo is not shown on the public page until someone who is logged in has
  looked at it (SHOWN_AT_ONCE below). It is on the plant's working page at once, marked
  private like any other private photo.
- It is recorded as added by a login named "visitor", which nobody can log in with. That
  is how such photos are told from the rest: Edit records > Photos, added by visitor.
  There the waiting ones are shown as small pictures, to be ticked and then made public
  or deleted several at a time. The plant list says how many are waiting.
- Only JPEG, PNG and WebP pictures of an ordinary size are taken, and each is saved
  afresh by photos.add like any other photo, so nothing a visitor sends is ever stored or
  handed out as it arrived, and where a picture was taken is not kept.
- Only so many are taken in a day, for one plant and in all, counted from the photos
  themselves. Past that the page says to come back tomorrow.

To switch it off without taking it out, put TALISIA_VISITOR_PHOTOS=off in talisia.env and
restart Talisia: the form leaves the public pages and its address answers "not found".
Photos already sent stay.

It is all here, so that it can be taken out: this file,
templates/collection/_visitor_photo.html, the address in config/urls.py, VISITOR_PHOTOS in
config/settings.py (and its lines in deploy/talisia.env.example and DEPLOY.md), the lines
marked TEMPORARY in views.py (plant_by_qr and plant_list), public_plant.html,
plant_list.html, admin.py (PhotoAdmin) and tests.py (PublicPageTests),
VisitorPhotoTests, and what DESIGN.md and USING.md say of it. The "visitor" login can be
deleted afterwards under Edit records; its photos stay, with nobody recorded as having
added them.
"""

from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from PIL import Image, UnidentifiedImageError

from . import photos
from .models import Photo

VISITOR = "visitor"          # the login such photos are recorded under
SHOWN_AT_ONCE = False        # True puts a visitor's photo on the public page unlooked-at
FORMATS = {"JPEG", "MPO", "PNG", "WEBP"}  # MPO is what some phones call their JPEGs
MAX_BYTES = 15_000_000       # one file; the page makes a picture far smaller before sending
MAX_PIXELS = 60_000_000      # more than any phone's largest picture
MOST_AT_ONCE = 5
PER_PLANT_A_DAY = 10
IN_ALL_A_DAY = 300           # about 170 megabytes at most

SAID = {
    "thanks": "Thank you. Your photo has been added."
              + ("" if SHOWN_AT_ONCE else " It will be shown here once someone at the collection has looked at it."),
    "none": "No photo was chosen.",
    "unusable": "That file could not be used as a photo.",
    "full": "Enough photos have been added for today. Please try again tomorrow.",
}


def offer(request, plant):
    """What the public page needs to offer the form, or None when it does not: when it is
    switched off, and for a plant that has died or left, which nobody can photograph."""
    if not settings.VISITOR_PHOTOS or not plant.in_collection:
        return None
    outcome = request.GET.get("photo")
    return {"said": SAID.get(outcome, ""), "problem": outcome != "thanks", "looked_at_first": not SHOWN_AT_ONCE}


def visitor():
    """The login that visitors' photos are recorded under. Nobody can log in with it."""
    user, new = get_user_model().objects.get_or_create(username=VISITOR, defaults={"is_active": False})
    if new:
        user.set_unusable_password()
        user.save()
    return user


def waiting():
    """How many visitors' photos have not been looked at, and where to look at them."""
    count = Photo.objects.filter(added_by__username=VISITOR, is_public=False).count()
    if not count:
        return None
    link = f"{reverse('admin:collection_photo_changelist')}?added_by__id__exact={visitor().pk}&is_public__exact=0"
    return {"count": count, "link": link}


def _usable(upload):
    """Whether a file is a picture of a usual kind and size. Looked at before it is opened in full."""
    if upload.size > MAX_BYTES:
        return False
    try:
        with Image.open(upload) as image:
            return image.format in FORMATS and image.width * image.height <= MAX_PIXELS
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return False
    finally:
        upload.seek(0)


def _save(plant, uploads, days):
    """Save what a visitor sent as photos of this plant. Returns a word of SAID."""
    if not uploads:
        return "none"
    today = Photo.objects.filter(added_by__username=VISITOR, created__gt=timezone.now() - timedelta(days=1))
    room = min(MOST_AT_ONCE, PER_PLANT_A_DAY - today.filter(plant=plant).count(), IN_ALL_A_DAY - today.count())
    if room <= 0:
        return "full"
    saved = 0
    for position, upload in enumerate(uploads[:room]):
        try:
            taken = date.fromisoformat(days[position]) if position < len(days) else None
        except ValueError:
            taken = None
        if not _usable(upload):
            continue
        try:
            with transaction.atomic():
                photo = photos.add(plant, upload, visitor(), taken)
                if not SHOWN_AT_ONCE:
                    photo.is_public = False
                    photo.save(update_fields=["is_public", "updated"])
            saved += 1
        except photos.PhotoError:
            pass
    return "thanks" if saved else "unusable"


@require_POST
def add(request, code):
    """Photos sent from a plant's public page: /p/<uuid>/photos/add."""
    from . import views  # here, not above: views itself uses this module

    plant = views._scanned(code)
    # Only for a plant whose public page a visitor can see, and which is still there.
    if not settings.VISITOR_PHOTOS or not views._on_public_view(plant) or not plant.in_collection:
        raise Http404
    outcome = _save(plant, request.FILES.getlist("photos"), request.POST.getlist("taken"))
    # Someone logged in is trying it from "Public page"; send them back to that.
    public = "&view=public" if request.user.is_authenticated else ""
    return redirect(f"{reverse('plant_by_qr', args=[plant.pk])}?photo={outcome}{public}#add-photo")
