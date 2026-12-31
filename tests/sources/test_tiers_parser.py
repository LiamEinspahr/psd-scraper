import copy
from pathlib import Path

import pytest

from psd_scraper.sources.jsdata import parse_js_export
from psd_scraper.sources.tiers import TIER_SECTIONS, parse_tiers

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "dex" / "teambuilder-tables.js"


@pytest.fixture(scope="module")
def table() -> dict:
    return parse_js_export(FIXTURE.read_text(encoding="utf-8"))


def test_gen9_singles_from_top_level(table: dict) -> None:
    result = parse_tiers(table)
    assert result.tiers["gen9"]["garchomp"] == "UUBL"
    assert result.tiers["gen9"]["kingambit"] == "OU"


def test_section_uses_override_tier(table: dict) -> None:
    result = parse_tiers(table)
    # The tiers list files Pikachu under "NFEs not in a higher tier"; overrideTier says "NFE".
    assert result.tiers["natdexchampions"]["pikachu"] == "NFE"
    assert result.tiers["natdexchampions"]["garchomp"] == "OU"
    assert result.tiers["gen9doubles"]["charizard"] == "(DUU)"
    assert result.tiers["gen9lc"]["garchomp"] == "Illegal"


def test_vgc_uses_list_headers(table: dict) -> None:
    result = parse_tiers(table)
    assert result.tiers["gen9vgc"]["garchomp"] == "Regular"
    assert result.tiers["gen6vgc"]["charizard"] == "Regular"


def test_vgc_unlisted_species_absent(table: dict) -> None:
    result = parse_tiers(table)
    assert "kingambit" not in result.tiers["gen6vgc"]
    assert "incineroar" not in result.tiers["gen6vgc"]

    handmade = {"gen9vgc": {"tiers": ["stray", ["header", "Regular"], "pikachu"]}}
    only = parse_tiers(handmade, ["gen9vgc"])
    assert only.tiers["gen9vgc"] == {"pikachu": "Regular"}


def test_champions_sections_present(table: dict) -> None:
    result = parse_tiers(table)
    assert result.tiers["champions"]["charizard"] == "RU"
    assert result.tiers["champions"]["garchomp"] == "OU"
    assert result.tiers["championsdoubles"]["garchomp"] == "DOU"
    assert "garchomp" in result.tiers["natdexchampions"]


def test_missing_section_reported(table: dict) -> None:
    broken = copy.deepcopy(table)
    del broken["gen7vgc"]
    broken["gen6"] = {"something": "else"}
    result = parse_tiers(broken)
    assert "gen7vgc" in result.errors
    assert "gen6" in result.errors
    assert "gen7vgc" not in result.tiers
    assert "gen6" not in result.tiers
    assert len(result.tiers) == len(TIER_SECTIONS) - 2


def test_only_configured_sections_returned(table: dict) -> None:
    result = parse_tiers(table)
    assert len(TIER_SECTIONS) == 21
    assert sorted(result.tiers.keys()) == sorted(TIER_SECTIONS)
    assert result.errors == {}

    subset = parse_tiers(table, ["gen9", "champions"])
    assert sorted(subset.tiers.keys()) == ["champions", "gen9"]
