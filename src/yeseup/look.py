"""Static obstacles, without an agent and without running anything."""

import json
import re
import shlex
from pathlib import PurePosixPath

FENCES = ("sh", "bash", "shell", "console", "zsh", "")
TESTS = re.compile(r"(?:^|/)(?:tests?|checks?|spec|__tests__)/|(?:^|/)test_[^/]*$|[._](?:test|spec)\.[a-z]+$")
SERVICES = {
    "PostgreSQL": re.compile(r"postgres(?:ql)?://|\bpsycopg2?\b"),
    "MySQL": re.compile(r"mysql://|\bpymysql\b"),
    "Redis": re.compile(r"redis://|\bredis\.(?:Redis|from_url)\b"),
    "MongoDB": re.compile(r"mongodb(?:\+srv)?://|\bMongoClient\b"),
    "a server on localhost": re.compile(r"https?://(?:localhost|127\.0\.0\.1):\d"),
}
NEEDED = re.compile(r"os\.environ\[[\"'](\w{1,80})[\"']\]")
DECLARES = re.compile(r"^(?:pyproject\.toml|setup\.py|setup\.cfg|Pipfile|tox\.ini|noxfile\.py|environment\.ya?ml|[^/]*requirements[^/]*|requirements/.*)$")
LOCKS = {
    "package.json": ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb"),
    "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock", "pylock.toml", "requirements.txt", "requirements.lock"),
    "Gemfile": ("Gemfile.lock",),
    "Cargo.toml": ("Cargo.lock",),
    "go.mod": ("go.sum",),
}


def commands(markdown: str) -> list[tuple[int, str]]:
    """Commands in shell code blocks, with their line numbers."""
    found, language = [], None
    for number, line in enumerate(markdown.splitlines(), 1):
        text = line.strip()
        if text.startswith("```"):
            language = text[3:].strip().split(" ")[0].lower() if language is None else None
        elif language in FENCES and text and not text.startswith("#"):
            found.append((number, text.removeprefix("$ ")))
    return found


def broken(command: str, files: dict[str, str]) -> str:
    """Why this command cannot work with the committed files, or nothing."""
    try:
        words = shlex.split(command, comments=True)
    except ValueError:
        return ""
    while words and re.fullmatch(r"\w+=.*", words[0]):
        words = words[1:]
    if not words:
        return ""
    program, rest = words[0], words[1:]
    plain = [word for word in rest if not word.startswith("-")]
    if program == "make" and "-C" not in rest and "-f" not in rest:
        makefile = next((files[name] for name in ("GNUmakefile", "makefile", "Makefile") if name in files), None)
        if makefile is None:
            return "there is no Makefile"
        targets = [word for word in plain if "=" not in word]
        if "include " not in makefile and "%" not in makefile:
            for target in targets:
                if not re.search(rf"^[^\t#=\n]*(?<![\w-]){re.escape(target)}(?![\w-])[^=\n]*:", makefile, re.M):
                    return f"the Makefile has no target {target}"
    if program in ("npm", "pnpm", "yarn") and plain and (plain[0] == "run" or plain[0] == "test") and "--prefix" not in rest:
        script = "test" if plain[0] == "test" else (plain[1] if len(plain) > 1 else "")
        try:
            scripts = json.loads(files.get("package.json", "{}")).get("scripts", {})
        except (ValueError, AttributeError):
            return "package.json cannot be read"
        if script and script not in scripts:
            return f"package.json has no script {script}" if "package.json" in files else "there is no package.json"
    if "pip" in " ".join(words[:4]) and "install" in rest + [program]:
        for flag, name in zip(rest, rest[1:], strict=False):
            if flag in ("-r", "--requirement") and name.removeprefix("./") not in files:
                return f"there is no {name}"
    script = program if program.startswith("./") else plain[0] if program in ("python", "python3", "bash", "sh", "node") and rest and not rest[0].startswith("-") else ""
    clean = script.removeprefix("./")
    if clean and not PurePosixPath(clean).is_absolute() and ".." not in clean and "$" not in clean and "<" not in clean and re.search(r"\.\w+$", clean) and clean not in files:
        return f"there is no {clean}"
    return ""


def look(raw: dict[str, bytes]) -> list[tuple[str, str]]:
    """Pairs of place and obstacle."""
    files = {name: text.decode("utf-8", "replace") for name, text in raw.items() if len(text) < 1_000_000}
    found = []
    readme = next((name for name in files if name.lower() in ("readme.md", "readme", "readme.rst", "readme.txt")), None)
    guides = [name for name in files if name in ("AGENTS.md", "CLAUDE.md") or name == readme]
    tests = [name for name in files if TESTS.search(name)]
    told = []
    if readme is None:
        found.append((".", "there is no README"))
    for guide in guides:
        moved = False
        for number, line in commands(files[guide]):
            for part in re.split(r"&&|;", line):
                told.append(part)
                moved = moved or part.split()[:1] in (["cd"], ["git"])
                why = "" if moved else broken(part, files)  # after cd or git clone the folder is not known
                if why:
                    found.append((f"{guide}:{number}", f"`{part.strip()}` cannot work: {why}"))
    if tests and guides and not any(re.search(r"test|tox|nox|check|spec", part) for part in told):
        found.append((guides[0], "no command for running the tests in a shell block"))
    declared = "\n".join(text for name, text in files.items() if DECLARES.search(name))
    if any(re.search(r"\bpytest\b", part) for part in told) and "pytest" not in declared:
        found.append((guides[0], "pytest is used but no committed file declares it as a dependency"))
    for manifest, locks in LOCKS.items():
        if manifest in files and not any(lock in files for lock in locks):
            text = files[manifest]
            if manifest == "package.json" and "ependencies" not in text or manifest == "go.mod" and "require" not in text:
                continue
            if manifest == "pyproject.toml" and not re.search(r"^dependencies\s?=\s?\[\s*[\"']|^\[tool\.poetry\.dependencies\]", text, re.M):
                continue
            found.append((manifest, "dependencies without a lock file, so versions are a guess"))
    for service, pattern in SERVICES.items():
        places = [name for name in tests if pattern.search(files[name])]
        if places:
            found.append((places[0], f"tests seem to need {service}" + (f" ({len(places)} files)" if len(places) > 1 else "")))
    documents = "\n".join(text for name, text in files.items() if name in guides or PurePosixPath(name).name.startswith(".env"))
    for name, text in files.items():
        if name.endswith(".py"):
            for variable in dict.fromkeys(NEEDED.findall(text)):
                if variable not in documents:
                    found.append((name, f"stops without the environment variable {variable}, which no document names"))
    return found
