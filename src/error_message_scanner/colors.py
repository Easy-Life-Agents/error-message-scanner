"""The colors of the report in a terminal. Code looks as it does in the Dark+ theme of VS Code.

Color is only ever added around a text that is finished and cleaned. Without the color, the report is the same.
"""

from __future__ import annotations

import os
import re
import sys

from .model import SEVERITIES

# The color itself, and the nearest of the 256 colors for a terminal that has no others.
STYLES = {
    "control": ((197, 134, 192), 176),
    "keyword": ((86, 156, 214), 74),
    "text": ((206, 145, 120), 173),
    "comment": ((106, 153, 85), 65),
    "number": ((181, 206, 168), 151),
    "function": ((220, 220, 170), 187),
    "type": ((78, 201, 176), 79),
    "variable": ((156, 220, 254), 117),
    "high": ((241, 76, 76), 203),
    "medium": ((209, 134, 22), 172),
    "low": ((55, 148, 255), 69),
    "good": ((137, 209, 133), 114),
    "quiet": ((133, 133, 133), 102),
}
BOLD = "1"

CONTROL = (
    "if else elif elseif for foreach while do switch case default match break continue return try catch except finally "
    "raise throw yield await with as import from export then fi done esac in goto assert endif endforeach pass"
)
OTHER = (
    "def class function fn new lambda and or not is None True False null true false undefined const let var static "
    "public private protected final abstract async extends implements interface trait enum namespace use echo print "
    "void int float bool boolean string self this global nonlocal del typeof instanceof throws package super type "
    "readonly declare delete local unset"
)
WORDS = dict.fromkeys(CONTROL.split(), "control") | dict.fromkeys(OTHER.split(), "keyword")

# A text ends with its line when its other end is missing, as in a line that was cut.
TEXT = (
    r"""(?P<text>\"{3}.*?(?:\"{3}|\Z)|'{3}.*?(?:'{3}|\Z)"""
    r"""|"(?:[^"\\\n]|\\.)*+"?|'(?:[^'\\\n]|\\.)*+'?|`(?:[^`\\]|\\.)*+`?)"""
)
NUMBER = r"(?P<number>\b\d[\w.]*)"
NAME = r"(?P<name>\$?[^\W\d]\w*)(?P<call>(?=\s?\())?"
SLASHES = r"(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))"


def _tokens(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), re.DOTALL)


CURLY = _tokens(SLASHES, TEXT, NUMBER, NAME)
CODE = {
    "Python": _tokens(r"(?P<comment>\#[^\n]*)", TEXT, NUMBER, NAME),
    "PHP": _tokens(r"(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z)|\#(?!\[)[^\n]*)", TEXT, NUMBER, NAME),
    "Shell": _tokens(
        r"(?P<comment>(?:(?<=\s)|(?<![\s\S]))\#[^\n]*)", TEXT, r"(?P<variable>\$(?:\{[^}\n]*\}?|\w+|[?!@*\#$-]))",
        r"(?P<function>(?:(?<=[|&;(]\s)|(?<=\n)|(?<![\s\S]))[^\W\d][\w.-]*(?![\w.=-]))", r"(?P<word>[\w./-]+)",
    ),
    "Java": CURLY,
    "JavaScript": CURLY,
    "TypeScript": CURLY,
}
MARKUP = _tokens(
    r"(?P<comment><!--.*?(?:-->|\Z)|\{\#.*?(?:\#\}|\Z))", r"(?P<control>\{%-?\s*\w+|\{[\#:/@]\w+)",
    r"(?P<keyword></?[A-Za-z][\w:.-]*>?)", r"(?P<variable>(?<=\s)[\w:@.-]+(?==))",
    r"""(?P<text>(?<==)(?:"[^"]*"?|'[^']*'?))""",
)
# Their code is markup or a script.
PAGES = {"HTML", "Twig", "Svelte"}
REASON = re.compile(r"(?:#|//|\{#|<!--) error-scan: .*")


def _exact() -> bool:
    """Whether the terminal shows every color. Windows Terminal does and does not say so inside Linux."""
    return os.environ.get("COLORTERM") in ("truecolor", "24bit") or "WT_SESSION" in os.environ


def wanted(choice: str) -> bool:
    """Whether to color the report: always, never, or only where a person reads it in a terminal."""
    if choice != "auto":
        return choice == "always"
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    if os.name == "nt" and "WT_SESSION" not in os.environ:
        return False
    return sys.stdout is not None and sys.stdout.isatty()


class Paint:
    """Puts a color around a text, or leaves the text alone when there are to be no colors."""

    def __init__(self, on: bool) -> None:
        self.on = on
        exact = on and _exact()
        self.codes = {
            name: "38;2;{};{};{}".format(*color) if exact else f"38;5;{near}" for name, (color, near) in STYLES.items()
        }
        self.codes["bold"] = BOLD
        self.codes |= {f"bold {severity}": f"{BOLD};{self.codes[severity]}" for severity in SEVERITIES}

    def __call__(self, style: str, text: str) -> str:
        return f"\x1b[{self.codes[style]}m{text}\x1b[0m" if self.on and text else text

    def part(self, style: str, line: str, part: str) -> str:
        """The line with a color around the first place where the part stands."""
        before, found, after = line.partition(part) if part else (line, "", "")
        return before + self(style, found) + after

    def reason(self, line: str) -> str:
        """The line with a color around the comment that it offers."""
        return REASON.sub(lambda found: self("comment", found.group()), line)

    def code(self, language: str, lines: list[str]) -> list[str]:
        """Lines of code that belong together, as a text can go on over several of them."""
        source = "\n".join(lines)
        tokens = CODE.get(language)
        if language in PAGES:
            tokens = MARKUP if source.lstrip().startswith(("<", "{")) else CURLY
        if not self.on or tokens is None:
            return lines
        return tokens.sub(self._token, source).split("\n")

    def _token(self, found: re.Match[str]) -> str:
        kind, text = found.lastgroup, found.group()
        if kind in ("name", "call", "word", "function"):
            if kind in ("word", "function"):
                # A shell calls nearly everything a command.
                kind = "control" if WORDS.get(text) == "control" else kind.replace("word", "")
            elif text in WORDS:
                kind = WORDS[text]
            elif text[0].isupper() and not text.isupper():
                kind = "type"
            else:
                kind = "function" if kind == "call" else "variable"
        # Every line has a color of its own, so that none runs on into the rest of the report.
        return "\n".join(self(kind, line) for line in text.split("\n")) if kind else text
