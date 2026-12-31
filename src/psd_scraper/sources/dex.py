"""Turn Showdown's dex data (already loaded as dicts) into row dataclasses for storage.

Parsers are pure: no I/O, and the input dicts are never modified. Missing or wrongly typed
required fields raise ValueError naming the entry.
"""

import json
import re
from dataclasses import dataclass

# Pokédex tier fields are dropped everywhere: tiers come from teambuilder-tables.js only.
POKEDEX_TIER_FIELDS = ("tier", "doublesTier", "natDexTier")

# Fields a forme takes from its base species when it leaves them out.
INHERITED_FIELDS = ("num", "types", "baseStats", "abilities", "heightm", "weightkg")

NON_ID_CHARS = re.compile(r"[^a-z0-9]")

# Last National Dex number of each generation, used when an entry has no "gen" field.
GENERATION_ENDS = (
    (1, 151),
    (2, 251),
    (3, 386),
    (4, 493),
    (5, 649),
    (6, 721),
    (7, 809),
    (8, 905),
    (9, 1025),
)

LEARNSET_CODE = re.compile(r"(\d+)([A-Z])(\d*)")

# Showdown's damageTaken codes: 0 normal, 1 weak, 2 resists, 3 immune.
DAMAGE_CODES = {0: 1.0, 1: 2.0, 2: 0.5, 3: 0.0}
IMMUNE_CODE = 3


@dataclass
class SpeciesRow:
    id: str
    num: int
    name: str
    base_species: str | None
    forme: str | None
    type1: str
    type2: str | None
    hp: int
    atk: int
    def_: int
    spa: int
    spd: int
    spe: int
    height_m: float | None
    weight_kg: float | None
    gen: int | None
    prevo: str | None
    is_nonstandard: str | None
    raw_json: str


@dataclass
class SpeciesAbilityRow:
    species_id: str
    slot: str
    ability_name: str


@dataclass
class PokedexData:
    species: list[SpeciesRow]
    abilities: list[SpeciesAbilityRow]


@dataclass
class MoveRow:
    id: str
    num: int
    name: str
    type: str
    category: str
    base_power: int
    accuracy: int | None
    pp: int
    priority: int
    target: str
    is_nonstandard: str | None
    raw_json: str


@dataclass
class ItemRow:
    id: str
    num: int
    name: str
    gen: int | None
    is_nonstandard: str | None
    mega_stone: str | None
    is_berry: bool
    fling_power: int | None
    raw_json: str


@dataclass
class AbilityRow:
    id: str
    num: int
    name: str
    rating: float | None
    is_nonstandard: str | None
    raw_json: str


@dataclass
class LearnsetRow:
    species_id: str
    move_id: str
    gen: int
    method: str
    detail: str


@dataclass
class TypeRow:
    id: str
    name: str
    raw_json: str


@dataclass
class TypeMatchupRow:
    attacking_type: str
    defending_type: str
    multiplier: float


@dataclass
class TypeImmunityRow:
    defending_type: str
    effect: str


@dataclass
class TypechartData:
    types: list[TypeRow]
    matchups: list[TypeMatchupRow]
    immunities: list[TypeImmunityRow]


@dataclass
class AliasRow:
    alias: str
    target: str


# ---- field helpers -------------------------------------------------------------------------


def to_raw_json(entry: dict) -> str:
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def require(entry: dict, key: str, kind: type | tuple[type, ...], entry_id: str) -> object:
    """Return entry[key], raising ValueError if it's missing or not of `kind`."""
    if key not in entry:
        raise ValueError(f"{entry_id}: missing field {key!r}")
    value = entry[key]
    # bool is a subclass of int in Python, so `true` must be rejected explicitly for int fields.
    allows_bool = kind is bool
    if isinstance(kind, tuple) and bool in kind:
        allows_bool = True
    if isinstance(value, bool) and not allows_bool:
        raise ValueError(f"{entry_id}: field {key!r} has the wrong type")
    if not isinstance(value, kind):
        raise ValueError(f"{entry_id}: field {key!r} has the wrong type")
    return value


def optional_str(entry: dict, key: str) -> str | None:
    value = entry.get(key)
    if isinstance(value, str) and value != "":
        return value
    return None


def optional_int(entry: dict, key: str) -> int | None:
    value = entry.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def optional_float(entry: dict, key: str) -> float | None:
    value = entry.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def require_dict(data: object, what: str) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{what}: expected an object at the top level")
    return data


def entry_dict(entry: object, entry_id: str) -> dict:
    if not isinstance(entry, dict):
        raise ValueError(f"{entry_id}: entry is not an object")
    return entry


