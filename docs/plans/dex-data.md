# Plan: dex-data

## Goal
Download Showdown's Pokédex, moves, items, abilities, learnsets, type chart, aliases and tiers
and load them into SQLite as queryable tables. A re-run updates rows in place, skips files that
haven't changed, and records every tier change with a date. Implements the SPEC **v1 scope** row
"Dex data" and its acceptance criterion.

This is the first feature, so it also builds the shared pieces later sources reuse: the HTTP
client (rate limit, User-Agent, retry, on-disk cache) and the SQLite connection and migrations.

## Decisions (from plan review)
- **Type chart and aliases:** loaded in this plan.
- **Tiers:** loaded from `teambuilder-tables.js`, not `formats-data.js`, because only the former has Champions and past-gen tiers. Current tiers and a change history are tracked for **21 sections**:
  - Gen 9 and Gen 8: singles, doubles, National Dex, LC, VGC
  - Gen 7 and Gen 6: singles, doubles, LC, VGC (Showdown has no Gen 6/7 National Dex)
  - Champions: `natdexchampions` ([Gen 9 Champions] National Dex), `champions` ([Gen 9 Champions] OU/UU), `championsdoubles` ([Gen 9 Champions] Doubles OU)
- The pokedex `tier`, `doublesTier` and `natDexTier` fields are dropped, including from `raw_json`, so tiers have one source of truth.
- **Champions learnsets and stat/move/ability/item overrides:** separate plan (`/plan champions-data`). The same file and parser are reused there.
- **Descriptions:** separate plan (`/plan dex-text`). They aren't in the `play.pokemonshowdown.com/data/` files.
- **Non-standard entries** (Past, CAP, Future, Custom, Gmax, LGPE, Unobtainable): all stored, with an `is_nonstandard` column. Read functions take `standard_only: bool = False`.
- **Data location:** `data/psd.db`, cache in `data/cache/` (both gitignored).

## Endpoints (checked 2026-12-30)
| Dataset | URL | Format | Size | Entries |
|---|---|---|---|---|
| pokedex | `https://play.pokemonshowdown.com/data/pokedex.json` | JSON | 524 KB | 1519 |
| moves | `.../data/moves.json` | JSON | 261 KB | 954 |
| learnsets | `.../data/learnsets.json` | JSON | 3.2 MB | 1290 |
| items | `.../data/items.js` | JS (`exports.BattleItems = {...};`) | 69 KB | 593 |
| abilities | `.../data/abilities.js` | JS (`exports.BattleAbilities = {...};`) | 27 KB | 322 |
| typechart | `.../data/typechart.js` | JS (`exports.BattleTypeChart = {...};`) | 4 KB | 19 |
| aliases | `.../data/aliases.js` | JS (`exports.BattleAliases = {...};`) | 58 KB | 2567 |
| tiers | `.../data/teambuilder-tables.js` | JS (`// comment` + `exports.BattleTeambuilderTable = JSON.parse('...');`) | 16 MB (1.75 MB gzip) | 68 sections, 21 used |

