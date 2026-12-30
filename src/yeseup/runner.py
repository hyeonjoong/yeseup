"""Give the copy to an agent, then check what it says."""

import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from yeseup import Problem
from yeseup.config import Config
from yeseup.snapshot import Snapshot, outside_git
from yeseup.transcript import Session, answers, ran, read, tidy

SECRET = re.compile(r"TOKEN|SECRET|PASSW|CREDENTIAL|API_?KEY|PRIVATE_KEY|ACCESS_KEY", re.I)
SUMMARIES = [  # one for each suite that the command runs, so they are added up; Jest also counts suites and snapshots as passed
    re.compile(p, re.M)
    for p in (r"^test result: ok\. (\d+) passed", r"^ *Tests:? .{0,80}?\b(\d{1,9}) passed\b", r"\b(\d{1,9}) passed\b.{0,200}? in \d", r"^Ran (\d+) tests? in\b")
]
PASSED = [re.compile(p, re.M) for p in (r"\b(\d+) passed\b", r"^(?:\S )?pass (\d+)$")]
DOCUMENTS = {".md", ".rst", ".txt", ""}
TAIL = """
Work only inside this folder. Do not ask questions, nobody will answer. If you are missing something, make the best assumption and go on.
End your last message with these lines, one item per line, plain text:
{answer}
ASSUMED: something you had to guess because the repository does not say it (repeat the line for each, or write none)
PERSON: a step that only a person can do, such as getting a key (repeat the line for each, or write none)"""
COMMAND_LINE = "TEST_COMMAND: the exact shell command, run from the top folder, that runs the whole test suite, exactly as you ran it with success"


def tasks(config: Config) -> list[dict[str, str]]:
    found = [
        {
            "name": "setup",
            "title": "set it up and run the tests",
            "prompt": "You have never seen this repository. Set it up and run its whole test suite. Do not change files that are already there." + TAIL.format(answer=COMMAND_LINE),
        }
    ]
    for number, feature in enumerate(config.features, 1):
        prompt = f"You have never seen this repository. Find the file where this is implemented: {feature['name']}. Do not change anything."
        found.append(
            {
                "name": f"find-{number}",
                "title": f"find: {feature['name']}",
                "prompt": prompt + TAIL.format(answer="FILE: the path of that one file, from the top folder"),
                "feature": feature["name"],
                "contains": feature["contains"],
            }
        )
    prompt = "You have never seen this repository. Make one harmless change of one line in one source file: add a short comment. Change nothing else."
    prompt += " Then prove with the test suite that everything still works."
    found.append({"name": "change", "title": "change one line and prove it works", "prompt": prompt + TAIL.format(answer=COMMAND_LINE)})
    return found


def agent_command(config: Config) -> list[str]:
    if config.command:
        return config.command
    fence = {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False, "failIfUnavailable": True, "network": {"allowedDomains": config.allow_domains}}
    settings = {"sandbox": fence, "disableAllHooks": True}  # hooks would run outside the sandbox
    return [
        *("claude", "-p", "--model", config.model, "--strict-mcp-config", "--tools", "Bash,Read,Edit,Write,Grep,Glob"),
        *("--allowedTools", "Bash"),  # the sandbox is the fence, so approval prompts would only disturb the measurement
        *("--setting-sources", "project", "--settings", json.dumps(settings), "--permission-mode", "acceptEdits"),
        *("--no-session-persistence", "--output-format", "stream-json", "--verbose"),
    ]


def environment(keep: list[str], agent: bool) -> dict[str, str]:
    """No secrets, and nothing of the Python environment that yeseup itself runs in."""
    env = {}
    for name, value in (outside_git(os.environ) | {name: os.environ[name] for name in keep if name in os.environ}).items():
        own = agent and name.startswith(("ANTHROPIC_", "CLAUDE_CODE_OAUTH"))
        if name in keep or own or not (SECRET.search(name) or name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")):
            env[name] = value
    if sys.prefix != sys.base_prefix:
        inside = Path(sys.prefix).resolve()
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if p and Path(p).resolve().parent != inside)
    if agent:
        env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"  # notes of one agent would lie outside the copy
    return env


def run(command: list[str] | str, folder: Path, env: dict[str, str], timeout: float, output: Path, stdin: str = "") -> tuple[int | None, float]:
    """Exit code (None when the time ran out) and seconds. Ends the whole process group."""
    if isinstance(command, list):
        program = shutil.which(command[0], path=env.get("PATH"))
        if not program:
            raise Problem(f"The program {command[0]} was not found.")
        command = [program, *command[1:]]
    started = time.monotonic()
    with output.open("wb") as out:
        child = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, shell=isinstance(command, str), start_new_session=os.name == "posix")
        try:
            print(f"    process {child.pid} in {folder.parent}", file=sys.stderr, flush=True)
            child.communicate(stdin.encode("utf-8"), timeout=timeout)
            code = child.returncode
            if os.name == "posix":
                end(os.killpg, child.pid)  # what it left running in its own group
        except BaseException as error:
            stop(child)
            if not isinstance(error, subprocess.TimeoutExpired):
                raise
            code = None
    return code, time.monotonic() - started