def to_id(text: str) -> str:
    """Showdown's toID: lowercase, letters and digits only ("Mr. Mime" -> "mrmime")."""
    return NON_ID_CHARS.sub("", text.lower())


def generation_for(num: int) -> int | None:
    if num <= 0:
        return None
    for generation, last_num in GENERATION_ENDS:
        if num <= last_num:
            return generation
    return None


# ---- parsers -------------------------------------------------------------------------------


def with_inherited_fields(data: dict, species_id: str, entry: dict) -> dict:
    """Fill fields a forme leaves out from its base species, as Showdown's own dex does.

    Cosmetic formes (Burmy-Sandy, Gastrodon-East, ...) are listed with only name, baseSpecies
    and forme. Returns a merged copy; the input is not modified.
    """
    missing = False
    for key in INHERITED_FIELDS:
        if key not in entry:
            missing = True
    if not missing:
        return entry
    base_name = entry.get("baseSpecies")
    if not isinstance(base_name, str):
        return entry
    base = data.get(to_id(base_name))
    if not isinstance(base, dict):
        raise ValueError(f"{species_id}: base species {base_name!r} not found")
    merged = dict(entry)
    for key in INHERITED_FIELDS:
        if key not in merged and key in base:
            merged[key] = base[key]
    return merged


def parse_pokedex(data: dict) -> PokedexData:
    """Species rows plus their ability slots. `raw_json` is the entry as Showdown sent it, minus
    the tier fields: values inherited from a base species are not copied into it."""
    species: list[SpeciesRow] = []
    abilities: list[SpeciesAbilityRow] = []
    for species_id, raw_entry in require_dict(data, "pokedex").items():
        original = entry_dict(raw_entry, species_id)
        entry = with_inherited_fields(data, species_id, original)
        num = require(entry, "num", int, species_id)
        types = require(entry, "types", list, species_id)
        if len(types) == 0 or len(types) > 2:
            raise ValueError(f"{species_id}: expected 1 or 2 types, got {len(types)}")
        type2 = None
        if len(types) == 2:
            type2 = types[1]
        stats = require(entry, "baseStats", dict, species_id)
        gen = optional_int(entry, "gen")
        if gen is None:
            gen = generation_for(num)

        kept = {}
        for key, value in original.items():
            if key not in POKEDEX_TIER_FIELDS:
                kept[key] = value

        species.append(
            SpeciesRow(
                id=species_id,
                num=num,
                name=require(entry, "name", str, species_id),
                base_species=optional_str(entry, "baseSpecies"),
                forme=optional_str(entry, "forme"),
                type1=types[0],
                type2=type2,
                hp=require(stats, "hp", int, species_id),
                atk=require(stats, "atk", int, species_id),
                def_=require(stats, "def", int, species_id),
                spa=require(stats, "spa", int, species_id),
                spd=require(stats, "spd", int, species_id),
                spe=require(stats, "spe", int, species_id),
                height_m=optional_float(entry, "heightm"),
                weight_kg=optional_float(entry, "weightkg"),
                gen=gen,
                prevo=optional_str(entry, "prevo"),
                is_nonstandard=optional_str(entry, "isNonstandard"),
                raw_json=to_raw_json(kept),
            )
        )

        slots = entry.get("abilities")
        if isinstance(slots, dict):
            for slot, ability_name in slots.items():
                if isinstance(ability_name, str) and ability_name != "":
                    abilities.append(SpeciesAbilityRow(species_id, slot, ability_name))
    return PokedexData(species=species, abilities=abilities)


def parse_moves(data: dict) -> list[MoveRow]:
    rows: list[MoveRow] = []
    for move_id, raw_entry in require_dict(data, "moves").items():
        entry = entry_dict(raw_entry, move_id)
        accuracy_value = require(entry, "accuracy", (int, bool), move_id)
        accuracy = None
        if accuracy_value is not True:
            if isinstance(accuracy_value, bool):
                raise ValueError(f"{move_id}: accuracy must be a number or true")
            accuracy = accuracy_value
        rows.append(
            MoveRow(
                id=move_id,
                num=require(entry, "num", int, move_id),
                name=require(entry, "name", str, move_id),
                type=require(entry, "type", str, move_id),
                category=require(entry, "category", str, move_id),
                base_power=require(entry, "basePower", int, move_id),
                accuracy=accuracy,
                pp=require(entry, "pp", int, move_id),
                priority=require(entry, "priority", int, move_id),
                target=require(entry, "target", str, move_id),
                is_nonstandard=optional_str(entry, "isNonstandard"),
                raw_json=to_raw_json(entry),
            )
        )
    return rows