**Confirmed:**
- There's no JSON version of items, abilities or the type chart (`.json` returns 404).
- The `.js` object-literal files have unquoted keys, double-quoted strings only (as of 2026-12-30) and no functions. A small tokenizer turns all of them into valid JSON (tested).
- `teambuilder-tables.js` is different: one JS single-quoted string passed to `JSON.parse`. Decoding the JS string escapes gives valid JSON (tested).
- The server sends `ETag` and `Last-Modified`. A request with `If-None-Match` returns **304**. All data files currently share one `Last-Modified`, so they appear to be rebuilt together.
- Responses are compressed (`br`/`gzip`; httpx uses gzip).
- Pokedex entries are keyed by ID (`garchompmega`) and include formes (`baseSpecies`, `forme`). Non-standard counts: Pokémon 606 of 1519, moves 269 of 954.
- Learnset sources are codes like `9M`, `9L27`, `6S4`, `8V`: generation + method letter (L level, M TM, T tutor, E egg, S event, V virtual console, ...) + optional detail. 56 learnset entries have no `learnset` key (e.g. `deoxysattack`), and 2 learnset keys aren't in the pokedex.
- Type chart: `{type: {damageTaken: {Attacker: code}, HPivs, HPdvs}}`. Codes: 0 = 1×, 1 = 2×, 2 = 0.5×, 3 = 0×. 19 types including Stellar. Lowercase `damageTaken` keys mean "immune to this effect": `brn`, `par`, `frz`, `psn`, `tox`, `sandstorm`, `hail`, `powder`, `prankster`.
- Aliases: flat `{alias_id: "Target Name"}`, all strings. Targets can be Pokémon, moves, items, abilities or formats.
- Tiers in `teambuilder-tables.js`:
  - Gen 9 singles lives at the top level (`tiers`, `overrideTier`). Every other section is a key (`gen8`, `gen9doubles`, `natdexchampions`, ...).
  - `overrideTier` maps every species ID to its tier (1519 for Gen 9 and Champions, fewer for older gens). It's the authoritative per-species tier, and its values include `Illegal`, `NFE`, `LC`, `CAP`.
  - VGC sections have no `overrideTier`. Their tier is the header of the group the species is listed under in `tiers` (`Mythical`, `Restricted`, `Regular`, `LC`, ...). Unlisted means not legal. No species appears under two headers.
  - The `tiers` list is a display grouping. It differs from `overrideTier` for 122 species in `natdexchampions` ("NFEs not in a higher tier" vs "NFE"), so it's only used where `overrideTier` is missing.
  - Example tiers: Garchomp is `UUBL` in gen9, `OU` in natdexchampions and `OU` in champions. Charizard is `RU` in champions.

**Unknown:** published rate limits (none found). We send 8 requests per run, one per second, with a named User-Agent.

## Design
- `sources/http.py` `HttpClient`: wraps `httpx.Client`. Per-host minimum interval (default 1 s), User-Agent `psd-scraper/<version> (+https://github.com/LiamEinspahr/psd-scraper)`, retries with exponential backoff on network errors / 429 / 5xx (3 attempts, then raises `FetchError`). Every retry and failure is logged.
- `sources/cache.py` `DiskCache`: stores body + ETag + Last-Modified under `data/cache/<host>/<path>`. The client sends conditional headers; on 304 it returns the cached body with `from_cache=True`.
- `sources/jsdata.py`:
  - `parse_js_export(text) -> dict`: skips leading `//` comment lines, strips `exports.X = ` and the trailing `;`.
  - If the value is `JSON.parse('...')`, it decodes the JS string escapes (`\'`, `\\`, `\uXXXX`, ...) and `json.loads` the result.
  - Otherwise it quotes bare keys and converts single-quoted strings, then runs `json.loads`.
  - Raises `ValueError` with position on anything unexpected (no `eval`, no JS engine).
- `storage/db.py`: `connect(path)` (WAL, `foreign_keys=ON`) and `migrate(conn)` applying numbered migrations from `storage/schema.py` and tracking `schema_version`.
- **Tables (migration 1):**
  - `dex_sources(dataset PK, url, etag, last_modified, sha256, entry_count, fetched_at)`
  - `species(id PK, num, name, base_species, forme, type1, type2, hp, atk, def, spa, spd, spe, height_m, weight_kg, gen, prevo, is_nonstandard, raw_json)`: no tier columns
  - `species_abilities(species_id, slot, ability_name, PK(species_id, slot))`
  - `moves(id PK, num, name, type, category, base_power, accuracy NULL = always hits, pp, priority, target, is_nonstandard, raw_json)`
  - `items(id PK, num, name, gen, is_nonstandard, mega_stone, is_berry, fling_power, raw_json)`
  - `abilities(id PK, num, name, rating, is_nonstandard, raw_json)`
  - `learnsets(species_id, move_id, gen, method, detail, PK(all five))` plus an index on `(move_id, gen)`
  - `types(id PK, name, raw_json)`: `raw_json` keeps HPivs/HPdvs
  - `type_matchups(attacking_type, defending_type, multiplier REAL, PK(attacking_type, defending_type))`
  - `type_immunities(defending_type, effect, PK(defending_type, effect))`
  - `aliases(alias PK, target)`
  - `species_tiers(section, species_id, tier, since, PK(section, species_id))`: current tier. `since` is when this tier was first seen.
  - `tier_history(id PK, section, species_id, old_tier NULL, new_tier NULL, observed_at, source_last_modified)`, indexed on `(species_id, section)` and `(observed_at)`:
    - `old_tier NULL` marks the first sighting.
    - `new_tier NULL` means the species left the section (e.g. dropped from a VGC list).
  - No foreign keys between datasets: they load independently, and the data has dangling references (above).
  - `raw_json` keeps every field except the pokedex tier fields, so later features can use fields without a schema change.
