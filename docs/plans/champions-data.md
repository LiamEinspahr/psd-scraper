# Plan: champions-data

## Goal
Load Pokémon Champions learnsets and Champions' changes to species, moves, abilities and items
(base power, accuracy, PP, type, legality, ...) into SQLite, with read functions that return
the Champions version of a move, species, ability or item. This extends the SPEC **v1 scope** row
"Dex data" (learnsets) to the Champions formats the dex-data plan already tracks tiers for.
It was deferred from [dex-data](dex-data.md) ("Decisions").

## Endpoint (checked 2026-12-30)
Everything comes from the file dex-data already downloads:
`https://play.pokemonshowdown.com/data/teambuilder-tables.js` (16 MB, `JSON.parse('...')`,
parsed by `sources/jsdata.py`). No new URL and no extra request (see Design).

**Confirmed:**
- `champions` has `learnsets` (281 species, 520 distinct moves) and four override tables:
  - `overrideSpeciesData` (783 entries)
  - `overrideMoveData` (283)
  - `overrideAbilityData` (97)
  - `overrideItemData` (245)
- `natdexchampions` has `learnsets` (1234 species) and no override tables. `championsdoubles` has neither.
- **Learnset values are strings, not lists of codes.** In `champions` every value is `"9a"`. In `natdexchampions` they look like `"456789pqga"`. The Showdown client's `build-tools/build-indexes` builds them this way:
  - The digits are the generations in which the move is legal.
  - `p` = learnable in gen 6, `q` = gen 7 (not Virtual Console), `g` = gen 8, `a` = gen 9.
  - `e` = gen 9 egg move.
  - In `natdexchampions`, `9a` is appended for moves that only Champions adds. Champions-only species get Champions moves only.
- There's no per-move method (level, TM, ...) to lose. The server's own `data/mods/champions/learnsets.ts` lists every move as `["9M"]`, and no JSON form is published (`data/learnsets-champions.json` and `data/mods/champions/learnsets.json` both return 404).
- **Overrides only list the fields that differ** from the base Gen 9 data (`pokedex.json`, `moves.json`, ...). The fields that can appear:

  | Kind | Fields |
  |---|---|
  | Species | `abilities`, `baseStats`, `cosmeticFormes`, `isNonstandard`, `requiredItems`, `types`, `unreleasedHidden` |
  | Moves | `accuracy`, `basePower`, `category`, `flags`, `isNonstandard`, `pp`, `priority`, `target`, `type` |
  | Abilities | `flags`, `isNonstandard`, `rating` |
  | Items | `fling`, `isNonstandard`, `naturalGift` |

- What the current file overrides:
  - Species: only `isNonstandard` (635 to `Past`, 148 to `null`, e.g. `venusaurmega`).
  - Moves: `isNonstandard` 191, `pp` 105, `basePower` 25, `accuracy` 10, `flags` 8, `type` 2, `target` 1. Examples:
    - `growth` changes from Normal to Grass.
    - `tropkick` changes from 70 to 85 base power.
    - `clangoroussoul` goes from 100 accuracy to `true`.
    - `snaptrap` becomes Steel and standard.
  - Abilities and items: only `isNonstandard`. Items include mega stones set to `null`.
- A `null` override value means "standard in Champions", which is different from "no override".
- Every override and learnset ID exists in the base dex files (no dangling IDs today).
- All Champions formats (OU, UU, National Dex, Doubles OU, VGC, BSS) use the server mod `champions` (`config/formats.ts`). So the move, ability and item changes apply to `natdexchampions` and `championsdoubles` too. Legality differs: National Dex allows `Past`. Per-format species legality is already stored as tiers (`Illegal`).
- Megas and other formes have no learnset entry, the same as in `learnsets.json`.

**Unknown:**
- Published rate limits: none are published. This plan adds no requests.
- Whether Showdown will later add stat or ability overrides for species. The parser and storage take any field generically, so nothing changes if it does.

## Design
- **Datasets:** add `"champions": "teambuilder-tables.js"` to `DATASETS` in `sources/dex_update.py`.
  - `update_dex` keeps one `FetchResult` per URL for the run, so `tiers` and `champions` share one request.
  - Each dataset keeps its own `dex_sources` row and its own unchanged check.
  - `--only champions` works alone.
