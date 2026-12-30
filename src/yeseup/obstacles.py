"""Group what went wrong, count its cost, and draft the line that would have prevented it."""

import re
from typing import Any

from yeseup.transcript import tidy

MISSING = re.compile(r"command not found|No rule to make target|No such file|does not exist|Could not open requirements file")
GUIDES = ("readme", "claude.md", "agents.md", "contributing")


def one_line(text: str, longest: int = 160) -> str:
    text = " ".join(text.replace("`", "'").split())
    return text if len(text) <= longest else text[: longest - 3] + "..."


def collect(tasks: list[dict[str, str]], runs: list[dict[str, Any]], files: dict[str, bytes], absent: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Every step is counted once at most, so the costs can be added up."""
    by_name = {task["name"]: task for task in tasks}
    guides = "\n".join(text.decode("utf-8", "replace") for name, text in files.items() if name.lower().startswith(GUIDES))
    checked = [run["answer"] for run in runs if run["task"] in ("setup", "change") and run["passed"] and not re.search(r"[`\n]", run["answer"])]
    best = max(checked, key=lambda command: (checked.count(command), -len(command))) if checked else ""

    def there(path: str) -> bool:
        """Committed, as a file or a folder, also when it is missing in the copy."""
        path = path.removeprefix("./").rstrip("/")
        return path in ("", ".") or any(name == path or name.startswith(path + "/") for name in files | dict.fromkeys(absent)) or any(path.startswith(name + "/") for name in absent)

    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(kind: str, title: str, run: dict[str, Any], step: dict[str, Any] | None, line: str = "", worked: str = "") -> None:
        item = found.setdefault((kind, title), {"kind": kind, "title": title, "steps": 0, "seconds": 0.0, "runs": [], "evidence": [], "line": "", "worked": ""})
        label = f"{run['task']} run {run['number']}"
        if label not in item["runs"]:
            item["runs"].append(label)
        if step:
            item["steps"] += 1
            item["seconds"] += step["seconds"]
            item["evidence"].append(f"{label}, step {step['number']}: {one_line(step['what'])}" + (f" ({one_line(step['error'])})" if step["error"] else ""))
        item["line"] = item["line"] or line
        item["worked"] = item["worked"] or worked

    for run in runs:
        task = by_name[run["task"]]
        places = [name for name, text in files.items() if "contains" in task and task["contains"] in text.decode("utf-8", "replace")]
        arrived = next((n for n, step in enumerate(run["steps"]) if step["tool"] in ("Read", "Bash") and any(name in step["what"] for name in places)), len(run["steps"]))
        for index, step in enumerate(run["steps"]):
            what, purpose = one_line(tidy(step["what"])), step["purpose"]
            if step["fenced"]:
                add("fence", f"stopped by the sandbox of this measurement: {what}", run, step)
            elif step["failed"]:
                later = [s for s in run["steps"][index + 1 :] if s["purpose"] == purpose and not s["failed"]]
                worked = one_line(tidy(later[0]["what"])) if later else ""
                line = ""
                if purpose == "test" and best:
                    line = f"Run the whole test suite with `{best}`."
                elif step["tool"] == "Read":
                    line = f"There is no `{what}`, although the documents name it." if what in guides and not there(what) else ""
                elif MISSING.search(step["error"]) and tidy(step["what"]) in guides and not any(tidy(s["what"]) == tidy(step["what"]) for s in later):
                    line = f"`{what}` does not work here ({MISSING.search(step['error'])[0]})."  # not the whole message: a repository can print anything
                unread = f"{'could not be read' if there(what) else 'file is not there'}: {what}"
                title = unread if step["tool"] == "Read" else one_line(re.sub(r" in [\d.]+s\b", "", step["error"])) or f"{what} (no clear message)"
                add("failed", "the tests failed or did not start" if purpose == "test" else title, run, step, line, worked)
            elif step["empty"]:
                add("vain", f"search without a result: {what}", run, step)
            elif "feature" in task and step["tool"] == "Read" and index < arrived and not what.lower().startswith(GUIDES):
                line = f"{task['feature'][:1].upper()}{task['feature'][1:]}: see `{one_line(places[0])}`." if len(places) == 1 and places[0] not in guides else ""
                add("vain", f"opened other files first, looking for: {task['feature']}", run, step, line)
            elif step["purpose"] == "probe":
                add("guess", "had to find out which tools or versions there are", run, step)
        for text in run["assumed"]:
            add("assumed", one_line(text, 300), run, None)
        for text in run["person"]:
            add("person", one_line(text, 300), run, None)
    return sorted(found.values(), key=lambda item: (-item["seconds"], -item["steps"], item["title"]))


def addition(items: list[dict[str, Any]]) -> str:
    """Lines for AGENTS.md or CLAUDE.md, the costliest first, each once."""
    lines = list(dict.fromkeys(item["line"] for item in items if item["line"]))
    return "## Before you start\n\n" + "\n".join(f"- {line}" for line in lines) + "\n" if lines else ""
