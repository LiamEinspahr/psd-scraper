import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from psd_scraper.sources.dex import (
    parse_abilities,
    parse_aliases,
    parse_items,
    parse_learnsets,
    parse_moves,
    parse_pokedex,
    parse_typechart,
)
from psd_scraper.sources.jsdata import parse_js_export
from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.dex import (
    get_ability,
    get_item,
    get_learnset,
    get_move,
    get_species,
    get_species_abilities,
    get_type_immunities,
    get_type_multiplier,
    list_moves,
    list_species,
    resolve_alias,
    save_abilities,
    save_aliases,
    save_items,
    save_learnsets,
    save_moves,
    save_pokedex,
    save_typechart,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "dex"


def load_json(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load_js(name: str) -> dict:
    return parse_js_export((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "psd.db")
    migrate(connection)
    yield connection
    connection.close()


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_save_species_then_get_species(conn: sqlite3.Connection) -> None:
    saved = save_pokedex(conn, parse_pokedex(load_json("pokedex.json")))
    assert saved == 7
    garchomp = get_species(conn, "garchomp")
    assert garchomp is not None
    assert garchomp.name == "Garchomp"
    assert garchomp.type2 == "Ground"
    assert garchomp.def_ == 95
    assert "tier" not in json.loads(garchomp.raw_json)
    assert get_species_abilities(conn, "garchomp") == {"0": "Sand Veil", "H": "Rough Skin"}


def test_resave_updates_rows_in_place(conn: sqlite3.Connection) -> None:
    pokedex = load_json("pokedex.json")
    save_pokedex(conn, parse_pokedex(pokedex))
    rowid_before = conn.execute("SELECT rowid FROM species WHERE id = 'garchomp'").fetchone()[0]

    changed = json.loads(json.dumps(pokedex))
    changed["garchomp"]["baseStats"]["spe"] = 103
    changed["garchomp"]["abilities"] = {"0": "Sand Veil"}
    save_pokedex(conn, parse_pokedex(changed))

    rowid_after = conn.execute("SELECT rowid FROM species WHERE id = 'garchomp'").fetchone()[0]
    assert rowid_after == rowid_before
    garchomp = get_species(conn, "garchomp")
    assert garchomp is not None
    assert garchomp.spe == 103
    assert get_species_abilities(conn, "garchomp") == {"0": "Sand Veil"}
    assert count(conn, "species") == 7


def test_resave_deletes_removed_ids(conn: sqlite3.Connection) -> None:
    pokedex = load_json("pokedex.json")
    save_pokedex(conn, parse_pokedex(pokedex))
    moves = load_json("moves.json")
    save_moves(conn, parse_moves(moves))

    del pokedex["pikachu"]
    del moves["swift"]
    save_pokedex(conn, parse_pokedex(pokedex))
    save_moves(conn, parse_moves(moves))

    assert get_species(conn, "pikachu") is None
    assert get_species_abilities(conn, "pikachu") == {}
    assert get_move(conn, "swift") is None
    assert count(conn, "species") == 6
    assert count(conn, "moves") == 3


def test_get_learnset_all_gens(conn: sqlite3.Connection) -> None:
    save_learnsets(conn, parse_learnsets(load_json("learnsets.json")))
    rows = get_learnset(conn, "garchomp")
    keys = []
    for row in rows:
        keys.append((row.move_id, row.gen, row.method, row.detail))
    assert ("bite", 9, "L", "27") in keys
    assert ("aquatail", 4, "T", "") in keys
    assert len(keys) == 5 + 4 + 5 + 2 + 2
    assert get_learnset(conn, "deoxysattack") == []


def test_get_learnset_filtered_by_gen(conn: sqlite3.Connection) -> None:
    save_learnsets(conn, parse_learnsets(load_json("learnsets.json")))
    rows = get_learnset(conn, "garchomp", gen=9)
    moves = set()
    for row in rows:
        assert row.gen == 9
        moves.add(row.move_id)
    assert moves == {"aerialace", "bite", "bodyslam"}

    # A re-save replaces the learnset rows rather than adding to them.
    save_learnsets(conn, parse_learnsets({"garchomp": {"learnset": {"bite": ["9L27"]}}}))
    assert len(get_learnset(conn, "garchomp")) == 1
    assert get_learnset(conn, "pikachu") == []


def test_standard_only_filters_nonstandard(conn: sqlite3.Connection) -> None:
    save_pokedex(conn, parse_pokedex(load_json("pokedex.json")))
    save_moves(conn, parse_moves(load_json("moves.json")))

    all_species = []
    for row in list_species(conn):
        all_species.append(row.id)
    standard_species = []
    for row in list_species(conn, standard_only=True):
        standard_species.append(row.id)
    assert len(all_species) == 7
    assert "garchompmega" in all_species
    assert sorted(standard_species) == ["bulbasaur", "deoxysattack", "garchomp", "pikachu"]

    standard_moves = []
    for row in list_moves(conn, standard_only=True):
        standard_moves.append(row.id)
    assert sorted(standard_moves) == ["earthquake", "swift", "thunderbolt"]
    assert len(list_moves(conn)) == 4


def test_get_type_multiplier(conn: sqlite3.Connection) -> None:
    save_typechart(conn, parse_typechart(load_js("typechart.js")))
    assert get_type_multiplier(conn, "Fire", "Grass") == 2.0
    assert get_type_multiplier(conn, "fire", "water") == 0.5
    assert get_type_multiplier(conn, "Ground", "Flying") == 0.0
    assert get_type_multiplier(conn, "Normal", "Normal") == 1.0
    assert get_type_multiplier(conn, "Shadow", "Normal") is None
    assert count(conn, "types") == 19
    assert count(conn, "type_matchups") == 361


def test_type_immunity_saved(conn: sqlite3.Connection) -> None:
    save_typechart(conn, parse_typechart(load_js("typechart.js")))
    assert "prankster" in get_type_immunities(conn, "Dark")
    assert "brn" in get_type_immunities(conn, "fire")
    assert get_type_immunities(conn, "Shadow") == []


def test_resolve_alias_hit_and_miss(conn: sqlite3.Connection) -> None:
    save_aliases(conn, parse_aliases(load_js("aliases.js")))
    assert resolve_alias(conn, "bulu") == "Tapu Bulu"
    assert resolve_alias(conn, "BuLu") == "Tapu Bulu"
    assert resolve_alias(conn, "a-jet") == "Aqua Jet"
    assert resolve_alias(conn, "nothing") is None
    assert resolve_alias(conn, "") is None


def test_get_unknown_returns_none(conn: sqlite3.Connection) -> None:
    save_pokedex(conn, parse_pokedex(load_json("pokedex.json")))
    save_moves(conn, parse_moves(load_json("moves.json")))
    save_items(conn, parse_items(load_js("items.js")))
    save_abilities(conn, parse_abilities(load_js("abilities.js")))
    assert get_species(conn, "agumon") is None
    assert get_move(conn, "hyperbeam") is None
    assert get_item(conn, "choiceband") is None
    assert get_ability(conn, "levitate") is None

    leftovers = get_item(conn, "leftovers")
    assert leftovers is not None
    assert leftovers.fling_power == 10
    assert leftovers.is_berry is False
    intimidate = get_ability(conn, "intimidate")
    assert intimidate is not None
    assert intimidate.rating == 3.5
    swift = get_move(conn, "swift")
    assert swift is not None
    assert swift.accuracy is None
