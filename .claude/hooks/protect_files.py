"""PreToolUse hook (Edit|Write|NotebookEdit): block edits to sensitive files.

Blocked: .env*, *.db / *.sqlite / *.sqlite3, anything under .git/, .claude/settings.json,
and anything under .github/workflows/. The user edits these by hand.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hooklib import block, project_dir, read_payload, tool_input  # noqa: E402

DB_SUFFIXES = (".db", ".sqlite", ".sqlite3")


def relative_path(file_path: str, project: Path) -> str:
    """Lower-case, forward-slash path relative to the project (absolute if outside it)."""
    path = Path(file_path)
    if not path.is_absolute():
        path = project / path
    full = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(os.path.abspath(project))
    if full.startswith(root + os.sep):
        full = full[len(root) + 1 :]
    return full.replace("\\", "/").lower()


def reason_to_block(rel: str) -> str | None:
    parts = rel.split("/")
    name = parts[-1]
    if name.startswith(".env"):
        return "it may contain secrets (.env*)"
    if name.endswith(DB_SUFFIXES):
        return "it is a database file; change data through code, not by editing the file"
    for part in parts:
        if part == ".git":
            return "it is inside .git/"
    if rel == ".claude/settings.json":
        return "it holds this project's guardrails; the user edits it by hand"
    if rel.startswith(".github/workflows/"):
        return "CI workflows are protected; the user edits them by hand"
    return None


def main() -> None:
    payload = read_payload()
    params = tool_input(payload)
    file_path = params.get("file_path")
    if not isinstance(file_path, str):
        file_path = params.get("notebook_path")
    if not isinstance(file_path, str) or not file_path:
        return

    rel = relative_path(file_path, project_dir(payload))
    reason = reason_to_block(rel)
    if reason is not None:
        block(
            "Blocked edit to "
            + file_path
            + ": "
            + reason
            + ". Ask the user to make this change themselves."
        )


if __name__ == "__main__":
    main()
