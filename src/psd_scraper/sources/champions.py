"""Read Pokémon Champions learnsets and overrides from teambuilder-tables.js (already parsed).

Learnsets: `table[section]["learnsets"]` is {species_id: {move_id: sources}}. `sources` is the
teambuilder's string, not a list of learnset codes, and is stored as is:
- the digits are the generations in which the move is legal;
- `p`, `q`, `g`, `a` mean learnable in gen 6, 7 (not Virtual Console), 8 and 9 games;
- `e` means a gen 9 egg move;
- in `natdexchampions`, a trailing `9a` marks a move only Champions adds;
- an empty string means legal in no generation, so the entry is skipped.
In `champions` every value is `"9a"`: the server lists every Champions move as a TM ("9M").

Overrides: `table[mod]["override<Kind>Data"]` is {entity_id: {field: value}} with only the
fields that differ from the base Gen 9 data. One row is kept per field, its value as JSON text,
because `null` ("standard in Champions") must stay different from "no override".
"""

import json
from dataclasses import dataclass, field

# Sections whose learnsets are loaded and mods whose overrides are loaded. Adding one is all a
# new section or mod needs (past-gen overrides chain to the next gen; see the plan).
LEARNSET_SECTIONS = ("champions", "natdexchampions")
OVERRIDE_MODS = ("champions",)
OVERRIDE_TABLES = {
    "species": "overrideSpeciesData",
    "move": "overrideMoveData",
    "ability": "overrideAbilityData",
    "item": "overrideItemData",
}


@dataclass(frozen=True)
class SectionLearnsetRow:
    section: str
    species_id: str
    move_id: str
    sources: str


@dataclass(frozen=True)
class ModOverrideRow:
    mod: str
    kind: str
    entity_id: str
    field: str
    value_json: str


@dataclass
class ChampionsParseResult:
    learnsets: list[SectionLearnsetRow] = field(default_factory=list)
    overrides: list[ModOverrideRow] = field(default_factory=list)
    # Sections and mods that parsed cleanly: only these should be saved.
    learnset_sections: list[str] = field(default_factory=list)
    override_mods: list[str] = field(default_factory=list)
    # "<section>.learnsets" or "<mod>.<table>" -> reason.
    errors: dict[str, str] = field(default_factory=dict)


def parse_champions(
    table: dict,
    sections: list[str] | tuple[str, ...] | None = None,
    mods: list[str] | tuple[str, ...] | None = None,
) -> ChampionsParseResult:
    """Parse learnsets for each section and overrides for each mod.

    A missing or malformed learnset table goes into `errors` and its section is left out. Any
    missing or malformed override table leaves its whole mod out, so a save can't wipe the
    tables that did parse. Everything else is still returned.
    """
    if sections is None:
        sections = LEARNSET_SECTIONS
    if mods is None:
        mods = OVERRIDE_MODS
    result = ChampionsParseResult()

    for section in sections:
        key = section + ".learnsets"
        try:
            rows = learnset_rows(section, section_table(table, section, "learnsets"))
        except ValueError as error:
            result.errors[key] = str(error)
            continue
        result.learnsets.extend(rows)
        result.learnset_sections.append(section)

    for mod in mods:
        mod_rows = []
        failed = False
        for kind, table_name in OVERRIDE_TABLES.items():
            try:
                rows = override_rows(mod, kind, section_table(table, mod, table_name))
            except ValueError as error:
                result.errors[mod + "." + table_name] = str(error)
                failed = True
                continue
            mod_rows.extend(rows)
        if not failed:
            result.overrides.extend(mod_rows)
            result.override_mods.append(mod)
    return result


def section_table(table: dict, section: str, name: str) -> dict:
    source = table.get(section)
    if not isinstance(source, dict):
        raise ValueError("section not found in teambuilder-tables.js")
    value = source.get(name)
    if not isinstance(value, dict):
        raise ValueError(f"section has no {name} object")
    return value


def learnset_rows(section: str, learnsets: dict) -> list[SectionLearnsetRow]:
    rows = []
    for species_id, moves in learnsets.items():
        if not isinstance(moves, dict):
            raise ValueError(f"{species_id}: learnset is not an object")
        for move_id, sources in moves.items():
            if not isinstance(sources, str):
                raise ValueError(f"{species_id}.{move_id}: sources is not a string")
            if sources == "":
                # Legal in no generation (seen for a few CAP moves): not learnable here.
                continue
            rows.append(SectionLearnsetRow(section, species_id, move_id, sources))
    return rows


def override_rows(mod: str, kind: str, overrides: dict) -> list[ModOverrideRow]:
    rows = []
    for entity_id, fields in overrides.items():
        if not isinstance(fields, dict):
            raise ValueError(f"{entity_id}: override is not an object")
        for field_name, value in fields.items():
            rows.append(ModOverrideRow(mod, kind, entity_id, field_name, json.dumps(value)))
    return rows