- **`sources/champions.py`** (pure parsing):
  - `LEARNSET_SECTIONS = ("champions", "natdexchampions")`
  - `OVERRIDE_MODS = ("champions",)`
  - `OVERRIDE_TABLES = {"species": "overrideSpeciesData", "move": "overrideMoveData", "ability": "overrideAbilityData", "item": "overrideItemData"}`
  - `parse_champions(table) -> ChampionsParseResult(learnsets, overrides, errors)`:
    - `learnsets` holds `SectionLearnsetRow(section, species_id, move_id, sources)`.
    - `overrides` holds `ModOverrideRow(mod, kind, entity_id, field, value_json)`.
    - `errors` maps each missing or malformed section or table to its reason, like `parse_tiers`.
  - `sources` keeps the raw string (`"9a"`, `"456789pqga"`), documented in the module docstring.
- **Tables (migration 2, `STRICT`):**
  - `section_learnsets(section, species_id, move_id, sources TEXT NOT NULL, PK(section, species_id, move_id)) WITHOUT ROWID`, plus an index `section_learnsets_by_move(section, move_id)`.
  - `mod_overrides(mod, kind CHECK (kind IN ('species','move','ability','item')), entity_id, field, value_json TEXT NOT NULL, PK(mod, kind, entity_id, field)) WITHOUT ROWID`.
    - `value_json` is the JSON text, so `null`, `true` and objects survive.
  - No foreign keys to the dex tables. As in dex-data, datasets load on their own.
- **`storage/champions.py`:**
  - **Saves.** Both join or start a transaction. Each rewrites only the sections or mods it's given, so a section that failed to parse keeps its stored rows.
    - `save_section_learnsets(conn, rows, sections)`
    - `save_mod_overrides(conn, rows, mods)`
  - **Raw reads:**
    - `get_section_learnset(conn, section, species_id) -> list[SectionLearnsetRow]`
    - `species_learning(conn, section, move_id) -> list[str]`
    - `get_overrides(conn, mod, kind, entity_id) -> dict[str, object]`
  - **Merged reads.** These return the existing row dataclasses with overrides applied:
    - `get_move_in(conn, mod, move_id)`: `accuracy: true` becomes `None`. `flags` and unknown fields go into `raw_json` only.
    - `get_species_in(conn, mod, species_id)`: `baseStats` maps to `hp`..`spe`, `types` to `type1`/`type2`.
    - `get_species_abilities_in(conn, mod, species_id)`
    - `get_ability_in(conn, mod, ability_id)`
    - `get_item_in(conn, mod, item_id)`: `fling.basePower` maps to `fling_power`.
    - `list_moves_in(conn, mod, standard_only)` and `list_items_in(conn, mod, standard_only)`: an SQL `LEFT JOIN` on the `isNonstandard` override.
  - Inputs are normalised with `to_id`, and unknown IDs return `None` or an empty list, matching `storage/dex.py`.
- **CLI:** `dex update` prints `champions  loaded N learnset rows, M overrides` or `unchanged`. Section errors print as warnings, like tiers.

## Tasks
- [x] 1. **Fixtures.** Extend `tools/capture_dex_fixtures.py` so the trimmed `teambuilder-tables.js` also keeps the following (details in Fixtures below):
  - *Note:* the refresh left the other 7 fixtures byte-identical and the tier data unchanged (checked by decoding both files). The new fixture is 8.4 KB.
  - `learnsets` in `champions` and `natdexchampions` for the 5 tier species, trimmed to 5 moves each.
  - The `override*Data` entries in `champions` for a named list of IDs.

  Re-run it and commit the output.
  - Files: `tools/capture_dex_fixtures.py`, `tests/fixtures/dex/teambuilder-tables.js`
  - Tests: none new (data only). The existing tier and jsdata tests must still pass on the new fixture.
  - Done:
    - The fixture is under 50 KB.
    - `ruff check tools` is clean.
    - The full `pytest` suite is green.
