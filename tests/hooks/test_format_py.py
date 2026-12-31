from __future__ import annotations

import shutil
from pathlib import Path

import pytest

UGLY = "x   =  [1,2,\n 3]\n"
PRETTY = "x = [1, 2, 3]\n"


def payload(file_path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(file_path)}}


@pytest.fixture(scope="module")
def fake_project(repo_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temp project folder with its own copy of the venv's ruff binary."""
    candidates = [
        (repo_root / ".venv" / "Scripts" / "ruff.exe", Path(".venv") / "Scripts" / "ruff.exe"),
        (repo_root / ".venv" / "bin" / "ruff", Path(".venv") / "bin" / "ruff"),
    ]
    for source, relative in candidates:
        if source.is_file():
            project = tmp_path_factory.mktemp("project")
            destination = project / relative
            destination.parent.mkdir(parents=True)
            shutil.copy2(source, destination)
            return project
    pytest.skip("needs the project .venv with ruff")


@pytest.fixture(scope="module")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_silent_when_ruff_missing(run_hook, tmp_path: Path) -> None:
    target = tmp_path / "a.py"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    assert target.read_text(encoding="utf-8") == UGLY


def test_formats_python_file_inside_project(run_hook, fake_project: Path) -> None:
    target = fake_project / "src" / "a.py"
    target.parent.mkdir(exist_ok=True)
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), fake_project)
    assert result.returncode == 0, result.stderr
    assert target.read_text(encoding="utf-8") == PRETTY


def test_relative_path_resolved_against_project(run_hook, fake_project: Path) -> None:
    target = fake_project / "rel.py"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(Path("rel.py")), fake_project)
    assert result.returncode == 0, result.stderr
    assert target.read_text(encoding="utf-8") == PRETTY


def test_ignores_file_outside_project(run_hook, fake_project: Path, tmp_path: Path) -> None:
    target = tmp_path / "outside.py"
    target.write_text("print(undefined_name)\n" + UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), fake_project)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    assert target.read_text(encoding="utf-8") == "print(undefined_name)\n" + UGLY


def test_ignores_non_python(run_hook, fake_project: Path) -> None:
    target = fake_project / "notes.md"
    target.write_text(UGLY, encoding="utf-8")
    result = run_hook("format_py.py", payload(target), fake_project)
    assert result.returncode == 0
    assert target.read_text(encoding="utf-8") == UGLY


def test_reports_unfixable_lint(run_hook, fake_project: Path) -> None:
    target = fake_project / "b.py"
    target.write_text("print(undefined_name)\n", encoding="utf-8")
    result = run_hook("format_py.py", payload(target), fake_project)
    assert result.returncode == 2
    assert "F821" in result.stderr