def end(kill: Callable[[int, int], None], number: int) -> None:
    try:
        kill(number, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # gone already
        pass


def descendants(pid: int) -> list[tuple[int, int]]:
    """Process and group numbers of everything started below pid. An agent gives its shells groups of their own."""
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = [tuple(map(int, line.split())) for line in listed.splitlines() if len(line.split()) == 3]
    found, wanted = [], {pid}
    while wanted:
        below = [(own, group) for own, parent, group in rows if parent in wanted]
        found += below
        wanted = {own for own, _ in below}
    return found


def stop(child: subprocess.Popen) -> None:
    if os.name == "posix":
        below = descendants(child.pid)
        end(os.killpg, child.pid)
        for own, group in below:
            end(os.killpg if own == group else os.kill, own)
    else:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)
    child.wait()


def fenced(command: str, folder: Path) -> list[str] | str:
    """On macOS the check runs without network and can write only in the copy and its own temporary folder."""
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").exists():
        return command
    profile = (
        "(version 1)(allow default)(deny network*)"
        '(allow network* (local ip "localhost:*"))(allow network* (remote ip "localhost:*"))(allow network* (remote unix-socket))'
        '(deny file-write*)(allow file-write* (subpath (param "COPY")) (subpath "/dev"))'
    )
    return ["/usr/bin/sandbox-exec", "-D", f"COPY={folder.resolve().parent}", "-p", profile, "/bin/sh", "-c", command]


def passed_tests(output: str) -> int | None:
    for pattern in SUMMARIES:
        numbers = pattern.findall(output[-200_000:])
        if numbers:
            return sum(map(int, numbers))
    for pattern in PASSED:
        numbers = pattern.findall(output[-200_000:])
        if numbers:
            return int(numbers[-1])
    return None


def check_tests(command: str, session: Session, folder: Path, config: Config) -> tuple[bool | None, str]:
    """Run the reported command again in the copy. Only a command that the agent really ran is accepted.

    A step may hold several commands and fail because of another one, so whether the step failed says nothing here.
    """
    if not any(ran(command, step.what) for step in session.steps if step.tool == "Bash"):
        return None, "the agent never ran the test command that it reported, so it was not run here either"
    env = environment(config.keep_env, agent=False)
    place = folder.parent / "tmp"
    place.mkdir(exist_ok=True)
    env.update({"TMPDIR": str(place), "TEMP": str(place), "TMP": str(place)})
    output = folder.parent / "check.txt"
    code, _ = run(fenced(command, folder), folder, env, config.timeout, output)
    count = passed_tests(output.read_text(encoding="utf-8", errors="replace"))
    if code is None:
        return False, "the reported test command did not finish in time when run again"
    if code:
        return False, f"the reported test command ended with exit code {code} when run again"
    if config.tests is not None and count is not None and count < config.tests:
        return False, f"the reported test command ran {count} of {config.tests} tests"
    if count == 0:
        return False, "the reported test command ran no tests"
    if count is None:
        return None, "the reported test command ended without an error, but the number of tests could not be read"
    return True, f"{count} tests ran again in the copy and passed"


def changes(before: dict[str, bytes], folder: Path) -> dict[str, tuple[int, int]]:
    """Added and removed lines for every file that was there at the start. Read from the files, not from git."""
    found = {}
    for name, old in before.items():
        path = folder / name
        new = path.read_bytes() if path.is_file() else b""
        if new != old or not path.is_file():
            lines = list(difflib.unified_diff(old.decode("utf-8", "replace").splitlines(), new.decode("utf-8", "replace").splitlines(), lineterm="", n=0))[2:]
            found[name] = (sum(x.startswith("+") for x in lines), sum(x.startswith("-") for x in lines))
    return found


