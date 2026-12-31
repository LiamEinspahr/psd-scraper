"""Shared helpers for this project's Claude Code hooks. Standard library only."""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

SEPARATOR_CHARS = set(";&|()")


def read_payload() -> dict:
    """Read the hook's JSON payload from stdin. Returns {} if stdin is empty."""
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    if not raw.strip():
        return {}
    data = json.loads(raw)
    if isinstance(data, dict):
        return data
    return {}


def project_dir(payload: dict) -> Path:
    """The project root: $CLAUDE_PROJECT_DIR, else the payload's cwd, else the process cwd."""
    env_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    if env_dir:
        return Path(env_dir)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Path(cwd)
    return Path.cwd()


def venv_tool(project: Path, name: str) -> Path | None:
    """Path to an executable in the project's .venv, or None if it isn't there."""
    windows_path = project / ".venv" / "Scripts" / (name + ".exe")
    if windows_path.is_file():
        return windows_path
    posix_path = project / ".venv" / "bin" / name
    if posix_path.is_file():
        return posix_path
    return None


def is_inside(path: Path, project: Path) -> bool:
    """True if path is the project folder or inside it (case-insensitive on Windows)."""
    full = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(os.path.abspath(project))
    if full == root:
        return True
    return full.startswith(root.rstrip(os.sep) + os.sep)


def tool_input(payload: dict) -> dict:
    value = payload.get("tool_input")
    if isinstance(value, dict):
        return value
    return {}


def command_name(token: str) -> str:
    """Normalise a token to a bare command name: '/usr/bin/Git.exe' -> 'git'."""
    name = token.rsplit("/", 1)[-1].lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def _is_separator(token: str) -> bool:
    if not token:
        return False
    for char in token:
        if char not in SEPARATOR_CHARS:
            return False
    return True


def _tokenize_line(line: str) -> list[str]:
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = []
        for token in lexer:
            tokens.append(token)
        return tokens
    except ValueError:
        # Unbalanced quotes: fall back to a plain split that still breaks on separators.
        tokens = []
        word = ""
        for char in line:
            if char in SEPARATOR_CHARS:
                if word:
                    tokens.append(word)
                    word = ""
                tokens.append(char)
            elif char.isspace():
                if word:
                    tokens.append(word)
                    word = ""
            else:
                word = word + char
        if word:
            tokens.append(word)
        return tokens


def split_segments(command: str) -> list[list[str]]:
    """Split a shell command into simple-command token lists.

    Splits on newlines and on ; & | ( ). Quotes are respected. Backslashes are turned into
    forward slashes first so Windows paths survive POSIX tokenizing.
    """
    text = command.replace("\\", "/")
    segments = []
    for line in text.splitlines():
        current = []
        for token in _tokenize_line(line):
            if _is_separator(token):
                if current:
                    segments.append(current)
                current = []
            else:
                current.append(token)
        if current:
            segments.append(current)
    return segments


def block(message: str) -> None:
    """Exit with code 2 so Claude Code blocks the call and shows the message to Claude."""
    sys.stderr.write(message.rstrip() + "\n")
    sys.exit(2)
