import copy
import json
from pathlib import Path

import pytest

from psd_scraper.sources.champions import (
    LEARNSET_SECTIONS,
    OVERRIDE_MODS,
    ModOverrideRow,
    SectionLearnsetRow,
    parse_champions,
)
from psd_scraper.sources.jsdata import parse_js_export

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "dex" / "teambuilder-tables.js"


@pytest.fixture(scope="module")
def table() -> dict:
    return parse_js_export(FIXTURE.read_text(encoding="utf-8"))


def rows_for_section(rows: list[SectionLearnsetRow], section: str) -> list[SectionLearnsetRow]:
    found = []
    for row in rows:
        if row.section == section:
            found.append(row)
    return found


def override_values(rows: list[ModOverrideRow], kind: str, entity_id: str) -> dict[str, str]:
    values = {}
    for row in rows:
        if row.kind == kind and row.entity_id == entity_id:
            values[row.field] = row.value_json
    return values


def test_champions_learnset_rows(table: dict) -> None:
    result = parse_champions(table)
    champions = rows_for_section(result.learnsets, "champions")
    assert len(champions) == 25
    assert SectionLearnsetRow("champions", "garchomp", "earthquake", "9a") in champions
    assert SectionLearnsetRow("champions", "pikachu", "charge", "9a") in champions


def test_natdexchampions_learnset_keeps_sources_string(table: dict) -> None:
    result = parse_champions(table)
    natdex = rows_for_section(result.learnsets, "natdexchampions")
    assert SectionLearnsetRow("natdexchampions", "garchomp", "earthquake", "456789pqga") in natdex
    assert SectionLearnsetRow("natdexchampions", "garchomp", "doubleedge", "9a") in natdex


def test_only_configured_sections_returned(table: dict) -> None:
    assert LEARNSET_SECTIONS == ("champions", "natdexchampions")
    assert OVERRIDE_MODS == ("champions",)

    result = parse_champions(table)
    sections = set()
    for row in result.learnsets:
        sections.add(row.section)
    assert sections == {"champions", "natdexchampions"}

    subset = parse_champions(table, sections=["champions"], mods=[])
    assert subset.learnset_sections == ["champions"]
    assert subset.override_mods == []
    assert subset.overrides == []
    for row in subset.learnsets:
        assert row.section == "champions"


def test_missing_learnset_section_reported(table: dict) -> None:
    broken = copy.deepcopy(table)
    del broken["natdexchampions"]["learnsets"]
    result = parse_champions(broken)
    assert "natdexchampions.learnsets" in result.errors
    assert result.learnset_sections == ["champions"]
    assert rows_for_section(result.learnsets, "natdexchampions") == []
    assert len(rows_for_section(result.learnsets, "champions")) == 25

    malformed = {"champions": {"learnsets": {"garchomp": ["earthquake"]}}}
    bad = parse_champions(malformed, sections=["champions"], mods=[])
    assert "champions.learnsets" in bad.errors
    assert bad.learnsets == []
    assert bad.learnset_sections == []

    missing = parse_champions({}, sections=["champions"], mods=[])
    assert "champions.learnsets" in missing.errors


def test_empty_sources_skipped_not_fatal() -> None:
    # The live file has a few entries with "" (legal in no generation), e.g. CAP Tomohawk.
    handmade = {
        "natdexchampions": {
            "learnsets": {"tomohawk": {"earthpower": "", "hurricane": "9a"}},
        }
    }
    result = parse_champions(handmade, sections=["natdexchampions"], mods=[])
    assert result.errors == {}
    assert result.learnset_sections == ["natdexchampions"]
    assert result.learnsets == [
        SectionLearnsetRow("natdexchampions", "tomohawk", "hurricane", "9a"),
    ]


def test_override_rows_one_per_field(table: dict) -> None:
    result = parse_champions(table)
    assert len(result.overrides) == 12
    for row in result.overrides:
        assert row.mod == "champions"
    snaptrap = override_values(result.overrides, "move", "snaptrap")
    assert snaptrap == {"isNonstandard": "null", "type": '"Steel"'}
    assert override_values(result.overrides, "move", "growth") == {"type": '"Grass"'}
    assert override_values(result.overrides, "move", "tropkick") == {"basePower": "85"}
    assert override_values(result.overrides, "species", "bulbasaur") == {"isNonstandard": '"Past"'}
    assert override_values(result.overrides, "ability", "airlock") == {
        "isNonstandard": '"Unobtainable"'
    }
    assert override_values(result.overrides, "item", "abilityshield") == {"isNonstandard": '"Past"'}


def test_override_null_kept_as_json_null(table: dict) -> None:
    result = parse_champions(table)
    venusaur = override_values(result.overrides, "species", "venusaurmega")
    assert venusaur == {"isNonstandard": "null"}
    assert json.loads(venusaur["isNonstandard"]) is None
    abomasite = override_values(result.overrides, "item", "abomasite")
    assert abomasite == {"isNonstandard": "null"}


def test_override_true_and_objects_round_trip(table: dict) -> None:
    result = parse_champions(table)
    soul = override_values(result.overrides, "move", "clangoroussoul")
    assert json.loads(soul["accuracy"]) is True
    claw = override_values(result.overrides, "move", "crushclaw")
    flags = json.loads(claw["flags"])
    assert flags == table["champions"]["overrideMoveData"]["crushclaw"]["flags"]
    assert flags["slicing"] == 1


def test_missing_override_table_reported(table: dict) -> None:
    broken = copy.deepcopy(table)
    del broken["champions"]["overrideItemData"]
    result = parse_champions(broken)
    assert "champions.overrideItemData" in result.errors
    # One bad table leaves the whole mod out, so saving it can't wipe the stored tables.
    assert result.override_mods == []
    assert result.overrides == []
    assert result.learnset_sections == ["champions", "natdexchampions"]

    malformed = copy.deepcopy(table)
    malformed["champions"]["overrideMoveData"]["growth"] = "Grass"
    bad = parse_champions(malformed)
    assert "champions.overrideMoveData" in bad.errors
    assert bad.override_mods == []


def test_parses_fixture(table: dict) -> None:
    result = parse_champions(table)
    assert result.errors == {}
    assert result.learnset_sections == ["champions", "natdexchampions"]
    assert result.override_mods == ["champions"]
    assert len(result.learnsets) == 50
    kinds = set()
    for row in result.overrides:
        kinds.add(row.kind)
    assert kinds == {"species", "move", "ability", "item"}
