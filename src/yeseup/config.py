"""Read yeseup.toml."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from yeseup import Problem

NAME = "yeseup.toml"


@dataclass
class Config:
    command: list[str] = field(default_factory=list)  # empty: the built-in claude command
    model: str = "haiku"
    allow_domains: list[str] = field(default_factory=list)
    keep_env: list[str] = field(default_factory=list)
    file: str = "CLAUDE.md"  # where the addition goes when measuring again
    runs: int = 2
    timeout: int = 300
    tests: int | None = None  # how many tests the whole suite has
    features: list[dict[str, str]] = field(default_factory=list)


KNOWN = {"agent": {"command": list, "model": str, "allow_domains": list, "keep_env": list, "file": str}, "run": {"runs": int, "timeout": int}, "setup": {"tests": int}}


def load(path: Path) -> Config:
    config = Config()
    if not path.exists():
        return config
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise Problem(f"{path.name} cannot be read: {error}") from None
    for section, values in data.items():
        if section == "feature":
            continue
        if section not in KNOWN or not isinstance(values, dict):
            raise Problem(f"{path.name}: unknown section [{section}]. Known: [agent], [run], [setup], [[feature]].")
        for key, value in values.items():
            kind = KNOWN[section].get(key)
            if kind is None:
                raise Problem(f"{path.name}: unknown key {key} in [{section}]. Known: {', '.join(KNOWN[section])}.")
            if type(value) is not kind or (kind is list and not all(isinstance(item, str) for item in value)):
                raise Problem(f"{path.name}: {key} in [{section}] must be {'a list of strings' if kind is list else 'a whole number' if kind is int else 'text'}.")
            if kind is int and value < 1:
                raise Problem(f"{path.name}: {key} in [{section}] must be 1 or more.")
            setattr(config, key, value)
    if Path(config.file).name != config.file:
        raise Problem(f"{path.name}: file in [agent] must be a plain file name such as AGENTS.md.")
    features = data.get("feature", [])
    if not isinstance(features, list):
        raise Problem(f"{path.name}: write features as [[feature]] with double brackets.")
    for item in features:
        if set(item) != {"name", "contains"} or not all(isinstance(v, str) and v.strip() for v in item.values()):
            raise Problem(f"{path.name}: every [[feature]] needs name and contains, both text.")
    config.features = features
    return config