- [x] 2. **Champions parser.**
  - *Note:* the result also has `learnset_sections` and `override_mods` (what parsed cleanly, so saves only rewrite those). Error keys are `<section>.learnsets` and `<mod>.<table>`. Any bad override table leaves its whole mod out.
  - Files: `src/psd_scraper/sources/champions.py`
  - Tests: `tests/sources/test_champions_parser.py`:
    - `test_champions_learnset_rows`
    - `test_natdexchampions_learnset_keeps_sources_string`
    - `test_only_configured_sections_returned`
    - `test_missing_learnset_section_reported`
    - `test_override_rows_one_per_field`
    - `test_override_null_kept_as_json_null`
    - `test_override_true_and_objects_round_trip`
    - `test_missing_override_table_reported`
    - `test_parses_fixture`
  - Done: `pytest tests/sources/test_champions_parser.py` passes.
- [x] 3. **Schema (migration 2).**
  - Files: `src/psd_scraper/storage/schema.py`
  - Tests: `tests/storage/test_champions_schema.py`:
    - `test_migration_2_tables_exist`
    - `test_section_learnsets_primary_key`
    - `test_section_learnsets_move_index_exists`
    - `test_mod_overrides_primary_key`
    - `test_mod_overrides_rejects_unknown_kind`
    - `test_migrates_existing_v1_db`
  - Done: those tests pass, and `migrate` on a v1 db reaches version 2.
- [x] 4. **Storage: save + raw reads.**
  - *Note:* a save raises `ValueError` if a row's section or mod isn't in the list it was given, instead of dropping the row silently.
  - Files: `src/psd_scraper/storage/champions.py`
  - Tests: `tests/storage/test_champions_storage.py`:
    - `test_save_then_get_section_learnset`
    - `test_resave_replaces_section_rows`
    - `test_sections_not_given_are_left_alone`
    - `test_species_learning_move`
    - `test_save_then_get_overrides`
    - `test_resave_drops_removed_overrides`
    - `test_unknown_ids_return_empty`
  - Done: those tests pass.
- [x] 5. **Merged reads** (base row + Champions overrides).
  - *Note:* moves, items and abilities lay the overrides over `raw_json` and re-run the base parser, so the same rules apply. Species are patched field by field, because cosmetic formes keep only their own fields in `raw_json`. `list_*_in` merge in Python (one overrides query per kind) instead of an SQL `LEFT JOIN`, so the rows they return are the Champions versions too.
  - Files: `src/psd_scraper/storage/champions.py`
  - Tests: `tests/storage/test_champions_merged.py`:
    - `test_move_in_applies_base_power_and_type`
    - `test_move_in_accuracy_true_is_none`
    - `test_move_in_without_overrides_equals_base`
    - `test_move_in_flags_only_in_raw_json`
    - `test_species_in_null_override_makes_standard`
    - `test_species_in_applies_base_stats_and_types`
    - `test_species_abilities_in_applies_override`
    - `test_item_in_fling_power`
    - `test_ability_in_rating`
    - `test_list_moves_in_standard_only_uses_override`
    - `test_list_items_in_standard_only_uses_override`
    - `test_unknown_id_returns_none`
  - Done: those tests pass.
- [x] 6. **Orchestrator: `champions` dataset, one fetch shared with `tiers`.**
  - *Note:* `champions` runs after `tiers`. Changed existing tests:
    - `test_records_dex_sources_row` now expects 9 `dex_sources` rows (was 8).
    - `tests/test_cli.py` lists `champions` and finds the `tiers` line by name, not as the last line.
    - A failed fetch isn't reused, so the next dataset retries it.
  - Files: `src/psd_scraper/sources/dex_update.py`. `DatasetResult` gets an `override_count` field.
  - Tests: added to `tests/sources/test_update_dex.py`:
    - `test_champions_loaded`
    - `test_tiers_and_champions_share_one_request`
    - `test_champions_unchanged_on_304`
    - `test_changed_override_replaced`
    - `test_champions_section_missing_reported_others_saved`
    - `test_only_champions`
  - Done: those tests and the existing `test_update_dex.py` tests pass.