def check(task: dict[str, str], session: Session, before: dict[str, bytes], folder: Path, config: Config) -> dict[str, Any]:
    """The verdict comes from the copy. True, False, or None when it cannot be decided."""
    changed = changes(before, folder)
    if task["name"].startswith("find"):
        given = (answers(session.says, "FILE") or [""])[-1].removeprefix("./").replace("\\", "/")
        if changed:
            return {"passed": False, "why": "files were changed although only a search was asked for", "answer": given}
        if given not in before:
            return {"passed": False, "why": f"the named file does not exist: {given}" if given else "no file was named", "answer": given}
        right = task["contains"] in before[given].decode("utf-8", "replace")
        return {"passed": right, "why": f"{given} {'contains' if right else 'does not contain'} the configured text", "answer": given}
    command = tidy((answers(session.says, "TEST_COMMAND") or [""])[-1])
    if task["name"] == "setup" and changed:
        return {"passed": False, "why": f"files were changed to get there: {', '.join(sorted(changed)[:5])}", "answer": command}
    if task["name"] == "change":
        if len(changed) != 1:
            return {"passed": False, "why": f"{len(changed)} files were changed instead of 1", "answer": command}
        [(name, (added, removed))] = changed.items()
        if added != 1 or removed > 1 or Path(name).suffix in DOCUMENTS:
            return {"passed": False, "why": f"the change is not one line in a source file: {name}, {added} added, {removed} removed", "answer": command}
        edits = [step.number for step in session.steps if step.tool in ("Edit", "Write") and not step.failed]
        if command and edits and not any(ran(command, step.what) and step.number > edits[-1] for step in session.steps):
            return {"passed": False, "why": "the agent did not run the reported test command after the change", "answer": command}
    if not command:
        return {"passed": False, "why": "no test command was reported", "answer": ""}
    passed, why = check_tests(command, session, folder, config)
    return {"passed": passed, "why": why, "answer": command}


def remove(folder: Path) -> None:
    def retry(function: Any, path: str, _: Any) -> None:
        try:  # git writes read-only files, which Windows does not delete; elsewhere a read-only folder is in the way
            os.chmod(os.path.dirname(path), 0o700)
            if not os.path.islink(path):  # chmod would change the file that the link points to
                os.chmod(path, 0o700)
            function(path)
        except OSError:
            pass

    main = threading.current_thread() is threading.main_thread()
    before = signal.signal(signal.SIGINT, signal.SIG_IGN) if main else None  # a second Ctrl-C must not leave half a copy
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(folder, onexc=retry)
        else:
            shutil.rmtree(folder, onerror=retry)
    finally:
        if main:
            signal.signal(signal.SIGINT, before)
    if folder.exists():
        print(f"yeseup: could not delete all of {folder}", file=sys.stderr)


def projects() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def left_behind(copies: list[Path]) -> list[str]:
    """Folders that Claude Code named after the copies. It writes every character but letters and digits as a hyphen."""
    names = [re.sub(r"[^A-Za-z0-9]", "-", str(copy)) for copy in copies]
    try:
        return sorted(path.name for path in projects().iterdir() if any(path.name == name or path.name.startswith(name + "-") for name in names))
    except OSError:
        return []


def one_run(snapshot: Snapshot, config: Config, task: dict[str, str], transcript: Path, addition: str = "", copies: list[Path] | None = None) -> dict[str, Any]:
    """One task, one new copy, one new agent. Returns what the report needs, as plain data."""
    place = Path(tempfile.mkdtemp(prefix="yeseup-")).resolve()
    try:
        folder = place / "repo"
        folder.mkdir()
        if copies is not None:
            copies.append(folder)
        before = snapshot.write(folder, addition, config.file)
        env = environment(config.keep_env, agent=True) | {"CLAUDE_CODE_TMPDIR": str(place / "t")}  # its own files are deleted with the copy
        (place / "t").mkdir()
        code, seconds = run(agent_command(config), folder, env, config.timeout, transcript, task["prompt"])
        session = read(transcript.read_text(encoding="utf-8", errors="replace"), str(folder))
        if not any(name.startswith(".claude/") for name in before):
            for step in session.steps:  # the sandbox of Claude Code leaves this folder in the copy
                step.fenced = step.fenced or (step.failed and ".claude" in (step.error or step.what))
        if code is None:
            session.problem = f"stopped after {config.timeout} seconds"
        elif not session.steps and not session.says:
            tail = transcript.read_text(encoding="utf-8", errors="replace").strip()[-300:]
            raise Problem(f"The agent gave no readable transcript (exit code {code}). It must print Claude Code stream-json. Last output: {tail or 'nothing'}")
        verdict = {"passed": False, "why": session.problem, "answer": ""} if session.problem else check(task, session, before, folder, config)
        steps = [
            {name: getattr(s, name) for name in ("number", "tool", "what", "purpose", "failed", "fenced", "empty")} | {"error": s.error if s.failed else "", "seconds": round(s.seconds, 2)}
            for s in session.steps
        ]
        return {
            "task": task["name"],
            **verdict,
            "turns": session.turns,
            "seconds": round(session.seconds if session.seconds is not None else seconds, 1),
            "cost": session.cost,
            "steps": steps,
            "assumed": answers(session.says, "ASSUMED"),
            "person": answers(session.says, "PERSON"),
        }
    finally:
        remove(place)
