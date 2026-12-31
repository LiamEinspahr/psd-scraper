"""SQLite connection and migrations.

Connections run in autocommit mode (`isolation_level=None`): nothing is wrapped in a transaction
unless the caller asks for one with `transaction(conn)`. Each migration runs in its own
transaction, so a failing migration leaves the database at the previous version.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from psd_scraper.storage.schema import MIGRATIONS, Migration

SCHEMA_VERSION_TABLE = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (creating folders as needed) a database with WAL and foreign keys on."""
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block in one transaction: commit on success, roll back on any exception."""
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


@contextmanager
def ensure_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Join the caller's open transaction, or run the block in a new one."""
    if conn.in_transaction:
        yield
    else:
        with transaction(conn):
            yield


def current_version(conn: sqlite3.Connection) -> int:
    conn.execute(SCHEMA_VERSION_TABLE)
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    if row[0] is None:
        return 0
    return row[0]


def migrate(conn: sqlite3.Connection, migrations: list[Migration] | None = None) -> list[int]:
    """Apply every migration newer than the database's version. Return the versions applied."""
    if migrations is None:
        migrations = MIGRATIONS
    ordered = sorted(migrations, key=migration_version)
    seen: set[int] = set()
    for migration in ordered:
        if migration.version in seen:
            raise ValueError(f"duplicate migration version {migration.version}")
        seen.add(migration.version)

    version = current_version(conn)
    latest = 0
    if len(ordered) > 0:
        latest = ordered[-1].version
    if version > latest:
        raise ValueError(
            f"database is at schema version {version}, newer than this program ({latest})"
        )

    applied: list[int] = []
    for migration in ordered:
        if migration.version <= version:
            continue
        apply_migration(conn, migration)
        applied.append(migration.version)
    return applied


def apply_migration(conn: sqlite3.Connection, migration: Migration) -> None:
    # executescript commits any open transaction before it runs, so BEGIN goes inside the
    # script. The version row is then added in the same still-open transaction.
    try:
        conn.executescript("BEGIN;\n" + migration.sql)
        conn.execute(
            "INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)",
            (migration.version, migration.name, datetime.now(UTC).isoformat()),
        )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def migration_version(migration: Migration) -> int:
    return migration.version
