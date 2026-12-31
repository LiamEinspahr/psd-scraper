"""PreToolUse hook (Bash|PowerShell): audit what a `pip install` would add, before it runs.

1. Dry-run the same install with `pip install ... --dry-run --report <tmp>.json`.
2. Take every package that would be installed or upgraded (transitive deps included),
   skipping local directory/file installs such as this project itself.
3. Nothing new: allow without scanning.
4. Otherwise run `pip-audit -r <pins> --no-deps --disable-pip` on the exact name==version pins.
5. Vulnerable: write docs/security/audit-YYYY-MM-DD-<pkg>.md per package and block (exit 2).
6. Clean: allow. Any error in steps 1 or 4 blocks (fail closed).

Set PSD_SECURITY_DIR to write reports somewhere other than <project>/docs/security (tests).
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _hooklib import (  # noqa: E402
    block,
    command_name,
    project_dir,
    read_payload,
    split_segments,
    tool_input,
    venv_tool,
)

BOOTSTRAP_MESSAGE = (
    "check_install: pip-audit is not installed in .venv, so this install can't be audited. "
    "Ask the user to run the bootstrap install manually: "
    ".venv\\Scripts\\python.exe -m pip install -e .[dev]"
)
OSV_URL = "https://api.osv.dev/v1/vulns/"
DRY_RUN_TIMEOUT = 150
AUDIT_TIMEOUT = 120


def find_pip_installs(command: str) -> list[list[str]]:
    """Return the argument list of every `pip install` in the command."""
    installs = []
    for tokens in split_segments(command):
        position = 0
        for token in tokens:
            name = command_name(token)
            if name == "pip" or name.startswith("pip3"):
                next_position = position + 1
                if next_position < len(tokens) and tokens[next_position] == "install":
                    installs.append(tokens[next_position + 1 :])
                    break
            position = position + 1
    return installs


def tail(text: str, lines: int) -> str:
    parts = text.strip().splitlines()
    return "\n".join(parts[-lines:])


def is_local_source(entry: dict) -> bool:
    info = entry.get("download_info")
    if not isinstance(info, dict):
        return False
    if "dir_info" in info:
        return True
    url = info.get("url", "")
    if isinstance(url, str) and url.startswith("file:"):
        return True
    return False


def planned_packages(python: Path, args: list[str], project: Path, workdir: Path) -> list[tuple]:
    """Run the dry-run and return [(name, version), ...] that would be installed."""
    report_path = workdir / "pip-report.json"
    command = [str(python), "-m", "pip", "install"]
    for arg in args:
        command.append(arg)
    command.extend(["--dry-run", "--quiet", "--report", str(report_path)])
    try:
        result = subprocess.run(
            command,
            cwd=project,
            capture_output=True,
            text=True,
            timeout=DRY_RUN_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        block("check_install: the pip dry-run timed out; install not audited, so it is blocked.")
    if result.returncode != 0 or not report_path.is_file():
        block(
            "check_install: the pip dry-run failed, so the install is blocked "
            "(fail closed):\n" + tail(result.stdout + result.stderr, 15)
        )

    report = json.loads(report_path.read_text(encoding="utf-8"))
    packages = []
    for entry in report.get("install", []):
        if is_local_source(entry):
            continue
        metadata = entry.get("metadata", {})
        name = metadata.get("name")
        version = metadata.get("version")
        if name and version:
            packages.append((name, version))
    return packages


def run_pip_audit(pip_audit: Path, packages: list[tuple], workdir: Path) -> list[dict]:
    """Audit exact pins. Returns pip-audit's dependency entries that have vulns."""
    requirements = workdir / "pins.txt"
    lines = []
    for name, version in packages:
        lines.append(name + "==" + version)
    requirements.write_text("\n".join(lines) + "\n", encoding="utf-8")

    command = [
        str(pip_audit),
        "-r",
        str(requirements),
        "--no-deps",
        "--disable-pip",
        "--format",
        "json",
        "--progress-spinner",
        "off",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=AUDIT_TIMEOUT, check=False
        )
    except subprocess.TimeoutExpired:
        block("check_install: pip-audit timed out; install not audited, so it is blocked.")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        block(
            "check_install: pip-audit failed, so the install is blocked (fail closed):\n"
            + tail(result.stdout + result.stderr, 15)
        )

    vulnerable = []
    for dependency in data.get("dependencies", []):
        if dependency.get("vulns"):
            vulnerable.append(dependency)
    return vulnerable


