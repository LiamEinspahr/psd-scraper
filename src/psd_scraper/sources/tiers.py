"""Read current tiers from Showdown's teambuilder-tables.js (already parsed into a dict).

Gen 9 singles lives at the top level of the table; every other section is a key. In each
section `overrideTier` ({species_id: tier}) is authoritative. VGC sections have no
`overrideTier`, so their tier is the header of the group a species is listed under in `tiers`.
"""

from dataclasses import dataclass, field

TOP_LEVEL_SECTION = "gen9"

# Sections tracked (docs/plans/dex-data.md). Adding one here is all a new section needs.
TIER_SECTIONS = [
    "gen9",
    "gen9doubles",
    "gen9natdex",
    "gen9lc",
    "gen9vgc",
    "gen8",
    "gen8doubles",
    "gen8natdex",
    "gen8lc",
    "gen8vgc",
    "gen7",
    "gen7doubles",
    "gen7lc",
    "gen7vgc",
    "gen6",
    "gen6doubles",
    "gen6lc",
    "gen6vgc",
    "natdexchampions",
    "champions",
    "championsdoubles",
]


@dataclass
class TierParseResult:
    tiers: dict[str, dict[str, str]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def parse_tiers(table: dict, sections: list[str] | None = None) -> TierParseResult:
    """Return {section: {species_id: tier}} for each configured section.

    A section that is missing or has neither `overrideTier` nor `tiers` goes into `errors`
    and is left out of `tiers`; the other sections are still returned.
    """
    if sections is None:
        sections = TIER_SECTIONS
    result = TierParseResult()
    for section in sections:
        if section == TOP_LEVEL_SECTION:
            source = table
        else:
            source = table.get(section)
        if not isinstance(source, dict):
            result.errors[section] = "section not found in teambuilder-tables.js"
            continue

        override = source.get("overrideTier")
        listing = source.get("tiers")
        if isinstance(override, dict):
            result.tiers[section] = tiers_from_override(override)
        elif isinstance(listing, list):
            result.tiers[section] = tiers_from_listing(listing)
        else:
            result.errors[section] = "section has neither overrideTier nor tiers"
    return result


def tiers_from_override(override: dict) -> dict[str, str]:
    tiers = {}
    for species_id, tier in override.items():
        if isinstance(tier, str) and tier != "":
            tiers[species_id] = tier
    return tiers


def tiers_from_listing(listing: list) -> dict[str, str]:
    """Map each listed species to the most recent ["header", name] above it."""
    tiers = {}
    header = None
    for item in listing:
        if isinstance(item, list):
            if len(item) == 2 and item[0] == "header" and isinstance(item[1], str):
                header = item[1]
        elif isinstance(item, str) and header is not None:
            tiers[item] = header
    return tiers
