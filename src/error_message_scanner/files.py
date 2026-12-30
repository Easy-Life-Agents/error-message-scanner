"""Opens files that somebody else may have put there to stop or fill the scan."""

from __future__ import annotations

import errno
import os
import re
import stat
from pathlib import Path
from typing import BinaryIO

# What a shell hands over for `--baseline <(git show main:errors.json)`.
HANDED_OVER = re.compile(r"/dev/(stdin|fd/\d+)|/proc/self/fd/\d+")


def read_file(path: str | Path, most: int) -> bytes:
    """The content of an ordinary file. A pipe or a device could be read forever, so those are refused."""
    if HANDED_OVER.fullmatch(str(path)):
        with open(path, "rb") as opened:
            return _read(opened, most)
    # Without O_NONBLOCK, opening a pipe waits until something writes to it.
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as opened:
        found = os.fstat(descriptor)
        if not stat.S_ISREG(found.st_mode):
            raise OSError(errno.EINVAL, "it is not an ordinary file")
        if found.st_size > most:
            raise OSError(errno.EFBIG, f"it is larger than {most:,} bytes")
        return _read(opened, most)


def _read(opened: BinaryIO, most: int) -> bytes:
    # Some files, such as those in /proc, are longer than they say.
    content = opened.read(most + 1)
    if len(content) > most:
        raise OSError(errno.EFBIG, f"it is larger than {most:,} bytes")
    return content


def shown_name(path: str | Path) -> str:
    """A path as text that any program can read, also when its bytes are not UTF-8."""
    return os.fsencode(path).decode("utf-8", "backslashreplace")
