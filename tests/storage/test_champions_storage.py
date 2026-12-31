import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.sources.champions import ModOverrideRow, SectionLearnsetRow
from psd_scraper.storage.champions import (
    get_overrides,
    get_section_learnset,
    save_mod_overrides,
    save_section_learnsets,
    species_learning,
)
from psd_scraper.storage.db import connect, migrate

LEARNSETS = [
    SectionLearnsetRow("champions", "garchomp", "earthquake", "9a"),
    SectionLearnsetRow("champions", "garchomp", "dragonclaw", "9a"),
    SectionLearnsetRow("champions", "pikachu", "thunderbolt", "9a"),
    SectionLearnsetRow("natdexchampions", "garchomp", "earthquake", "456789pqga"),
    SectionLearnsetRow("natdexchampions", "garchomp", "doubleedge", "9a"),
]

OVERRIDES = [
    ModOverrideRow("champions", "move", "snaptrap", "type", '"Steel"'),
    ModOverrideRow("champions", "move", "snaptrap", "isNonstandard", "null"),
    ModOverrideRow("champions", "move", "clangoroussoul", "accuracy", "true"),
    ModOverrideRow("champions", "move", "crushclaw", "flags", '{"contact": 1, "slicing": 1}'),
    ModOverrideRow("champions", "species", "bulbasaur", "isNonstandard", '"Past"'),
]


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def test_save_then_get_section_learnset(conn: sqlite3.Connection) -> None:
    count = save_section_learnsets(conn, LEARNSETS, ["champions", "natdexchampions"])
    assert count == 5
    champions = get_section_learnset(conn, "champions", "Garchomp")
    assert champions == [
        SectionLearnsetRow("champions", "garchomp", "dragonclaw", "9a"),
        SectionLearnsetRow("champions", "garchomp", "earthquake", "9a"),
    ]
    natdex = get_section_learnset(conn, "natdexchampions", "garchomp")
    assert SectionLearnsetRow("natdexchampions", "garchomp", "earthquake", "456789pqga") in natdex
    assert len(natdex) == 2


def test_resave_replaces_section_rows(conn: sqlite3.Connection) -> None:
    save_section_learnsets(conn, LEARNSETS, ["champions", "natdexchampions"])
    newer = [
        SectionLearnsetRow("champions", "garchomp", "earthquake", "9a"),
        SectionLearnsetRow("champions", "garchomp", "outrage", "9a"),
        SectionLearnsetRow("natdexchampions", "garchomp", "earthquake", "56789pqga"),
    ]
    save_section_learnsets(conn, newer, ["champions", "natdexchampions"])
    moves = []
    for row in get_section_learnset(conn, "champions", "garchomp"):
        moves.append(row.move_id)
    assert moves == ["earthquake", "outrage"]
    assert get_section_learnset(conn, "champions", "pikachu") == []
    assert get_section_learnset(conn, "natdexchampions", "garchomp") == [
        SectionLearnsetRow("natdexchampions", "garchomp", "earthquake", "56789pqga")
    ]


def test_sections_not_given_are_left_alone(conn: sqlite3.Connection) -> None:
    save_section_learnsets(conn, LEARNSETS, ["champions", "natdexchampions"])
    only_champions = [SectionLearnsetRow("champions", "garchomp", "outrage", "9a")]
    save_section_learnsets(conn, only_champions, ["champions"])
    assert len(get_section_learnset(conn, "champions", "garchomp")) == 1
    assert len(get_section_learnset(conn, "natdexchampions", "garchomp")) == 2

    save_mod_overrides(conn, OVERRIDES, ["champions"])
    save_mod_overrides(conn, [ModOverrideRow("other", "move", "x", "pp", "5")], ["other"])
    assert get_overrides(conn, "champions", "move", "snaptrap")["type"] == "Steel"

    # A row for a section or mod that isn't being saved is a caller bug, not silently dropped.
    with pytest.raises(ValueError):
        save_section_learnsets(conn, LEARNSETS, ["champions"])
    with pytest.raises(ValueError):
        save_mod_overrides(conn, OVERRIDES, ["other"])


def test_species_learning_move(conn: sqlite3.Connection) -> None:
    save_section_learnsets(conn, LEARNSETS, ["champions", "natdexchampions"])
    extra = list(LEARNSETS)
    extra.append(SectionLearnsetRow("champions", "excadrill", "earthquake", "9a"))
    save_section_learnsets(conn, extra, ["champions", "natdexchampions"])
    assert species_learning(conn, "champions", "Earthquake") == ["excadrill", "garchomp"]
    assert species_learning(conn, "natdexchampions", "doubleedge") == ["garchomp"]
    assert species_learning(conn, "champions", "doubleedge") == []


def test_save_then_get_overrides(conn: sqlite3.Connection) -> None:
    assert save_mod_overrides(conn, OVERRIDES, ["champions"]) == 5
    assert get_overrides(conn, "champions", "move", "Snap Trap") == {
        "isNonstandard": None,
        "type": "Steel",
    }
    assert get_overrides(conn, "champions", "move", "clangoroussoul") == {"accuracy": True}
    assert get_overrides(conn, "champions", "move", "crushclaw") == {
        "flags": {"contact": 1, "slicing": 1}
    }
    assert get_overrides(conn, "champions", "species", "bulbasaur") == {"isNonstandard": "Past"}


def test_resave_drops_removed_overrides(conn: sqlite3.Connection) -> None:
    save_mod_overrides(conn, OVERRIDES, ["champions"])
    newer = [ModOverrideRow("champions", "move", "snaptrap", "type", '"Steel"')]
    assert save_mod_overrides(conn, newer, ["champions"]) == 1
    assert get_overrides(conn, "champions", "move", "snaptrap") == {"type": "Steel"}
    assert get_overrides(conn, "champions", "move", "clangoroussoul") == {}
    assert get_overrides(conn, "champions", "species", "bulbasaur") == {}


def test_unknown_ids_return_empty(conn: sqlite3.Connection) -> None:
    save_section_learnsets(conn, LEARNSETS, ["champions", "natdexchampions"])
    save_mod_overrides(conn, OVERRIDES, ["champions"])
    assert get_section_learnset(conn, "champions", "missingno") == []
    assert get_section_learnset(conn, "gen9", "garchomp") == []
    assert species_learning(conn, "champions", "notamove") == []
    assert get_overrides(conn, "champions", "move", "earthquake") == {}
    assert get_overrides(conn, "champions", "item", "snaptrap") == {}
    assert get_overrides(conn, "nomod", "move", "snaptrap") == {}