def fetch_osv(vuln_id: str) -> dict | None:
    request = urllib.request.Request(OSV_URL + vuln_id, headers={"User-Agent": "psd-scraper-hook"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return None


def severity_for(vuln: dict) -> str:
    """Severity level from OSV (GHSA 'database_specific'), else a CVSS vector, else 'unknown'."""
    ids = [vuln.get("id", "")]
    for alias in vuln.get("aliases", []):
        ids.append(alias)
    vector = ""
    for vuln_id in ids:
        if not vuln_id:
            continue
        data = fetch_osv(vuln_id)
        if data is None:
            continue
        specific = data.get("database_specific")
        if isinstance(specific, dict):
            level = specific.get("severity")
            if isinstance(level, str) and level:
                return level.upper()
        if not vector:
            for entry in data.get("severity", []):
                score = entry.get("score")
                if isinstance(score, str) and score:
                    vector = score
                    break
    if vector:
        return vector
    return "unknown"


def recommended_action(vuln: dict) -> tuple[str, str]:
    fixes = vuln.get("fix_versions", [])
    if fixes:
        return fixes[0], "Upgrade to " + fixes[0] + " or later"
    return "none", "No fix available: avoid this package or have the user accept the risk"


def safe_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def version_key(version: str) -> tuple:
    """Rough numeric sort key for release versions ('2.32.4' -> (2, 32, 4))."""
    key = []
    for part in version.split("."):
        digits = ""
        for char in part:
            if char.isdigit():
                digits = digits + char
            else:
                break
        if digits:
            key.append(int(digits))
        else:
            key.append(0)
    return tuple(key)


def overall_action(highest_fix: str, unfixed: int) -> str:
    if highest_fix and unfixed == 0:
        return "Upgrade to " + highest_fix + " or later to fix all of them."
    if highest_fix:
        return (
            "Upgrade to "
            + highest_fix
            + " or later; "
            + str(unfixed)
            + " have no fix (avoid the package or have the user accept the risk)."
        )
    return "No fix available: avoid this package or have the user accept the risk."


def write_report(dependency: dict, command: str, security_dir: Path) -> tuple[Path, str]:
    """Write the per-package report. Returns (path, one-line summary)."""
    today = datetime.date.today().isoformat()
    name = dependency.get("name", "unknown")
    version = dependency.get("version", "?")
    rows = []
    ids = []
    highest_fix = ""
    unfixed = 0
    for vuln in dependency.get("vulns", []):
        vuln_id = vuln.get("id", "?")
        if vuln_id in ids:
            continue
        ids.append(vuln_id)
        fixed, action = recommended_action(vuln)
        if fixed == "none":
            unfixed = unfixed + 1
        elif not highest_fix or version_key(fixed) > version_key(highest_fix):
            highest_fix = fixed
        severity = severity_for(vuln)
        rows.append(
            "| "
            + name
            + " "
            + version
            + " | "
            + vuln_id
            + " | "
            + severity
            + " | "
            + fixed
            + " | "
            + action
            + " |"
        )

    lines = [
        "# Install audit: " + name + " " + version + " (" + today + ")",
        "",
        "Blocked by the `check_install` hook before running:",
        "",
        "```",
        command,
        "```",
        "",
        "| Package | ID | Severity | Fixed version | Recommended action |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(row)
    action = overall_action(highest_fix, unfixed)
    lines.append("")
    lines.append("**Overall:** " + action)
    lines.append("")

    security_dir.mkdir(parents=True, exist_ok=True)
    path = security_dir / ("audit-" + today + "-" + safe_name(name) + ".md")
    path.write_text("\n".join(lines), encoding="utf-8")
    summary = name + " " + version + ": " + str(len(ids)) + " vulns (" + ", ".join(ids) + "). "
    summary = summary + action
    return path, summary


def main() -> None:
    payload = read_payload()
    command = tool_input(payload).get("command")
    if not isinstance(command, str):
        return
    installs = find_pip_installs(command)
    if not installs:
        return

    project = project_dir(payload)
    pip_audit = venv_tool(project, "pip-audit")
    python = venv_tool(project, "python")
    if pip_audit is None or python is None:
        block(BOOTSTRAP_MESSAGE)

    packages = []
    with tempfile.TemporaryDirectory(prefix="check_install_") as temp:
        workdir = Path(temp)
        for args in installs:
            for package in planned_packages(python, args, project, workdir):
                packages.append(package)
        if not packages:
            print("check_install: nothing new would be installed; scan skipped.")
            return
        vulnerable = run_pip_audit(pip_audit, packages, workdir)

    if not vulnerable:
        print(
            "check_install: "
            + str(len(packages))
            + " package(s) scanned, no known vulnerabilities."
        )
        return

    security_dir = project / "docs" / "security"
    override = os.environ.get("PSD_SECURITY_DIR")
    if override:
        security_dir = Path(override)

    messages = ["check_install: blocked. Known vulnerabilities in packages this install adds:"]
    for dependency in vulnerable:
        path, summary = write_report(dependency, command, security_dir)
        messages.append("- " + summary + " Report: " + str(path))
    messages.append(
        "Pin a fixed version instead. If the user accepts the risk, they can run the install "
        "themselves."
    )
    block("\n".join(messages))


if __name__ == "__main__":
    main()
