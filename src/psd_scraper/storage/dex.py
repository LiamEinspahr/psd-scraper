"""Save and read dex data.

Each save function replaces one dataset: entity tables (species, moves, items, abilities, types,
aliases) are upserted so unchanged IDs keep their rows, then IDs missing from the new data are
deleted; link tables (species_abilities, learnsets, type_matchups, type_immunities) are
rewritten. A save runs in one transaction, or joins the caller's if one is open.

SQL is written out per table (no string-built statements).
"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from psd_scraper.sources.dex import (
    AbilityRow,
    AliasRow,
    ItemRow,
    LearnsetRow,
    MoveRow,
    PokedexData,
    SpeciesRow,
    TypechartData,
)
from psd_scraper.storage.db import transaction

NON_ID_CHARS = re.compile(r"[^a-z0-9]")


@contextmanager
def ensure_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    if conn.in_transaction:
        yield
    else:
        with transaction(conn):
            yield


def to_id(text: str) -> str:
    """Showdown's toID: lowercase, letters and digits only."""
    return NON_ID_CHARS.sub("", text.lower())


def type_name(text: str) -> str:
    """Normalise "fire" / "FIRE" / "Fire" to the stored form "Fire"."""
    lowered = text.strip().lower()
    if lowered == "":
        return ""
    return lowered[0].upper() + lowered[1:]


def delete_missing(
    conn: sqlite3.Connection, select_sql: str, delete_sql: str, keep: set[str]
) -> None:
    stale = []
    for row in conn.execute(select_sql):
        if row[0] not in keep:
            stale.append((row[0],))
    conn.executemany(delete_sql, stale)


# ---- species -------------------------------------------------------------------------------

UPSERT_SPECIES = """
INSERT INTO species (id, num, name, base_species, forme, type1, type2, hp, atk, def, spa, spd,
                     spe, height_m, weight_kg, gen, prevo, is_nonstandard, raw_json)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    num = excluded.num, name = excluded.name, base_species = excluded.base_species,
    forme = excluded.forme, type1 = excluded.type1, type2 = excluded.type2,
    hp = excluded.hp, atk = excluded.atk, def = excluded.def, spa = excluded.spa,
    spd = excluded.spd, spe = excluded.spe, height_m = excluded.height_m,
    weight_kg = excluded.weight_kg, gen = excluded.gen, prevo = excluded.prevo,
    is_nonstandard = excluded.is_nonstandard, raw_json = excluded.raw_json
"""

SELECT_SPECIES = """
SELECT id, num, name, base_species, forme, type1, type2, hp, atk, def, spa, spd, spe,
       height_m, weight_kg, gen, prevo, is_nonstandard, raw_json
FROM species WHERE id = ?
"""

LIST_SPECIES = """
SELECT id, num, name, base_species, forme, type1, type2, hp, atk, def, spa, spd, spe,
       height_m, weight_kg, gen, prevo, is_nonstandard, raw_json
FROM species WHERE (? = 0 OR is_nonstandard IS NULL) ORDER BY num, id
"""


def save_pokedex(conn: sqlite3.Connection, data: PokedexData) -> int:
    """Replace species and species_abilities. Returns the number of species saved."""
    species_values = []
    keep: set[str] = set()
    for row in data.species:
        keep.add(row.id)
        species_values.append(
            (
                row.id,
                row.num,
                row.name,
                row.base_species,
                row.forme,
                row.type1,
                row.type2,
                row.hp,
                row.atk,
                row.def_,
                row.spa,
                row.spd,
                row.spe,
                row.height_m,
                row.weight_kg,
                row.gen,
                row.prevo,
                row.is_nonstandard,
                row.raw_json,
            )
        )
    ability_values = []
    for ability in data.abilities:
        ability_values.append((ability.species_id, ability.slot, ability.ability_name))

    with ensure_transaction(conn):
        conn.execute("DELETE FROM species_abilities")
        conn.executemany(UPSERT_SPECIES, species_values)
        delete_missing(conn, "SELECT id FROM species", "DELETE FROM species WHERE id = ?", keep)
        conn.executemany(
            "INSERT INTO species_abilities (species_id, slot, ability_name) VALUES (?, ?, ?)",
            ability_values,
        )
    return len(species_values)


