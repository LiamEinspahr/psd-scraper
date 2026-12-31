"""Live check against play.pokemonshowdown.com. Run on demand:
.venv\\Scripts\\python.exe -m pytest -m network tests/sources/test_dex_live.py
"""

import sqlite3
from pathlib import Path

import pytest

from psd_scraper.sources.cache import DiskCache
from psd_scraper.sources.dex_update import DATASETS, update_dex
from psd_scraper.sources.http import HttpClient
from psd_scraper.sources.tiers import TIER_SECTIONS
from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.tiers import get_tier


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.network
def test_live_update(tmp_path: Path) -> None:
    conn = connect(tmp_path / "psd.db")
    migrate(conn)
    client = HttpClient(cache=DiskCache(tmp_path / "cache"), timeout=120.0)
    try:
        first = update_dex(client, conn)
        for item in first.results:
            assert item.status == "loaded", f"{item.dataset}: {item.error}"
        assert count(conn, "species") > 1400
        assert count(conn, "moves") > 900
        assert count(conn, "items") > 550
        assert count(conn, "abilities") > 300
        assert count(conn, "learnsets") > 100000
        assert count(conn, "types") == 19
        assert count(conn, "type_matchups") == 361
        assert count(conn, "aliases") > 2000
        sections = set()
        for row in conn.execute("SELECT DISTINCT section FROM species_tiers"):
            sections.add(row[0])
        assert sections == set(TIER_SECTIONS)
        assert get_tier(conn, "garchomp", "natdexchampions") is not None

        second = update_dex(client, conn)
        assert len(second.results) == len(DATASETS)
        for item in second.results:
            assert item.status == "unchanged", item.dataset
    finally:
        client.close()
        conn.close()
