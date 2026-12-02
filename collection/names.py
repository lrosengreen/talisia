"""Tidying and splitting plant names and other spreadsheet text."""

import re

_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})

_GENUS = re.compile(r"[A-Z][a-z-]+\.?")          # Hoya, Blc.
_EPITHET = re.compile(r"[a-z][a-z-]*\.?")        # baginda, var., sp.
_QUALIFIED = re.compile(r"^([A-Z][a-z-]+) (cf|aff)\.? (?=[a-z])")


def clean_text(value):
    """Straight quotes, single spaces, no stray spaces at the ends."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.translate(_TYPOGRAPHY)).strip()


def clean_name(value):
    """A scientific name as typed, tidied: one quote style and a real hybrid sign."""
    name = clean_text(value).replace('"', "'")
    # A lone "x" or "_" between words is a hybrid sign that was typed or lost in export.
    return re.sub(r"(?<= )[x_](?= )", "×", name)


def clean_range(value):
    """A native range: a lone "_" is a range dash lost in export."""
    return re.sub(r"(?<= )_(?= )", "–", clean_text(value))


def parse_name(value):
    """Split a name into its Latin part, its cultivar part and any doubt marker.

    >>> parse_name("Alocasia baginda 'Dragon Scale'")["botanical_name"]
    'Alocasia baginda'
    """
    name = clean_name(value)
    qualifier = ""
    if "(?)" in name:
        qualifier = "?"
        name = clean_text(name.replace("(?)", " "))
    match = _QUALIFIED.match(name)
    if match:
        qualifier = match.group(2) + "."
        name = match.group(1) + " " + name[match.end():]

    tokens = name.split(" ") if name else []
    latin = []
    if tokens and _GENUS.fullmatch(tokens[0]):
        latin.append(tokens[0])
        for token in tokens[1:]:
            if token == "×" or _EPITHET.fullmatch(token):
                latin.append(token)
            else:
                break
    # A trailing hybrid sign belongs to what follows it (a cross between named clones).
    while latin and latin[-1] == "×":
        latin.pop()

    return {
        "full_name": name,
        "botanical_name": " ".join(latin),
        "cultivar": " ".join(tokens[len(latin):]),
        "is_hybrid": "×" in latin,
        "qualifier": qualifier,
    }