def species_from_row(row: sqlite3.Row) -> SpeciesRow:
    return SpeciesRow(
        id=row["id"],
        num=row["num"],
        name=row["name"],
        base_species=row["base_species"],
        forme=row["forme"],
        type1=row["type1"],
        type2=row["type2"],
        hp=row["hp"],
        atk=row["atk"],
        def_=row["def"],
        spa=row["spa"],
        spd=row["spd"],
        spe=row["spe"],
        height_m=row["height_m"],
        weight_kg=row["weight_kg"],
        gen=row["gen"],
        prevo=row["prevo"],
        is_nonstandard=row["is_nonstandard"],
        raw_json=row["raw_json"],
    )


def get_species(conn: sqlite3.Connection, species_id: str) -> SpeciesRow | None:
    row = conn.execute(SELECT_SPECIES, (to_id(species_id),)).fetchone()
    if row is None:
        return None
    return species_from_row(row)


def list_species(conn: sqlite3.Connection, standard_only: bool = False) -> list[SpeciesRow]:
    result = []
    for row in conn.execute(LIST_SPECIES, (int(standard_only),)):
        result.append(species_from_row(row))
    return result


def get_species_abilities(conn: sqlite3.Connection, species_id: str) -> dict[str, str]:
    """Return {slot: ability name}, slots being "0", "1", "H" and "S"."""
    result = {}
    query = "SELECT slot, ability_name FROM species_abilities WHERE species_id = ? ORDER BY slot"
    for row in conn.execute(query, (to_id(species_id),)):
        result[row["slot"]] = row["ability_name"]
    return result


# ---- moves ---------------------------------------------------------------------------------

UPSERT_MOVE = """
INSERT INTO moves (id, num, name, type, category, base_power, accuracy, pp, priority, target,
                   is_nonstandard, raw_json)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    num = excluded.num, name = excluded.name, type = excluded.type,
    category = excluded.category, base_power = excluded.base_power,
    accuracy = excluded.accuracy, pp = excluded.pp, priority = excluded.priority,
    target = excluded.target, is_nonstandard = excluded.is_nonstandard,
    raw_json = excluded.raw_json
"""

SELECT_MOVE = """
SELECT id, num, name, type, category, base_power, accuracy, pp, priority, target,
       is_nonstandard, raw_json
FROM moves WHERE id = ?
"""

LIST_MOVES = """
SELECT id, num, name, type, category, base_power, accuracy, pp, priority, target,
       is_nonstandard, raw_json
FROM moves WHERE (? = 0 OR is_nonstandard IS NULL) ORDER BY num, id
"""


def save_moves(conn: sqlite3.Connection, rows: list[MoveRow]) -> int:
    values = []
    keep: set[str] = set()
    for row in rows:
        keep.add(row.id)
        values.append(
            (
                row.id,
                row.num,
                row.name,
                row.type,
                row.category,
                row.base_power,
                row.accuracy,
                row.pp,
                row.priority,
                row.target,
                row.is_nonstandard,
                row.raw_json,
            )
        )
    with ensure_transaction(conn):
        conn.executemany(UPSERT_MOVE, values)
        delete_missing(conn, "SELECT id FROM moves", "DELETE FROM moves WHERE id = ?", keep)
    return len(values)


def move_from_row(row: sqlite3.Row) -> MoveRow:
    return MoveRow(
        id=row["id"],
        num=row["num"],
        name=row["name"],
        type=row["type"],
        category=row["category"],
        base_power=row["base_power"],
        accuracy=row["accuracy"],
        pp=row["pp"],
        priority=row["priority"],
        target=row["target"],
        is_nonstandard=row["is_nonstandard"],
        raw_json=row["raw_json"],
    )


def get_move(conn: sqlite3.Connection, move_id: str) -> MoveRow | None:
    row = conn.execute(SELECT_MOVE, (to_id(move_id),)).fetchone()
    if row is None:
        return None
    return move_from_row(row)


def list_moves(conn: sqlite3.Connection, standard_only: bool = False) -> list[MoveRow]:
    result = []
    for row in conn.execute(LIST_MOVES, (int(standard_only),)):
        result.append(move_from_row(row))
    return result


# ---- items ---------------------------------------------------------------------------------

UPSERT_ITEM = """
INSERT INTO items (id, num, name, gen, is_nonstandard, mega_stone, is_berry, fling_power,
                   raw_json)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    num = excluded.num, name = excluded.name, gen = excluded.gen,
    is_nonstandard = excluded.is_nonstandard, mega_stone = excluded.mega_stone,
    is_berry = excluded.is_berry, fling_power = excluded.fling_power,
    raw_json = excluded.raw_json
"""

SELECT_ITEM = """
SELECT id, num, name, gen, is_nonstandard, mega_stone, is_berry, fling_power, raw_json
FROM items WHERE id = ?
"""

