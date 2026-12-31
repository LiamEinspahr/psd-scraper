---
description: Implement the next unchecked task of a plan, test first, then commit
argument-hint: <plan-name> [task-number]
---

# /build $ARGUMENTS

Implement exactly **one** task from `docs/plans/<plan-name>.md`: the task number given, or else
the first unchecked task.

## Steps
1. Read the plan, `CLAUDE.md`, and the files the task names.
2. Write the task's tests first and run them. They should fail for the expected reason.
3. Write the code to make them pass. Follow CLAUDE.md conventions (explicit loops and if/else,
   type hints, Qt only in `ui/`, no network in unit tests). Don't change the step-2 tests to make
   them pass. If a test was wrong, say so and explain why before changing it.
4. Stay inside the files the task lists. If another file must change, say which one and why
   before changing it.
5. Run the checks:
   - `.venv\Scripts\ruff.exe check .`
   - `.venv\Scripts\ruff.exe format --check .`
   - `.venv\Scripts\python.exe -m pytest`
6. Tick the task in the plan file (`- [x]`) and add a one-line note if anything changed from the plan.
7. Commit the task's files and the plan file with the message
   `<plan-name>: task N - <title>`. No `Co-Authored-By` or "Generated with" lines.

## Exit criteria (all required)
- [ ] The task's new and changed tests pass.
- [ ] Step-2 tests were not changed, or every change was announced with a reason.
- [ ] `ruff check .` and `ruff format --check .` are clean.
- [ ] The full `pytest` suite is green.
- [ ] The task is ticked in the plan file.
- [ ] Any edit outside the task's listed files was announced.
- [ ] The commit exists with the required message and no attribution lines.

If any criterion can't be met, **stop**. Do not tick the task or commit. Report what is blocking,
what you tried, and what decision you need from the user.
