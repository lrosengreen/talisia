"""Slowing down password guessing at the login screen.

Every wrong password is written down. After a few in a short time, further tries are
refused without looking at the password, so guessing thousands of passwords would
take years:

- 5 wrong passwords for one login name, from anywhere, or
- 20 wrong passwords from one internet address, for any login names,

within 15 minutes, and that name or address has to wait until the oldest of them is
15 minutes old. Logging in successfully clears the count for that name. A manager can
see the wrong passwords under Edit records, and delete them to end a wait early.
"""

import math
from datetime import timedelta

from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.exceptions import ValidationError
from django.dispatch import receiver
from django.utils import timezone

from .models import LoginFailure

WINDOW = timedelta(minutes=15)
PER_NAME = 5
PER_ADDRESS = 20
KEEP = timedelta(days=30)  # how long wrong passwords stay listed


def tidy(username):
    return (username or "").strip().lower()[:150]


def address_of(request):
    """The internet address a request came from."""
    if request is None:
        return ""
    if settings.HOSTS:
        # On a server every request arrives through Caddy, which adds the visitor's real
        # address to the end of this header. Anything before it was sent by the visitor
        # and cannot be trusted.
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if forwarded:
            return forwarded[:45]
    return request.META.get("REMOTE_ADDR", "")[:45]


def wait_for(username, address):
    """How long this login name or address must wait before trying again, or None."""
    now = timezone.now()
    recent = LoginFailure.objects.filter(at__gt=now - WINDOW).order_by("-at")
    waits = []
    for tried, limit in ((recent.filter(username=tidy(username)), PER_NAME),
                         (recent.filter(address=address) if address else None, PER_ADDRESS)):
        if tried is None:
            continue
        times = list(tried.values_list("at", flat=True)[:limit])
        if len(times) >= limit:
            # Free again once the oldest of the last few is outside the window.
            waits.append(times[-1] + WINDOW - now)
    return max(waits) if waits else None


@receiver(user_login_failed)
def note_failure(sender, credentials, request=None, **kwargs):
    LoginFailure.objects.create(username=tidy(credentials.get("username")), address=address_of(request))
    LoginFailure.objects.filter(at__lt=timezone.now() - KEEP).delete()


@receiver(user_logged_in)
def forget_failures(sender, request, user, **kwargs):
    LoginFailure.objects.filter(username=tidy(user.get_username())).delete()


class LoginForm(AdminAuthenticationForm):
    """The login form, refusing to look at a password while a wait is in force."""

    def clean(self):
        wait = wait_for(self.cleaned_data.get("username"), address_of(self.request))
        if wait:
            minutes = max(1, math.ceil(wait.total_seconds() / 60))
            raise ValidationError(
                "Too many wrong passwords. Wait %(minutes)s minute%(s)s and try again.",
                code="too_many_tries", params={"minutes": minutes, "s": "" if minutes == 1 else "s"},
            )
        return super().clean()