LIST_ITEMS = """
SELECT id, num, name, gen, is_nonstandard, mega_stone, is_berry, fling_power, raw_json
FROM items WHERE (? = 0 OR is_nonstandard IS NULL) ORDER BY num, id
"""


def save_items(conn: sqlite3.Connection, rows: list[ItemRow]) -> int:
    values = []
    keep: set[str] = set()
    for row in rows:
        keep.add(row.id)
        values.append(
            (
                row.id,
                row.num,
                row.name,
                row.gen,
                row.is_nonstandard,
                row.mega_stone,
                int(row.is_berry),
                row.fling_power,
                row.raw_json,
            )
        )
    with ensure_transaction(conn):
        conn.executemany(UPSERT_ITEM, values)
        delete_missing(conn, "SELECT id FROM items", "DELETE FROM items WHERE id = ?", keep)
    return len(values)


def item_from_row(row: sqlite3.Row) -> ItemRow:
    return ItemRow(
        id=row["id"],
        num=row["num"],
        name=row["name"],
        gen=row["gen"],
        is_nonstandard=row["is_nonstandard"],
        mega_stone=row["mega_stone"],
        is_berry=row["is_berry"] == 1,
        fling_power=row["fling_power"],
        raw_json=row["raw_json"],
    )


def get_item(conn: sqlite3.Connection, item_id: str) -> ItemRow | None:
    row = conn.execute(SELECT_ITEM, (to_id(item_id),)).fetchone()
    if row is None:
        return None
    return item_from_row(row)


def list_items(conn: sqlite3.Connection, standard_only: bool = False) -> list[ItemRow]:
    result = []
    for row in conn.execute(LIST_ITEMS, (int(standard_only),)):
        result.append(item_from_row(row))
    return result


# ---- abilities -----------------------------------------------------------------------------

UPSERT_ABILITY = """
INSERT INTO abilities (id, num, name, rating, is_nonstandard, raw_json)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    num = excluded.num, name = excluded.name, rating = excluded.rating,
    is_nonstandard = excluded.is_nonstandard, raw_json = excluded.raw_json
"""

SELECT_ABILITY = """
SELECT id, num, name, rating, is_nonstandard, raw_json FROM abilities WHERE id = ?
"""

LIST_ABILITIES = """
SELECT id, num, name, rating, is_nonstandard, raw_json
FROM abilities WHERE (? = 0 OR is_nonstandard IS NULL) ORDER BY num, id
"""


def save_abilities(conn: sqlite3.Connection, rows: list[AbilityRow]) -> int:
    values = []
    keep: set[str] = set()
    for row in rows:
        keep.add(row.id)
        values.append((row.id, row.num, row.name, row.rating, row.is_nonstandard, row.raw_json))
    with ensure_transaction(conn):
        conn.executemany(UPSERT_ABILITY, values)
        delete_missing(conn, "SELECT id FROM abilities", "DELETE FROM abilities WHERE id = ?", keep)
    return len(values)


def ability_from_row(row: sqlite3.Row) -> AbilityRow:
    return AbilityRow(
        id=row["id"],
        num=row["num"],
        name=row["name"],
        rating=row["rating"],
        is_nonstandard=row["is_nonstandard"],
        raw_json=row["raw_json"],
    )


def get_ability(conn: sqlite3.Connection, ability_id: str) -> AbilityRow | None:
    row = conn.execute(SELECT_ABILITY, (to_id(ability_id),)).fetchone()
    if row is None:
        return None
    return ability_from_row(row)


def list_abilities(conn: sqlite3.Connection, standard_only: bool = False) -> list[AbilityRow]:
    result = []
    for row in conn.execute(LIST_ABILITIES, (int(standard_only),)):
        result.append(ability_from_row(row))
    return result


# ---- learnsets -----------------------------------------------------------------------------

INSERT_LEARNSET = """
INSERT INTO learnsets (species_id, move_id, gen, method, detail) VALUES (?, ?, ?, ?, ?)
"""

LEARNSET_ALL_GENS = """
SELECT species_id, move_id, gen, method, detail FROM learnsets
WHERE species_id = ? ORDER BY gen DESC, move_id, method, detail
"""

LEARNSET_ONE_GEN = """
SELECT species_id, move_id, gen, method, detail FROM learnsets
WHERE species_id = ? AND gen = ? ORDER BY move_id, method, detail
"""


