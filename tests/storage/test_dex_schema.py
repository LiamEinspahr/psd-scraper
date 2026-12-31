import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.storage.db import connect, migrate

DEX_TABLES = [
    "dex_sources",
    "species",
    "species_abilities",
    "moves",
    "items",
    "abilities",
    "learnsets",
    "types",
    "type_matchups",
    "type_immunities",
    "aliases",
    "species_tiers",
    "tier_history",
]


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def column_names(conn: sqlite3.Connection, table: str) -> list[str]:
    names = []
    for row in conn.execute(f"PRAGMA table_info({table})"):
        names.append(row["name"])
    return names


def index_columns(conn: sqlite3.Connection, table: str) -> list[list[str]]:
    """Return the column list of every explicit index on `table`."""
    result = []
    for index in conn.execute(f"PRAGMA index_list({table})"):
        if index["origin"] != "c":
            continue
        columns = []
        for info in conn.execute(f"PRAGMA index_info({index['name']})"):
            columns.append(info["name"])
        result.append(columns)
    return result


def test_dex_tables_exist(conn: sqlite3.Connection) -> None:
    names = set()
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        names.add(row["name"])
    for table in DEX_TABLES:
        assert table in names


def test_species_has_no_tier_columns(conn: sqlite3.Connection) -> None:
    columns = column_names(conn, "species")
    assert "id" in columns
    assert "raw_json" in columns
    assert "is_nonstandard" in columns
    for column in columns:
        assert "tier" not in column.lower()


def test_learnsets_primary_key_rejects_duplicates(conn: sqlite3.Connection) -> None:
    insert = (
        "INSERT INTO learnsets (species_id, move_id, gen, method, detail) VALUES (?, ?, ?, ?, ?)"
    )
    conn.execute(insert, ("garchomp", "earthquake", 9, "L", "1"))
    conn.execute(insert, ("garchomp", "earthquake", 9, "M", ""))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("garchomp", "earthquake", 9, "L", "1"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("garchomp", "earthquake", 9, "M", ""))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("garchomp", "earthquake", 9, "M", None))


def test_learnsets_move_index_exists(conn: sqlite3.Connection) -> None:
    assert ["move_id", "gen"] in index_columns(conn, "learnsets")


def test_type_matchups_primary_key(conn: sqlite3.Connection) -> None:
    insert = (
        "INSERT INTO type_matchups (attacking_type, defending_type, multiplier) VALUES (?, ?, ?)"
    )
    conn.execute(insert, ("Ground", "Flying", 0.0))
    conn.execute(insert, ("Flying", "Ground", 1.0))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("Ground", "Flying", 2.0))


def test_species_tiers_primary_key(conn: sqlite3.Connection) -> None:
    insert = "INSERT INTO species_tiers (section, species_id, tier, since) VALUES (?, ?, ?, ?)"
    conn.execute(insert, ("gen9", "garchomp", "UUBL", "2026-12-30"))
    conn.execute(insert, ("natdexchampions", "garchomp", "OU", "2026-12-30"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, ("gen9", "garchomp", "OU", "2026-12-31"))


def test_tier_history_indexes_exist(conn: sqlite3.Connection) -> None:
    indexes = index_columns(conn, "tier_history")
    assert ["species_id", "section"] in indexes
    assert ["observed_at"] in indexes
    # old_tier NULL marks a first sighting, new_tier NULL a species leaving the section.
    conn.execute(
        "INSERT INTO tier_history (section, species_id, old_tier, new_tier, observed_at)"
        " VALUES ('gen9', 'garchomp', NULL, 'OU', '2026-12-30')"
    )
    conn.execute(
        "INSERT INTO tier_history (section, species_id, old_tier, new_tier, observed_at)"
        " VALUES ('gen9vgc2026', 'garchomp', 'Regular', NULL, '2026-12-31')"
    )
