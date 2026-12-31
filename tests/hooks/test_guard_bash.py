from __future__ import annotations

from pathlib import Path

import pytest

BLOCKED_BASH = [
    "git push --force",
    "git push --force origin feature",
    "git push -f origin x",
    "git push -uf origin x",
    "git push --force-with-lease",
    "git push --force-with-lease=main origin feature",
    "git push origin +feature",
    "git push origin main",
    "git push origin feature:main",
    "git push --all origin",
    "git reset --hard",
    "git reset --hard HEAD~1",
    "git commit --no-verify -m x",
    "git commit -nm x",
    "rm -rf x",
    "rm -fr x",
    "rm -r -f x",
    "rm -f -r x",
    "rm -Rf x",
    "rm --recursive --force x",
    "sudo rm -rf /",
    "echo hi && rm -rf /",
    "echo hi; git push -f",
    "ls | xargs rm -rf",
    "Remove-Item x -Recurse",
    'powershell -c "Remove-Item x -Recurse -Force"',
    'bash -c "rm -rf x"',
    "cmd /c rd /s /q x",
    "C:\\Program Files\\Git\\bin\\git.exe push --force",
]

BLOCKED_POWERSHELL = [
    "Remove-Item x -Recurse",
    "Remove-Item -Path x -Recurse -Force",
    "rm x -r",
    "ri x -Rec",
    "del .\\data -Recurse",
    "git push --force; Write-Host done",
]

ALLOWED_BASH = [
    "git status",
    "git push origin feature",
    "git push -u origin feature",
    "git commit -m x",
    'git commit -m "fix rm -rf bug"',
    "git reset --soft HEAD~1",
    "rm file.txt",
    "rm -r build",
    "rm -f file.txt",
    "ls -la",
    ".venv/Scripts/python.exe -m pytest",
]

ALLOWED_POWERSHELL = [
    "Remove-Item file.txt",
    "Get-ChildItem -Recurse",
    "git push origin feature",
]


def payload(tool_name: str, command: str) -> dict:
    return {"tool_name": tool_name, "tool_input": {"command": command}}


@pytest.mark.parametrize("command", BLOCKED_BASH)
def test_blocks_bash(command: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("guard_bash.py", payload("Bash", command), tmp_path)
    assert result.returncode == 2, result.stderr
    assert "Blocked by guard_bash" in result.stderr


@pytest.mark.parametrize("command", BLOCKED_POWERSHELL)
def test_blocks_powershell(command: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("guard_bash.py", payload("PowerShell", command), tmp_path)
    assert result.returncode == 2, result.stderr


@pytest.mark.parametrize("command", ALLOWED_BASH)
def test_allows_bash(command: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("guard_bash.py", payload("Bash", command), tmp_path)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("command", ALLOWED_POWERSHELL)
def test_allows_powershell(command: str, run_hook, tmp_path: Path) -> None:
    result = run_hook("guard_bash.py", payload("PowerShell", command), tmp_path)
    assert result.returncode == 0, result.stderr
