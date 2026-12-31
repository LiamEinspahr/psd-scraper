"""Download Showdown's dex data files and write trimmed copies to tests/fixtures/dex/.

Usage (needs network):
    .venv\\Scripts\\python.exe tools\\capture_dex_fixtures.py [--out tests/fixtures/dex]

The trimming works on the original text, not through psd_scraper's own parsers, so the
fixtures keep Showdown's exact syntax (unquoted keys, JSON.parse wrapper) and test data is
never produced by the code it tests. Review the diff before committing a refresh.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

BASE_URL = "https://play.pokemonshowdown.com/data/"
USER_AGENT = "psd-scraper-fixture-capture (+https://github.com/LiamEinspahr/psd-scraper)"
REQUEST_INTERVAL_SECONDS = 1.0
MAX_FIXTURE_BYTES = 50_000

POKEDEX_KEYS = ["bulbasaur", "garchomp", "garchompmega", "pikachu", "deoxysattack"]
MOVE_KEYS = ["earthquake", "thunderbolt", "swift", "10000000voltthunderbolt"]
LEARNSET_TRIMMED_KEYS = ["garchomp", "pikachu"]
LEARNSET_FULL_KEYS = ["deoxysattack"]
LEARNSET_MOVES_PER_SPECIES = 5
ITEM_KEYS = ["leftovers", "abilityshield", "charizarditex", "sitrusberry"]
ABILITY_KEYS = ["intimidate", "roughskin", "noability"]
ALIAS_KEYS = ["bulu", "randbats"]
TIER_SPECIES = ["garchomp", "charizard", "incineroar", "kingambit", "pikachu"]
TIER_SECTIONS = [
    "gen9",
    "gen9doubles",
    "gen9natdex",
    "gen9lc",
    "gen9vgc",
    "gen8",
    "gen8doubles",
    "gen8natdex",
    "gen8lc",
    "gen8vgc",
    "gen7",
    "gen7doubles",
    "gen7lc",
    "gen7vgc",
    "gen6",
    "gen6doubles",
    "gen6lc",
    "gen6vgc",
    "natdexchampions",
    "champions",
    "championsdoubles",
]
TIER_SECTION_KEYS = ["tiers", "overrideTier"]
CHAMPIONS_LEARNSET_SECTIONS = ["champions", "natdexchampions"]
# Moves kept before the first-N fill, so the fixture has a Champions-only ("9a") move and a
# multi-gen move for Garchomp in the National Dex section.
CHAMPIONS_REQUIRED_MOVES = {
    ("champions", "garchomp"): ["earthquake"],
    ("natdexchampions", "garchomp"): ["doubleedge", "earthquake"],
}
CHAMPIONS_OVERRIDE_SECTION = "champions"
CHAMPIONS_OVERRIDE_KEYS = {
    "overrideSpeciesData": ["bulbasaur", "venusaurmega"],
    "overrideMoveData": ["growth", "tropkick", "clangoroussoul", "snaptrap", "crushclaw"],
    "overrideAbilityData": ["angershell", "airlock"],
    "overrideItemData": ["abilityshield", "abomasite"],
}


# ---------------------------------------------------------------- download


def download_all(names: list[str]) -> dict[str, str]:
    texts = {}
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(headers=headers, timeout=120, follow_redirects=True) as client:
        first = True
        for name in names:
            if not first:
                time.sleep(REQUEST_INTERVAL_SECONDS)
            first = False
            response = client.get(BASE_URL + name)
            response.raise_for_status()
            texts[name] = response.content.decode("utf-8")
            print("downloaded", name, len(response.content), "bytes")
    return texts


# ---------------------------------------------------------------- JS text scanning


def skip_string(text: str, start: int) -> int:
    """Index just past the JS string literal that starts at text[start]."""
    quote = text[start]
    index = start + 1
    while text[index] != quote:
        if text[index] == "\\":
            index = index + 2
        else:
            index = index + 1
    return index + 1


def value_end(text: str, start: int) -> int:
    """Index of the ',' or closing '}' that ends the value starting at text[start]."""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == '"' or char == "'":
            index = skip_string(text, index)
            continue
        if char == "{" or char == "[":
            depth = depth + 1
        elif char == "}" or char == "]":
            if depth == 0:
                return index
            depth = depth - 1
        elif char == "," and depth == 0:
            return index
        index = index + 1
    raise ValueError("unterminated value starting at " + str(start))


def key_end(text: str, start: int) -> int:
    """Index of the ':' that ends the object key starting at text[start]."""
    index = start
    while text[index] != ":":
        if text[index] == '"' or text[index] == "'":
            index = skip_string(text, index)
        else:
            index = index + 1
    return index


def split_object(body: str) -> list[tuple[str, str]]:
    """Split a top-level JS object literal into (raw key, raw value) text pairs."""
    body = body.strip()
    if not body.startswith("{") or not body.endswith("}"):
        raise ValueError("expected an object literal")
    entries = []
    index = 1
    last = len(body) - 1
    while index < last:
        colon = key_end(body, index)
        end = value_end(body, colon + 1)
        entries.append((body[index:colon].strip(), body[colon + 1 : end]))
        index = end + 1
    return entries


def bare_key(raw_key: str) -> str:
    if raw_key[0] == '"' or raw_key[0] == "'":
        return raw_key[1:-1]
    return raw_key


def has_single_quoted_string(value: str) -> bool:
    index = 0
    while index < len(value):
        char = value[index]
        if char == "'":
            return True
        if char == '"':
            index = skip_string(value, index)
            continue
        index = index + 1
    return False


def split_export(text: str) -> tuple[str, str, str]:
    """Split 'header exports.X = BODY;' into (prefix up to and including '= ', body, suffix)."""
    marker = text.index("exports.")
    equals = text.index("=", marker)
    prefix_end = equals + 1
    while text[prefix_end] == " ":
        prefix_end = prefix_end + 1
    body = text[prefix_end:].rstrip()
    suffix = ""
    if body.endswith(";"):
        body = body[:-1]
        suffix = ";"
    return text[:prefix_end], body, suffix + "\n"


def select_js_entries(text: str, wanted: list[str], want_single_quoted: bool) -> str:
    prefix, body, suffix = split_export(text)
    entries = split_object(body)
    kept = []
    found_single = False
    for raw_key, value in entries:
        key = bare_key(raw_key)
        keep = key in wanted
        if want_single_quoted and not found_single and has_single_quoted_string(value):
            keep = True
            found_single = True
            print("  single-quoted string entry:", key)
        if keep:
            kept.append(raw_key + ":" + value)
    if want_single_quoted and not found_single:
        print("  note: no entry with a single-quoted string in this file")
    check_all_found(entries, wanted)
    return prefix + "{" + ",".join(kept) + "}" + suffix


def check_all_found(entries: list[tuple[str, str]], wanted: list[str]) -> None:
    present = set()
    for raw_key, _value in entries:
        present.add(bare_key(raw_key))
    for key in wanted:
        if key not in present:
            raise KeyError("fixture key not found in source file: " + key)


# ---------------------------------------------------------------- JSON.parse('...') wrapper

SIMPLE_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "0": "\0",
}


def decode_js_string(raw: str) -> str:
    out = []
    index = 0
    while index < len(raw):
        char = raw[index]
        if char != "\\":
            out.append(char)
            index = index + 1
            continue
        code = raw[index + 1]
        if code == "u":
            out.append(chr(int(raw[index + 2 : index + 6], 16)))
            index = index + 6
        elif code == "x":
            out.append(chr(int(raw[index + 2 : index + 4], 16)))
            index = index + 4
        elif code in SIMPLE_ESCAPES:
            out.append(SIMPLE_ESCAPES[code])
            index = index + 2
        else:
            out.append(code)
            index = index + 2
    return "".join(out)


def encode_js_single_quoted(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def trim_teambuilder(text: str) -> str:
    opener = "JSON.parse('"
    start = text.index(opener) + len(opener)
    end = text.rindex("')")
    table = json.loads(decode_js_string(text[start:end]))

    trimmed = {}
    for section in TIER_SECTIONS:
        if section == "gen9":
            source = table
        else:
            if section not in table:
                raise KeyError("tier section not found: " + section)
            source = table[section]
        cut = trim_tier_section(source)
        if section in CHAMPIONS_LEARNSET_SECTIONS:
            cut["learnsets"] = trim_section_learnsets(section, source["learnsets"])
        if section == CHAMPIONS_OVERRIDE_SECTION:
            for table_name, keys in CHAMPIONS_OVERRIDE_KEYS.items():
                cut[table_name] = pick(source[table_name], keys)
        if section == "gen9":
            for key in cut:
                trimmed[key] = cut[key]
        else:
            trimmed[section] = cut

    payload = json.dumps(trimmed, separators=(",", ":"), ensure_ascii=True)
    return text[:start] + encode_js_single_quoted(payload) + text[end:].rstrip() + "\n"


def trim_tier_section(section: dict) -> dict:
    cut = {}
    if "tiers" in section:
        tiers = []
        for entry in section["tiers"]:
            if isinstance(entry, list):
                tiers.append(entry)
            elif entry in TIER_SPECIES:
                tiers.append(entry)
        cut["tiers"] = tiers
    if "overrideTier" in section:
        override = {}
        for species in TIER_SPECIES:
            if species in section["overrideTier"]:
                override[species] = section["overrideTier"][species]
        cut["overrideTier"] = override
    return cut


def trim_section_learnsets(section: str, learnsets: dict) -> dict:
    """Keep the tier species that have a learnset here, each cut to a few moves."""
    out = {}
    for species in TIER_SPECIES:
        if species not in learnsets:
            continue
        source = learnsets[species]
        moves = {}
        required = CHAMPIONS_REQUIRED_MOVES.get((section, species), [])
        for move in required:
            if move not in source:
                raise KeyError(f"{section}.learnsets.{species} has no move {move}")
            moves[move] = source[move]
        for move, sources in source.items():
            if len(moves) >= LEARNSET_MOVES_PER_SPECIES:
                break
            if move not in moves:
                moves[move] = sources
        out[species] = moves
    if len(out) == 0:
        raise KeyError(f"no tier species have a learnset in {section}")
    return out


# ---------------------------------------------------------------- JSON files


def dump_json(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def trim_pokedex(text: str) -> str:
    data = json.loads(text)
    wanted = list(POKEDEX_KEYS)
    extra_num = ""
    extra_past = ""
    for key, entry in data.items():
        if not extra_num and entry.get("num", 1) <= 0:
            extra_num = key
        if not extra_past and entry.get("isNonstandard") == "Past" and key not in wanted:
            extra_past = key
    wanted.append(extra_num)
    wanted.append(extra_past)
    print("  extra pokedex keys:", extra_num, extra_past)
    return dump_json(pick(data, wanted))


def trim_moves(text: str) -> str:
    return dump_json(pick(json.loads(text), MOVE_KEYS))


def trim_learnsets(text: str) -> str:
    data = json.loads(text)
    out = {}
    for key in LEARNSET_TRIMMED_KEYS:
        moves = {}
        for move, sources in data[key]["learnset"].items():
            if len(moves) >= LEARNSET_MOVES_PER_SPECIES:
                break
            moves[move] = sources
        out[key] = {"learnset": moves}
    for key in LEARNSET_FULL_KEYS:
        out[key] = data[key]
    return dump_json(out)


def pick(data: dict, keys: list[str]) -> dict:
    out = {}
    for key in keys:
        if key not in data:
            raise KeyError("fixture key not found in source file: " + key)
        out[key] = data[key]
    return out


# ---------------------------------------------------------------- aliases


def string_value(raw_value: str) -> str:
    raw_value = raw_value.strip()
    return decode_js_string(raw_value[1:-1])


def names_from_js(text: str) -> set[str]:
    _prefix, body, _suffix = split_export(text)
    names = set()
    for _raw_key, value in split_object(body):
        marker = value.find('name:"')
        if marker >= 0:
            start = marker + len('name:"')
            names.add(value[start : value.index('"', start)])
    return names


def trim_aliases(text: str, move_names: set[str], item_names: set[str]) -> str:
    _prefix, body, _suffix = split_export(text)
    entries = split_object(body)
    wanted = list(ALIAS_KEYS)
    move_alias = ""
    item_alias = ""
    for raw_key, value in entries:
        target = string_value(value)
        if not move_alias and target in move_names:
            move_alias = bare_key(raw_key)
        if not item_alias and target in item_names:
            item_alias = bare_key(raw_key)
    if not move_alias or not item_alias:
        raise KeyError("could not find a move alias and an item alias")
    print("  move alias:", move_alias, " item alias:", item_alias)
    wanted.append(move_alias)
    wanted.append(item_alias)
    return select_js_entries(text, wanted, True)


# ---------------------------------------------------------------- main


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="tests/fixtures/dex", help="output folder")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)

    names = [
        "pokedex.json",
        "moves.json",
        "learnsets.json",
        "items.js",
        "abilities.js",
        "typechart.js",
        "aliases.js",
        "teambuilder-tables.js",
    ]
    texts = download_all(names)

    moves = json.loads(texts["moves.json"])
    move_names = set()
    for entry in moves.values():
        move_names.add(entry["name"])

    outputs = {}
    print("trimming pokedex.json")
    outputs["pokedex.json"] = trim_pokedex(texts["pokedex.json"])
    outputs["moves.json"] = trim_moves(texts["moves.json"])
    outputs["learnsets.json"] = trim_learnsets(texts["learnsets.json"])
    print("trimming items.js")
    outputs["items.js"] = select_js_entries(texts["items.js"], ITEM_KEYS, True)
    print("trimming abilities.js")
    outputs["abilities.js"] = select_js_entries(texts["abilities.js"], ABILITY_KEYS, True)
    outputs["typechart.js"] = texts["typechart.js"].rstrip() + "\n"
    print("trimming aliases.js")
    item_names = names_from_js(texts["items.js"])
    outputs["aliases.js"] = trim_aliases(texts["aliases.js"], move_names, item_names)
    outputs["teambuilder-tables.js"] = trim_teambuilder(texts["teambuilder-tables.js"])

    out_dir.mkdir(parents=True, exist_ok=True)
    too_big = []
    for name in names:
        data = outputs[name].encode("utf-8")
        (out_dir / name).write_bytes(data)
        print("wrote", out_dir / name, len(data), "bytes")
        if len(data) > MAX_FIXTURE_BYTES:
            too_big.append(name)
    if too_big:
        print("ERROR: fixtures over", MAX_FIXTURE_BYTES, "bytes:", ", ".join(too_big))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
