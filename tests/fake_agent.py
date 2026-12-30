"""Plays Claude Code: reads the task on stdin, prints stream-json with fixed times. Used by the tests only."""

import json
import os
import pathlib
import sys

task = sys.stdin.read()
test = f'"{sys.executable}" -m unittest discover -s tests -t .'
helped = pathlib.Path("CLAUDE.md").exists()
clock = 0


def show(kind, seconds, content, **more):
    global clock
    clock += seconds
    print(json.dumps({"type": kind, "timestamp": f"2026-01-01T00:00:{clock:02d}Z", "message": {"id": f"m{clock}", "content": content}, **more}))


def step(name, given, output, failed=False, takes=2):
    show("assistant", 1, [{"type": "tool_use", "id": f"t{clock}", "name": name, "input": given}])
    used = f"t{clock - 1}"
    show("user", takes - 1, [{"type": "tool_result", "tool_use_id": used, "content": output, "is_error": failed}])


here = os.getcwd()
if "Set it up" in task:
    if not helped:
        step("Bash", {"command": "make setup"}, "Exit code 2\nmake: *** No rule to make target 'setup'.  Stop.", True, 3)
        step("Bash", {"command": "pytest | tail -5"}, "(eval):1: command not found: pytest", False, 4)
    step("Bash", {"command": test}, "Ran 2 tests in 0.001s\n\nOK")
    says = f"Done.\nTEST_COMMAND: `{test}`\nASSUMED: Python 3.11 is enough\nPERSON: none"
elif "Find the file" in task:
    step("Read", {"file_path": f"{here}/README.md"}, "text")
    if not helped:
        step("Read", {"file_path": f"{here}/shop/coupons.py"}, "text", False, 5)
    step("Read", {"file_path": f"{here}/shop/sizes.py"}, "text")
    says = "FILE: ./shop/sizes.py\nASSUMED: none"
else:
    path = pathlib.Path("shop/sizes.py")
    path.write_text("# sizes of an order\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    step("Edit", {"file_path": f"{here}/shop/sizes.py"}, "ok")
    step("Bash", {"command": test}, "Ran 2 tests in 0.001s\n\nOK")
    says = f"TEST_COMMAND: {test}"
show("assistant", 1, [{"type": "text", "text": says}])
print(json.dumps({"type": "result", "subtype": "success", "num_turns": clock, "duration_ms": clock * 1000, "total_cost_usd": 0.01}))
