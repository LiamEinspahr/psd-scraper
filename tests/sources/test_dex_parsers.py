import json
from pathlib import Path

import pytest

from psd_scraper.sources.dex import (
    parse_abilities,
    parse_aliases,
    parse_items,
    parse_learnset_code,
    parse_learnsets,
    parse_moves,
    parse_pokedex,
    parse_typechart,
)
from psd_scraper.sources.jsdata import parse_js_export

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "dex"
TIER_FIELDS = ["tier", "doublesTier", "natDexTier"]


def load_json(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load_js(name: str) -> dict:
    return parse_js_export((FIXTURES / name).read_text(encoding="utf-8"))


def species_by_id() -> dict:
    result = {}
    for row in parse_pokedex(load_json("pokedex.json")).species:
        result[row.id] = row
    return result


def test_parse_learnset_code_level() -> None:
    assert parse_learnset_code("9L27") == (9, "L", "27")
    assert parse_learnset_code("3L1") == (3, "L", "1")


def test_parse_learnset_code_tm() -> None:
    assert parse_learnset_code("9M") == (9, "M", "")
    assert parse_learnset_code("8V") == (8, "V", "")


def test_parse_learnset_code_event() -> None:
    assert parse_learnset_code("6S41") == (6, "S", "41")
    assert parse_learnset_code("3S0") == (3, "S", "0")


def test_parse_learnset_code_rejects_garbage() -> None:
    for code in ["", "9", "L27", "9l27", "9L2x", "M9", "9LL"]:
        with pytest.raises(ValueError):
            parse_learnset_code(code)


def test_species_single_type_has_null_type2() -> None:
    species = species_by_id()
    assert species["pikachu"].type1 == "Electric"
    assert species["pikachu"].type2 is None
    assert species["garchomp"].type1 == "Dragon"
    assert species["garchomp"].type2 == "Ground"


def test_species_forme_fields() -> None:
    species = species_by_id()
    mega = species["garchompmega"]
    assert mega.name == "Garchomp-Mega"
    assert mega.base_species == "Garchomp"
    assert mega.forme == "Mega"
    assert mega.is_nonstandard == "Past"
    assert species["garchomp"].base_species is None
    assert species["garchomp"].forme is None
    assert species["garchomp"].is_nonstandard is None
    assert species["garchomp"].prevo == "Gabite"
    assert species["garchomp"].hp == 108
    assert species["garchomp"].def_ == 95
    assert species["garchomp"].spe == 102
    assert species["garchomp"].height_m == 1.9
    assert species["garchomp"].weight_kg == 95.0


def test_species_gen_from_number() -> None:
    species = species_by_id()
    assert species["bulbasaur"].gen == 1
    assert species["pikachu"].gen == 1
    assert species["garchomp"].gen == 4
    assert species["deoxysattack"].gen == 3
    assert species["missingno"].gen is None


def test_species_abilities_slots() -> None:
    abilities = {}
    for row in parse_pokedex(load_json("pokedex.json")).abilities:
        abilities[(row.species_id, row.slot)] = row.ability_name
    assert abilities[("garchomp", "0")] == "Sand Veil"
    assert abilities[("garchomp", "H")] == "Rough Skin"
    assert ("garchomp", "1") not in abilities
    assert abilities[("garchompmega", "0")] == "Sand Force"
    # MissingNo.'s ability is an empty string in the source; it is skipped.
    assert ("missingno", "0") not in abilities


def test_cosmetic_forme_inherits_from_base_species() -> None:
    # Live data lists cosmetic formes with only name/baseSpecies/forme (e.g. Burmy-Sandy).
    pokedex = load_json("pokedex.json")
    pokedex["pikachuworld"] = {
        "isCosmeticForme": True,
        "name": "Pikachu-World",
        "baseSpecies": "Pikachu",
        "forme": "World",
        "color": "Yellow",
    }
    data = parse_pokedex(pokedex)
    forme = None
    for row in data.species:
        if row.id == "pikachuworld":
            forme = row
    assert forme is not None
    assert forme.num == 25
    assert forme.type1 == "Electric"
    assert forme.spe == 90
    assert forme.weight_kg == 6.0
    assert forme.gen == 1
    assert forme.base_species == "Pikachu"
    assert forme.forme == "World"
    assert json.loads(forme.raw_json) == pokedex["pikachuworld"]
    slots = {}
    for ability in data.abilities:
        if ability.species_id == "pikachuworld":
            slots[ability.slot] = ability.ability_name
    assert slots == {"0": "Static", "H": "Lightning Rod"}

    del pokedex["pikachu"]
    with pytest.raises(ValueError):
        parse_pokedex(pokedex)


def test_species_raw_json_has_no_tier_fields() -> None:
    source = load_json("pokedex.json")
    assert source["garchomp"]["tier"] == "UUBL"
    for row in parse_pokedex(source).species:
        raw = json.loads(row.raw_json)
        for field in TIER_FIELDS:
            assert field not in raw
    # The input dict is not modified.
    assert source["garchomp"]["tier"] == "UUBL"


def test_move_accuracy_true_is_null() -> None:
    moves = {}
    for row in parse_moves(load_json("moves.json")):
        moves[row.id] = row
    assert moves["swift"].accuracy is None
    assert moves["earthquake"].accuracy == 100
    assert moves["earthquake"].base_power == 100
    assert moves["earthquake"].category == "Physical"
    assert moves["earthquake"].target == "allAdjacent"
    assert moves["10000000voltthunderbolt"].is_nonstandard == "Past"
    assert moves["thunderbolt"].is_nonstandard is None


def test_item_fling_power() -> None:
    items = {}
    for row in parse_items(load_js("items.js")):
        items[row.id] = row
    assert items["leftovers"].fling_power == 10
    assert items["abilityshield"].fling_power == 30
    assert items["sitrusberry"].fling_power is None
    assert items["sitrusberry"].is_berry is True
    assert items["leftovers"].is_berry is False
    assert items["charizarditex"].mega_stone == "Charizard-Mega-X"
    assert items["leftovers"].mega_stone is None
    assert items["leftovers"].gen == 2


def test_learnsets_skip_entries_without_learnset() -> None:
    rows = parse_learnsets(load_json("learnsets.json"))
    species = set()
    keys = set()
    for row in rows:
        species.add(row.species_id)
        keys.add((row.species_id, row.move_id, row.gen, row.method, row.detail))
    assert species == {"garchomp", "pikachu"}
    assert ("garchomp", "bite", 9, "L", "27") in keys
    assert ("pikachu", "agility", 6, "S", "41") in keys
    assert ("garchomp", "aerialace", 9, "M", "") in keys
    assert len(keys) == len(rows)


def test_learnsets_drop_duplicate_codes() -> None:
    rows = parse_learnsets({"mew": {"learnset": {"pound": ["9L1", "9L1", "8L1"]}}})
    assert len(rows) == 2


def test_typechart_codes_to_multipliers() -> None:
    chart = parse_typechart(load_js("typechart.js"))
    matchups = {}
    for row in chart.matchups:
        matchups[(row.attacking_type, row.defending_type)] = row.multiplier
    assert matchups[("Fire", "Bug")] == 2.0
    assert matchups[("Fighting", "Bug")] == 0.5
    assert matchups[("Normal", "Bug")] == 1.0
    assert matchups[("Ground", "Flying")] == 0.0
    assert len(chart.types) == 19
    assert len(chart.matchups) == 19 * 19


def test_typechart_lowercase_keys_become_immunities() -> None:
    chart = parse_typechart(load_js("typechart.js"))
    immunities = set()
    for row in chart.immunities:
        immunities.add((row.defending_type, row.effect))
    assert ("Dark", "prankster") in immunities
    assert ("Fire", "brn") in immunities
    for row in chart.matchups:
        assert row.attacking_type[0].isupper()


def test_typechart_includes_stellar() -> None:
    chart = parse_typechart(load_js("typechart.js"))
    names = set()
    for row in chart.types:
        names.add(row.name)
    assert "Stellar" in names
    stellar_attacks = 0
    for row in chart.matchups:
        if row.attacking_type == "Stellar":
            stellar_attacks += 1
    assert stellar_attacks == 19


def test_aliases_pairs() -> None:
    pairs = {}
    for row in parse_aliases(load_js("aliases.js")):
        pairs[row.alias] = row.target
    assert pairs["bulu"] == "Tapu Bulu"
    assert pairs["ajet"] == "Aqua Jet"
    assert len(pairs) == 4
    with pytest.raises(ValueError):
        parse_aliases({"bad": 5})


def test_raw_json_round_trips() -> None:
    moves = load_json("moves.json")
    for row in parse_moves(moves):
        assert json.loads(row.raw_json) == moves[row.id]
    items = load_js("items.js")
    for row in parse_items(items):
        assert json.loads(row.raw_json) == items[row.id]
    abilities = load_js("abilities.js")
    for row in parse_abilities(abilities):
        assert json.loads(row.raw_json) == abilities[row.id]
    pokedex = load_json("pokedex.json")
    for row in parse_pokedex(pokedex).species:
        expected = dict(pokedex[row.id])
        for field in TIER_FIELDS:
            expected.pop(field, None)
        assert json.loads(row.raw_json) == expected
    chart = load_js("typechart.js")
    for row in parse_typechart(chart).types:
        assert json.loads(row.raw_json) == chart[row.id]