- `sources/dex.py`: pure parsers that turn dicts into row dataclasses, plus `update_dex(client, conn, datasets)`, which fetches, parses and saves each dataset in its own transaction.
  - It skips parsing when the response came from cache **and** `sha256` matches `dex_sources`.
  - It upserts (`INSERT ... ON CONFLICT DO UPDATE`), then deletes IDs that are no longer in the file.
  - A failed dataset is logged and reported in the result, and the other datasets continue.
- `sources/tiers.py`: `TIER_SECTIONS` (the 21 section keys in code, easy to extend) and `parse_tiers(table) -> dict[section, dict[species_id, tier]]`. It uses `overrideTier` when present and the `tiers` list headers otherwise. A configured section that's missing from the file is reported as an error for that section only.
- `storage/tiers.py`: `save_tiers(conn, tiers, observed_at, source_last_modified) -> TierChanges` diffs the new tiers against `species_tiers`. It writes a `tier_history` row for each new, changed or removed tier and updates `species_tiers`. Unchanged tiers write nothing.
  - Read functions: `get_tier(species_id, section)`, `get_tiers(species_id)` (all sections), and `get_tier_history(species_id=None, section=None, since=None)`.
- `storage/dex.py`: save functions plus read functions `get_species`, `get_move`, `get_item`, `get_ability`, `get_learnset(species_id, gen=None)`, `get_type_multiplier(attacking, defending)` and `resolve_alias(text)`. List-style reads take `standard_only`.
- CLI `python -m psd_scraper dex update [--data-dir data] [--only pokedex,tiers]` prints a per-dataset line: `loaded N`, `unchanged` or `FAILED: reason`. For tiers it adds `N tier changes`. Exits 1 if any dataset failed. `python -m psd_scraper dex tier-changes [--since YYYY-MM-DD] [--section natdexchampions]` lists recorded changes.

## Tasks
- [x] 1. **Fixtures.** Add `tools/capture_dex_fixtures.py`, which downloads the 8 files and writes trimmed copies to `tests/fixtures/dex/` (keys listed in the Fixtures section below). Run it once and commit the output.
  - *Note:* the current Showdown `.js` files contain no single-quoted strings (the earlier probe mistook apostrophes inside double-quoted strings for them), so the fixtures have none. Task 2 still tests single-quoted parsing with handwritten input.
  - Files: `tools/capture_dex_fixtures.py`, `tests/fixtures/dex/*`
  - Tests: none (data only)
  - Done: the 8 fixture files exist, each is under 50 KB, and `ruff check tools` is clean.
