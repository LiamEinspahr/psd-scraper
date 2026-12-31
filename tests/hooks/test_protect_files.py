from __future__ import annotations

from pathlib import Path

import pytest

BLOCKED = [
    ".env",
    ".env.local",
    "config/.env",
    "data/x.db",
    "scrape.sqlite",
    "cache.SQLITE3",
    ".git/config",
    ".claude/settings.json",
    ".github/workflows/ci.yml",
]

ALLOWED = [
    "src/a.py",
    "docs/SPEC.md",
    ".claude/settings.local.json",
    ".claude/hooks/guard_bash.py",
    ".github/dependabot.yml",
    "src/psd_scraper/storage/db.py",
]


def payload(file_path: str) -> dict:
    return {"tool_name": "Edit", "tool_input": {"file_path": file_path}}


@pytest.mark.parametrize("rel", BLOCKED)
def test_blocks_relative(rel: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("protect_files.py", payload(rel), tmp_path)
    assert result.returncode == 2, result.stderr
    assert "Blocked edit" in result.stderr


@pytest.mark.parametrize("rel", BLOCKED)
def test_blocks_absolute(rel: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("protect_files.py", payload(str(tmp_path / rel)), tmp_path)
    assert result.returncode == 2, result.stderr


@pytest.mark.parametrize("rel", ALLOWED)
def test_allows(rel: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("protect_files.py", payload(str(tmp_path / rel)), tmp_path)
    assert result.returncode == 0, result.stderr


def test_blocks_notebook_path(run_hook, tmp_path: Path) -> None:
    data = {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": ".env"}}
    result = run_hook("protect_files.py", data, tmp_path)
    assert result.returncode == 2
