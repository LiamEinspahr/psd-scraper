from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOKS_DIR = REPO_ROOT / ".claude" / "hooks"

HookRunner = Callable[..., subprocess.CompletedProcess]


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def run_hook() -> HookRunner:
    """Run a hook script with a JSON payload on stdin, like Claude Code does."""

    def runner(
        script: str,
        payload: dict,
        project: Path,
        extra_env: dict | None = None,
        timeout: int = 60,
    ) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["CLAUDE_PROJECT_DIR"] = str(project)
        if extra_env is not None:
            for key in extra_env:
                env[key] = extra_env[key]
        return subprocess.run(
            [sys.executable, str(HOOKS_DIR / script)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
            check=False,
        )

    return runner
