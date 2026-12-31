import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.tiers import get_tier, get_tier_history, get_tiers, save_tiers

DAY1 = "2026-12-01T00:00:00+00:00"
DAY2 = "2026-12-15T00:00:00+00:00"
DAY3 = "2027-01-01T00:00:00+00:00"
LAST_MODIFIED = "Tue, 01 Dec 2026 00:00:00 GMT"

BASELINE = {
    "gen9": {"garchomp": "OU", "pikachu": "ZU"},
    "gen9vgc": {"garchomp": "Regular"},
}


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def history_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM tier_history").fetchone()[0]


def test_first_load_writes_baseline_history_with_null_old_tier(conn: sqlite3.Connection) -> None:
    changes = save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    assert len(changes.changes) == 3
    assert changes.count_new() == 3
    history = get_tier_history(conn)
    assert len(history) == 3
    for row in history:
        assert row.old_tier is None
        assert row.observed_at == DAY1
    assert get_tier(conn, "garchomp", "gen9") == "OU"


def test_no_change_writes_no_history(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    changes = save_tiers(conn, BASELINE, DAY2, LAST_MODIFIED)
    assert changes.changes == []
    assert history_count(conn) == 3


def test_ou_to_uubl_recorded_with_old_and_new(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    changes = save_tiers(
        conn, {"gen9": {"garchomp": "UUBL", "pikachu": "ZU"}, "gen9vgc": BASELINE["gen9vgc"]}, DAY2
    )
    assert changes.count_changed() == 1
    change = changes.changes[0]
    assert (change.section, change.species_id, change.old_tier, change.new_tier) == (
        "gen9",
        "garchomp",
        "OU",
        "UUBL",
    )
    history = get_tier_history(conn, species_id="garchomp", section="gen9")
    assert len(history) == 2
    assert history[-1].old_tier == "OU"
    assert history[-1].new_tier == "UUBL"
    assert history[-1].observed_at == DAY2
    assert get_tier(conn, "garchomp", "gen9") == "UUBL"


def test_species_leaving_section_recorded_with_null_new_tier(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    changes = save_tiers(conn, {"gen9": BASELINE["gen9"], "gen9vgc": {}}, DAY2, LAST_MODIFIED)
    assert changes.count_removed() == 1
    history = get_tier_history(conn, section="gen9vgc")
    assert history[-1].old_tier == "Regular"
    assert history[-1].new_tier is None
    assert get_tier(conn, "garchomp", "gen9vgc") is None


def test_since_updates_only_on_change(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    save_tiers(conn, {"gen9": {"garchomp": "UUBL", "pikachu": "ZU"}}, DAY2, LAST_MODIFIED)
    since = {}
    for row in conn.execute("SELECT species_id, since FROM species_tiers WHERE section = 'gen9'"):
        since[row["species_id"]] = row["since"]
    assert since == {"garchomp": DAY2, "pikachu": DAY1}


def test_sections_not_given_are_left_alone(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    # gen9vgc failed to parse this time, so it isn't passed in: its tiers must stay.
    changes = save_tiers(conn, {"gen9": BASELINE["gen9"]}, DAY2, LAST_MODIFIED)
    assert changes.changes == []
    assert get_tier(conn, "garchomp", "gen9vgc") == "Regular"


def test_get_tiers_all_sections_for_species(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    assert get_tiers(conn, "garchomp") == {"gen9": "OU", "gen9vgc": "Regular"}
    assert get_tiers(conn, "Pikachu") == {"gen9": "ZU"}
    assert get_tiers(conn, "missingno") == {}


def test_get_tier_history_filters_by_section_and_since(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    save_tiers(conn, {"gen9": {"garchomp": "UUBL", "pikachu": "PU"}}, DAY2, LAST_MODIFIED)
    save_tiers(conn, {"gen9": {"garchomp": "OU", "pikachu": "PU"}}, DAY3, LAST_MODIFIED)

    assert len(get_tier_history(conn)) == 3 + 2 + 1
    assert len(get_tier_history(conn, section="gen9vgc")) == 1
    recent = get_tier_history(conn, since="2026-12-15")
    assert len(recent) == 3
    for row in recent:
        assert row.section == "gen9"
    newest = get_tier_history(conn, section="gen9", since="2026-12-20")
    assert len(newest) == 1
    assert newest[0].species_id == "garchomp"
    assert newest[0].new_tier == "OU"


def test_records_source_last_modified(conn: sqlite3.Connection) -> None:
    save_tiers(conn, BASELINE, DAY1, LAST_MODIFIED)
    save_tiers(conn, {"gen9": {"garchomp": "UUBL", "pikachu": "ZU"}}, DAY2)
    history = get_tier_history(conn, species_id="garchomp", section="gen9")
    assert history[0].source_last_modified == LAST_MODIFIED
    assert history[1].source_last_modified is None
