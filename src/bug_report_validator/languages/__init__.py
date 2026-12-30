"""The language packs. Each turns source code into `FileFacts`."""

from __future__ import annotations

from .base import LanguagePack
from .php import PhpPack
from .python import PythonPack

PACKS: tuple[LanguagePack, ...] = (PythonPack(), PhpPack())

BY_EXTENSION = {extension: pack for pack in PACKS for extension in pack.extensions}
