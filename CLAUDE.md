# PSD Scraper

Desktop tool that collects Pokémon Showdown data into SQLite. Full spec: [docs/SPEC.md](docs/SPEC.md).

## Stack
Python 3.13, venv + pip, PySide6 (QtWebEngine in-app browser), httpx, websockets,
beautifulsoup4, SQLite. Dev tools: ruff, pytest, pytest-qt, pip-audit, bandit.

## Layout
- `src/psd_scraper/{sources,live,importers,storage,queries}/`: no Qt imports
- `src/psd_scraper/ui/`: the only place PySide6 is imported
- `tests/`: mirrors `src/`; recorded HTTP fixtures in `tests/fixtures/`
- `docs/plans/`: feature plans from `/plan`; `docs/security/`: audit reports
- `.claude/hooks/`: guard and format hooks (with tests in `tests/hooks/`)

## Commands (Windows, from the repo root)
- Bootstrap: `py -3.13 -m venv .venv` then `.venv\Scripts\python.exe -m pip install -e .[dev]`
- Lint: `.venv\Scripts\ruff.exe check .` and `.venv\Scripts\ruff.exe format --check .`
- Format: `.venv\Scripts\ruff.exe format .`
- Tests: `.venv\Scripts\python.exe -m pytest` (network tests excluded; add `-m network` to run them)
- Run the app: `.venv\Scripts\python.exe -m psd_scraper` (once `ui/` exists)
- Security: `/audit`

## Scope rules
- Build only what SPEC lists under **v1 scope**.
- Don't implement **Later** items, but don't make design choices that block them: follow their design hints.
- Never build **Non-goals**.

## Conventions
- Explicit `for` loops and `if`/`else` blocks: no list/dict/set comprehensions, no ternary expressions.
- Type hints on all functions.
- Unit tests never touch the network. Use recorded fixtures; mark live tests `@pytest.mark.network`.
- Be polite to servers: rate limit, cache, and send a User-Agent naming the tool.
- Commits: no `Co-Authored-By: Claude` lines and no "Generated with Claude Code" text.

## Workflow
`/plan <feature>` → `/build <plan> [task#]` → `/test [path]`. Run `/audit` before releases and
after dependency changes. Hooks auto-format Python, block edits to secrets, db files, settings and
CI workflows, block destructive git/shell commands, and audit every `pip install` before it runs.
