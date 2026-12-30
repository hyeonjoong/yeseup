# Changelog

## 0.1.1 (2026-12-30)

- An agent that ended without a single step, for example because it was not logged in, crashed yeseup with a traceback. Now its message is reported.
- A proposed line could deny what is there: "There is no `docs`" after an agent tried to read a folder, a file marked export-ignore or a file in a submodule.
- A documented command that failed first and worked later in the same run was proposed as "does not work here".
- With Jest, passed snapshots were counted instead of tests. With several suites in one command only the last was counted. Both could turn a complete run into "no".
- A test run that passed but logged an expected traceback counted as a failed step.
- On a disk that ignores case, `yeseup again` replaced a `Claude.md` in the copy with the proposed lines instead of adding to it. The repository itself was not touched.
- New: at the end, the exact names of folders that Claude Code left, if any, in `~/.claude/projects` for the deleted copies. yeseup deletes nothing there.

## 0.1.0 (2026-12-30)

- `yeseup look`: static obstacles, nothing is run.
- `yeseup run`: new agents in fresh copies of the committed state, checks in the copy, obstacles by cost, proposed lines in a separate file.
- `yeseup again`: the same tasks with the proposed lines, both sides in one table.
