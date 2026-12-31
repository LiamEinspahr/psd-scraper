---
description: Run lint and the test suite, or add missing tests for one module
argument-hint: "[path]"
---

# /test $ARGUMENTS

## Without a path: run everything
1. `.venv\Scripts\ruff.exe check .`
2. `.venv\Scripts\ruff.exe format --check .`
3. `.venv\Scripts\python.exe -m pytest -m "not network"`

Report the pass/fail/skip counts for each. For every failure, give one root-cause line
(`file:line`, what broke, why).

## With a path: add missing tests for that module
1. Read the module and its existing tests.
2. List the untested behaviour (public functions, branches, error paths).
3. Add tests in the mirrored location under `tests/`. Use recorded fixtures, never the network.
4. Run the full sequence above.

## Rules
- Never change code under `src/` to make a test pass unless the user asks. Report the bug instead.
- Never delete, skip, or weaken an existing test to get a green run.

## Exit criteria (all required)
- [ ] Lint and test counts are reported.
- [ ] Every failure has a root-cause line, or there are no failures.
- [ ] With a path: the new tests exist and pass, or fail only on a reported real bug.
