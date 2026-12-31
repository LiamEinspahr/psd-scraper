import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from psd_scraper.storage.db import connect, current_version, migrate, transaction
from psd_scraper.storage.schema import MIGRATIONS, Migration

FIRST = Migration(1, "create a", "CREATE TABLE a (id INTEGER PRIMARY KEY, name TEXT);")
SECOND = Migration(2, "add column to a", "ALTER TABLE a ADD COLUMN extra TEXT;")

OpenDb = Callable[[str], sqlite3.Connection]


@pytest.fixture
def open_db(tmp_path: Path) -> Iterator[OpenDb]:
    """Open databases under tmp_path by name; all are closed when the test ends."""
    opened: list[sqlite3.Connection] = []

    def opener(name: str) -> sqlite3.Connection:
        conn = connect(tmp_path / name)
        opened.append(conn)
        return conn

    yield opener
    for conn in opened:
        conn.close()


def table_names(conn: sqlite3.Connection) -> list[str]:
    names = []
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"):
        names.append(row[0])
    return names


def test_connect_enables_wal_and_foreign_keys(tmp_path: Path, open_db: OpenDb) -> None:
    conn = open_db("nested/psd.db")
    assert (tmp_path / "nested" / "psd.db").exists()
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_migrate_fresh_db_reaches_latest(open_db: OpenDb) -> None:
    conn = open_db("psd.db")
    applied = migrate(conn, [FIRST, SECOND])
    assert applied == [1, 2]
    assert current_version(conn) == 2
    columns = []
    for row in conn.execute("PRAGMA table_info(a)"):
        columns.append(row[1])
    assert columns == ["id", "name", "extra"]

    # The real migration list also applies cleanly to a fresh database.
    other = open_db("real.db")
    migrate(other)
    assert current_version(other) == len(MIGRATIONS)


def test_migrate_is_idempotent(open_db: OpenDb) -> None:
    conn = open_db("psd.db")
    migrate(conn, [FIRST, SECOND])
    conn.close()
    conn = open_db("psd.db")
    assert migrate(conn, [FIRST, SECOND]) == []
    assert current_version(conn) == 2
    rows = conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    assert len(rows) == 2


def test_migrations_apply_in_order(open_db: OpenDb) -> None:
    conn = open_db("psd.db")
    # Listed out of order: the ALTER only works if version 1 runs first.
    assert migrate(conn, [SECOND, FIRST]) == [1, 2]

    with pytest.raises(ValueError):
        migrate(open_db("dupes.db"), [FIRST, Migration(1, "again", "SELECT 1;")])

    newer = open_db("newer.db")
    migrate(newer, [FIRST, SECOND])
    with pytest.raises(ValueError):
        migrate(newer, [FIRST])


def test_failed_migration_rolls_back(open_db: OpenDb) -> None:
    conn = open_db("psd.db")
    broken = Migration(2, "broken", "CREATE TABLE b (x TEXT); INSERT INTO missing VALUES (1);")
    with pytest.raises(sqlite3.Error):
        migrate(conn, [FIRST, broken])
    assert current_version(conn) == 1
    assert "a" in table_names(conn)
    assert "b" not in table_names(conn)
    assert conn.in_transaction is False


def test_transaction_commits_or_rolls_back(open_db: OpenDb) -> None:
    conn = open_db("psd.db")
    migrate(conn, [FIRST])
    with transaction(conn):
        conn.execute("INSERT INTO a (name) VALUES ('kept')")
    with pytest.raises(RuntimeError):
        with transaction(conn):
            conn.execute("INSERT INTO a (name) VALUES ('dropped')")
            raise RuntimeError("boom")
    names = []
    for row in conn.execute("SELECT name FROM a"):
        names.append(row[0])
    assert names == ["kept"]
