from __future__ import annotations

from pathlib import Path

import pytest

UGLY = "x   =  [1,2,\n 3]\n"
PRETTY = "x = [1, 2, 3]\n"


def payload(file_path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(file_path)}}


def test_silent_when_ruff_missing(run_hook, tmp_path: Path) -> None:
    target = tmp_path / "a.py"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    assert target.read_text(encoding="utf-8") == UGLY


def test_formats_python_file(run_hook, repo_root: Path, tmp_path: Path) -> None:
    if not (repo_root / ".venv").is_dir():
        pytest.skip("needs the project .venv with ruff")
    target = tmp_path / "a.py"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), repo_root)
    assert result.returncode == 0, result.stderr
    assert target.read_text(encoding="utf-8") == PRETTY


def test_ignores_non_python(run_hook, repo_root: Path, tmp_path: Path) -> None:
    target = tmp_path / "notes.md"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), repo_root)
    assert result.returncode == 0
    assert target.read_text(encoding="utf-8") == UGLY


def test_reports_unfixable_lint(run_hook, repo_root: Path, tmp_path: Path) -> None:
    if not (repo_root / ".venv").is_dir():
        pytest.skip("needs the project .venv with ruff")
    target = tmp_path / "b.py"
    target.write_text("print(undefined_name)\n", encoding="utf-8")
    result = run_hook("format_py.py", payload(target), repo_root)
    assert result.returncode == 2
    assert "F821" in result.stderr