- [x] 2. **JS data parser** (object literals and `JSON.parse('...')`).
  - *Note:* strings are decoded with JS escape rules and re-encoded with `json.dumps`, so JS-only escapes (`\'`, `\x41`, `\v`) become valid JSON; trailing commas are dropped.
  - Files: `src/psd_scraper/sources/__init__.py`, `sources/jsdata.py`
  - Tests: `tests/sources/test_jsdata.py`: `test_quotes_bare_keys`, `test_numeric_keys`, `test_single_quoted_strings`, `test_escaped_quotes_inside_strings`, `test_colon_and_braces_inside_strings`, `test_nested_objects_and_arrays`, `test_skips_leading_comment_lines`, `test_json_parse_wrapper`, `test_json_parse_wrapper_unicode_and_quote_escapes`, `test_rejects_missing_exports_prefix`, `test_parses_items_fixture`, `test_parses_abilities_fixture`, `test_parses_typechart_fixture`, `test_parses_aliases_fixture`, `test_parses_teambuilder_fixture`
  - Done: `pytest tests/sources/test_jsdata.py` passes.
- [x] 3. **HTTP client: rate limit, User-Agent, retries.**
  - *Note:* `get()` returns a `FetchResult` (`status_code`, `content`, `headers`, `from_cache`); 4xx other than 429 raises `FetchError` at once with `status_code` set.
  - Files: `sources/http.py`
  - Tests: `tests/sources/test_http.py` (uses `httpx.MockTransport` and a fake clock/sleep, no network): `test_sends_user_agent`, `test_waits_min_interval_per_host`, `test_different_hosts_not_delayed`, `test_retries_5xx_then_succeeds`, `test_retries_429`, `test_gives_up_after_max_attempts_raises_fetch_error`, `test_does_not_retry_404`, `test_logs_each_retry`
  - Done: those tests pass.
