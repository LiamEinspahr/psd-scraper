import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from psd_scraper.sources.cache import DiskCache
from psd_scraper.sources.dex_update import DATASETS, update_dex
from psd_scraper.sources.http import HttpClient
from psd_scraper.storage.champions import get_overrides, get_section_learnset
from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.dex import get_move, get_species
from psd_scraper.storage.tiers import get_tier, get_tier_history

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "dex"
LAST_MODIFIED = "Wed, 30 Dec 2026 12:00:00 GMT"
FILE_NAMES = [
    "pokedex.json",
    "moves.json",
    "learnsets.json",
    "items.js",
    "abilities.js",
    "typechart.js",
    "aliases.js",
    "teambuilder-tables.js",
]


class FixtureServer:
    """Serves the dex fixtures under /data/, with an ETag per file and 304 support."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        for name in FILE_NAMES:
            self.files[name] = (FIXTURES / name).read_bytes()
        self.statuses: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def etag(self, name: str) -> str:
        return '"' + hashlib.sha256(self.files[name]).hexdigest()[:16] + '"'

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        name = request.url.path.rsplit("/", 1)[-1]
        if name in self.statuses:
            return httpx.Response(self.statuses[name])
        if name not in self.files:
            return httpx.Response(404)
        etag = self.etag(name)
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        headers = {"ETag": etag, "Last-Modified": LAST_MODIFIED}
        return httpx.Response(200, content=self.files[name], headers=headers)


@pytest.fixture
def server() -> FixtureServer:
    return FixtureServer()


@pytest.fixture
def client(server: FixtureServer, tmp_path: Path) -> Iterator[HttpClient]:
    http = HttpClient(
        transport=httpx.MockTransport(server),
        min_interval=0.0,
        max_attempts=1,
        cache=DiskCache(tmp_path / "cache"),
    )
    yield http
    http.close()


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def by_dataset(result: object) -> dict:
    found = {}
    for item in result.results:
        found[item.dataset] = item
    return found


def test_first_run_loads_all_datasets(client: HttpClient, conn: sqlite3.Connection) -> None:
    result = update_dex(client, conn)
    results = by_dataset(result)
    assert list(results.keys()) == list(DATASETS.keys())
    for item in result.results:
        assert item.status == "loaded", item.error
    assert result.failed is False
    assert results["pokedex"].count == 7
    assert results["moves"].count == 4
    assert results["items"].count == 4
    assert results["abilities"].count == 3
    assert results["typechart"].count == 19
    assert results["aliases"].count == 4
    assert results["learnsets"].count == 18 + 25
    assert results["tiers"].count == 21
    assert results["tiers"].tier_changes is not None
    assert results["tiers"].tier_changes.count_new() > 0
    assert get_species(conn, "garchomp") is not None
    assert get_tier(conn, "garchomp", "natdexchampions") == "OU"


def test_second_run_304_reports_unchanged_and_writes_nothing(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    writes_before = conn.total_changes
    result = update_dex(client, conn)
    for item in result.results:
        assert item.status == "unchanged"
    assert conn.total_changes == writes_before
    for request in server.requests[len(FILE_NAMES) :]:
        assert "If-None-Match" in request.headers


def test_changed_file_updates_in_place(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    rowid_before = conn.execute("SELECT rowid FROM moves WHERE id = 'earthquake'").fetchone()[0]
    original = server.files["moves.json"]
    server.files["moves.json"] = original.replace(b'"basePower": 100', b'"basePower": 95', 1)
    assert server.files["moves.json"] != original

    results = by_dataset(update_dex(client, conn))
    assert results["moves"].status == "loaded"
    assert results["pokedex"].status == "unchanged"
    earthquake = get_move(conn, "earthquake")
    assert earthquake is not None
    assert earthquake.base_power == 95
    rowid_after = conn.execute("SELECT rowid FROM moves WHERE id = 'earthquake'").fetchone()[0]
    assert rowid_after == rowid_before


def test_changed_teambuilder_file_records_tier_change(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    text = server.files["teambuilder-tables.js"].decode("utf-8")
    old = '"overrideTier":{"garchomp":"UUBL"'
    assert text.count(old) == 1
    server.files["teambuilder-tables.js"] = text.replace(old, '"overrideTier":{"garchomp":"OU"')
    server.files["teambuilder-tables.js"] = server.files["teambuilder-tables.js"].encode("utf-8")

    results = by_dataset(update_dex(client, conn))
    changes = results["tiers"].tier_changes
    assert changes is not None
    assert changes.count_changed() == 1
    assert changes.count_new() == 0
    assert get_tier(conn, "garchomp", "gen9") == "OU"
    history = get_tier_history(conn, species_id="garchomp", section="gen9")
    assert history[-1].old_tier == "UUBL"
    assert history[-1].new_tier == "OU"
    assert history[-1].source_last_modified == LAST_MODIFIED


def test_one_dataset_failing_does_not_stop_others(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    server.statuses["items.js"] = 404
    server.files["abilities.js"] = b"exports.BattleAbilities = {broken"
    result = update_dex(client, conn)
    results = by_dataset(result)
    assert result.failed is True
    assert results["items"].status == "failed"
    assert "404" in results["items"].error
    assert results["abilities"].status == "failed"
    assert results["abilities"].error
    assert results["moves"].status == "loaded"
    assert results["tiers"].status == "loaded"
    assert conn.execute("SELECT COUNT(*) FROM abilities").fetchone()[0] == 0
    sources = conn.execute("SELECT dataset FROM dex_sources WHERE dataset = 'abilities'")
    assert sources.fetchone() is None


def test_records_dex_sources_row(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    row = conn.execute("SELECT * FROM dex_sources WHERE dataset = 'moves'").fetchone()
    assert row["url"] == "https://play.pokemonshowdown.com/data/moves.json"
    assert row["etag"] == server.etag("moves.json")
    assert row["last_modified"] == LAST_MODIFIED
    assert row["sha256"] == hashlib.sha256(server.files["moves.json"]).hexdigest()
    assert row["entry_count"] == 4
    assert row["fetched_at"].startswith("20")
    assert conn.execute("SELECT COUNT(*) FROM dex_sources").fetchone()[0] == 9


def teambuilder_requests(server: FixtureServer) -> int:
    count = 0
    for request in server.requests:
        if request.url.path.endswith("/teambuilder-tables.js"):
            count += 1
    return count


def test_champions_loaded(client: HttpClient, conn: sqlite3.Connection) -> None:
    results = by_dataset(update_dex(client, conn))
    champions = results["champions"]
    assert champions.status == "loaded", champions.error
    assert champions.count == 50
    assert champions.override_count == 12
    assert champions.section_errors == {}
    moves = []
    for row in get_section_learnset(conn, "champions", "garchomp"):
        moves.append(row.move_id)
    assert "earthquake" in moves
    assert len(get_section_learnset(conn, "natdexchampions", "garchomp")) == 5
    assert get_overrides(conn, "champions", "move", "growth") == {"type": "Grass"}


def test_tiers_and_champions_share_one_request(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    assert teambuilder_requests(server) == 1
    assert len(server.requests) == len(FILE_NAMES)
    update_dex(client, conn)
    assert teambuilder_requests(server) == 2


def test_champions_unchanged_on_304(client: HttpClient, conn: sqlite3.Connection) -> None:
    update_dex(client, conn)
    results = by_dataset(update_dex(client, conn))
    assert results["champions"].status == "unchanged"
    assert results["tiers"].status == "unchanged"


def test_changed_override_replaced(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    text = server.files["teambuilder-tables.js"].decode("utf-8")
    old = '"tropkick":{"basePower":85}'
    assert text.count(old) == 1
    text = text.replace(old, '"tropkick":{"basePower":90}')
    server.files["teambuilder-tables.js"] = text.encode("utf-8")

    results = by_dataset(update_dex(client, conn))
    assert results["champions"].status == "loaded"
    assert get_overrides(conn, "champions", "move", "tropkick") == {"basePower": 90}
    changes = results["tiers"].tier_changes
    assert changes is not None
    assert len(changes.changes) == 0


def test_champions_section_missing_reported_others_saved(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    update_dex(client, conn)
    text = server.files["teambuilder-tables.js"].decode("utf-8")
    section = text.index('"natdexchampions":{')
    key = text.index('"learnsets":', section)
    text = text[:key] + '"learnsetz":' + text[key + len('"learnsets":') :]
    text = text.replace('"tropkick":{"basePower":85}', '"tropkick":{"basePower":90}')
    server.files["teambuilder-tables.js"] = text.encode("utf-8")

    results = by_dataset(update_dex(client, conn))
    champions = results["champions"]
    assert champions.status == "loaded"
    assert "natdexchampions.learnsets" in champions.section_errors
    assert champions.count == 25
    # The section that failed keeps what the last good run stored.
    assert len(get_section_learnset(conn, "natdexchampions", "garchomp")) == 5
    assert get_overrides(conn, "champions", "move", "tropkick") == {"basePower": 90}


def test_only_champions(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    result = update_dex(client, conn, ["champions"])
    assert list(by_dataset(result).keys()) == ["champions"]
    assert len(server.requests) == 1
    assert result.results[0].status == "loaded"
    assert len(get_section_learnset(conn, "champions", "pikachu")) == 5


def test_only_subset_of_datasets(
    client: HttpClient, conn: sqlite3.Connection, server: FixtureServer
) -> None:
    result = update_dex(client, conn, ["pokedex", "tiers"])
    assert list(by_dataset(result).keys()) == ["pokedex", "tiers"]
    assert len(server.requests) == 2
    with pytest.raises(ValueError):
        update_dex(client, conn, ["pokedex", "nonsense"])
    assert len(server.requests) == 2
