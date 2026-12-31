"""Save and read Champions learnsets (section_learnsets) and mod overrides (mod_overrides),
plus merged reads that return a base dex row with a mod's overrides applied.

A save rewrites only the sections or mods it is given, so one that failed to parse keeps its
stored rows. A save runs in one transaction, or joins the caller's if one is open.

SQL is written out per statement (no string-built statements).
"""

import dataclasses
import json
import sqlite3

from psd_scraper.sources.champions import ModOverrideRow, SectionLearnsetRow
from psd_scraper.sources.dex import (
    AbilityRow,
    ItemRow,
    MoveRow,
    SpeciesRow,
    optional_str,
    parse_abilities,
    parse_items,
    parse_moves,
    require,
    to_id,
    to_raw_json,
)
from psd_scraper.storage.db import ensure_transaction
from psd_scraper.storage.dex import (
    get_ability,
    get_item,
    get_move,
    get_species,
    get_species_abilities,
    list_items,
    list_moves,
)

# ---- section learnsets ---------------------------------------------------------------------

DELETE_SECTION_LEARNSETS = "DELETE FROM section_learnsets WHERE section = ?"

INSERT_SECTION_LEARNSET = """
INSERT INTO section_learnsets (section, species_id, move_id, sources) VALUES (?, ?, ?, ?)
"""

SELECT_SECTION_LEARNSET = """
SELECT section, species_id, move_id, sources FROM section_learnsets
WHERE section = ? AND species_id = ? ORDER BY move_id
"""

SELECT_SPECIES_LEARNING = """
SELECT species_id FROM section_learnsets
WHERE section = ? AND move_id = ? ORDER BY species_id
"""


def save_section_learnsets(
    conn: sqlite3.Connection, rows: list[SectionLearnsetRow], sections: list[str]
) -> int:
    """Replace the learnsets of each section in `sections`. Returns the number of rows saved.

    Raises ValueError if a row belongs to a section not in `sections`."""
    values = []
    for row in rows:
        if row.section not in sections:
            raise ValueError(f"learnset row for section {row.section!r} not in {sections}")
        values.append((row.section, row.species_id, row.move_id, row.sources))
    with ensure_transaction(conn):
        for section in sections:
            conn.execute(DELETE_SECTION_LEARNSETS, (section,))
        conn.executemany(INSERT_SECTION_LEARNSET, values)
    return len(values)


def get_section_learnset(
    conn: sqlite3.Connection, section: str, species_id: str
) -> list[SectionLearnsetRow]:
    """Every move the species can learn in the section, by move ID."""
    result = []
    for row in conn.execute(SELECT_SECTION_LEARNSET, (to_id(section), to_id(species_id))):
        result.append(
            SectionLearnsetRow(
                section=row["section"],
                species_id=row["species_id"],
                move_id=row["move_id"],
                sources=row["sources"],
            )
        )
    return result


def species_learning(conn: sqlite3.Connection, section: str, move_id: str) -> list[str]:
    """IDs of the species that can learn the move in the section."""
    result = []
    for row in conn.execute(SELECT_SPECIES_LEARNING, (to_id(section), to_id(move_id))):
        result.append(row["species_id"])
    return result


# ---- mod overrides -------------------------------------------------------------------------

DELETE_MOD_OVERRIDES = "DELETE FROM mod_overrides WHERE mod = ?"

INSERT_MOD_OVERRIDE = """
INSERT INTO mod_overrides (mod, kind, entity_id, field, value_json) VALUES (?, ?, ?, ?, ?)
"""

SELECT_OVERRIDES = """
SELECT field, value_json FROM mod_overrides
WHERE mod = ? AND kind = ? AND entity_id = ? ORDER BY field
"""


def save_mod_overrides(
    conn: sqlite3.Connection, rows: list[ModOverrideRow], mods: list[str]
) -> int:
    """Replace the overrides of each mod in `mods`. Returns the number of rows saved.

    Raises ValueError if a row belongs to a mod not in `mods`."""
    values = []
    for row in rows:
        if row.mod not in mods:
            raise ValueError(f"override row for mod {row.mod!r} not in {mods}")
        values.append((row.mod, row.kind, row.entity_id, row.field, row.value_json))
    with ensure_transaction(conn):
        for mod in mods:
            conn.execute(DELETE_MOD_OVERRIDES, (mod,))
        conn.executemany(INSERT_MOD_OVERRIDE, values)
    return len(values)


def get_overrides(
    conn: sqlite3.Connection, mod: str, kind: str, entity_id: str
) -> dict[str, object]:
    """{field: decoded value} the mod changes for one entity; empty if it changes nothing.

    `kind` is "species", "move", "ability" or "item". A value of None means the mod sets the
    field to null (e.g. isNonstandard: null, "standard in this mod")."""
    result: dict[str, object] = {}
    for row in conn.execute(SELECT_OVERRIDES, (to_id(mod), kind, to_id(entity_id))):
        result[row["field"]] = json.loads(row["value_json"])
    return result


SELECT_KIND_OVERRIDES = """
SELECT entity_id, field, value_json FROM mod_overrides WHERE mod = ? AND kind = ?
"""


def overrides_by_entity(
    conn: sqlite3.Connection, mod: str, kind: str
) -> dict[str, dict[str, object]]:
    """{entity_id: {field: decoded value}} for every entity of one kind the mod changes."""
    result: dict[str, dict[str, object]] = {}
    for row in conn.execute(SELECT_KIND_OVERRIDES, (to_id(mod), kind)):
        entity_id = row["entity_id"]
        if entity_id not in result:
            result[entity_id] = {}
        result[entity_id][row["field"]] = json.loads(row["value_json"])
    return result