- [x] 4. **On-disk cache + conditional GET.**
  - *Note:* added `test_cache_paths_stay_inside_root` (URL-derived paths can't escape the cache folder); a 304 returns `status_code=304` with the cached body.
  - Files: `sources/cache.py`, `sources/http.py`
  - Tests: `tests/sources/test_cache.py`: `test_stores_body_and_validators`, `test_sends_if_none_match_and_if_modified_since`, `test_304_returns_cached_body_from_cache_true`, `test_200_replaces_cache_entry`, `test_no_validators_no_conditional_headers`
  - Done: those tests pass.
- [x] 5. **SQLite connection + migrations.**
  - *Note:* connections are autocommit (`isolation_level=None`) with `sqlite3.Row` rows; added `transaction(conn)` and `test_transaction_commits_or_rolls_back`, since later save functions need explicit transactions.
  - Files: `src/psd_scraper/storage/__init__.py`, `storage/db.py`, `storage/schema.py` (empty migration list)
  - Tests: `tests/storage/test_db.py`: `test_connect_enables_wal_and_foreign_keys`, `test_migrate_fresh_db_reaches_latest`, `test_migrate_is_idempotent`, `test_migrations_apply_in_order`, `test_failed_migration_rolls_back`
  - Done: those tests pass.
- [x] 6. **Dex schema (migration 1).**
  - *Note:* tables are `STRICT`; `is_nonstandard` stores the tag text (NULL = standard); `learnsets.detail` is `NOT NULL DEFAULT ''` so the primary key catches duplicates; `species_abilities` cascades from `species` (same dataset).
  - Files: `storage/schema.py`
  - Tests: `tests/storage/test_dex_schema.py`: `test_dex_tables_exist`, `test_species_has_no_tier_columns`, `test_learnsets_primary_key_rejects_duplicates`, `test_learnsets_move_index_exists`, `test_type_matchups_primary_key`, `test_species_tiers_primary_key`, `test_tier_history_indexes_exist`
  - Done: those tests pass.
- [x] 7. **Dex parsers.**
  - *Note:* pokedex has no `gen` field, so `gen` comes from the National Dex number range (NULL for `num <= 0`); `parse_pokedex` returns `PokedexData(species, abilities)`; empty ability names and duplicate learnset codes are skipped; `mega_stone` holds the mega forme name(s). Added `test_species_gen_from_number` and `test_learnsets_drop_duplicate_codes`.
  - Files: `sources/dex.py` (row dataclasses + `parse_pokedex`, `parse_moves`, `parse_items`, `parse_abilities`, `parse_learnsets`, `parse_learnset_code`, `parse_typechart`, `parse_aliases`)
  - Tests: `tests/sources/test_dex_parsers.py`: `test_parse_learnset_code_level`, `test_parse_learnset_code_tm`, `test_parse_learnset_code_event`, `test_parse_learnset_code_rejects_garbage`, `test_species_single_type_has_null_type2`, `test_species_forme_fields`, `test_species_abilities_slots`, `test_species_raw_json_has_no_tier_fields`, `test_move_accuracy_true_is_null`, `test_item_fling_power`, `test_learnsets_skip_entries_without_learnset`, `test_typechart_codes_to_multipliers`, `test_typechart_lowercase_keys_become_immunities`, `test_typechart_includes_stellar`, `test_aliases_pairs`, `test_raw_json_round_trips`
  - Done: those tests pass.
- [x] 8. **Dex storage: save + read functions.**
  - *Note:* entity tables are upserted then pruned; link tables (`species_abilities`, `learnsets`, `type_matchups`, `type_immunities`) are rewritten. Saves join an open transaction or start one. Added `get_species_abilities`, `get_type_immunities` and `list_species/moves/items/abilities(standard_only)`; lookups normalise input with Showdown's toID.
  - Files: `storage/dex.py`
  - Tests: `tests/storage/test_dex_storage.py`: `test_save_species_then_get_species`, `test_resave_updates_rows_in_place`, `test_resave_deletes_removed_ids`, `test_get_learnset_all_gens`, `test_get_learnset_filtered_by_gen`, `test_standard_only_filters_nonstandard`, `test_get_type_multiplier`, `test_type_immunity_saved`, `test_resolve_alias_hit_and_miss`, `test_get_unknown_returns_none`
  - Done: those tests pass.
- [x] 9. **Tier tracking: parser + change detection.**
  - *Note:* `parse_tiers` returns `TierParseResult(tiers, errors)`; `save_tiers` only diffs the sections it is given, so a section that failed to parse keeps its stored tiers (added `test_sections_not_given_are_left_alone`). `ensure_transaction` moved from `storage/dex.py` to `storage/db.py` so both modules share it.
  - Files: `sources/tiers.py`, `storage/tiers.py`
  - Tests:
    - `tests/sources/test_tiers_parser.py`: `test_gen9_singles_from_top_level`, `test_section_uses_override_tier`, `test_vgc_uses_list_headers`, `test_vgc_unlisted_species_absent`, `test_champions_sections_present`, `test_missing_section_reported`, `test_only_configured_sections_returned`
    - `tests/storage/test_tier_tracking.py`: `test_first_load_writes_baseline_history_with_null_old_tier`, `test_no_change_writes_no_history`, `test_ou_to_uubl_recorded_with_old_and_new`, `test_species_leaving_section_recorded_with_null_new_tier`, `test_since_updates_only_on_change`, `test_get_tiers_all_sections_for_species`, `test_get_tier_history_filters_by_section_and_since`, `test_records_source_last_modified`
  - Done: those tests pass.
- [x] 10. **`update_dex` orchestrator.**
  - *Note:* lives in `sources/dex_update.py`, not `sources/dex.py`: `storage/dex.py` imports the row types from `sources/dex.py`, so importing the save functions back would be circular. Results are `UpdateResult(results=[DatasetResult(dataset, status, count, error, tier_changes, section_errors)])`.
  - Files: `sources/dex_update.py`
  - Tests: `tests/sources/test_update_dex.py` (MockTransport serving the fixtures, temp db): `test_first_run_loads_all_datasets`, `test_second_run_304_reports_unchanged_and_writes_nothing`, `test_changed_file_updates_in_place`, `test_changed_teambuilder_file_records_tier_change`, `test_one_dataset_failing_does_not_stop_others`, `test_records_dex_sources_row`, `test_only_subset_of_datasets`
  - Done: those tests pass.
- [x] 11. **CLI.**
  - *Note:* the live run found 37 cosmetic formes (e.g. `burmysandy`) listed without `num`/`types`/`baseStats`; `parse_pokedex` now fills missing fields from the base species (`test_cosmetic_forme_inherits_from_base_species`), and `to_id` moved to `sources/dex.py`. `dex tier-changes` hides each section's first-load baseline unless `--all`, and takes `--species` (via new `first_load_times` in `storage/tiers.py`). Live result: 1519 species, 954 moves, 593 items, 322 abilities, 321,871 learnset rows, 2567 aliases, 25,421 tiers in 21 sections; second run all `unchanged`, 0 tier changes.
  - Files: `src/psd_scraper/__main__.py`, `src/psd_scraper/cli.py`
  - Tests: `tests/test_cli.py`: `test_dex_update_prints_per_dataset_lines`, `test_dex_update_prints_tier_change_count`, `test_exit_code_1_on_failure`, `test_only_flag_validates_names`, `test_data_dir_flag`, `test_tier_changes_lists_rows`, `test_tier_changes_since_and_section_filters`; plus `tests/sources/test_dex_live.py::test_live_update` (marked `network`)
  - Done: the tests pass, and a manual `.venv\Scripts\python.exe -m pytest -m network tests/sources/test_dex_live.py` loads:
    - about 1500 species, 950 moves, 590 items and 320 abilities, plus the learnsets
    - 19 types (361 matchups) and about 2560 aliases
    - tiers for all 21 sections, with Garchomp present in `natdexchampions`

    Running it again prints `unchanged` for all eight datasets and 0 tier changes.

## Fixtures
`tests/fixtures/dex/`, captured by `tools/capture_dex_fixtures.py` (task 1). The script keeps the original file format (JSON stays JSON, JS stays `exports.X = ...;`) and only the keys below:
- `pokedex.json`: `bulbasaur`, `garchomp`, `garchompmega`, `pikachu`, `deoxysattack`, one entry with `num <= 0`, one `isNonstandard: "Past"`
- `moves.json`: `earthquake`, `thunderbolt`, `swift` (accuracy `true`), `10000000voltthunderbolt` (Z-move, nonstandard)
- `learnsets.json`: `garchomp` and `pikachu` trimmed to 5 moves each, `deoxysattack` (no learnset)
- `items.js`: `leftovers`, `abilityshield`, `charizarditex` (mega stone), `sitrusberry`, plus the first entry containing a single-quoted string
- `abilities.js`: `intimidate`, `roughskin`, `noability`, plus the first entry containing a single-quoted string
- `typechart.js`: the full file (4 KB)
- `aliases.js`: `bulu`, `randbats`, one move alias, one item alias, plus the first entry containing a single-quoted string
- `teambuilder-tables.js`: all 21 sections, each cut down to `tiers` + `overrideTier` for `garchomp`, `charizard`, `incineroar`, `kingambit` and `pikachu`, with list headers kept. It's re-encoded in the original `JSON.parse('...')` form with the leading comment. The test for a tier change edits a copy of this fixture in memory.

To refresh: re-run the script and review the diff before committing.

## Later-compatibility
- **Team builder:** dex data lives in typed tables with read functions (`get_learnset`, `get_species`, `get_type_multiplier`, `get_tiers`, ...), not JSON blobs. `learnsets` is indexed by move, so "who learns X in gen N" is a fast query. `raw_json` keeps fields we don't model yet (e.g. `eventData`, `requiredItem`). Champions learnsets and overrides come next in `/plan champions-data`, reusing the teambuilder parser.
- **Analytics dashboard:** nothing here imports Qt. `tier_history` is shaped for "what moved this month" views. Cross-dataset questions go in `queries/` when they're needed.
- **More tier sections:** adding one is a one-line change to `TIER_SECTIONS`. Its first run writes baseline history rows.

## Open questions
None. All were resolved in plan review (see Decisions).
