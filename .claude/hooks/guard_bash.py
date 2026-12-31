"""PreToolUse hook (Bash|PowerShell): block destructive shell and git commands.

Blocks: git force pushes (--force, -f, --force-with-lease, +refspec), pushes to main,
git reset --hard, --no-verify, rm with both recursive and force flags (-rf, -fr, -r -f, ...),
recursive Remove-Item (and its aliases) and rd/rmdir /s. Chained commands (&&, ;, |) and
quoted sub-commands (powershell -c "...") are checked piece by piece.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hooklib import (  # noqa: E402
    block,
    command_name,
    project_dir,
    read_payload,
    split_segments,
    tool_input,
)

PROTECTED_BRANCH = "main"
POWERSHELL_REMOVE = ("remove-item", "ri", "rm", "del", "erase", "rd", "rmdir")
GIT_SUBCOMMANDS = ("push", "reset", "commit")
NESTED_SHELLS = (
    "bash",
    "sh",
    "zsh",
    "wsl",
    "cmd",
    "powershell",
    "pwsh",
    "eval",
    "iex",
    "invoke-expression",
)


def current_branch(project: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def short_flag_letters(token: str) -> str:
    """'-rf' -> 'rf'. Returns '' for long options, plain words and a bare '-'."""
    if token.startswith("-") and not token.startswith("--") and len(token) > 1:
        return token[1:]
    return ""


def check_push(args: list[str], project: Path) -> str | None:
    positionals = []
    pushes_everything = False
    for arg in args:
        lowered = arg.lower()
        if lowered == "--force" or lowered.startswith("--force-with-lease"):
            return "force push (" + arg + ")"
        if lowered == "--no-verify":
            return "push with --no-verify skips hooks"
        if lowered == "--all" or lowered == "--mirror":
            pushes_everything = True
        if "f" in short_flag_letters(arg):
            return "force push (" + arg + ")"
        if not arg.startswith("-"):
            positionals.append(arg)

    if pushes_everything:
        return "push --all/--mirror would also push " + PROTECTED_BRANCH

    refspecs = positionals[1:]
    for refspec in refspecs:
        if refspec.startswith("+"):
            return "force push via +refspec (" + refspec + ")"
        destination = refspec
        if ":" in refspec:
            destination = refspec.split(":", 1)[1]
        if destination.startswith("refs/heads/"):
            destination = destination[len("refs/heads/") :]
        if destination == PROTECTED_BRANCH:
            return "push to " + PROTECTED_BRANCH + "; push a feature branch and open a PR"

    if not refspecs and current_branch(project) == PROTECTED_BRANCH:
        return "push from " + PROTECTED_BRANCH + "; push a feature branch and open a PR"
    return None


def check_git(tokens: list[str], project: Path) -> str | None:
    git_index = -1
    position = 0
    for token in tokens:
        if command_name(token) == "git":
            git_index = position
            break
        position = position + 1
    if git_index < 0:
        return None

    rest = tokens[git_index + 1 :]
    for token in rest:
        if token.lower() == "--no-verify":
            return "--no-verify skips git hooks"

    sub_index = -1
    position = 0
    for token in rest:
        if token.lower() in GIT_SUBCOMMANDS:
            sub_index = position
            break
        position = position + 1
    if sub_index < 0:
        return None

    subcommand = rest[sub_index].lower()
    args = rest[sub_index + 1 :]
    if subcommand == "push":
        return check_push(args, project)
    if subcommand == "reset":
        for arg in args:
            if arg.lower() == "--hard":
                return "git reset --hard discards work"
        return None
    if subcommand == "commit":
        for arg in args:
            if "n" in short_flag_letters(arg):
                return "git commit -n skips hooks (" + arg + ")"
    return None


def check_rm(tokens: list[str]) -> str | None:
    """POSIX rm: block when both a recursive and a force flag are present."""
    position = 0
    for token in tokens:
        if command_name(token) == "rm":
            recursive = False
            force = False
            for arg in tokens[position + 1 :]:
                lowered = arg.lower()
                letters = short_flag_letters(arg)
                if lowered == "--recursive" or "r" in letters or "R" in letters:
                    recursive = True
                if lowered == "--force" or "f" in letters:
                    force = True
            if recursive and force:
                return "rm with recursive + force flags"
        position = position + 1
    return None


def check_powershell_remove(tokens: list[str]) -> str | None:
    """Remove-Item (and aliases) with -Recurse or any abbreviation of it."""
    position = 0
    for token in tokens:
        if command_name(token) in POWERSHELL_REMOVE:
            for arg in tokens[position + 1 :]:
                if arg.lower().startswith("-r"):
                    return token + " " + arg + " deletes recursively"
        position = position + 1
    return None


def check_cmd_rd(tokens: list[str]) -> str | None:
    position = 0
    for token in tokens:
        if command_name(token) in ("rd", "rmdir"):
            for arg in tokens[position + 1 :]:
                if arg.lower() == "/s":
                    return token + " /s deletes recursively"
        position = position + 1
    return None


def check_command(command: str, tool_name: str, project: Path, depth: int) -> str | None:
    for tokens in split_segments(command):
        checks = [check_git(tokens, project), check_rm(tokens), check_cmd_rd(tokens)]
        if tool_name == "PowerShell":
            checks.append(check_powershell_remove(tokens))
        else:
            checks.append(check_powershell_remove_explicit(tokens))
        for reason in checks:
            if reason is not None:
                return reason
        if depth < 2:
            nested = check_nested_shell(tokens, tool_name, project, depth)
            if nested is not None:
                return nested
    return None


def check_nested_shell(tokens: list[str], tool_name: str, project: Path, depth: int) -> str | None:
    """Check quoted strings that are passed to a shell (bash -c "...", powershell -c "...")."""
    inside_shell = False
    for token in tokens:
        if inside_shell and " " in token:
            nested = check_command(token, tool_name, project, depth + 1)
            if nested is not None:
                return nested
        if command_name(token) in NESTED_SHELLS:
            inside_shell = True
    return None


def check_powershell_remove_explicit(tokens: list[str]) -> str | None:
    """Outside PowerShell, only the full Remove-Item name counts (rm -r is POSIX here)."""
    position = 0
    for token in tokens:
        if command_name(token) == "remove-item":
            for arg in tokens[position + 1 :]:
                if arg.lower().startswith("-r"):
                    return token + " " + arg + " deletes recursively"
        position = position + 1
    return None


def main() -> None:
    payload = read_payload()
    command = tool_input(payload).get("command")
    if not isinstance(command, str) or not command.strip():
        return
    tool_name = payload.get("tool_name", "")
    reason = check_command(command, str(tool_name), project_dir(payload), 0)
    if reason is not None:
        block(
            "Blocked by guard_bash: "
            + reason
            + ". If this is really intended, ask the user to run it themselves."
        )


if __name__ == "__main__":
    main()
