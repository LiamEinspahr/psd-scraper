"""Fetch every dex dataset and load it into SQLite, one transaction per dataset.

Lives apart from `sources/dex.py` because `storage/dex.py` imports the row types from there;
importing the save functions back into that module would be circular.
"""

import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from psd_scraper.sources.champions import parse_champions
from psd_scraper.sources.dex import (
    parse_abilities,
    parse_aliases,
    parse_items,
    parse_learnsets,
    parse_moves,
    parse_pokedex,
    parse_typechart,
)
from psd_scraper.sources.http import FetchResult, HttpClient
from psd_scraper.sources.jsdata import parse_js_export
from psd_scraper.sources.tiers import parse_tiers
from psd_scraper.storage.champions import save_mod_overrides, save_section_learnsets
from psd_scraper.storage.db import transaction
from psd_scraper.storage.dex import (
    save_abilities,
    save_aliases,
    save_items,
    save_learnsets,
    save_moves,
    save_pokedex,
    save_typechart,
)
from psd_scraper.storage.tiers import TierChanges, save_tiers

logger = logging.getLogger(__name__)

BASE_URL = "https://play.pokemonshowdown.com/data/"

# Dataset name -> file under BASE_URL, in the order they are updated. Datasets that share a
# file (tiers, champions) share one request per run.
DATASETS = {
    "pokedex": "pokedex.json",
    "moves": "moves.json",
    "learnsets": "learnsets.json",
    "items": "items.js",
    "abilities": "abilities.js",
    "typechart": "typechart.js",
    "aliases": "aliases.js",
    "tiers": "teambuilder-tables.js",
    "champions": "teambuilder-tables.js",
}

LOADED = "loaded"
UNCHANGED = "unchanged"
FAILED = "failed"

UPSERT_SOURCE = """
INSERT INTO dex_sources (dataset, url, etag, last_modified, sha256, entry_count, fetched_at)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (dataset) DO UPDATE SET
    url = excluded.url, etag = excluded.etag, last_modified = excluded.last_modified,
    sha256 = excluded.sha256, entry_count = excluded.entry_count,
    fetched_at = excluded.fetched_at
"""


@dataclass
class DatasetResult:
    dataset: str
    status: str
    count: int = 0
    error: str | None = None
    tier_changes: TierChanges | None = None
    section_errors: dict[str, str] = field(default_factory=dict)
    # champions only: `count` is learnset rows, this is override rows.
    override_count: int = 0


@dataclass
class UpdateResult:
    results: list[DatasetResult] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        for item in self.results:
            if item.status == FAILED:
                return True
        return False


def utc_now() -> datetime:
    return datetime.now(UTC)


def update_dex(
    client: HttpClient,
    conn: sqlite3.Connection,
    datasets: list[str] | None = None,
    now: Callable[[], datetime] = utc_now,
) -> UpdateResult:
    """Update the given datasets (all of DATASETS by default). A dataset that fails is
    logged and reported in the result; the others still run."""
    if datasets is None:
        datasets = list(DATASETS.keys())
    for name in datasets:
        if name not in DATASETS:
            raise ValueError(f"unknown dataset {name!r}; choose from {', '.join(DATASETS)}")

    result = UpdateResult()
    # One fetch per URL per run. A failed fetch isn't kept, so the next dataset retries it.
    fetches: dict[str, FetchResult] = {}
    for name in datasets:
        try:
            item = update_one(client, conn, name, now().isoformat(), fetches)
        except Exception as error:
            logger.error("dex update of %s failed: %s", name, error)
            item = DatasetResult(dataset=name, status=FAILED, error=str(error))
        result.results.append(item)
    return result


def fetch_once(client: HttpClient, url: str, fetches: dict[str, FetchResult]) -> FetchResult:
    if url not in fetches:
        fetches[url] = client.get(url)
    return fetches[url]


def update_one(
    client: HttpClient,
    conn: sqlite3.Connection,
    name: str,
    timestamp: str,
    fetches: dict[str, FetchResult] | None = None,
) -> DatasetResult:
    if fetches is None:
        fetches = {}
    url = BASE_URL + DATASETS[name]
    fetched = fetch_once(client, url, fetches)
    digest = hashlib.sha256(fetched.content).hexdigest()

    row = conn.execute("SELECT sha256 FROM dex_sources WHERE dataset = ?", (name,)).fetchone()
    if fetched.from_cache and row is not None and row["sha256"] == digest:
        logger.info("dex %s unchanged", name)
        return DatasetResult(dataset=name, status=UNCHANGED)

    data = decode(fetched, url)
    item = DatasetResult(dataset=name, status=LOADED)
    with transaction(conn):
        item.count = save_dataset(conn, name, data, timestamp, fetched, item)
        conn.execute(
            UPSERT_SOURCE,
            (
                name,
                url,
                fetched.headers.get("ETag"),
                fetched.headers.get("Last-Modified"),
                digest,
                item.count,
                timestamp,
            ),
        )
    logger.info("dex %s loaded %d", name, item.count)
    return item


def decode(fetched: FetchResult, url: str) -> dict:
    text = fetched.content.decode("utf-8")
    if url.endswith(".json"):
        data = json.loads(text)
    else:
        data = parse_js_export(text)
    if not isinstance(data, dict):
        raise ValueError(f"{url}: expected an object at the top level")
    return data


def save_dataset(
    conn: sqlite3.Connection,
    name: str,
    data: dict,
    timestamp: str,
    fetched: FetchResult,
    item: DatasetResult,
) -> int:
    """Parse and save one dataset inside the caller's transaction. Returns the entry count."""
    if name == "pokedex":
        return save_pokedex(conn, parse_pokedex(data))
    if name == "moves":
        return save_moves(conn, parse_moves(data))
    if name == "learnsets":
        return save_learnsets(conn, parse_learnsets(data))
    if name == "items":
        return save_items(conn, parse_items(data))
    if name == "abilities":
        return save_abilities(conn, parse_abilities(data))
    if name == "typechart":
        return save_typechart(conn, parse_typechart(data))
    if name == "aliases":
        return save_aliases(conn, parse_aliases(data))
    if name == "tiers":
        parsed = parse_tiers(data)
        for section, reason in parsed.errors.items():
            logger.warning("tier section %s skipped: %s", section, reason)
        item.section_errors = parsed.errors
        item.tier_changes = save_tiers(
            conn, parsed.tiers, timestamp, fetched.headers.get("Last-Modified")
        )
        return len(parsed.tiers)
    if name == "champions":
        parsed = parse_champions(data)
        for part, reason in parsed.errors.items():
            logger.warning("champions %s skipped: %s", part, reason)
        item.section_errors = parsed.errors
        count = save_section_learnsets(conn, parsed.learnsets, parsed.learnset_sections)
        item.override_count = save_mod_overrides(conn, parsed.overrides, parsed.override_mods)
        return count
    raise ValueError(f"unknown dataset {name!r}")
