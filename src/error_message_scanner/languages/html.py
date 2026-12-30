"""Reads HTML pages, and the Jinja, Django and similar templates that are kept in `.html` files."""

from __future__ import annotations

import re

from ..model import FileFacts
from ..rules import Rules
from .twig import MARK, Template, TwigPack

# Django's `{% trans "text" %}`, which has no `{% endtrans %}`.
SHORT_TRANS = re.compile(r"(?:trans|translate)\s+(['\"].*)", re.DOTALL)


class HtmlPack(TwigPack):
    name = "HTML"
    extensions = (".html", ".htm")

    def read(self, source: bytes, rules: Rules, extension: str = "") -> FileFacts:
        return Page(source.decode("utf-8", "replace").replace(MARK, " ")).read(self._scripts, rules)


class Page(Template):
    marks_must_end = False

    def __init__(self, source: str) -> None:
        super().__init__(source)
        for piece in self.pieces:
            short = SHORT_TRANS.match(piece.body) if piece.kind == "{%" else None
            if short is not None:
                piece.kind, piece.body = "{{", short.group(1).split(" as ")[0].strip()