def parse_items(data: dict) -> list[ItemRow]:
    rows: list[ItemRow] = []
    for item_id, raw_entry in require_dict(data, "items").items():
        entry = entry_dict(raw_entry, item_id)
        fling_power = None
        fling = entry.get("fling")
        if isinstance(fling, dict):
            fling_power = optional_int(fling, "basePower")
        rows.append(
            ItemRow(
                id=item_id,
                num=require(entry, "num", int, item_id),
                name=require(entry, "name", str, item_id),
                gen=optional_int(entry, "gen"),
                is_nonstandard=optional_str(entry, "isNonstandard"),
                mega_stone=mega_stone_formes(entry.get("megaStone")),
                is_berry=entry.get("isBerry") is True,
                fling_power=fling_power,
                raw_json=to_raw_json(entry),
            )
        )
    return rows


def mega_stone_formes(value: object) -> str | None:
    """`megaStone` is {base species: mega forme} (or a plain forme name in older data)."""
    if isinstance(value, str) and value != "":
        return value
    if isinstance(value, dict):
        formes: list[str] = []
        for forme in value.values():
            if isinstance(forme, str):
                formes.append(forme)
        if len(formes) > 0:
            return ", ".join(formes)
    return None


def parse_abilities(data: dict) -> list[AbilityRow]:
    rows: list[AbilityRow] = []
    for ability_id, raw_entry in require_dict(data, "abilities").items():
        entry = entry_dict(raw_entry, ability_id)
        rows.append(
            AbilityRow(
                id=ability_id,
                num=require(entry, "num", int, ability_id),
                name=require(entry, "name", str, ability_id),
                rating=optional_float(entry, "rating"),
                is_nonstandard=optional_str(entry, "isNonstandard"),
                raw_json=to_raw_json(entry),
            )
        )
    return rows


def parse_learnset_code(code: str) -> tuple[int, str, str]:
    """Split a learnset source like "9L27" into (generation, method letter, detail)."""
    match = LEARNSET_CODE.fullmatch(code)
    if match is None:
        raise ValueError(f"not a learnset code: {code!r}")
    return int(match.group(1)), match.group(2), match.group(3)


def parse_learnsets(data: dict) -> list[LearnsetRow]:
    """One row per (species, move, code). Entries without a `learnset` key are skipped."""
    rows: list[LearnsetRow] = []
    for species_id, raw_entry in require_dict(data, "learnsets").items():
        entry = entry_dict(raw_entry, species_id)
        learnset = entry.get("learnset")
        if learnset is None:
            continue
        if not isinstance(learnset, dict):
            raise ValueError(f"{species_id}: learnset is not an object")
        for move_id, codes in learnset.items():
            if not isinstance(codes, list):
                raise ValueError(f"{species_id}/{move_id}: sources are not a list")
            seen: set[str] = set()
            for code in codes:
                if not isinstance(code, str):
                    raise ValueError(f"{species_id}/{move_id}: source is not a string")
                if code in seen:
                    continue
                seen.add(code)
                try:
                    gen, method, detail = parse_learnset_code(code)
                except ValueError as error:
                    raise ValueError(f"{species_id}/{move_id}: {error}") from None
                rows.append(LearnsetRow(species_id, move_id, gen, method, detail))
    return rows


def parse_typechart(data: dict) -> TypechartData:
    """Capitalised `damageTaken` keys are attacking types; lowercase keys are effects
    (status, weather, powder, prankster), recorded as immunities when the code is 3."""
    types: list[TypeRow] = []
    matchups: list[TypeMatchupRow] = []
    immunities: list[TypeImmunityRow] = []
    for type_id, raw_entry in require_dict(data, "typechart").items():
        entry = entry_dict(raw_entry, type_id)
        if type_id == "":
            raise ValueError("typechart: empty type id")
        name = type_id[0].upper() + type_id[1:]
        types.append(TypeRow(id=type_id, name=name, raw_json=to_raw_json(entry)))
        damage_taken = require(entry, "damageTaken", dict, type_id)
        for key, code in damage_taken.items():
            if isinstance(code, bool) or not isinstance(code, int) or code not in DAMAGE_CODES:
                raise ValueError(f"{type_id}: unknown damage code {code!r} for {key!r}")
            if key[0].isupper():
                matchups.append(TypeMatchupRow(key, name, DAMAGE_CODES[code]))
            elif code == IMMUNE_CODE:
                immunities.append(TypeImmunityRow(name, key))
    return TypechartData(types=types, matchups=matchups, immunities=immunities)


def parse_aliases(data: dict) -> list[AliasRow]:
    rows: list[AliasRow] = []
    for alias, target in require_dict(data, "aliases").items():
        if not isinstance(target, str):
            raise ValueError(f"alias {alias!r}: target is not a string")
        rows.append(AliasRow(alias=alias, target=target))
    return rows