def save_learnsets(conn: sqlite3.Connection, rows: list[LearnsetRow]) -> int:
    """Rewrite the whole learnsets table."""
    values = []
    for row in rows:
        values.append((row.species_id, row.move_id, row.gen, row.method, row.detail))
    with ensure_transaction(conn):
        conn.execute("DELETE FROM learnsets")
        conn.executemany(INSERT_LEARNSET, values)
    return len(values)


def get_learnset(
    conn: sqlite3.Connection, species_id: str, gen: int | None = None
) -> list[LearnsetRow]:
    """Every (move, gen, method, detail) the species learns, newest generation first."""
    if gen is None:
        cursor = conn.execute(LEARNSET_ALL_GENS, (to_id(species_id),))
    else:
        cursor = conn.execute(LEARNSET_ONE_GEN, (to_id(species_id), gen))
    result = []
    for row in cursor:
        result.append(
            LearnsetRow(
                species_id=row["species_id"],
                move_id=row["move_id"],
                gen=row["gen"],
                method=row["method"],
                detail=row["detail"],
            )
        )
    return result


# ---- type chart ----------------------------------------------------------------------------

UPSERT_TYPE = """
INSERT INTO types (id, name, raw_json) VALUES (?, ?, ?)
ON CONFLICT (id) DO UPDATE SET name = excluded.name, raw_json = excluded.raw_json
"""


def save_typechart(conn: sqlite3.Connection, data: TypechartData) -> int:
    """Replace types, type_matchups and type_immunities. Returns the number of types."""
    type_values = []
    keep: set[str] = set()
    for row in data.types:
        keep.add(row.id)
        type_values.append((row.id, row.name, row.raw_json))
    matchup_values = []
    for matchup in data.matchups:
        matchup_values.append((matchup.attacking_type, matchup.defending_type, matchup.multiplier))
    immunity_values = []
    for immunity in data.immunities:
        immunity_values.append((immunity.defending_type, immunity.effect))

    with ensure_transaction(conn):
        conn.executemany(UPSERT_TYPE, type_values)
        delete_missing(conn, "SELECT id FROM types", "DELETE FROM types WHERE id = ?", keep)
        conn.execute("DELETE FROM type_matchups")
        conn.executemany(
            "INSERT INTO type_matchups (attacking_type, defending_type, multiplier)"
            " VALUES (?, ?, ?)",
            matchup_values,
        )
        conn.execute("DELETE FROM type_immunities")
        conn.executemany(
            "INSERT INTO type_immunities (defending_type, effect) VALUES (?, ?)",
            immunity_values,
        )
    return len(type_values)


def get_type_multiplier(conn: sqlite3.Connection, attacking: str, defending: str) -> float | None:
    """Damage multiplier of an `attacking`-type move against a `defending`-type Pokémon.
    None if either type is unknown."""
    row = conn.execute(
        "SELECT multiplier FROM type_matchups WHERE attacking_type = ? AND defending_type = ?",
        (type_name(attacking), type_name(defending)),
    ).fetchone()
    if row is None:
        return None
    return row["multiplier"]


def get_type_immunities(conn: sqlite3.Connection, defending: str) -> list[str]:
    """Effects the type is immune to, e.g. ["prankster"] for Dark or ["brn"] for Fire."""
    result = []
    query = "SELECT effect FROM type_immunities WHERE defending_type = ? ORDER BY effect"
    for row in conn.execute(query, (type_name(defending),)):
        result.append(row["effect"])
    return result


# ---- aliases -------------------------------------------------------------------------------

UPSERT_ALIAS = """
INSERT INTO aliases (alias, target) VALUES (?, ?)
ON CONFLICT (alias) DO UPDATE SET target = excluded.target
"""


def save_aliases(conn: sqlite3.Connection, rows: list[AliasRow]) -> int:
    values = []
    keep: set[str] = set()
    for row in rows:
        keep.add(row.alias)
        values.append((row.alias, row.target))
    with ensure_transaction(conn):
        conn.executemany(UPSERT_ALIAS, values)
        delete_missing(
            conn, "SELECT alias FROM aliases", "DELETE FROM aliases WHERE alias = ?", keep
        )
    return len(values)


def resolve_alias(conn: sqlite3.Connection, text: str) -> str | None:
    """Return the name an alias points to ("bulu" -> "Tapu Bulu"), or None if it isn't one."""
    alias = to_id(text)
    if alias == "":
        return None
    row = conn.execute("SELECT target FROM aliases WHERE alias = ?", (alias,)).fetchone()
    if row is None:
        return None
    return row["target"]
