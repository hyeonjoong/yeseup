"""The texts a person reads."""

from typing import Any

HEADS = {
    "failed": "failed",
    "vain": "looked in vain",
    "guess": "tools",
    "fence": "caused by this measurement",
}


def verdict(value: bool | None) -> str:
    return {True: "yes", False: "no", None: "unclear"}[value]


def number(value: float | int | None, form: str = "{:.0f}") -> str:
    return "?" if value is None else form.format(value)


def failures(run: dict[str, Any]) -> int:
    return sum(step["failed"] and not step["fenced"] for step in run["steps"])


COLUMNS = (
    ("done", lambda run: verdict(run["passed"])),
    ("steps", lambda run: str(len(run["steps"]))),
    ("failed steps", lambda run: str(failures(run))),
    ("turns", lambda run: number(run["turns"])),
    ("seconds", lambda run: number(run["seconds"])),
    ("USD", lambda run: number(run["cost"], "{:.3f}")),
)


def table(tasks: list[dict[str, str]], sides: dict[str, list[dict[str, Any]]]) -> list[str]:
    """One line per task (and side). A cell lists every run, so nobody mistakes an average of two for a result."""
    several = len(sides) > 1
    lines = ["| task | " + ("side | " if several else "") + " | ".join(name for name, _ in COLUMNS) + " |", "|---|" + ("---|" if several else "") + "---|" * len(COLUMNS)]
    for task in tasks:
        for side, runs in sides.items():
            own = [run for run in runs if run["task"] == task["name"]]
            lines.append(f"| {task['title'].replace('|', '/')} | " + (f"{side} | " if several else "") + " | ".join(", ".join(cell(run) for run in own) for _, cell in COLUMNS) + " |")
    return lines


def total(runs: list[dict[str, Any]]) -> str:
    costs = [run["cost"] for run in runs if run["cost"] is not None]
    text = f"{len(runs)} runs, {sum(run['passed'] is True for run in runs)} done, {sum(failures(run) for run in runs)} failed step(s), {sum(run['seconds'] for run in runs):.0f} seconds"
    return text + (f", {sum(costs):.3f} USD" if len(costs) == len(runs) else ", cost not reported for every run")


def checks(runs: list[dict[str, Any]]) -> list[str]:
    return [f"- {run['task']} run {run['number']}: {verdict(run['passed'])}, {run['why']}" for run in runs]


def obstacles(items: list[dict[str, Any]]) -> list[str]:
    lines = []
    costly = [item for item in items if item["kind"] in HEADS]
    if not costly:
        lines += ["No failed step, search in vain or question about tools was found.", ""]
    for place, item in enumerate(costly, 1):
        lines += [f"{place}. {HEADS[item['kind']]}: {item['title']}", f"   - cost: {item['steps']} step(s), {item['seconds']:.1f} seconds, seen in {len(item['runs'])} run(s)"]
        lines += [f"   - evidence: {text}" for text in item["evidence"][:3]]
        if len(item["evidence"]) > 3:
            lines.append(f"   - and {len(item['evidence']) - 3} more")
        if item["worked"]:
            lines.append(f"   - what worked next: `{item['worked']}`")
        if item["kind"] == "fence":
            lines.append("   - line: none, the sandbox stopped this and not the repository")
        else:
            lines.append(f"   - line: {item['line'] or 'none proposed, a person has to decide'}")
        lines.append("")
    for kind, title in (("assumed", "Said by the agent: it had to assume"), ("person", "Said by the agent: only a person can do")):
        own = [item for item in items if item["kind"] == kind]
        if own:
            lines += [f"## {title}", "", *(f"- {item['title']} ({', '.join(item['runs'])})" for item in own), ""]
    return lines


def first(result: dict[str, Any], items: list[dict[str, Any]], lines: str) -> str:
    out = ["# First day of a new agent", "", f"Commit {result['commit'][:12]}, {total(result['runs'])}. Each run had a new copy and a new agent.", ""]
    out += [f"- {note}" for note in result["notes"]] + ([""] if result["notes"] else [])
    out += [*table(result["tasks"], {"": result["runs"]}), "", "Done is decided by checks in the copy, not by what the agent said:", "", *checks(result["runs"]), ""]
    out += ["## Obstacles, the costliest first", "", *obstacles(items)]
    out += ["## Proposed lines", ""]
    if lines:
        out += ["A draft for you to check, not a result. The evidence for each line is above. The words come from the repository and from a model,"]
        out += ["so a line can be wrong, true only on this computer, or planted by someone who can write to the repository.", ""]
    out += [lines.strip().replace("## ", "### ") if lines else "None. Nothing that went wrong led to a line that could be checked.", ""]
    return "\n".join(out)


def compare(result: dict[str, Any], after: list[dict[str, Any]], items: list[dict[str, Any]], file: str) -> str:
    runs = max(run["number"] for run in after)
    out = ["# Before and after the proposed lines", "", f"Commit {result['commit'][:12]}. The lines were added to {file} in the copies only.", ""]
    out += [*table(result["tasks"], {"before": result["runs"], "after": after}), "", f"- before: {total(result['runs'])}", f"- after: {total(after)}", ""]
    out += [f"This is {runs} run(s) per task and side. Agents differ from run to run, so a difference between so few runs proves little.", ""]
    out += ["The lines were drawn from these same tasks: a gain shows that they are read and help here, not that other work gets easier.", ""]
    out += ["Checks after:", "", *checks(after), "", "## What still went wrong", "", *obstacles(items)]
    return "\n".join(out)
