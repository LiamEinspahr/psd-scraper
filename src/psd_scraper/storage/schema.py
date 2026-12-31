"""Numbered schema migrations. Append new ones; never edit one that has shipped."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


# Dex data (docs/plans/dex-data.md). Datasets load independently and the source data has
# dangling references, so there are no foreign keys between datasets; species_abilities
# belongs to species and is removed with it. `is_nonstandard` holds Showdown's tag
# ("Past", "CAP", ...) or NULL for standard entries. `raw_json` keeps unmodelled fields.
DEX_SCHEMA = """
CREATE TABLE dex_sources (
    dataset TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    etag TEXT,
    last_modified TEXT,
    sha256 TEXT NOT NULL,
    entry_count INTEGER NOT NULL,
    fetched_at TEXT NOT NULL
) STRICT;

CREATE TABLE species (
    id TEXT PRIMARY KEY,
    num INTEGER NOT NULL,
    name TEXT NOT NULL,
    base_species TEXT,
    forme TEXT,
    type1 TEXT NOT NULL,
    type2 TEXT,
    hp INTEGER NOT NULL,
    atk INTEGER NOT NULL,
    def INTEGER NOT NULL,
    spa INTEGER NOT NULL,
    spd INTEGER NOT NULL,
    spe INTEGER NOT NULL,
    height_m REAL,
    weight_kg REAL,
    gen INTEGER,
    prevo TEXT,
    is_nonstandard TEXT,
    raw_json TEXT NOT NULL
) STRICT;

CREATE TABLE species_abilities (
    species_id TEXT NOT NULL REFERENCES species (id) ON DELETE CASCADE,
    slot TEXT NOT NULL,
    ability_name TEXT NOT NULL,
    PRIMARY KEY (species_id, slot)
) STRICT, WITHOUT ROWID;

CREATE TABLE moves (
    id TEXT PRIMARY KEY,
    num INTEGER NOT NULL,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    category TEXT NOT NULL,
    base_power INTEGER NOT NULL,
    accuracy INTEGER,
    pp INTEGER NOT NULL,
    priority INTEGER NOT NULL,
    target TEXT NOT NULL,
    is_nonstandard TEXT,
    raw_json TEXT NOT NULL
) STRICT;

CREATE TABLE items (
    id TEXT PRIMARY KEY,
    num INTEGER NOT NULL,
    name TEXT NOT NULL,
    gen INTEGER,
    is_nonstandard TEXT,
    mega_stone TEXT,
    is_berry INTEGER NOT NULL DEFAULT 0,
    fling_power INTEGER,
    raw_json TEXT NOT NULL
) STRICT;

CREATE TABLE abilities (
    id TEXT PRIMARY KEY,
    num INTEGER NOT NULL,
    name TEXT NOT NULL,
    rating REAL,
    is_nonstandard TEXT,
    raw_json TEXT NOT NULL
) STRICT;

CREATE TABLE learnsets (
    species_id TEXT NOT NULL,
    move_id TEXT NOT NULL,
    gen INTEGER NOT NULL,
    method TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (species_id, move_id, gen, method, detail)
) STRICT, WITHOUT ROWID;

CREATE INDEX learnsets_by_move ON learnsets (move_id, gen);

CREATE TABLE types (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    raw_json TEXT NOT NULL
) STRICT;

CREATE TABLE type_matchups (
    attacking_type TEXT NOT NULL,
    defending_type TEXT NOT NULL,
    multiplier REAL NOT NULL,
    PRIMARY KEY (attacking_type, defending_type)
) STRICT, WITHOUT ROWID;

CREATE TABLE type_immunities (
    defending_type TEXT NOT NULL,
    effect TEXT NOT NULL,
    PRIMARY KEY (defending_type, effect)
) STRICT, WITHOUT ROWID;

CREATE TABLE aliases (
    alias TEXT PRIMARY KEY,
    target TEXT NOT NULL
) STRICT;

CREATE TABLE species_tiers (
    section TEXT NOT NULL,
    species_id TEXT NOT NULL,
    tier TEXT NOT NULL,
    since TEXT NOT NULL,
    PRIMARY KEY (section, species_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE tier_history (
    id INTEGER PRIMARY KEY,
    section TEXT NOT NULL,
    species_id TEXT NOT NULL,
    old_tier TEXT,
    new_tier TEXT,
    observed_at TEXT NOT NULL,
    source_last_modified TEXT
) STRICT;

CREATE INDEX tier_history_by_species ON tier_history (species_id, section);
CREATE INDEX tier_history_by_time ON tier_history (observed_at);
"""

# Champions data (docs/plans/champions-data.md), from teambuilder-tables.js.
# section_learnsets: per teambuilder section (champions, natdexchampions); `sources` is the
# teambuilder's legality string ("9a", "456789pqga"), described in sources/champions.py.
# mod_overrides: the fields a server mod changes from the base Gen 9 data, one row per field.
# `value_json` is JSON text so that a JSON null ("standard in this mod") differs from no row.
CHAMPIONS_SCHEMA = """
CREATE TABLE section_learnsets (
    section TEXT NOT NULL,
    species_id TEXT NOT NULL,
    move_id TEXT NOT NULL,
    sources TEXT NOT NULL,
    PRIMARY KEY (section, species_id, move_id)
) STRICT, WITHOUT ROWID;

CREATE INDEX section_learnsets_by_move ON section_learnsets (section, move_id);

CREATE TABLE mod_overrides (
    mod TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('species', 'move', 'ability', 'item')),
    entity_id TEXT NOT NULL,
    field TEXT NOT NULL,
    value_json TEXT NOT NULL,
    PRIMARY KEY (mod, kind, entity_id, field)
) STRICT, WITHOUT ROWID;
"""

MIGRATIONS: list[Migration] = [
    Migration(1, "dex data", DEX_SCHEMA),
    Migration(2, "champions data", CHAMPIONS_SCHEMA),
]
