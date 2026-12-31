# PSD Scraper: Specification

## Goal
A local desktop tool that collects Pokémon Showdown data into a single SQLite database for
personal analysis. It covers historical data (replays, usage stats, dex data, ladders) and
live battles, both watched in an in-app browser and collected by a headless spectator.

## v1 scope

| Area | What it does | Source (verify during `/plan`) |
|---|---|---|
| Replays | Search by format, user and page; fetch each replay's metadata and battle log | `replay.pokemonshowdown.com/search.json`, `/<id>.json` |
| Usage stats | Monthly usage, moveset, teammate and lead stats per format and rating cutoff | `www.smogon.com/stats/<YYYY-MM>/` (chaos JSON) |
| Dex data | Pokédex, moves, items, abilities, learnsets | `play.pokemonshowdown.com/data/` |
| Ladder | Top-N ladder per format; a single user's ratings | `pokemonshowdown.com/ladder/<format>.json`, `/users/<id>.json` |
| Live: browser hook | The PySide6 app embeds the Showdown client in QtWebEngine. Injected JS taps the client's websocket messages and sends them to Python over QWebChannel | in-app browser |
| Live: headless spectator | A websocket client joins public battle rooms by ID or format and records the protocol stream | Showdown websocket server |
| HTML import | Import saved replay `.html` files by parsing the embedded `battle-log-data` script block | local files |
| Storage | One SQLite db. Dedupe by replay or battle ID. Raw protocol logs are kept alongside parsed tables | local |
| Politeness | Rate limit per host, a User-Agent naming the tool, on-disk HTTP cache, incremental runs that skip known IDs | — |

### Acceptance criteria
- **Replays:** given a format and a page limit, new replays are stored once. Re-running stores no duplicates.
- **Usage stats:** given a month, format and rating cutoff, per-Pokémon usage, moves, items, abilities, spreads and teammates are queryable.
- **Dex data:** each dataset is loaded into tables. Re-loading a newer version updates rows in place.
- **Ladder:** a snapshot of the top N is stored with a timestamp. Snapshots are kept over time.
- **Live (browser):** a battle played or watched in the app ends up as a complete protocol log in the db, linked to its room ID.
- **Live (headless):** given room IDs or a format, the spectator records battles to the same tables as the browser hook.
- **HTML import:** importing a saved replay produces the same stored battle as fetching that replay online.
- **All sources:** the network layer is tested against recorded fixtures with no network access. Failures are logged and retried with backoff, never silently dropped.

## Later (deferred, not rejected)
Not built in v1, but v1 must not make design choices that block them.
- **Team builder.** Design hint: dex, learnsets and usage stats must be queryable through
  `storage/` functions (e.g. `get_learnset(species)`, `get_usage(format, month)`), not left
  as raw JSON blobs.
- **Analytics dashboard.** Design hint: query and aggregation logic lives in a non-UI module
  (`psd_scraper/queries/`) so a future dashboard can reuse it. `ui/` only calls it.

## Non-goals
Never built in this project:
- Battle bots or AI that plays games
- Damage calculator
- Running or modifying a Showdown server
- Storing account passwords or automating logins
- Cloud deployment or multi-user hosting
- Collecting private replays or anything a logged-out visitor can't see (except the user's own
  battles seen in the in-app browser)

## Architecture sketch
```
src/psd_scraper/
  sources/     # HTTP fetchers: replays, usage stats, dex, ladder (no Qt)
  live/        # protocol parser, headless spectator client (no Qt)
  importers/   # saved replay HTML import (no Qt)
  storage/     # SQLite schema, migrations, read/write functions (no Qt)
  queries/     # reusable query and aggregation logic (no Qt)
  ui/          # PySide6 app, QtWebEngine browser, QWebChannel bridge (only Qt module)
```
The browser hook and the headless spectator both feed the same protocol parser in `live/`.

## Open questions
- Exact endpoints, pagination and rate limits for each source (confirm before each `/plan`).
- Which formats and rating cutoffs to collect by default.
- Retention: keep raw HTTP responses after parsing, or only parsed rows?
- Whether the in-app browser should remember the user's Showdown login cookie between runs.
