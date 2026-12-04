"""Which major group a plant family belongs to.

Used to suggest a group when a family is new to the collection. Only the families
that are *not* eudicots are listed: any other family found in the Kew checklist,
which covers vascular plants only, is a eudicot.

The magnoliid group follows the collection's own usage: the magnoliids proper plus
the few small early-diverging flowering plant families, such as the water lilies.
"""

_GROUPS = {
    "lycophyte": "Isoetaceae Lycopodiaceae Selaginellaceae",
    "fern": (
        # As circumscribed in the Kew checklist
        "Aspleniaceae Cyatheaceae Cystodiaceae Dennstaedtiaceae Dipteridaceae Equisetaceae "
        "Gleicheniaceae Hymenophyllaceae Hypodematiaceae Lindsaeaceae Lonchitidaceae "
        "Marattiaceae Marsileaceae Matoniaceae Ophioglossaceae Osmundaceae Polypodiaceae "
        "Psilotaceae Pteridaceae Saccolomataceae Salviniaceae Schizaeaceae "
        # Narrower families still in common use
        "Anemiaceae Athyriaceae Blechnaceae Cibotiaceae Culcitaceae Cystopteridaceae "
        "Davalliaceae Dicksoniaceae Didymochlaenaceae Diplaziopsidaceae Dryopteridaceae "
        "Lomariopsidaceae Loxsomataceae Lygodiaceae Metaxyaceae Nephrolepidaceae Oleandraceae "
        "Onocleaceae Plagiogyriaceae Tectariaceae Thelypteridaceae Thyrsopteridaceae Woodsiaceae"
    ),
    "conifer": (
        "Araucariaceae Cephalotaxaceae Cupressaceae Phyllocladaceae Pinaceae Podocarpaceae "
        "Sciadopityaceae Taxaceae Taxodiaceae"
    ),
    "cycad": "Cycadaceae Stangeriaceae Zamiaceae",
    "ginkgophyte": "Ginkgoaceae",
    "gnetophyte": "Ephedraceae Gnetaceae Welwitschiaceae",
    "magnoliid": (
        "Annonaceae Aristolochiaceae Atherospermataceae Calycanthaceae Canellaceae Degeneriaceae "
        "Eupomatiaceae Gomortegaceae Hernandiaceae Himantandraceae Hydnoraceae Lactoridaceae "
        "Lauraceae Magnoliaceae Monimiaceae Myristicaceae Piperaceae Saururaceae Siparunaceae "
        "Winteraceae "
        # Early-diverging flowering plants, grouped here for want of a group of their own
        "Amborellaceae Austrobaileyaceae Cabombaceae Ceratophyllaceae Chloranthaceae "
        "Hydatellaceae Nymphaeaceae Schisandraceae Trimeniaceae"
    ),
    "monocot": (
        "Acoraceae Alismataceae Alstroemeriaceae Amaryllidaceae Aponogetonaceae Araceae Arecaceae "
        "Asparagaceae Asphodelaceae Asteliaceae Blandfordiaceae Boryaceae Bromeliaceae "
        "Burmanniaceae Butomaceae Campynemataceae Cannaceae Colchicaceae Commelinaceae "
        "Corsiaceae Costaceae Cyclanthaceae Cymodoceaceae Cyperaceae Dasypogonaceae "
        "Dioscoreaceae Doryanthaceae Ecdeiocoleaceae Eriocaulaceae Flagellariaceae "
        "Haemodoraceae Hanguanaceae Heliconiaceae Hydrocharitaceae Hypoxidaceae Iridaceae "
        "Ixioliriaceae Joinvilleaceae Juncaceae Juncaginaceae Lanariaceae Liliaceae Lowiaceae "
        "Marantaceae Maundiaceae Mayacaceae Melanthiaceae Musaceae Nartheciaceae Orchidaceae "
        "Pandanaceae Petermanniaceae Petrosaviaceae Philesiaceae Philydraceae Poaceae "
        "Pontederiaceae Posidoniaceae Potamogetonaceae Rapateaceae Restionaceae Ripogonaceae "
        "Ruppiaceae Scheuchzeriaceae Smilacaceae Stemonaceae Strelitziaceae Taccaceae "
        "Tecophilaeaceae Thismiaceae Thurniaceae Tofieldiaceae Triuridaceae Typhaceae "
        "Velloziaceae Xeronemataceae Xyridaceae Zingiberaceae Zosteraceae"
    ),
    "bryophyte": (
        "Anthocerotaceae Bryaceae Funariaceae Hypnaceae Lunulariaceae Marchantiaceae Mniaceae "
        "Polytrichaceae Ricciaceae Sphagnaceae"
    ),
}

GROUP_OF_FAMILY = {
    family: group for group, families in _GROUPS.items() for family in families.split()
}


def group_for(family, in_checklist=False):
    """The group to suggest for a family, or "" when there is no basis for one.

    `in_checklist` says the family came from the Kew checklist, where every family
    not listed above is a eudicot.
    """
    group = GROUP_OF_FAMILY.get(family.strip().capitalize(), "")
    if not group and in_checklist and family.strip().endswith("aceae"):
        return "eudicot"
    return group
