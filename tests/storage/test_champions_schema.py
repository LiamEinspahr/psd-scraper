import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.storage.db import connect, current_version, migrate
from psd_scraper.storage.schema import MIGRATIONS

INSERT_LEARNSET = (
    "INSERT INTO section_learnsets (section, species_id, move_id, sources) VALUES (?, ?, ?, ?)"
)
INSERT_OVERRIDE = (
    "INSERT INTO mod_overrides (mod, kind, entity_id, field, value_json) VALUES (?, ?, ?, ?, ?)"
)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def table_names(conn: sqlite3.Connection) -> set[str]:
    names = set()
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        names.add(row["name"])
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


def test_migration_2_tables_exist(conn: sqlite3.Connection) -> None:
    names = table_names(conn)
    assert "section_learnsets" in names
    assert "mod_overrides" in names
    assert current_version(conn) == 2


def test_section_learnsets_primary_key(conn: sqlite3.Connection) -> None:
    conn.execute(INSERT_LEARNSET, ("champions", "garchomp", "earthquake", "9a"))
    conn.execute(INSERT_LEARNSET, ("natdexchampions", "garchomp", "earthquake", "456789pqga"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT_LEARNSET, ("champions", "garchomp", "earthquake", "9a"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT_LEARNSET, ("champions", "garchomp", "outrage", None))


def test_section_learnsets_move_index_exists(conn: sqlite3.Connection) -> None:
    assert ["section", "move_id"] in index_columns(conn, "section_learnsets")


def test_mod_overrides_primary_key(conn: sqlite3.Connection) -> None:
    conn.execute(INSERT_OVERRIDE, ("champions", "move", "snaptrap", "type", '"Steel"'))
    conn.execute(INSERT_OVERRIDE, ("champions", "move", "snaptrap", "isNonstandard", "null"))
    conn.execute(INSERT_OVERRIDE, ("champions", "item", "snaptrap", "type", '"Steel"'))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT_OVERRIDE, ("champions", "move", "snaptrap", "type", '"Grass"'))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT_OVERRIDE, ("champions", "move", "growth", "type", None))


def test_mod_overrides_rejects_unknown_kind(conn: sqlite3.Connection) -> None:
    for kind in ["species", "move", "ability", "item"]:
        conn.execute(INSERT_OVERRIDE, ("champions", kind, "x", "isNonstandard", "null"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(INSERT_OVERRIDE, ("champions", "typechart", "x", "isNonstandard", "null"))


def test_migrates_existing_v1_db(tmp_path: Path) -> None:
    path = tmp_path / "psd.db"
    old = connect(path)
    assert migrate(old, MIGRATIONS[:1]) == [1]
    old.execute("INSERT INTO aliases (alias, target) VALUES ('chomp', 'Garchomp')")
    old.close()

    conn = connect(path)
    try:
        assert migrate(conn) == [2]
        assert current_version(conn) == 2
        assert "section_learnsets" in table_names(conn)
        row = conn.execute("SELECT target FROM aliases WHERE alias = 'chomp'").fetchone()
        assert row["target"] == "Garchomp"
    finally:
        conn.close()
