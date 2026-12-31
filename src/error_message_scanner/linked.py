"""What one file tells about the text of messages in another: functions that pass a text on, and constants."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .rules import CallRule

# Classes above each other that are looked through.
MAX_PARENTS = 20
# What one file may add to what is known about the whole scan, in names and in characters.
MAX_LINKS = 20_000
MAX_LINKED_IN_FILE = 2_000_000
SCRIPT_END = re.compile(r"\.(?:[mc]?[jt]sx?|svelte)$")


@dataclass(frozen=True)
class Written:
    """A text and the place it is written, for one used somewhere else. An empty path is the same file."""

    text: str
    literal: str
    values: tuple[str, ...]
    line: int
    path: str = ""
    # True for one that is listed as a message where it is written.
    judged: bool = False


@dataclass(frozen=True)
class PassedOn:
    """A function that hands one of its parameters on as a message. `owner` is its class."""

    owner: str
    name: str
    # Told apart by the number of parameters where a language allows two of one name.
    arity: int | None
    # Where the caller puts the text: its position, and its name.
    index: int | None
    keyword: str
    goes_to: str
    has_cause: bool

    def rule(self) -> CallRule:
        return CallRule(
            names=frozenset(), goes_to=self.goes_to, message=self.index, keyword=self.keyword,
            has_cause=self.has_cause, exact=True,
        )


@dataclass
class Links:
    """What one file defines and uses. The `owner` in a key is a class or an object, or empty."""

    passed_on: set[PassedOn] = field(default_factory=set)
    functions: Counter[tuple[str, str, int | None]] = field(default_factory=Counter)
    # Each class with those it extends. None for a name used for two of them.
    classes: dict[str, tuple[str, ...] | None] = field(default_factory=dict)
    # The texts a constant or a property can hold, and whether those are all of them.
    texts: dict[tuple[str, str], tuple[tuple[Written, ...], bool]] = field(default_factory=dict)
    # Classes of errors that write their own text, with its line.
    errors: dict[str, int] = field(default_factory=dict)
    # Each name brought in, with the module it comes from and its name there.
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)
    # The namespace or package the file says it is in.
    module: str = ""
    # The functions called here, as the owner, the name and the number of arguments where that counts.
    calls: set[tuple[str, str, int | None]] = field(default_factory=set)
    # The names that hold a message here and are not known from this file, and the classes of errors raised.
    asked: set[tuple[str, str]] = field(default_factory=set)
    raised: set[str] = field(default_factory=set)
    size: int = 0

    def has_room(self, *names: str) -> bool:
        """Counts one more record. False when there is no room for it."""
        length = sum(map(len, names))
        entries = sum(map(len, (self.functions, self.classes, self.texts, self.imports, self.calls, self.asked)))
        if entries >= MAX_LINKS or self.size + length > MAX_LINKED_IN_FILE:
            return False
        self.size += length + 50
        return True


class Known:
    """Everything the files of one family of languages define.

    A name is only followed when it can mean one thing: two classes of one
    name, or a function from a library that was not scanned, end the search.
    """

    def __init__(self, everywhere: bool = False) -> None:
        # True where a function can be called from any file without naming where it comes from.
        self.everywhere = everywhere
        self._files: dict[str, Links] = {}
        self._classes: dict[str, list[str]] = defaultdict(list)
        self._functions: dict[str, list[str]] = defaultdict(list)
        self._constants: dict[str, list[str]] = defaultdict(list)
        self._passed_on: dict[tuple[str, str, str, int | None], PassedOn | None] = {}
        # The names of the functions that pass a text on.
        self.names: set[str] = set()

    def add(self, path: str, links: Links) -> None:
        self._files[path] = links
        for name in links.classes:
            self._classes[name].append(path)
        for owner, name, _ in links.functions:
            if not owner and path not in self._functions[name][-1:]:
                self._functions[name].append(path)
        for owner, name in links.texts:
            if not owner:
                self._constants[name].append(path)
        self.pass_on(path, links.passed_on)

    def pass_on(self, path: str, found: set[PassedOn]) -> set[str]:
        """Adds functions that hand a text on, and gives the names of those not known before."""
        new = set()
        for one in found:
            key = (path, one.owner, one.name, one.arity)
            if key not in self._passed_on:
                new.add(one.name)
                self.names.add(one.name)
                self._passed_on[key] = one
            elif self._passed_on[key] != one:
                # It hands on two of its parameters, or one in two ways.
                self._passed_on[key] = self._both(self._passed_on[key], one)
        return new

    @staticmethod
    def _both(one: PassedOn | None, other: PassedOn) -> PassedOn | None:
        if one is None or (one.index, one.keyword) != (other.index, other.keyword):
            return None
        return min(one, other, key=lambda p: (p.goes_to != "screen", p.goes_to, p.has_cause))

    def _imports(self, path: str) -> dict[str, tuple[str, str]]:
        return self._files[path].imports if path in self._files else {}

    def _original(self, name: str, path: str) -> str:
        """What a name used in `path` is called where it is defined."""
        original = self._imports(path).get(name, ("", name))[1]
        return name if original == "default" else original

    def _home(self, name: str, path: str) -> tuple[str, str] | None:
        """The file and the name of a class used in `path`."""
        links = self._files.get(path)
        if links is not None and name in links.classes:
            return (path, name) if links.classes[name] is not None else None
        module, name = self._imports(path).get(name, ("", ""))[0], self._original(name, path)
        home = self._from(module, path, self._classes.get(name, []))
        return (home, name) if home is not None and self._files[home].classes[name] is not None else None

    def _from(self, module: str, path: str, paths: list[str]) -> str | None:
        """The one file out of `paths` that is `module` for the code in `path`. Any single one when it names none."""
        if not module:
            return paths[0] if len(paths) == 1 else None
        beside = beside_file(module, path)
        if beside is not None:
            names = (beside, f"{beside}/index", f"{beside}/__init__")
            exact = [one for one in paths if without_extension(one) in names]
            if len(exact) == 1:
                return exact[0]
        found = [one for one in paths if self._is_in(module, one)]
        return found[0] if len(found) == 1 else None

    def _is_in(self, module: str, path: str) -> bool:
        """True when the file at `path` belongs to `module`: by what it says itself, or else by its name."""
        said = self._files[path].module
        return module == said if said else comes_from(module, path)

    def _parents(self, name: str, path: str) -> Iterator[tuple[str, str]]:
        """A class and those it extends, as far as this scan knows them."""
        found = self._home(name, path)
        for _ in range(MAX_PARENTS):
            if found is None:
                return
            yield found
            parents = self._files[found[0]].classes[found[1]]
            if len(parents) != 1:
                return
            found = self._home(parents[0], found[0])

    def _file_of(self, name: str, path: str, paths: list[str]) -> str | None:
        """The one file out of `paths` that a name used in `path` comes from."""
        if path in paths:
            return path
        module = self._imports(path).get(name, ("", ""))[0]
        return self._from(module, path, paths) if module or self.everywhere else None

    def _module(self, name: str, path: str) -> str:
        """The module that `name` stands for in `path`, as in `import errors` or `from app import errors`."""
        module, original = self._imports(path).get(name, ("", ""))
        return "/".join(part for part in (module, original) if part and part not in ("*", "default"))

    def function(self, path: str, owner: str, name: str, arity: int | None) -> PassedOn | None:
        """The function that a call means. `owner` is a class or a module, or empty when it stands alone."""
        if not owner:
            original = self._original(name, path)
            home = self._file_of(name, path, self._functions.get(original, []))
            return self._one(home, "", original, arity) if home else None
        for home, parent in self._parents(owner, path):
            if (parent, name, arity) in self._files[home].functions:
                return self._one(home, parent, name, arity)
        module = self._module(owner, path)
        home = self._from(module, path, self._functions.get(name, [])) if module else None
        return self._one(home, "", name, arity) if home else None

    def _one(self, path: str, owner: str, name: str, arity: int | None) -> PassedOn | None:
        single = self._files[path].functions[owner, name, arity] == 1
        return self._passed_on.get((path, owner, name, arity)) if single else None

    def texts(self, path: str, owner: str, name: str) -> tuple[tuple[Written, ...], bool] | None:
        """The texts a constant or a property can hold, and whether those are all. None when it is not known."""
        if not owner:
            original = self._original(name, path)
            home = self._file_of(name, path, self._constants.get(original, []))
            return self._at(home, "", original, path) if home else None
        for home, parent in self._parents(owner, path):
            if (parent, name) in self._files[home].texts:
                return self._at(home, parent, name, path)
        module = self._module(owner, path)
        home = self._from(module, path, self._constants.get(name, [])) if module else None
        return self._at(home, "", name, path) if home else None

    def _at(self, home: str, owner: str, name: str, path: str) -> tuple[tuple[Written, ...], bool]:
        found, whole = self._files[home].texts[owner, name]
        shown = "" if home == path else home
        return tuple(Written(w.text, w.literal, w.values, w.line, shown, w.judged) for w in found), whole

    def helps(self, path: str, links: Links, new: set[str], first: bool) -> bool:
        """True when reading a file again gives more, now that the others are known."""
        return any(
            (name in new or self._original(name, path) in new) and self.function(path, owner, name, n)
            for owner, name, n in links.calls
        ) or (
            first and (
                any(self.texts(path, owner, name) is not None for owner, name in links.asked)
                or any(self.error(path, name) is not None for name in links.raised)
            )
        )

    def error(self, path: str, name: str) -> tuple[str, int] | None:
        """Where a class of errors writes its own text."""
        for home, parent in self._parents(name, path):
            line = self._files[home].errors.get(parent)
            if line is not None:
                return "" if home == path else home, line
        return None


def without_extension(path: str) -> str:
    short = SCRIPT_END.sub("", path)
    return short if short != path else path.rpartition(".")[0] or path


def beside_file(module: str, path: str) -> str | None:
    """The path that `./errors` or `..app.errors` stands for in the file at `path`, without its extension."""
    if not module.startswith("."):
        return None
    folder = PurePosixPath(path).parent
    if "/" not in module:
        words = module.lstrip(".")
        up, parts = len(module) - len(words) - 1, words.split(".") if words else []
    else:
        words = SCRIPT_END.sub("", module).split("/")
        up, parts = words.count(".."), [word for word in words if word not in ("", ".", "..")]
    if up > len(folder.parts):
        return None
    return PurePosixPath(*folder.parts[: len(folder.parts) - up], *parts).as_posix()


def comes_from(module: str, path: str) -> bool:
    """True when `path` can be the file of `module`, such as `pkg.errors`, `./errors` or `@/lib/errors`."""
    file = PurePosixPath(path)
    if "/" in module:
        words = [word for word in SCRIPT_END.sub("", module).split("/") if word.strip(".")]
    else:
        words = [word for word in re.split(r"[.\\]", module) if word]
    # The last word is the file, or the folder of a package that hands on what its files define.
    return bool(words) and words[-1] in (*file.parent.parts, file.stem, file.name.split(".", 1)[0])
