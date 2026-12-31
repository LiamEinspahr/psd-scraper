import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.sources.champions import ModOverrideRow
from psd_scraper.sources.dex import parse_abilities, parse_items, parse_moves, parse_pokedex
from psd_scraper.storage.champions import (
    get_ability_in,
    get_item_in,
    get_move_in,
    get_species_abilities_in,
    get_species_in,
    list_items_in,
    list_moves_in,
    save_mod_overrides,
)
from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.dex import (
    get_move,
    save_abilities,
    save_items,
    save_moves,
    save_pokedex,
)


def move(num: int, name: str, move_type: str, base_power: int, accuracy: object) -> dict:
    return {
        "num": num,
        "name": name,
        "type": move_type,
        "category": "Physical",
        "basePower": base_power,
        "accuracy": accuracy,
        "pp": 15,
        "priority": 0,
        "target": "normal",
        "flags": {"contact": 1},
    }


def species(num: int, name: str, types: list[str], nonstandard: str | None) -> dict:
    entry = {
        "num": num,
        "name": name,
        "types": types,
        "baseStats": {"hp": 80, "atk": 82, "def": 83, "spa": 100, "spd": 100, "spe": 80},
        "abilities": {"0": "Overgrow", "H": "Chlorophyll"},
        "heightm": 2.0,
        "weightkg": 100.0,
    }
    if nonstandard is not None:
        entry["isNonstandard"] = nonstandard
    return entry


MOVES = {
    "tropkick": move(688, "Trop Kick", "Grass", 70, 100),
    "growth": move(74, "Growth", "Normal", 0, True),
    "clangoroussoul": move(775, "Clangorous Soul", "Dragon", 0, 100),
    "crushclaw": move(306, "Crush Claw", "Normal", 75, 95),
    "snaptrap": move(779, "Snap Trap", "Grass", 35, 100),
    "metalclaw": move(232, "Metal Claw", "Steel", 50, 95),
    "earthquake": move(89, "Earthquake", "Ground", 100, 100),
}
MOVES["snaptrap"]["isNonstandard"] = "Past"

POKEDEX = {
    "bulbasaur": species(1, "Bulbasaur", ["Grass", "Poison"], None),
    "venusaurmega": species(3, "Venusaur-Mega", ["Grass", "Poison"], "Past"),
    "garchomp": species(445, "Garchomp", ["Dragon", "Ground"], None),
}

ITEMS = {
    "leftovers": {"num": 234, "name": "Leftovers", "gen": 2, "fling": {"basePower": 10}},
    "abilityshield": {"num": 1881, "name": "Ability Shield", "gen": 9},
    "abomasite": {"num": 674, "name": "Abomasite", "gen": 6, "isNonstandard": "Past"},
}

ABILITIES = {
    "intimidate": {"num": 22, "name": "Intimidate", "rating": 3.5},
    "airlock": {"num": 76, "name": "Air Lock", "rating": 1.5},
}


def override(kind: str, entity_id: str, field: str, value: object) -> ModOverrideRow:
    return ModOverrideRow("champions", kind, entity_id, field, json.dumps(value))


OVERRIDES = [
    override("move", "tropkick", "basePower", 85),
    override("move", "growth", "type", "Grass"),
    override("move", "clangoroussoul", "accuracy", True),
    override("move", "crushclaw", "flags", {"contact": 1, "slicing": 1}),
    override("move", "snaptrap", "isNonstandard", None),
    override("move", "snaptrap", "type", "Steel"),
    override("move", "metalclaw", "isNonstandard", "Past"),
    override("species", "bulbasaur", "isNonstandard", "Past"),
    override("species", "venusaurmega", "isNonstandard", None),
    override(
        "species",
        "garchomp",
        "baseStats",
        {"hp": 108, "atk": 130, "def": 95, "spa": 80, "spd": 85, "spe": 102},
    ),
    override("species", "garchomp", "types", ["Dragon"]),
    override("species", "garchomp", "abilities", {"0": "Sand Veil", "H": "Rough Skin"}),
    override("item", "leftovers", "fling", {"basePower": 30}),
    override("item", "abilityshield", "isNonstandard", "Past"),
    override("item", "abomasite", "isNonstandard", None),
    override("ability", "intimidate", "rating", 4),
    override("ability", "airlock", "isNonstandard", "Unobtainable"),
]


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    save_moves(connection, parse_moves(MOVES))
    save_pokedex(connection, parse_pokedex(POKEDEX))
    save_items(connection, parse_items(ITEMS))
    save_abilities(connection, parse_abilities(ABILITIES))
    save_mod_overrides(connection, OVERRIDES, ["champions"])
    yield connection
    connection.close()


