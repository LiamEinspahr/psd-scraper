---
description: Plan one feature as a checklist of small, testable tasks (no code edits)
argument-hint: <feature-name>
---

# /plan $ARGUMENTS

Write an implementation plan for **$ARGUMENTS**. Do not edit any file except the plan file.

## Steps
1. Read `docs/SPEC.md` and `CLAUDE.md`, then the code and tests that the feature touches.
2. **Scope check.** Find the feature in SPEC:
   - Under **v1 scope**: continue.
   - Under **Later** or **Non-goals**, or not in SPEC at all: stop, say which section it falls under and why, and write no plan.
3. Check any external endpoint the feature depends on (URL, response shape, pagination, rate
   limits). Record what you confirmed and what is still unknown.
4. Write `docs/plans/<feature-name>.md` with:
   - **Goal**: one or two sentences, linked to the SPEC row it implements.
   - **Tasks**: a checklist (`- [ ] 1. ...`). Each task is small enough for one `/build` run and names:
     - the files it creates or changes,
     - the tests it adds (file + test names),
     - its done-check (a command or observable result).
   - **Fixtures**: recorded responses needed under `tests/fixtures/`, and how to capture them.
   - **Later-compatibility**: how the design keeps the SPEC "Later" items possible.
   - **Open questions**.
5. Show the user the task list and open questions, and ask for approval.

## Exit criteria (all required)
- [ ] `docs/plans/<feature-name>.md` exists.
- [ ] Every task lists files, tests, and a done-check.
- [ ] Open questions are listed (or explicitly "none").
- [ ] The user has approved the plan. Until then the command is not done.
