"""Finds where a message that somebody has seen comes from, and what is at a place that a log names."""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

from .model import Finding, MessageEntry
from .scan import MAX_FOUND, FileResult, Job, ScanResult, callers, family_of
from .search import EXACT, MOST, PLACE, Search, same_file

# What an item can be: an error message, another text, code with a problem and no message, or only a line of code.
MESSAGE, TEXT, PROBLEM, LINE = "message", "text", "problem", "place"
# How many things may be looked for in one go.
MOST_LOOKED_FOR = 100
CALLERS_SHOWN = 20
# A name that is called more often than this is not that of one function, so only its own file is looked through.
MANY_CALLS = 100
# Every class has one, so its name says nothing about who calls it.
CONSTRUCTORS = {"", "__init__", "__construct", "__new__", "constructor"}
TESTS = re.compile(
    r"(^|/)([Tt]ests?|[Ss]pecs?|__tests__|fixtures)/|(^|/)test_[^/]*$|[._-](test|spec)s?\.\w+$|[a-z\d]Test\.\w+$"
)
# `src/Order.php:42`, and `src/Order.php:42:7` as some programs write it.
NOT_FOUND = (
    "No text in this code fits it. Try a part of it without the names and numbers that the program puts in. It can "
    "also come from code of others: to look there, give a folder such as vendor as the one to scan."
)
AT_LINE = re.compile(r"(.+?):([1-9]\d{0,8})(?::\d{1,9})?", re.DOTALL)


@dataclass(frozen=True)
class Caller:
    folder: str
    path: str
    line: int
    function: str


@dataclass
class Found:
    """One place in the code for something that was looked for."""

    kind: str
    match: str
    looked_for: int
    folder: str
    score: int
    about: MessageEntry
    findings: list[Finding] = field(default_factory=list)
    called_from: list[Caller] = field(default_factory=list)
    called_from_more: int = 0

    @property
    def order(self) -> tuple:
        """The best first. A test repeats a message and is not where it comes from."""
        kinds = [MESSAGE, PROBLEM, TEXT, LINE]
        return (
            self.looked_for, bool(TESTS.search(self.about.path)), self.match != EXACT, kinds.index(self.kind),
            -self.score, self.folder, self.about.path, self.about.line,
        )


@dataclass
class Answer:
    """What a search found in all the folders."""

    looked_for: list[str]
    # Why there is nothing for one of them, by its place in the list.
    notes: dict[int, str]
    folders: list[str]
    results: list[ScanResult]
    found: list[Found] = field(default_factory=list)
    # How many places there are for each thing looked for, also those left out of `found`.
    totals: Counter = field(default_factory=Counter)
    problems: list[str] = field(default_factory=list)

    @property
    def more(self) -> int:
        return self.totals.total() - len(self.found)

    @property
    def nothing_read(self) -> bool:
        return not any(result.languages for result in self.results)


def place_of(text: str) -> tuple[str, int] | None:
    """The file and the line in a text such as `src/Order.php:42`, or None when it is not one."""
    found = AT_LINE.fullmatch(text)
    return (found[1], int(found[2])) if found else None


def _inside(folder: Path, path: str) -> str | None:
    """The path as a report on this folder shows it, when the file is there."""
    real = os.path.realpath(folder)
    for given in (os.path.join(real, path), path):
        try:
            if not os.path.isfile(given):
                continue
        except ValueError:  # error-scan: ok a path with a zero byte in it names no file
            return None
        full = os.path.realpath(given)
        if full == real:
            return os.path.basename(folder)
        if full.startswith(real.rstrip(os.sep) + os.sep):
            return Path(os.path.relpath(full, real)).as_posix()
    return None


def _searches(folders: list[Path], texts: list[str], places: list[tuple[str, int]]) -> list[Search]:
    """What to look for in each folder. A file that is really in one of them is not looked for in the others."""
    wanted: list[list[tuple[int, str, int]]] = [[] for _ in folders]
    real: list[set[str]] = [set() for _ in folders]
    for number, (path, line) in enumerate(places, len(texts)):
        there = [_inside(folder, path) for folder in folders]
        for mine, sure, name in zip(wanted, real, there, strict=True):
            if name is not None or not any(there):
                mine.append((number, name or path, line))
                if name is not None:
                    sure.add(name)
    return [Search(tuple(texts), tuple(mine), frozenset(sure)) for mine, sure in zip(wanted, real, strict=True)]


def look(
    folders: list[Path], texts: list[str], places: list[tuple[str, int]],
    scan: Callable[[Path, Search, float | None], ScanResult], limit: int = 50, seconds: float = 0,
) -> Answer:
    """Looks in each folder. `scan` scans one of them, in the seconds it is given or without a limit for 0.

    `limit` is how many places to give for each thing looked for, 0 for all.
    """
    until = time.monotonic() + seconds if seconds else None
    results = []
    searches = _searches(folders, texts, places)
    for folder, search in zip(folders, searches, strict=True):
        # One that is out of time still names what it did not reach.
        results.append(scan(folder, search, max(0.001, until - time.monotonic()) if until is not None else 0))
    shown = [str(folder) for folder in folders]
    answer = Answer([*texts, *(f"{path}:{line}" for path, line in places)], {}, shown, results)
    every = sorted(
        (one for folder, result in zip(shown, results, strict=True) for one in _found_in(folder, result, len(texts))),
        key=lambda one: one.order,
    )
    size = 0
    for one in every:
        answer.totals[one.looked_for] += 1
        size += _size(one)
        if (not limit or answer.totals[one.looked_for] <= limit) and size <= MAX_FOUND:
            answer.found.append(one)
    if size > MAX_FOUND:
        answer.problems.append("There was no room to list every place that was found")
    for number in range(len(answer.looked_for)):
        if not answer.totals[number]:
            place = number - len(texts)
            answer.notes[number] = NOT_FOUND if place < 0 else _why_no_line(number, places[place], searches, results)
    _add_callers(answer, until)
    return answer