def test_move_in_applies_base_power_and_type(conn: sqlite3.Connection) -> None:
    kick = get_move_in(conn, "champions", "Trop Kick")
    assert kick is not None
    assert kick.base_power == 85
    assert kick.type == "Grass"
    growth = get_move_in(conn, "champions", "growth")
    assert growth is not None
    assert growth.type == "Grass"
    trap = get_move_in(conn, "champions", "snaptrap")
    assert trap is not None
    assert trap.type == "Steel"
    assert trap.is_nonstandard is None
    # The base row is untouched.
    base = get_move(conn, "tropkick")
    assert base is not None
    assert base.base_power == 70


def test_move_in_accuracy_true_is_none(conn: sqlite3.Connection) -> None:
    soul = get_move_in(conn, "champions", "clangoroussoul")
    assert soul is not None
    assert soul.accuracy is None
    assert json.loads(soul.raw_json)["accuracy"] is True


def test_move_in_without_overrides_equals_base(conn: sqlite3.Connection) -> None:
    assert get_move_in(conn, "champions", "earthquake") == get_move(conn, "earthquake")
    assert get_move_in(conn, "othermod", "tropkick") == get_move(conn, "tropkick")


def test_move_in_flags_only_in_raw_json(conn: sqlite3.Connection) -> None:
    claw = get_move_in(conn, "champions", "crushclaw")
    base = get_move(conn, "crushclaw")
    assert claw is not None
    assert base is not None
    assert json.loads(claw.raw_json)["flags"] == {"contact": 1, "slicing": 1}
    assert json.loads(base.raw_json)["flags"] == {"contact": 1}
    assert claw.base_power == base.base_power
    assert claw.accuracy == base.accuracy


def test_species_in_null_override_makes_standard(conn: sqlite3.Connection) -> None:
    mega = get_species_in(conn, "champions", "venusaurmega")
    assert mega is not None
    assert mega.is_nonstandard is None
    bulbasaur = get_species_in(conn, "champions", "Bulbasaur")
    assert bulbasaur is not None
    assert bulbasaur.is_nonstandard == "Past"
    assert json.loads(bulbasaur.raw_json)["isNonstandard"] == "Past"


def test_species_in_applies_base_stats_and_types(conn: sqlite3.Connection) -> None:
    chomp = get_species_in(conn, "champions", "garchomp")
    assert chomp is not None
    assert (chomp.hp, chomp.atk, chomp.def_, chomp.spa, chomp.spd, chomp.spe) == (
        108,
        130,
        95,
        80,
        85,
        102,
    )
    assert chomp.type1 == "Dragon"
    assert chomp.type2 is None
    assert chomp.name == "Garchomp"
    assert chomp.weight_kg == 100.0


def test_species_abilities_in_applies_override(conn: sqlite3.Connection) -> None:
    assert get_species_abilities_in(conn, "champions", "garchomp") == {
        "0": "Sand Veil",
        "H": "Rough Skin",
    }
    assert get_species_abilities_in(conn, "champions", "bulbasaur") == {
        "0": "Overgrow",
        "H": "Chlorophyll",
    }
    assert get_species_abilities_in(conn, "champions", "missingno") == {}


def test_item_in_fling_power(conn: sqlite3.Connection) -> None:
    leftovers = get_item_in(conn, "champions", "leftovers")
    assert leftovers is not None
    assert leftovers.fling_power == 30
    shield = get_item_in(conn, "champions", "abilityshield")
    assert shield is not None
    assert shield.is_nonstandard == "Past"
    assert shield.fling_power is None


def test_ability_in_rating(conn: sqlite3.Connection) -> None:
    intimidate = get_ability_in(conn, "champions", "intimidate")
    assert intimidate is not None
    assert intimidate.rating == 4.0
    airlock = get_ability_in(conn, "champions", "Air Lock")
    assert airlock is not None
    assert airlock.is_nonstandard == "Unobtainable"


def test_list_moves_in_standard_only_uses_override(conn: sqlite3.Connection) -> None:
    standard = []
    for row in list_moves_in(conn, "champions", standard_only=True):
        standard.append(row.id)
    assert "snaptrap" in standard
    assert "metalclaw" not in standard
    assert "earthquake" in standard

    everything = list_moves_in(conn, "champions")
    assert len(everything) == len(MOVES)
    for row in everything:
        if row.id == "tropkick":
            assert row.base_power == 85


def test_list_items_in_standard_only_uses_override(conn: sqlite3.Connection) -> None:
    standard = []
    for row in list_items_in(conn, "champions", standard_only=True):
        standard.append(row.id)
    assert sorted(standard) == ["abomasite", "leftovers"]
    assert len(list_items_in(conn, "champions")) == 3


def test_unknown_id_returns_none(conn: sqlite3.Connection) -> None:
    assert get_move_in(conn, "champions", "notamove") is None
    assert get_species_in(conn, "champions", "missingno") is None
    assert get_item_in(conn, "champions", "notanitem") is None
    assert get_ability_in(conn, "champions", "notanability") is None
