"""Current tiers per section, plus a history row for every tier that appears, changes or goes.

Only the sections passed to `save_tiers` are compared: a section that failed to parse this run
is simply not passed, so its stored tiers stay as they were.
"""

import sqlite3
from dataclasses import dataclass, field

from psd_scraper.storage.db import ensure_transaction
from psd_scraper.storage.dex import to_id

INSERT_HISTORY = """
INSERT INTO tier_history (section, species_id, old_tier, new_tier, observed_at,
                          source_last_modified)
VALUES (?, ?, ?, ?, ?, ?)
"""

SELECT_HISTORY = """
SELECT section, species_id, old_tier, new_tier, observed_at, source_last_modified
FROM tier_history
WHERE (? IS NULL OR species_id = ?)
  AND (? IS NULL OR section = ?)
  AND (? IS NULL OR observed_at >= ?)
ORDER BY observed_at, id
"""


@dataclass
class TierChange:
    section: str
    species_id: str
    old_tier: str | None
    new_tier: str | None


@dataclass
class TierChanges:
    changes: list[TierChange] = field(default_factory=list)

    def count_new(self) -> int:
        total = 0
        for change in self.changes:
            if change.old_tier is None:
                total += 1
        return total

    def count_changed(self) -> int:
        total = 0
        for change in self.changes:
            if change.old_tier is not None and change.new_tier is not None:
                total += 1
        return total

    def count_removed(self) -> int:
        total = 0
        for change in self.changes:
            if change.new_tier is None:
                total += 1
        return total


@dataclass
class TierHistoryRow:
    section: str
    species_id: str
    old_tier: str | None
    new_tier: str | None
    observed_at: str
    source_last_modified: str | None


def save_tiers(
    conn: sqlite3.Connection,
    tiers: dict[str, dict[str, str]],
    observed_at: str,
    source_last_modified: str | None = None,
) -> TierChanges:
    """Diff `tiers` against species_tiers, record every difference, and store the new tiers.

    `observed_at` (ISO 8601) becomes `since` for new or changed tiers. Unchanged tiers write
    nothing.
    """
    result = TierChanges()
    with ensure_transaction(conn):
        for section, new_tiers in tiers.items():
            stored = {}
            query = "SELECT species_id, tier FROM species_tiers WHERE section = ?"
            for row in conn.execute(query, (section,)):
                stored[row["species_id"]] = row["tier"]

            for species_id, tier in new_tiers.items():
                old_tier = stored.get(species_id)
                if old_tier == tier:
                    continue
                if old_tier is None:
                    conn.execute(
                        "INSERT INTO species_tiers (section, species_id, tier, since)"
                        " VALUES (?, ?, ?, ?)",
                        (section, species_id, tier, observed_at),
                    )
                else:
                    conn.execute(
                        "UPDATE species_tiers SET tier = ?, since = ?"
                        " WHERE section = ? AND species_id = ?",
                        (tier, observed_at, section, species_id),
                    )
                result.changes.append(TierChange(section, species_id, old_tier, tier))

            for species_id, old_tier in stored.items():
                if species_id not in new_tiers:
                    conn.execute(
                        "DELETE FROM species_tiers WHERE section = ? AND species_id = ?",
                        (section, species_id),
                    )
                    result.changes.append(TierChange(section, species_id, old_tier, None))

        history = []
        for change in result.changes:
            history.append(
                (
                    change.section,
                    change.species_id,
                    change.old_tier,
                    change.new_tier,
                    observed_at,
                    source_last_modified,
                )
            )
        conn.executemany(INSERT_HISTORY, history)
    return result


def get_tier(conn: sqlite3.Connection, species_id: str, section: str) -> str | None:
    row = conn.execute(
        "SELECT tier FROM species_tiers WHERE species_id = ? AND section = ?",
        (to_id(species_id), section),
    ).fetchone()
    if row is None:
        return None
    return row["tier"]


def get_tiers(conn: sqlite3.Connection, species_id: str) -> dict[str, str]:
    """Return {section: tier} for every section the species currently has a tier in."""
    result = {}
    query = "SELECT section, tier FROM species_tiers WHERE species_id = ? ORDER BY section"
    for row in conn.execute(query, (to_id(species_id),)):
        result[row["section"]] = row["tier"]
    return result


def first_load_times(conn: sqlite3.Connection) -> dict[str, str]:
    """Return {section: observed_at of its first load}. History rows from that load are the
    baseline (first sightings), not changes."""
    result = {}
    query = "SELECT section, MIN(observed_at) AS first FROM tier_history GROUP BY section"
    for row in conn.execute(query):
        result[row["section"]] = row["first"]
    return result


def get_tier_history(
    conn: sqlite3.Connection,
    species_id: str | None = None,
    section: str | None = None,
    since: str | None = None,
) -> list[TierHistoryRow]:
    """History rows, oldest first. `since` is an ISO date or timestamp (inclusive)."""
    species_key = None
    if species_id is not None:
        species_key = to_id(species_id)
    params = (species_key, species_key, section, section, since, since)
    result = []
    for row in conn.execute(SELECT_HISTORY, params):
        result.append(
            TierHistoryRow(
                section=row["section"],
                species_id=row["species_id"],
                old_tier=row["old_tier"],
                new_tier=row["new_tier"],
                observed_at=row["observed_at"],
                source_last_modified=row["source_last_modified"],
            )
        )
    return result