# ---- merged reads: the base row with a mod's overrides applied -------------------------------
#
# Moves, items and abilities: the overrides are laid over the stored raw_json and the entry is
# parsed again with the same parser as the base data, so `accuracy: true`, `fling` and so on
# follow the same rules. Fields without a column (flags, ...) end up in raw_json only.
# Species are patched field by field instead: a cosmetic forme's raw_json holds only its own
# fields, so parsing it alone would lose what it inherits from its base species.


def overlay(raw_json: str, overrides: dict[str, object]) -> dict:
    entry = json.loads(raw_json)
    for field_name, value in overrides.items():
        entry[field_name] = value
    return entry


def merged_move(base: MoveRow, overrides: dict[str, object]) -> MoveRow:
    if len(overrides) == 0:
        return base
    return parse_moves({base.id: overlay(base.raw_json, overrides)})[0]


def merged_item(base: ItemRow, overrides: dict[str, object]) -> ItemRow:
    if len(overrides) == 0:
        return base
    return parse_items({base.id: overlay(base.raw_json, overrides)})[0]


def merged_ability(base: AbilityRow, overrides: dict[str, object]) -> AbilityRow:
    if len(overrides) == 0:
        return base
    return parse_abilities({base.id: overlay(base.raw_json, overrides)})[0]


def merged_species(base: SpeciesRow, overrides: dict[str, object]) -> SpeciesRow:
    if len(overrides) == 0:
        return base
    hp, atk, def_, spa, spd, spe = base.hp, base.atk, base.def_, base.spa, base.spd, base.spe
    if "baseStats" in overrides:
        stats = require(overrides, "baseStats", dict, base.id)
        hp = require(stats, "hp", int, base.id)
        atk = require(stats, "atk", int, base.id)
        def_ = require(stats, "def", int, base.id)
        spa = require(stats, "spa", int, base.id)
        spd = require(stats, "spd", int, base.id)
        spe = require(stats, "spe", int, base.id)
    type1 = base.type1
    type2 = base.type2
    if "types" in overrides:
        types = require(overrides, "types", list, base.id)
        if len(types) == 0 or len(types) > 2:
            raise ValueError(f"{base.id}: expected 1 or 2 types, got {len(types)}")
        type1 = types[0]
        if len(types) == 2:
            type2 = types[1]
        else:
            type2 = None
    is_nonstandard = base.is_nonstandard
    if "isNonstandard" in overrides:
        is_nonstandard = optional_str(overrides, "isNonstandard")
    return dataclasses.replace(
        base,
        hp=hp,
        atk=atk,
        def_=def_,
        spa=spa,
        spd=spd,
        spe=spe,
        type1=type1,
        type2=type2,
        is_nonstandard=is_nonstandard,
        raw_json=to_raw_json(overlay(base.raw_json, overrides)),
    )


def get_move_in(conn: sqlite3.Connection, mod: str, move_id: str) -> MoveRow | None:
    """The move as it is in the mod (e.g. "champions"), or None if the move is unknown."""
    base = get_move(conn, move_id)
    if base is None:
        return None
    return merged_move(base, get_overrides(conn, mod, "move", base.id))


def get_species_in(conn: sqlite3.Connection, mod: str, species_id: str) -> SpeciesRow | None:
    """The species as it is in the mod: stats, types and isNonstandard overridden."""
    base = get_species(conn, species_id)
    if base is None:
        return None
    return merged_species(base, get_overrides(conn, mod, "species", base.id))


def get_species_abilities_in(conn: sqlite3.Connection, mod: str, species_id: str) -> dict[str, str]:
    """{slot: ability name} in the mod. An `abilities` override replaces every slot."""
    overrides = get_overrides(conn, mod, "species", species_id)
    if "abilities" not in overrides:
        return get_species_abilities(conn, species_id)
    slots = require(overrides, "abilities", dict, to_id(species_id))
    result = {}
    for slot, ability_name in slots.items():
        if isinstance(ability_name, str) and ability_name != "":
            result[slot] = ability_name
    return result


def get_item_in(conn: sqlite3.Connection, mod: str, item_id: str) -> ItemRow | None:
    base = get_item(conn, item_id)
    if base is None:
        return None
    return merged_item(base, get_overrides(conn, mod, "item", base.id))


def get_ability_in(conn: sqlite3.Connection, mod: str, ability_id: str) -> AbilityRow | None:
    base = get_ability(conn, ability_id)
    if base is None:
        return None
    return merged_ability(base, get_overrides(conn, mod, "ability", base.id))


def list_moves_in(conn: sqlite3.Connection, mod: str, standard_only: bool = False) -> list[MoveRow]:
    """Every move as it is in the mod. With standard_only, only moves the mod leaves (or
    makes) standard, judged by the overridden isNonstandard."""
    overrides = overrides_by_entity(conn, mod, "move")
    result = []
    for base in list_moves(conn):
        row = merged_move(base, overrides.get(base.id, {}))
        if standard_only and row.is_nonstandard is not None:
            continue
        result.append(row)
    return result


def list_items_in(conn: sqlite3.Connection, mod: str, standard_only: bool = False) -> list[ItemRow]:
    """Every item as it is in the mod; standard_only works as in list_moves_in."""
    overrides = overrides_by_entity(conn, mod, "item")
    result = []
    for base in list_items(conn):
        row = merged_item(base, overrides.get(base.id, {}))
        if standard_only and row.is_nonstandard is not None:
            continue
        result.append(row)
    return result