def _why_no_line(
    number: int, place: tuple[str, int], searches: list[Search], results: list[ScanResult]
) -> str:
    path, line = place
    real = [name for search in searches for at, name, _ in search.places if at == number and name in search.real]
    read = [job[1] for result in results for job in result.jobs]
    if real and real[0] not in read:
        return (
            "The file is there and was not read. It can be in a folder that is left out, such as vendor, or in a "
            "language that is not read. Give its own folder as the one to scan."
        )
    if real or same_file(path, read):
        return f"The file is there and it has no line {line}. It may have changed since the message was written."
    return (
        "No file that was read has this path. The report ends with what was not checked. To look in code of others, "
        "such as vendor, give that folder as the one to scan."
    )


def _size(one: Found) -> int:
    return len(json.dumps([vars(one.about), *map(vars, one.findings)], default=vars))


def _found_in(folder: str, result: ScanResult, texts: int) -> Iterator[Found]:
    for file in result.files:
        yield from _in_file(folder, file, texts)


def _in_file(folder: str, file: FileResult, texts: int) -> Iterator[Found]:
    named = {finding.fingerprint: finding for finding in file.findings}
    # Where each thing was found already, so that a text inside a message is not given a second time.
    covered: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for entry in file.messages:
        short = replace(entry, source=entry.source[:MOST], text=entry.text and entry.text[:MOST])
        mine = [named[name] for name in entry.findings if name in named]
        for hit in entry.hits:
            covered[hit.looked_for].append((entry.line, entry.line + entry.source.count("\n")))
            if entry.written_line and entry.written_path == file.path:
                covered[hit.looked_for].append((entry.written_line, entry.written_line))
            yield Found(MESSAGE, hit.match, hit.looked_for, folder, hit.score, short, mine)

    def is_covered(looked_for: int, begin: int, end: int = 0) -> bool:
        return any(first <= max(begin, end) and begin <= last for first, last in covered[looked_for])

    for text in file.texts:
        for hit in text.hits:
            # A line of a longer text comes before the whole of it, and says better where it is.
            if not is_covered(hit.looked_for, text.line, text.line + text.source.count("\n")):
                about = _entry(file, text.line, text.function, text.source, text.text)
                covered[hit.looked_for].append((text.line, text.line))
                yield Found(TEXT, hit.match, hit.looked_for, folder, hit.score, about)
    told = {name for entry in file.messages for name in entry.findings}
    for number, line in file.wanted:
        for finding in file.findings:
            last = finding.line + finding.source.count("\n")
            if finding.fingerprint not in told and finding.line <= line <= last:
                about = _entry(file, finding.line, finding.function, finding.source[:MOST])
                covered[number].append((line, line))
                yield Found(PROBLEM, PLACE, number, folder, 0, about, [finding])
        if line in file.around and not is_covered(number, line):
            yield Found(LINE, PLACE, number, folder, 0, _entry(file, line, *file.around[line]))


def _entry(file: FileResult, line: int, function: str, source: str, text: str | None = None) -> MessageEntry:
    """A place without an error message, with the keys of one."""
    return MessageEntry(text, source, file.language, file.path, line, function, "", None, "", None)


def _add_callers(answer: Answer, until: float | None) -> None:
    """Says from where the function of each item may be called. Only the name is compared."""
    names = frozenset(one.about.function for one in answer.found) - CONSTRUCTORS
    if not names:
        return
    counts: Counter[tuple[str, str]] = Counter()
    holding: list[list[tuple[Job, Counter]]] = []
    for result in answer.results:
        holding.append([])
        for job, file in zip(result.jobs, callers(result.jobs, names, False, until), strict=True):
            if file.problem:
                _not_looked_through(answer, file)
            elif file.named:
                counts.update({(family_of(file.language), name): count for name, count in file.named.items()})
                holding[-1].append((job, file.named))
    own = {(one.folder, one.about.path) for one in answer.found}
    calls: dict[tuple[str, str], list[Caller]] = defaultdict(list)
    for folder, files in zip(answer.folders, holding, strict=True):
        jobs = [
            job for job, named in files
            if (folder, job[1]) in own or any(counts[family_of(job[3]), name] <= MANY_CALLS for name in named)
        ]
        for file in callers(jobs, names, True, until):
            if file.problem:
                _not_looked_through(answer, file)
            for call in file.calls:
                calls[family_of(file.language), call.name].append(Caller(folder, file.path, call.line, call.function))
    for one in answer.found:
        name, path = one.about.function, one.about.path
        if name in CONSTRUCTORS:
            continue
        key = family_of(one.about.language), name
        many = counts[key] > MANY_CALLS
        # A function that calls itself says nothing about where it starts.
        mine = [
            call for call in calls[key]
            if (call.folder, call.path, call.function) != (one.folder, path, name)
            and (not many or (call.folder, call.path) == (one.folder, path))
        ]
        mine.sort(key=lambda call: ((call.folder, call.path) != (one.folder, path), call.folder != one.folder))
        one.called_from = mine[:CALLERS_SHOWN]
        one.called_from_more = (counts[key] if many else len(mine)) - len(one.called_from)


def _not_looked_through(answer: Answer, file: FileResult) -> None:
    problem = f"Who calls these functions could not be looked up in {file.problem}"
    if problem not in answer.problems:
        answer.problems.append(problem)
