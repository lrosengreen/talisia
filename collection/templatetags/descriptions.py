import re

from django import template
from django.utils.html import escape, linebreaks
from django.utils.safestring import mark_safe

register = template.Library()

# *Words between asterisks* are set in italics. The asterisks hug the words, so that one
# standing alone, or a pair around nothing, stays as typed.
ITALICS = re.compile(r"\*(\S(?:[^*\n]*\S)?)\*")


@register.filter
def described(text):
    """A description as it is shown: in paragraphs, with *italics* for botanical names.

    Italics are the only styling there is. Everything else typed is shown as typed.
    """
    return mark_safe(linebreaks(ITALICS.sub(r"<i>\1</i>", escape(text or ""))))
