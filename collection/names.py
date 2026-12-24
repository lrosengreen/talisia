"""Tidying and splitting plant names and other spreadsheet text."""

import re

_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})

_GENUS = re.compile(r"[A-Z][a-z-]+\.?")          # Hoya, Blc.
_EPITHET = re.compile(r"[a-z][a-z-]*\.?")        # baginda, var., sp.
_QUALIFIED = re.compile(r"^([A-Z][a-z-]+) (cf|aff)\.? (?=[a-z])")

# Words that stand where a species name would be when the species is not known, not
# yet named, or the plant is a hybrid of unrecorded parents: Medinilla sp. 'Gregori
# Hambali'. They are not Latin, so the Latin part of such a name ends before them. The
# value is how the word is written once tidied.
_NO_SPECIES = {
    "sp": "sp.", "species": "sp.", "spec": "sp.", "spp": "spp.",
    "hybrid": "hybrid", "hybrids": "hybrids", "unknown": "unknown",
    "unidentified": "unidentified", "indet": "indet.",
}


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


def grex_of(cultivar):
    """The grex in what follows an orchid's genus: the words before the clone in quotes.

    >>> grex_of("Lake Tahoe 'Blue Sky'")
    'Lake Tahoe'

    A grex is often written in quotes itself (Cattleya 'Lake Tahoe'), so with nothing
    before the quotes, what is in them is taken for it. "Mem." is spelled out, as the
    orchid register spells it. What starts without a capital ("sp.", "hybrid") is no grex.
    """
    text = clean_text(cultivar.replace("×", " "))
    if text.startswith("'"):
        quoted = re.match(r"'(.+?)'(?= |$)", text)
        text = quoted.group(1) if quoted else ""
    else:
        text = text.split(" '")[0]
    text = re.sub(r"^Mem\.? ", "Memoria ", text)
    return text if text[:1].isupper() else ""


def clean_range(value):
    """A native range: a lone "_" is a range dash lost in export."""
    return re.sub(r"(?<= )_(?= )", "–", clean_text(value))


def parse_name(value):
    """Split a name into its Latin part, its cultivar part and any doubt marker.

    >>> parse_name("Alocasia baginda 'Dragon Scale'")["botanical_name"]
    'Alocasia baginda'

    A name with no species keeps only its genus as the Latin part, and "species" is
    written the usual way:

    >>> parse_name("Medinilla species 'Gregori Hambali'")["full_name"]
    "Medinilla sp. 'Gregori Hambali'"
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
        for position, token in enumerate(tokens[1:], start=1):
            word = token.rstrip(".").lower()
            if word in _NO_SPECIES and token == token.lower():
                tokens[position] = _NO_SPECIES[word]
                break
            if token == "×" or _EPITHET.fullmatch(token):
                latin.append(token)
            else:
                break
        name = " ".join(tokens)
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
