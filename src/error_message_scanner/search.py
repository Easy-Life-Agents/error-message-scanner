"""Compares a message somebody has seen, in a log or on a screen, with the texts in the code."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import cache

# The names of values in a text: `%s`, `%(name)s`, `@name`, `%name`, `:name`, `$name` and `${name}`.
NAMED = re.compile(r"%\(\w+\)[a-z]|%[\d$.]*[sdifuxr]\b|[@%:!$][A-Za-z_]\w*|\$\{[^{}]*\}")
WORD = re.compile(r"[^\W_]+")
QUOTED = re.compile(r'"([^"\n]*)"|\'([^\'\n]*)\'|`([^`\n]*)`')
TAG = re.compile(r"<[^<>\n]*>")
# How much of a text has to be its own words before finding them says anything.
LEAST_LETTERS = 8
LEAST_WORDS = 2
# The same for a text that is no error message.
LEAST_WORDS_PLAIN = 3
# A part of the text that somebody looks for. One letter is in every text.
LEAST_PART = 4
# A text can end with a value and be cut off there, so this many words may be left over.
WORDS_LEFT = 3
MOST = 2000


@dataclass(frozen=True)
class Hit:
    """How well a text fits. `looked_for` is the place in the list of what was looked for."""

    looked_for: int
    match: str
    # The number of letters that are the same.
    score: int


EXACT, PART, PLACE = "exact", "part", "place"


def plain(text: str) -> str:
    """A text without what differs between a log and the code: capitals and the space between words."""
    return " ".join(text[:MOST].split()).casefold()


def _without_values(text: str) -> str:
    """The text with a line break, which `plain` leaves in no text, in place of each value in braces."""
    parts, depth = [], 0
    for letter in text[:MOST]:
        if letter == "{":
            depth += 1
            if depth == 1:
                parts.append("\n")
        elif letter == "}" and depth:
            depth -= 1
        elif not depth:
            parts.append(" " if letter == "\n" else letter)
    return "".join(parts)


def pieces(text: str) -> list[str]:
    """The fixed parts of a text, between its values."""
    fixed = (plain(part) for part in NAMED.sub("\n", _without_values(text)).split("\n"))
    return [part.strip(" .:;,'\"()[]") for part in fixed if WORD.search(part)]


@cache
def _vocabulary(text: str) -> frozenset[str]:
    return frozenset(WORD.findall(text))


def _words(parts: list[str]) -> int:
    return sum(len(WORD.findall(part)) for part in parts)


@dataclass(frozen=True)
class Search:
    """What to look for in one folder: texts, and lines of a file by its path as the report shows it."""

    texts: tuple[str, ...] = ()
    # The place in the list of what is looked for, the file and the line.
    places: tuple[tuple[int, str, int], ...] = ()
    # True to note every text, so that what is found can be kept for another search.
    everything: bool = False

    def settled(self, paths: Iterable[str]) -> Search:
        """The same with the files that are really there in place of the paths given.

        A path in a log is often that of another computer, so the files that
        end the same count as well.
        """
        paths = list(paths) if self.places else []
        return replace(self, places=tuple(
            (place, path, line) for place, given, line in self.places for path in same_file(given, paths)
        ))

    def lines(self, path: str) -> dict[int, list[int]]:
        """The lines looked for in a file, each with its places in the list."""
        lines: dict[int, list[int]] = {}
        for place, file, line in self.places:
            if file == path:
                lines.setdefault(line, []).append(place)
        return lines

    def hits(self, text: str, least_words: int = LEAST_WORDS) -> list[Hit]:
        whole = plain(text)
        if not whole:
            return []
        words = frozenset(WORD.findall(whole))
        parts: list[str] | None = None
        found = []
        for place, wanted in enumerate(_all_plain(self.texts)):
            if wanted not in whole:
                # Only then are the parts between the values needed, once for all that is looked for.
                if _vocabulary(wanted).isdisjoint(words):
                    continue
                parts = pieces(text) if parts is None else parts
                if parts and parts[0] not in wanted:
                    continue
            fits = _compare(wanted, whole, parts or [], least_words)
            if fits is not None:
                found.append(Hit(place, *fits))
        return found


@cache
def _all_plain(texts: tuple[str, ...]) -> list[str]:
    return [plain(text) for text in texts]


def _compare(wanted: str, whole: str, parts: list[str], least_words: int) -> tuple[str, int] | None:
    """How well a text of the code fits the one somebody has seen.

    `whole` is the text of the code made plain, and `parts` what stands between its values.
    """
    if not wanted:
        return None
    if whole.rstrip(" .!") == wanted.rstrip(" .!"):
        return EXACT, len(whole)
    if len(wanted) >= LEAST_PART and WORD.search(wanted) and wanted in whole:
        return PART, len(wanted)
    place, same, used = 0, 0, []
    for part in parts:
        at = wanted.find(part, place)
        if at < 0:
            break
        place, same = at + len(part), same + len(part)
        used.append(part)
    if same < LEAST_LETTERS or _words(used) < least_words:
        return None
    if len(used) < len(parts) and len(WORD.findall(wanted[place:])) > WORDS_LEFT:
        return None
    return PART, same


def same_file(given: str, paths: list[str]) -> list[str]:
    """The paths that a path from somewhere else can mean: those with the most names at the end in common.

    A name alone says too little, unless it is all there is on one of the two sides.
    """
    if given in paths:
        return [given]
    names = [name for name in given.replace("\\", "/").split("/") if name not in ("", ".")]
    best, found = 0, []
    for path in paths:
        mine = path.split("/")
        same = 0
        while same < min(len(mine), len(names)) and mine[-1 - same] == names[-1 - same]:
            same += 1
        if not same or (same == 1 and len(mine) > 1 and len(names) > 1):
            continue
        if same > best:
            best, found = same, []
        if same == best:
            found.append(path)
    return found


def texts_on_line(line: str) -> list[str]:
    """What a line of a page or a script says: between its tags, and in quotes."""
    found = [part.strip() for part in TAG.split(line)]
    found += [next(filter(None, one), "").strip() for one in QUOTED.findall(line)]
    return list(dict.fromkeys(part for part in found if part))
