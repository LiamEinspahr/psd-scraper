---
description: Run pip-audit and bandit, then write a dated security report
---

# /audit

## Steps
1. Run the scanners (capture JSON; a non-zero exit only means findings were reported):
   - `.venv\Scripts\pip-audit.exe --skip-editable --format json`
   - `.venv\Scripts\bandit.exe -r src -c pyproject.toml -f json`
2. Write `docs/security/audit-YYYY-MM-DD.md` (today's date) with:
   - **Summary counts:** dependencies scanned, vulnerabilities found, bandit issues by severity
     (high / medium / low).
   - **Findings table:**

     | Package / file | ID | Severity | Fixed version | Recommended action |
     |---|---|---|---|---|

     - pip-audit rows: package name and version, vuln ID (e.g. `GHSA-...`, `PYSEC-...`),
       severity (look it up at `https://api.osv.dev/v1/vulns/<id>`, or `unknown`),
       first fixed version, and an action ("upgrade to X", or "no fix: avoid or accept risk
       because ...").
     - bandit rows: `file:line`, test ID (e.g. `B603`), bandit severity, `n/a`, and the fix or
       the reason it is a false positive (then suggest a `# nosec B603` with that reason).
   - If there are no findings: a single line, **No action needed**.
3. Tell the user the report path and the counts. Don't change dependencies or code unless asked.

## Exit criteria (all required)
- [ ] `docs/security/audit-YYYY-MM-DD.md` exists.
- [ ] Every finding has a recommended action, or the report says "No action needed".
