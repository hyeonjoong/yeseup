"""Turn the stream-json output of an agent into steps."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

LONGEST = 20_000  # characters of one tool result that are looked at
TEST = re.compile(r"\b(?:pytest|unittest|tox|nox|jest|vitest|rspec)\b|\b(?:npm|yarn|pnpm|bun|make|go|cargo|mvn|gradle|node|just)(?: run)? (?:--)?test\b")
INSTALL = re.compile(r"\bpip3? install\b|\bmake (?:setup|install|deps)\b|\b(?:npm|pnpm|yarn|bun) (?:ci|install|i)\b|\buv (?:sync|pip|venv)\b|\bpoetry install\b|-m venv\b|\bbundle install\b")
PROBE = re.compile(r"(?:which|command -v|type) .+|[\w./-]+(?: -m \w+)? (?:--version|-V)(?: 2>&1)?")
PIPE = re.compile(r"(?:2>&1 ?)?\| ?(?:tail|head)(?: -n)?(?: ?-?\d+)?$|2>&1$")
ASIDE = re.compile(r"\b(?:which|command -v|type) [^;&|\n]*|(?<![\w./-])[\w./-]+(?: -m \w+)? --version\b")  # talks about a program without using it
HIDDEN = re.compile(
    r"command not found|No module named|NO TESTS RAN|no tests ran|Ran 0 tests|No rule to make target|Traceback \(most recent call last\)|Could not open requirements file|^FAILED", re.M
)
TELLING = re.compile(r"not found|No module named|Error\b|error:|No rule to make|No such file|does not exist|NO TESTS RAN|no tests ran|Ran 0 tests|FAILED|not permitted|denied")
FENCE = re.compile(r"<sandbox_violations>|blocked-by-allowlist|Operation not permitted|requires? approval|can't be checked before it runs|permission to use|haven't granted")


def tidy(command: str) -> str:
    """Without the parts that agents put around a command: cd to where they are, and cutting the output."""
    command = re.sub(r"^cd (?:\.|\"\.\"|'\.') && ", "", command.strip())
    return PIPE.sub("", command).rstrip()


def ran(command: str, what: str) -> bool:
    """Whether a step ran this command, alone or between others. More or less output (-v, -q) is no difference, pytest --version is one."""
    start, end = r"(?:^|[;&|\n({]|\b(?:do|then|else|time)[ \n])[ \t]*", r"(?: -(?:v+|q+|-verbose|-quiet)\b)*[ \t]*(?:$|[;&|\n)}<>]|\d>)"
    return bool(command) and re.search(start + re.escape(command) + end, what) is not None


def probing(command: str) -> bool:
    """Only asks which tools or versions there are. A command that also does something else does not count."""
    parts = [part.strip() for part in re.split(r"&&|\|\||[;\n]", command) if part.strip()]
    asks = [part for part in parts if not part.startswith("echo ")]
    return bool(asks) and all(PROBE.fullmatch(tidy(part)) for part in asks)


@dataclass
class Step:
    number: int
    tool: str
    what: str  # the command, path or pattern
    start: float
    output: str = ""
    failed: bool = False
    fenced: bool = False  # stopped by the measurement, not by the repository
    empty: bool = False  # a search without a result
    seconds: float = 0.0

    @property
    def purpose(self) -> str:
        if self.tool != "Bash":
            return self.tool.lower()
        used = ASIDE.sub("", self.what)
        return "test" if TEST.search(used) else "install" if INSTALL.search(used) else "probe" if probing(self.what) else "run"

    @property
    def error(self) -> str:
        lines = [line.strip() for line in self.output.splitlines() if line.strip() and not line.startswith(("Exit code", "<"))]
        telling = [line for line in lines if TELLING.search(line[:400])]
        cause = [line for line in telling if not line.startswith("FAILED")]  # that line only repeats that something failed
        return (cause or telling or [""])[-1].strip("= ")[:200]


@dataclass
class Session:
    steps: list[Step] = field(default_factory=list)
    says: str = ""  # the last message
    turns: int | None = None
    seconds: float | None = None
    cost: float | None = None
    problem: str = ""  # the agent itself did not work


def passed_with_a_log(step: Step) -> bool:
    """Tests that passed can print a traceback that they expect. With several commands in one step it stays unclear whose it is."""
    alone = not re.search(r"[;&|\n]", tidy(step.what))
    others = [found for found in HIDDEN.findall(step.output) if not found.startswith("Traceback")]
    last = next((line for line in reversed(step.output.splitlines()) if line.strip()), "")
    return alone and not others and re.search(r"^OK\b|\b\d{1,9} passed\b", last) is not None and not re.search(r"\d (?:failed|error)", last)


def _time(event: dict[str, Any]) -> float | None:
    try:
        return datetime.fromisoformat(event["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _plain(content: Any) -> str:
    if isinstance(content, list):
        content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content or "")


def read(text: str, folder: str = "") -> Session:
    """folder is the copy; it is written as . in everything a person sees."""
    session, open_steps, groups = Session(), {}, []
    now, last_message, seen_result = 0.0, None, False

    def tidy(value: Any) -> str:
        value = str(value or "")
        return value.replace(folder + "/", "").replace(folder + "\\", "").replace(folder, ".") if folder else value

    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("parent_tool_use_id"):
            continue
        now = _time(event) or now
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), list) else []
        content = [part for part in content if isinstance(part, dict)]
        if event.get("type") == "assistant":
            for part in content:
                if part.get("type") == "text":
                    session.says = tidy(part.get("text"))
                elif part.get("type") == "tool_use":
                    given = part.get("input") if isinstance(part.get("input"), dict) else {}
                    what = given.get("command") or given.get("file_path") or given.get("pattern") or given.get("path") or ""
                    step = Step(len(session.steps) + 1, str(part.get("name")), tidy(what)[:2000], now)
                    session.steps.append(step)
                    open_steps[part.get("id")] = step
                    if message.get("id") is None or message.get("id") != last_message:
                        groups.append([])
                    groups[-1].append(step)
                    last_message = message.get("id")
        elif event.get("type") == "user":
            for part in content:
                step = open_steps.get(part.get("tool_use_id")) if part.get("type") == "tool_result" else None
                if step is None:
                    continue
                full = _plain(part.get("content"))
                step.output = tidy(full if len(full) <= LONGEST else full[: LONGEST // 2] + "\n" + full[-LONGEST // 2 :])
                step.failed = bool(part.get("is_error"))
                if step.tool == "Bash" and not step.failed:
                    found = HIDDEN.search(step.output)
                    step.failed = bool(found) and (step.purpose in ("test", "install") or found[0] == "command not found")
                    if step.failed and passed_with_a_log(step):
                        step.failed = False
                step.fenced = step.failed and bool(FENCE.search(step.output))
                step.empty = step.tool in ("Grep", "Glob") and step.output.strip().lower().startswith(("no files found", "no matches found", "found 0"))
        elif event.get("type") == "result":
            seen_result = True
            session.turns, session.cost = event.get("num_turns"), event.get("total_cost_usd")
            if isinstance(event.get("duration_ms"), (int, float)):
                session.seconds = event["duration_ms"] / 1000
            if event.get("is_error") or event.get("subtype") not in (None, "success"):
                session.problem = str(event.get("result") or event.get("subtype"))[:300]
    # A step costs the time until the next message with steps; steps sent together share it.
    ends = [group[0].start for group in groups[1:]] + [now]
    for group, end in zip(groups, ends, strict=False):  # without any step there is one end and no group
        for step in group:
            step.seconds = max(0.0, end - group[0].start) / len(group)
    if not seen_result and not session.problem:
        session.problem = "the agent stopped before it finished"
    return session


def answers(says: str, label: str) -> list[str]:
    """Lines such as 'TEST_COMMAND: make test' at the end of the last message."""
    found = []
    for line in says.splitlines():
        line = line.strip().strip("*").lstrip("- ").strip()
        if line.startswith(label + ":"):
            value = line[len(label) + 1 :].strip().strip("*").strip()
            if value.count("`") == 2 and value[0] == value[-1] == "`":
                value = value.strip("`").strip()
            if value and value.lower().rstrip(".") not in ("none", "n/a", "nothing", "-"):
                found.append(value[:500])
    return found
