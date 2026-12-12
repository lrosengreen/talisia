"""Every controlled vocabulary in one place, so lists are easy to extend.

Each entry is (stored value, label shown to people).
"""

GROUPS = [
    ("bryophyte", "Bryophyte"),
    ("lycophyte", "Lycophyte"),
    ("fern", "Fern"),
    ("conifer", "Conifer"),
    ("cycad", "Cycad"),
    ("ginkgophyte", "Ginkgophyte"),
    ("gnetophyte", "Gnetophyte"),
    ("magnoliid", "Magnoliid"),
    ("monocot", "Monocot"),
    ("eudicot", "Eudicot"),
]

STATUSES = [
    ("alive", "Alive"),
    # On the books, but nobody has seen it: a plant from an old spreadsheet that has not
    # been found yet. It becomes alive when an inventory check finds it.
    ("unknown", "Unknown"),
    ("dead", "Dead"),
    ("donated", "Donated"),
    ("removed", "Removed"),
]
# Statuses that count as "in the collection": shown by default and totalled in reports.
IN_COLLECTION = ("alive",)

VALUE_BASES = [
    ("purchase", "Purchase price"),
    ("assessed", "Assessed"),
]

RECEIVED_AS = [
    ("plant", "Plant"),
    ("seed", "Seed"),
    ("cutting", "Cutting"),
    ("division", "Division"),
    ("flask", "Flask"),
    ("bare_root", "Bare root"),
]

SOURCE_KINDS = [
    ("nursery", "Nursery"),
    ("garden", "Garden or institution"),
    ("individual", "Individual"),
    # Bought through eBay or Etsy, whoever the seller was.
    ("ebay", "eBay"),
    ("etsy", "Etsy"),
    ("own", "Own propagation"),
    ("wild", "Wild"),
]

LOCATION_KINDS = [
    ("site", "Site"),
    ("building", "Building"),
    ("greenhouse", "Greenhouse"),
    ("room", "Room"),
    ("bench", "Bench"),
    ("garden", "Garden"),
    ("bed", "Bed"),
    ("area", "Area"),
]

NAME_STATUSES = [
    ("unchecked", "Not yet checked"),
    ("matched", "Matched"),
    ("genus", "Genus matched, no species given"),
    ("synonym", "Synonym"),
    ("unmatched", "No match found"),
    ("manual", "Set by hand"),
]

EVENT_KINDS = [
    ("check", "Inventory check"),
    ("moved", "Moved"),
    ("relabelled", "Relabelled"),
    ("renumbered", "Renumbered"),
    ("transferred", "Transferred"),
    ("died", "Died"),
    ("note", "Note"),
    ("test", "Test"),
    ("repotted", "Repotted"),
    ("flowered", "Flowered"),
]

CHECK_RESULTS = [
    ("present", "Present"),
    ("not_found", "Not found"),
    ("dead", "Dead"),
    ("wrong_location", "Wrong location"),
]
