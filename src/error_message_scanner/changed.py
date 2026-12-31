"""Tells which files are not as they were at a Git commit.

Git itself only lists what the commit holds. `git diff` would run programs that
the settings of the scanned repository name, and nothing of the scanned code is
ever run.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

from .files import read_file, shown_name

MOST_SECONDS = 120
# These say which repository Git works on, and are set while one of its hooks runs.
OF_A_HOOK = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_NAMESPACE",
}
ENTRY = re.compile(rb"\d+ (blob|commit) ([0-9a-f]+)\t(.+)", re.DOTALL)
# Repositories inside each other that are looked into.
MOST_INSIDE = 10


class ChangedError(Exception):
    """The files of a commit could not be listed."""


def _program() -> str | None:
    """Git, from the folders of the PATH alone. Windows would look in the current folder first."""
    name = "git.exe" if os.name == "nt" else "git"
    for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
        program = os.path.join(folder, name)
        if os.path.isabs(folder) and os.path.isfile(program) and os.access(program, os.X_OK):
            return program
    return None


def _git(folder: Path, *arguments: str) -> bytes:
    program = _program()
    if program is None:
        raise ChangedError("--changed-since needs the program git, which is not installed or not in the PATH.")
    if Path(program).resolve().is_relative_to(folder):
        raise ChangedError("The program git that would be run is in the scanned folder, so it was not run.")
    settings = {name: value for name, value in os.environ.items() if name not in OF_A_HOOK}
    # A commit that is not here whole is not fetched, as that can run programs too.
    settings |= {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    command = [program, "--no-pager", "-c", "core.fsmonitor=false", "-C", str(folder), *arguments]
    try:
        done = subprocess.run(  # noqa: S603 - Git, with the arguments given here and no shell
            command, env=settings, stdin=subprocess.DEVNULL, capture_output=True, timeout=MOST_SECONDS, check=True,
        )
    except subprocess.CalledProcessError as error:
        why = error.stderr.decode("utf-8", "replace").strip().removeprefix("fatal: ")
        raise ChangedError(why or f"git ended with code {error.returncode}") from error
    except subprocess.TimeoutExpired as error:
        raise ChangedError(f"git took longer than {MOST_SECONDS} seconds") from error
    except OSError as error:
        raise ChangedError(f"git could not be started: {error.strerror}") from error
    return done.stdout


def files_at(folder: Path, commit: str) -> dict[str, str]:
    """The files of the folder at a commit, by their path as a report shows it, each with the name of its content."""
    if not commit or commit.startswith("-"):
        raise ChangedError(f"--changed-since needs a commit, a branch or a tag, and not {commit!r}.")
    try:
        inside = _git(folder, "rev-parse", "--is-inside-work-tree").strip()
    except ChangedError as error:
        raise ChangedError(f"--changed-since needs a folder that Git keeps track of: {error}.") from error
    if inside != b"true":
        raise ChangedError("--changed-since needs a folder that Git keeps track of.")
    try:
        name = _git(folder, "rev-parse", "--verify", "--end-of-options", commit + "^{commit}").decode().strip()
    except ChangedError as error:
        raise ChangedError(
            f"There is no commit, branch or tag called {commit!r} here. A build server often fetches only the last "
            "commit, and then has to be told to fetch the others."
        ) from error
    return _listed(folder, name, "", 0)


def _listed(folder: Path, commit: str, above: str, depth: int) -> dict[str, str]:
    files: dict[str, str] = {}
    for entry in _git(folder, "ls-tree", "-r", "-z", commit).split(b"\0"):
        found = ENTRY.fullmatch(entry)
        if found is None:
            continue
        kind, name, path = found[1], found[2].decode(), os.fsdecode(found[3])
        if kind == b"blob":
            files[shown_name(above + path)] = name
            continue
        # A repository inside this one has files of its own, when it was fetched.
        inside = folder / path
        if depth < MOST_INSIDE and (inside / ".git").exists() and not inside.is_symlink():
            files |= _listed(inside, name, f"{above}{path}/", depth + 1)
    return files


def is_changed(full: str, name: str | None, most: int) -> bool:
    """Whether a file has another content than the one Git gave this name. One that cannot be read counts as changed."""
    if name is None:
        return True
    try:
        content = read_file(full, most, links=False)
    except OSError:  # error-scan: ok the scan reads it as well and says why it could not
        return True
    # Git can write other line ends into the folder than it keeps.
    return all(_name_of(text, name) != name for text in (content, content.replace(b"\r\n", b"\n")))


def _name_of(content: bytes, like: str) -> str:
    # Git's own way to name a content. It protects nothing here.
    made = hashlib.sha256() if len(like) == 64 else hashlib.sha1(usedforsecurity=False)
    made.update(b"blob %d\0" % len(content) + content)
    return made.hexdigest()
