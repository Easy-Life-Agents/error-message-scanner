"""Records today's findings so that later runs show only new ones."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .files import read_file
from .model import Finding
from .output import clean

VERSION = 1
MAX_BYTES = 100_000_000


class BaselineError(Exception):
    """The baseline file cannot be used. The message is for the person running the scan."""


def write(path: Path, findings: list[Finding]) -> None:
    entries = [
        {"fingerprint": f.fingerprint, "rule": f.rule, "path": f.path, "function": f.function}
        for f in sorted(findings, key=lambda f: (f.path, f.line, f.rule))
    ]
    text = json.dumps({"version": VERSION, "findings": entries}, indent=1) + "\n"
    shown = clean(str(path))
    if path.is_symlink():
        # A link in the code being scanned could point at any file of the person running this.
        raise BaselineError(f"{shown} is a link, so nothing was written. Give the path of the file itself.")
    try:
        _replace(path, text)
    except OSError as error:
        raise BaselineError(f"Could not write the baseline {shown}: {error.strerror}.") from error


def _replace(path: Path, text: str) -> None:
    """Writes beside the old file and then takes its place, so it is never left half written."""
    descriptor, beside = tempfile.mkstemp(prefix=".baseline-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as opened:
            opened.write(text)
        # A new file gets the rights any other would, and not the private ones of a temporary file.
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(beside, path.stat().st_mode & 0o777 if path.exists() else 0o666 & ~mask)
        os.replace(beside, path)
    except BaseException:
        os.unlink(beside)
        raise


def read(path: Path) -> set[str]:
    shown = clean(str(path))
    try:
        data = json.loads(read_file(path, MAX_BYTES))
        if data["version"] != VERSION:
            version = clean(str(data["version"]), 40)
            raise BaselineError(f"The baseline {shown} has version {version}. Write it again.")
        return {entry["fingerprint"] for entry in data["findings"]}
    except OSError as error:
        raise BaselineError(f"Could not read the baseline {shown}: {error.strerror}.") from error
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise BaselineError(f"{shown} is not a baseline file. Write it again with --write-baseline.") from error
