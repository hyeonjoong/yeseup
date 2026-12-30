# yeseup

Measure where a coding agent that has never seen your repository loses time, and draft the lines that would help.

Advice on what to write in AGENTS.md or CLAUDE.md does not fit every repository. One study saw a 28.64% lower median runtime with such a file ([arXiv 2601.20404](https://arxiv.org/abs/2601.20404)). Another found no general gain in task success and over 20% more cost, saw no help from repository overviews, and concluded that such files should be rigorously evaluated before deployment ([arXiv 2602.11988](https://arxiv.org/abs/2602.11988)). yeseup does a small evaluation of this kind on your own repository.

Yeseup is Korean for preparing before class.

[한국어 안내](https://github.com/hyeonjoong/yeseup/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/yeseup/blob/main/docs/planning.ko.md)

## What you get

From a real run on an invented repository with traps, two runs per task, Claude Haiku:

```text
1. failed: the tests failed or did not start
   - cost: 8 step(s), 34.5 seconds, seen in 4 run(s)
   - evidence: setup run 1, step 6: python3 -m pytest; echo "exit=$?"; ... (ERROR checks/check_total.py - KeyError: 'TEA_REGION')
   - line: Run the whole test suite with `TEA_REGION=kr python3 -m unittest discover -s checks -p 'check_*.py' -t .`.

3. looked in vain: opened other files first, looking for: the discount for large orders
   - cost: 4 step(s), 4.4 seconds, seen in 2 run(s)
   - evidence: find-1 run 1, step 2: orders/discounts.py
   - line: The discount for large orders: see `orders/shelf.py`.
```

And after `yeseup again`, with those two lines in the copy (shortened, every cell lists both runs). Two runs per task prove little.

| task | side | done | failed steps | seconds |
|---|---|---|---|---|
| set it up and run the tests | before | yes, yes | 3, 2 | 40, 30 |
| set it up and run the tests | after | yes, yes | 1, 0 | 14, 11 |
| find: the discount for large orders | before | yes, yes | 0, 0 | 7, 7 |
| find: the discount for large orders | after | yes, yes | 0, 0 | 6, 6 |
| change one line and prove it works | before | yes, yes | 2, 1 | 16, 22 |
| change one line and prove it works | after | yes, yes | 0, 0 | 12, 9 |

## Start

```bash
pip install git+https://github.com/hyeonjoong/yeseup
```

In your repository, look for static obstacles first. No agent is needed and nothing is run:

```bash
yeseup look
```

`look` starts only git, and tells it to ignore the filters, hooks and file monitor that the repository configures. Then measure. This needs [Claude Code](https://code.claude.com), costs tokens, and runs code of the repository:

```bash
yeseup run --run-code
```

Without `--run-code` it only says what it would do. The lines in `yeseup-report/addition.md` are a draft: check each one against the evidence in `report.md` and edit it. Then measure the same commit with those lines:

```bash
yeseup again --run-code
```

Your own AGENTS.md or CLAUDE.md is never changed. Copy the lines you want yourself.

## Settings

Put a `yeseup.toml` in the top folder ([example](https://github.com/hyeonjoong/yeseup/blob/main/examples/yeseup.toml)). It is left out of the copy, because it holds the answers.

```toml
[setup]
tests = 3                     # size of the suite, so that a part of it does not count; without it the report says that this was not checked

[[feature]]
name = "the discount for large orders"
contains = "edge, cut ="      # text that only the right file contains
```

Without a `[[feature]]` the search task is left out. `[agent]` sets `model`, `file` (where `again` puts the lines, default CLAUDE.md), `allow_domains` if the setup has to download packages, `keep_env` for variables that look like secrets but are needed, and `command` for another agent. That command gets the task on stdin and must print Claude Code stream-json. `[run]` sets `runs` and `timeout`.

## How it works

1. `git archive` puts the committed state in a new temporary folder for every run. Uncommitted and ignored files do not help the agent. The copy has no git remote.
2. A new agent gets one of three tasks: set the repository up and run the tests, find a named feature, change one line and prove that everything still works.
3. yeseup checks the result in the copy. It runs the reported test command again and counts the tests, looks for the configured text in the named file, and compares every file with the original. A test command that the agent never ran itself is not run; only more or less output (`-v`, `-q`) may differ.
4. It reads the transcript for failed commands (also those hidden by a pipe), files opened before the right one, searches without a result and questions about tools. Each step counts once, with the time until the next message.
5. It proposes a line only for what it could check: a test command that passed again, a documented command that fails, a file that is the only one with the configured text.

What the agent says it assumed, or says only a person can do, is listed apart as its own word.

## Safety

The built-in agent runs in the sandbox of Claude Code. What that limits, tried on macOS:

- Shell commands write in the copy and reach no network unless you set `allow_domains`. Variables that look like secrets are removed, and hooks are switched off.
- `.claude/settings.json` and `.claude/settings.local.json` of the repository are left out of the copy, because they could open the sandbox.

What it does not limit:

- Shell commands can read every file that you can read, also outside the copy, and what they read goes to the model. For a repository that you do not trust, use a separate account or machine.
- They can also write in the temporary folder that Claude Code gives its shells (`/tmp/claude-` and your user number). All your sessions share it and yeseup does not clean it. Claude Code can also leave a folder under `~/.claude/projects` that is named after the temporary copy, for example when a command prints very much. yeseup does not delete such folders. It lists their exact names at the end, so that you can.
- On macOS the second run of the test command writes only in the copy and reaches only this computer. On Linux and Windows it has no sandbox.
- With your own `command`, limits are up to you.

The proposed lines come from the repository and from a model. They can be wrong, true only on your computer, or planted by someone who can write to the repository. yeseup shows the evidence and never puts them in your files.

Ctrl-C, closing the terminal and a normal kill end the agent and what it started, by process number, and delete the copy. After `kill -9` or a crash both can stay. yeseup prints the process number and folder of every run, and the next run lists copies that are left (folders named `yeseup-*` in the temporary folder of the system). A process that detached itself during a run that ended normally is not found.

## What was tested

- Automated tests check the numbers and sentences of the report against hand-worked cases, with a scripted agent in place of a model.
- A trial with Claude Haiku on 2026-12-30, macOS, two invented Python repositories with three tests each, two runs per task. One had traps: a README with commands that do not work, test files with unusual names, an undocumented environment variable and a misleading file name.
- With traps: 6 of 6 runs done before and 6 of 6 after the proposed lines. Failed steps went from 8 to 1, total time from 124 to 58 seconds, reported cost from 0.028 to 0.019 USD. The agents solved every task without the lines too, only more slowly.
- Without traps: 6 of 6 done, no failed step, no line proposed, so there was nothing to measure again. The same measurement repeated took 60 and 57 seconds.
- Earlier trial rounds found faults in yeseup itself, among them correct test commands that it did not accept. They were fixed before this round. After the round, one failed step was moved from "caused by this measurement" to "failed", and the figures here were computed again from the stored transcripts.
- Stopping was tried once with Claude Code in the middle of a test run: the agent, its shell and the tests ended and the copy was gone. Hooks planted in the settings of a repository did not run.
- Not tested: large repositories, repositories that must download packages, other languages, other agents, Linux and Windows with a real agent.

## Limits

- A few runs prove little. The tables show every run instead of an average for that reason.
- The lines come from the same tasks they are measured on. A gain shows that they are read and help there, not that other work gets easier.
- Agents put several commands into one step. The whole step then counts as failed and its cost is the cost of all of them.
- A setup that has to change committed files, such as a lock file, counts as not done.
- `look` knows common patterns for Make, npm, pip, Python and a few services. It misses others, and a finding can be wrong.
- Files marked export-ignore and submodules are missing in the copy, and Git LFS files are only pointers. The report says so.

## Related tools

[AgentReady](https://github.com/ambient-code/agentready) scores a repository against a list of attributes and tests those attributes on Terminal-Bench. [agent-readiness](https://pypi.org/project/agent-readiness/) scans statically and can run the tests in Docker. Use them for a broad checklist. yeseup gives no score.

## Development

```bash
pip install -e ".[test]"
pytest -n 2
```

MIT license.
