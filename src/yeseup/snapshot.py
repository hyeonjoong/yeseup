"""A fresh copy of the committed state."""

import io
import os
import subprocess
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from yeseup import Problem
from yeseup.config import NAME

AGENT_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")  # they can hold hooks and open the sandbox
KEPT = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_EXEC_PATH")


def outside_git(env: Mapping[str, str]) -> dict[str, str]:
    """Without GIT_DIR and the like. Inside a git hook they point at the repository of the user."""
    return {name: value for name, value in env.items() if not name.startswith("GIT_") or name in KEPT}


def quiet(folder: Path) -> dict[str, str]:
    """An environment in which git starts no program that the configuration of a repository names, and writes no index on the side."""
    env = outside_git(os.environ) | {"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"}
    named = subprocess.run(["git", "-C", str(folder), "config", "-z", "--name-only", "--get-regexp", r"^filter\."], capture_output=True, timeout=120, env=env).stdout
    settings = [("core.fsmonitor", "false"), ("core.hooksPath", os.devnull)]
    for driver in sorted({name.rsplit(".", 1)[0] for name in named.decode("utf-8", "replace").split("\0") if name}):
        settings += [(f"{driver}.clean", ""), (f"{driver}.smudge", ""), (f"{driver}.process", ""), (f"{driver}.required", "false")]
    for number, (name, value) in enumerate(settings):
        env |= {f"GIT_CONFIG_KEY_{number}": name, f"GIT_CONFIG_VALUE_{number}": value}
    return env | {"GIT_CONFIG_COUNT": str(len(settings))}


def git(folder: Path, *words: str) -> bytes:
    try:
        done = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, timeout=120, env=quiet(folder))
    except FileNotFoundError:
        raise Problem("git was not found.") from None
    if done.returncode:
        raise Problem(f"git {words[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return done.stdout


@dataclass
class Snapshot:
    commit: str
    files: dict[str, bytes]  # what the copy starts with, by path
    notes: list[str]
    archive: bytes
    absent: frozenset[str] = frozenset()  # committed, but not in the copy; submodules by their folder

    def text(self, path: str) -> str:
        return self.files[path].decode("utf-8", "replace")

    def write(self, folder: Path, addition: str = "", file: str = "CLAUDE.md") -> dict[str, bytes]:
        """Unpack into an empty folder, add the proposed lines, and start a git history with no remote."""
        with tarfile.open(fileobj=io.BytesIO(self.archive)) as tar:
            try:
                tar.extractall(folder, filter="data")
            except tarfile.FilterError as error:
                raise Problem(f"The repository holds an entry that cannot be unpacked safely: {error}") from None
        (folder / NAME).unlink(missing_ok=True)  # it holds the answers
        files = dict(self.files)
        for name in AGENT_SETTINGS:
            path = folder / name
            if path.exists() or path.is_symlink():
                real = (path.parent.resolve() / path.name).relative_to(folder.resolve()).as_posix()
                path.unlink()
                files = {name: text for name, text in files.items() if name.lower() != real.lower()}
        if addition.strip():
            target = folder / file
            if target.is_symlink():
                raise Problem(f"{file} is a symbolic link. Set another file in [agent] of {NAME}.")
            if target.exists():  # on macOS and Windows Claude.md and CLAUDE.md are one file
                file = next((name for name in files if name.lower() == file.lower()), file)
            old = files.get(file, b"")
            files[file] = (old.rstrip() + b"\n\n" if old.strip() else b"") + addition.strip().encode("utf-8") + b"\n"
            target.write_bytes(files[file])
        git(folder, "init", "-q", "-b", "main", "--template=")
        git(folder, "add", "-A", "-f")
        git(folder, "-c", "user.name=yeseup", "-c", "user.email=yeseup@localhost", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Start")
        return files


def top_folder(repo: Path) -> Path:
    return Path(git(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip())


def take(repo: Path, commit: str = "HEAD") -> Snapshot:
    top = top_folder(repo)
    try:
        sha = git(top, "rev-parse", "--verify", f"{commit}^{{commit}}").decode().strip()
    except Problem:
        raise Problem("This repository has no commit yet. Only committed files are measured." if commit == "HEAD" else f"Commit {commit} is no longer in this repository.") from None
    archive = git(top, "archive", "--format=tar", sha)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            if member.isfile() and member.name != NAME:
                files[member.name] = tar.extractfile(member).read()
    notes = []
    waiting = [line for line in git(top, "status", "--porcelain", "-z", "--ignore-submodules=dirty").split(b"\0") if line and not line.endswith(b" " + NAME.encode())]
    if waiting:
        notes.append(f"{len(waiting)} uncommitted change(s) are not in the copy, as for anyone who clones.")
    entries = [line for line in git(top, "ls-tree", "-r", "-z", sha).split(b"\0") if line]
    modules = {line.split(b"\t", 1)[1].decode("utf-8", "replace") for line in entries if line.startswith(b"160000")}
    if modules:
        notes.append(f"{len(modules)} submodule(s) are empty in the copy.")
    regular = {line.split(b"\t", 1)[1].decode("utf-8", "replace") for line in entries if line.startswith(b"100")}
    hidden = regular - set(files) - {NAME}
    if hidden:
        notes.append(f"{len(hidden)} committed file(s) are missing in the copy because .gitattributes marks them export-ignore.")
    if any(name.lower() in AGENT_SETTINGS for name in files):
        notes.append("The .claude/settings files are left out of the copy: they can start programs and open the sandbox.")
    pointers = sum(text.startswith(b"version https://git-lfs.github.com/spec/") for text in files.values())
    if pointers:
        notes.append(f"{pointers} file(s) are Git LFS pointers in the copy, not the real content.")
    return Snapshot(sha, files, notes, archive, frozenset(hidden | modules | {NAME}))
