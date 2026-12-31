"""check_install hook. Network tests run locally on demand: pytest -m network tests/hooks.

Nothing is installed by these tests: the hook only does a pip dry run.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def payload(command: str, tool_name: str = "Bash") -> dict:
    return {"tool_name": tool_name, "tool_input": {"command": command}}


def test_ignores_non_pip_commands(run_hook, tmp_path: Path) -> None:
    result = run_hook("check_install.py", payload("git status"), tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""


def test_pip_list_is_not_an_install(run_hook, tmp_path: Path) -> None:
    result = run_hook("check_install.py", payload("pip list"), tmp_path)
    assert result.returncode == 0


def test_blocks_when_pip_audit_missing(run_hook, tmp_path: Path) -> None:
    result = run_hook("check_install.py", payload("pip install requests"), tmp_path)
    assert result.returncode == 2
    assert "run the bootstrap install manually" in result.stderr
    assert ".venv\\Scripts\\python.exe -m pip install -e .[dev]" in result.stderr


def needs_venv(repo_root: Path) -> None:
    if not (repo_root / ".venv").is_dir():
        pytest.skip("needs the project .venv with pip-audit")


@pytest.mark.network
def test_already_installed_skips_scan(run_hook, repo_root: Path, tmp_path: Path) -> None:
    needs_venv(repo_root)
    result = run_hook(
        "check_install.py",
        payload("pip install ruff"),
        repo_root,
        extra_env={"PSD_SECURITY_DIR": str(tmp_path)},
        timeout=240,
    )
    assert result.returncode == 0, result.stderr
    assert "scan skipped" in result.stdout


@pytest.mark.network
def test_clean_new_package_allowed(run_hook, repo_root: Path, tmp_path: Path) -> None:
    needs_venv(repo_root)
    result = run_hook(
        "check_install.py",
        # humanize has no dependencies and isn't needed by this project.
        payload(".venv\\Scripts\\python.exe -m pip install humanize", "PowerShell"),
        repo_root,
        extra_env={"PSD_SECURITY_DIR": str(tmp_path)},
        timeout=240,
    )
    assert result.returncode == 0, result.stderr
    assert "no known vulnerabilities" in result.stdout


@pytest.mark.network
def test_vulnerable_pin_blocked(run_hook, repo_root: Path, tmp_path: Path) -> None:
    needs_venv(repo_root)
    result = run_hook(
        "check_install.py",
        payload("pip install requests==2.19.1"),
        repo_root,
        extra_env={"PSD_SECURITY_DIR": str(tmp_path)},
        timeout=240,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "requests 2.19.1" in result.stderr
    reports = list(tmp_path.glob("audit-*-requests.md"))
    assert len(reports) == 1
    text = reports[0].read_text(encoding="utf-8")
    assert "| Package | ID | Severity | Fixed version | Recommended action |" in text
    assert "Upgrade to" in text
