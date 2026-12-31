from pathlib import Path

import pytest

from psd_scraper.sources.jsdata import parse_js_export

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "dex"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_quotes_bare_keys() -> None:
    result = parse_js_export('exports.X = {foo:"a",bar_2:1,$baz:true};')
    assert result == {"foo": "a", "bar_2": 1, "$baz": True}


def test_numeric_keys() -> None:
    result = parse_js_export('exports.X = {1:"one",22:{3:4}};')
    assert result == {"1": "one", "22": {"3": 4}}


def test_single_quoted_strings() -> None:
    result = parse_js_export("exports.X = {name:'Farfetch\\'d',plain:'say \"hi\"'};")
    assert result == {"name": "Farfetch'd", "plain": 'say "hi"'}


def test_escaped_quotes_inside_strings() -> None:
    result = parse_js_export('exports.X = {a:"he said \\"no\\"",b:"back\\\\slash"};')
    assert result == {"a": 'he said "no"', "b": "back\\slash"}


def test_colon_and_braces_inside_strings() -> None:
    result = parse_js_export('exports.X = {desc:"a: {b} [c], d",x:1};')
    assert result == {"desc": "a: {b} [c], d", "x": 1}


def test_nested_objects_and_arrays() -> None:
    text = 'exports.X = {a:{b:{c:[1,2,{d:"e"}]}},f:[],g:{},h:null,i:-1.5,j:false};'
    result = parse_js_export(text)
    assert result == {
        "a": {"b": {"c": [1, 2, {"d": "e"}]}},
        "f": [],
        "g": {},
        "h": None,
        "i": -1.5,
        "j": False,
    }


def test_skips_leading_comment_lines() -> None:
    text = "// DO NOT EDIT\n// second line\n\nexports.X = {a:1};\n"
    assert parse_js_export(text) == {"a": 1}


def test_json_parse_wrapper() -> None:
    text = '// header\n\nexports.Table = JSON.parse(\'{"a":[1,"b"],"c":{"d":null}}\');\n'
    assert parse_js_export(text) == {"a": [1, "b"], "c": {"d": None}}


def test_json_parse_wrapper_unicode_and_quote_escapes() -> None:
    text = (
        r"""exports.T = JSON.parse('{"name":"Farfetch\u2019d","q":"it\'s","""
        r""""e":"\\u00e9","s":"a\\"b"}');"""
    )
    result = parse_js_export(text)
    assert result == {"name": "Farfetch\u2019d", "q": "it's", "e": "\u00e9", "s": 'a"b'}


def test_rejects_missing_exports_prefix() -> None:
    with pytest.raises(ValueError):
        parse_js_export("var X = {a:1};")
    with pytest.raises(ValueError):
        parse_js_export("{a:1}")


def test_parses_items_fixture() -> None:
    items = parse_js_export(read_fixture("items.js"))
    assert items["leftovers"]["name"] == "Leftovers"
    assert items["leftovers"]["fling"] == {"basePower": 10}
    assert items["charizarditex"]["megaStone"] == {"Charizard": "Charizard-Mega-X"}
    assert items["sitrusberry"]["isBerry"] is True


def test_parses_abilities_fixture() -> None:
    abilities = parse_js_export(read_fixture("abilities.js"))
    assert abilities["intimidate"]["name"] == "Intimidate"
    assert abilities["intimidate"]["rating"] == 3.5
    assert abilities["noability"]["isNonstandard"] == "Past"


def test_parses_typechart_fixture() -> None:
    chart = parse_js_export(read_fixture("typechart.js"))
    assert len(chart) == 19
    assert "stellar" in chart
    assert chart["dark"]["damageTaken"]["prankster"] == 3
    assert chart["bug"]["damageTaken"]["Fire"] == 1
    assert chart["bug"]["HPivs"] == {"atk": 30, "def": 30, "spd": 30}


def test_parses_aliases_fixture() -> None:
    aliases = parse_js_export(read_fixture("aliases.js"))
    assert aliases["bulu"] == "Tapu Bulu"
    assert aliases["randbats"] == "[Gen 9] Random Battle"
    for value in aliases.values():
        assert isinstance(value, str)


def test_parses_teambuilder_fixture() -> None:
    table = parse_js_export(read_fixture("teambuilder-tables.js"))
    assert table["overrideTier"]["garchomp"] == "UUBL"
    assert ["header", "OU"] in table["tiers"]
    assert table["natdexchampions"]["overrideTier"]["garchomp"] == "OU"
    assert table["natdexchampions"]["overrideTier"]["pikachu"] == "NFE"
    assert "gen7vgc" in table
