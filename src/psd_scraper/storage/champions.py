"""Save and read Champions learnsets (section_learnsets) and mod overrides (mod_overrides).

A save rewrites only the sections or mods it is given, so one that failed to parse keeps its
stored rows. A save runs in one transaction, or joins the caller's if one is open.

SQL is written out per statement (no string-built statements).
"""

import json
import sqlite3

from psd_scraper.sources.champions import ModOverrideRow, SectionLearnsetRow
from psd_scraper.sources.dex import to_id
from psd_scraper.storage.db import ensure_transaction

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