- [x] 7. **CLI line + live check.**
  - *Note:* the live run found 6 `natdexchampions` entries with an empty code string (CAP Tomohawk). That failed the whole section, so `sources/champions.py` now skips empty entries (`test_empty_sources_skipped_not_fatal`).
  - Champions section warnings print as `warning: champions <section>.<table> skipped`.
  - Live result: 110,149 learnset rows and 1,467 overrides. A real run on a v1 db migrated it to v2. Both runs made 8 requests (one for `teambuilder-tables.js`), and the second was all `unchanged`.
  - Files: `src/psd_scraper/cli.py`, `tests/sources/test_dex_live.py`
  - Tests:
    - `tests/test_cli.py`: `test_dex_update_prints_champions_line`, `test_only_flag_accepts_champions`
    - Extended `test_dex_live.py::test_live_update`, which checks:
      - about 280 `champions` learnset species
      - `garchomp` learns `earthquake` in `champions`
      - `get_move_in("champions", "growth").type == "Grass"`
      - a `natdexchampions` learnset for `garchomp`
  - Done:
    - The tests pass.
    - A manual `.venv\Scripts\python.exe -m pytest -m network tests/sources/test_dex_live.py` passes.
    - On a real `dex update` (scratch data dir), the second run prints `champions  unchanged` and makes one request for `teambuilder-tables.js`.

## Fixtures
These are additions to `tests/fixtures/dex/teambuilder-tables.js`. They are captured by `tools/capture_dex_fixtures.py`, which keeps its existing tier trimming.
- **`champions.learnsets` and `natdexchampions.learnsets`:** `garchomp`, `charizard`, `incineroar`, `kingambit` and `pikachu` (only the ones present), each cut to 5 moves.
  - Garchomp's `natdexchampions` moves must include one `9a`-only move (`doubleedge`) and one multi-gen move (`earthquake`).
- **`champions` override tables**, a named list checked like the other fixtures:
  - species `bulbasaur` (`Past`), `venusaurmega` (`null`)
  - moves `growth` (type), `tropkick` (basePower), `clangoroussoul` (accuracy `true`), `snaptrap` (type + `null`), `crushclaw` (flags)
  - abilities `angershell`, `airlock`
  - items `abilityshield` (`Past`), `abomasite` (`null`)
- Merged-read tests (task 5) insert their own base rows with the dex save functions, so the fixture `pokedex.json` and `moves.json` don't need these IDs.

To refresh: re-run the script and review the diff before committing.

## Later-compatibility
- **Team builder:**
  - "What can X learn in Champions" is `get_section_learnset`.
  - "Who learns move Y" is indexed (`section_learnsets_by_move`).
  - The real Champions stats come from `get_*_in`.
  - Legal moves and items come from `list_*_in(standard_only=True)`.
  - Legal species come from the existing tiers (`Illegal`).
  - None of these are JSON blobs, and nothing imports Qt.
- **Analytics dashboard:** Champions-versus-base comparisons (e.g. "moves buffed in Champions") are a join on `mod_overrides`. That belongs in `queries/` when it's needed.
- **More sections:** other teambuilder sections have `learnsets` (`gen8bdsp`, `gen9dlc1`, `gen7letsgo`, ...) or override tables (past gens and other mods). Adding one is a change to `LEARNSET_SECTIONS` or `OVERRIDE_MODS`.
  - Past-gen overrides are relative to the *next* gen, not to Gen 9. A merged read for them would have to chain the overrides, so the plan documents this and only lists mods whose parent is the base Gen 9 data.

## Open questions
1. **Store `natdexchampions` learnsets too?** That's about 100k rows, mostly a copy of the National Dex learnsets plus the Champions-only moves. Proposed: **yes**, since Champions National Dex is one of your tracked formats and the legal moves differ.
2. **Formes with no learnset entry** (megas, e.g. `garchompmega`): fall back to the base species in reads? Proposed: **no**. That matches the existing `get_learnset`. Fallback logic can go in `queries/` with the team builder.
3. **Skip the other Champions keys?** These are `items` (the teambuilder's grouped item list), `metagameBans` (other-metagame bans) and `formatSlices` (UI tier slices). Proposed: **skip**. Item legality is already covered by the overrides.
4. **Add a CLI query** like `dex learnset garchomp --section champions`? Proposed: **not in this plan**. Reads are via storage functions, and the CLI only reports loads.
