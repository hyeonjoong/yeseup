"""Command line."""

import argparse
import json
import signal
import sys
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from yeseup import Problem, __version__, config, look, obstacles, report, runner, snapshot

CONSENT = """This starts {count} agent runs, one after the other, with: {program}
Each agent runs commands from this repository in a temporary copy, and yeseup runs the reported test command there again.
{fence}
Add --run-code if you agree. yeseup look runs nothing."""


def consent(settings: config.Config, count: int) -> str:
    if settings.command:
        fence = "Your own agent command decides what the agent may do. yeseup adds no sandbox to it."
    else:
        fence = "Claude Code runs with its sandbox: its shell writes only in the copy and in Claude Code's temporary folder, network only to: " + (", ".join(settings.allow_domains) or "nothing") + "."
        fence += "\nIt can read what you can read, also outside the copy, and what it reads goes to the model."
    if sys.platform != "darwin":
        fence += "\nOn this system the second run of the test command has no sandbox."
    return CONSENT.format(count=count, program=" ".join(runner.agent_command(settings)[:4]), fence=fence)


def measure(taken: snapshot.Snapshot, settings: config.Config, folder: Path, copies: list[Path], extra: str = "") -> list[dict[str, Any]]:
    todo = [(task, number) for number in range(1, settings.runs + 1) for task in runner.tasks(settings)]
    old = sorted(str(path) for path in Path(tempfile.gettempdir()).glob("yeseup-*"))
    if old:
        print(f"Copies of another or a killed yeseup run. Delete them if none is running: {', '.join(old)}", file=sys.stderr)
    results = []
    for place, (task, number) in enumerate(todo, 1):
        print(f"[{place}/{len(todo)}] {task['title']}, run {number}", file=sys.stderr, flush=True)
        done = runner.one_run(taken, settings, task, folder / f"{task['name']}-{number}.jsonl", extra, copies)
        results.append(done | {"number": number})
        print(f"    done: {report.verdict(done['passed'])}, {done['why']}", file=sys.stderr, flush=True)
    return results


def tell(copies: list[Path]) -> None:
    names = runner.left_behind(copies)
    if names:
        print(f"Claude Code left {len(names)} folder(s) named after the deleted copies in {runner.projects()}. yeseup does not delete them, you can:", file=sys.stderr)
        print("\n".join(f"  {name}" for name in names), file=sys.stderr)


