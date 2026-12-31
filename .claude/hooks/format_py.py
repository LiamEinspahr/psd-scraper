"""PostToolUse hook (Edit|Write): run ruff format + ruff check --fix on an edited .py file.

Exits 0 silently when the file isn't Python, is outside the project folder, or the venv's ruff
isn't installed yet.
Exits 2 with ruff's output when lint errors remain, so Claude sees and fixes them.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hooklib import (  # noqa: E402
    block,
    is_inside,
    project_dir,
    read_payload,
    tool_input,
    venv_tool,
)


def main() -> None:
    payload = read_payload()
    file_path = tool_input(payload).get("file_path")
    if not isinstance(file_path, str) or not file_path.lower().endswith(".py"):
        return

    project = project_dir(payload)
    ruff = venv_tool(project, "ruff")
    if ruff is None:
        return

    target = Path(file_path)
    if not target.is_absolute():
        target = project / target
    if not is_inside(target, project):
        return
    if not target.is_file():
        return

    subprocess.run(
        [str(ruff), "format", "--quiet", str(target)],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
    result = subprocess.run(
        [str(ruff), "check", "--fix", "--quiet", str(target)],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()
        block("ruff found problems it could not fix in " + str(target) + ":\n" + output)


if __name__ == "__main__":
    main()