def save(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(text)


def command_look(args: argparse.Namespace) -> int:
    taken = snapshot.take(args.repo)
    found = look.look(taken.files)
    print(f"{len(found)} static obstacle(s) in commit {taken.commit[:12]}. Nothing was run.")
    for place, text in found:
        print(f"- {place}: {text}")
    for note in taken.notes:
        print(f"- note: {note}")
    return 0


def command_run(args: argparse.Namespace) -> int:
    settings = config.load(snapshot.top_folder(args.repo) / config.NAME)
    settings.runs = args.runs or settings.runs
    taken = snapshot.take(args.repo)
    for feature in settings.features:
        if not any(feature["contains"] in taken.text(name) for name in taken.files):
            raise Problem(f"No committed file contains {feature['contains']!r}, the text configured for: {feature['name']}")
    if settings.tests is None:
        taken.notes.append("The size of the test suite is not set (tests in [setup]), so a command that runs only a part of it counts as done.")
    tasks = runner.tasks(settings)
    if not args.run_code:
        print(consent(settings, len(tasks) * settings.runs))
        return 2
    if not settings.features:
        print(f"No [[feature]] in {config.NAME}, so the search task is left out.", file=sys.stderr)
    folder = args.out
    if folder.exists():
        raise Problem(f"{folder} exists. Choose another folder with --out, or move the old one away.")
    (folder / "before").mkdir(parents=True)
    save(folder / ".gitignore", "*\n")
    runs = measure(taken, settings, folder / "before", args.copies)
    result = {"version": 1, "commit": taken.commit, "config": asdict(settings), "notes": taken.notes, "tasks": tasks, "runs": runs}
    items = obstacles.collect(tasks, runs, taken.files, taken.absent)
    lines = obstacles.addition(items)
    save(folder / "results.json", json.dumps(result, ensure_ascii=False, indent=1))
    save(folder / "addition.md", lines)
    text = report.first(result, items, lines)
    save(folder / "report.md", text)
    print(text)
    print(f"Files: {folder / 'report.md'}, {folder / 'addition.md'}. addition.md is a draft: check every line against the evidence and edit it, then: yeseup again {folder}")
    return 0


def command_again(args: argparse.Namespace) -> int:
    folder = args.folder
    try:
        result = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        lines = (folder / "addition.md").read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise Problem(f"No finished measurement in {folder}: {error}") from None
    if not lines.strip():
        raise Problem(f"{folder / 'addition.md'} is empty, so there is nothing to compare. Write lines into it first.")
    settings = config.load(snapshot.top_folder(args.repo) / config.NAME)
    settings.runs = result["config"]["runs"]
    if asdict(settings) != result["config"]:
        raise Problem(f"{config.NAME} has changed since the first measurement. Run yeseup run again, otherwise the two sides differ in more than the lines.")
    taken = snapshot.take(args.repo, result["commit"])
    if not args.run_code:
        print(consent(settings, len(result["tasks"]) * settings.runs))
        return 2
    number = 1
    while (folder / f"after-{number}").exists():
        number += 1
    (folder / f"after-{number}").mkdir()
    save(folder / f"after-{number}" / "addition.md", lines)
    after = measure(taken, settings, folder / f"after-{number}", args.copies, lines)
    text = report.compare(result, after, obstacles.collect(result["tasks"], after, taken.files, taken.absent), settings.file)
    save(folder / f"after-{number}" / "results.json", json.dumps(after, ensure_ascii=False, indent=1))
    save(folder / f"after-{number}" / "compare.md", text)
    print(text)
    print(f"File: {folder / f'after-{number}' / 'compare.md'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="yeseup", description="Measure where an agent that has never seen this repository loses time.")
    parser.add_argument("--version", action="version", version=__version__)
    parts = parser.add_subparsers(required=True, metavar="COMMAND")
    both = argparse.ArgumentParser(add_help=False)
    both.add_argument("--repo", type=Path, default=Path("."), help="the git repository (default: this folder)")
    one = parts.add_parser("look", parents=[both], help="list static obstacles, without an agent")
    one.set_defaults(work=command_look)
    one = parts.add_parser("run", parents=[both], help="measure with new agents in temporary copies")
    one.add_argument("--run-code", action="store_true", help="agree that code of this repository is run")
    one.add_argument("--runs", type=int, choices=range(1, 21), metavar="N", help="runs per task, 1 to 20")
    one.add_argument("--out", type=Path, default=Path("yeseup-report"), help="new folder for the results (default: yeseup-report)")
    one.set_defaults(work=command_run)
    one = parts.add_parser("again", parents=[both], help="measure with the proposed lines and compare")
    one.add_argument("folder", type=Path, nargs="?", default=Path("yeseup-report"), help="results of yeseup run (default: yeseup-report)")
    one.add_argument("--run-code", action="store_true", help="agree that code of this repository is run")
    one.set_defaults(work=command_again)
    args = parser.parse_args(argv)
    args.copies = []  # every copy of this call, for the last message
    for name in ("SIGTERM", "SIGHUP"):  # closing the terminal must also end the agent and delete the copy
        number = getattr(signal, name, None)
        if number and threading.current_thread() is threading.main_thread() and signal.getsignal(number) == signal.SIG_DFL:
            signal.signal(number, signal.default_int_handler)
    try:
        return args.work(args)
    except Problem as problem:
        print(f"yeseup: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("yeseup: stopped", file=sys.stderr)
        return 130
    finally:
        tell(args.copies)
