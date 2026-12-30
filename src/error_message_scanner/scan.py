"""Finds the files, picks the packs for each one and scans them."""

from __future__ import annotations

import fnmatch
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from .findings import find
from .languages import BY_EXTENSION
from .model import Finding
from .rules import load_rules
from .scoring import can_judge

SKIPPED_FOLDERS = {
    "venv", "env", "node_modules", "vendor", "bower_components", "__pycache__",
    "site-packages", "dist", "build", "contrib",
}
# Code this version has no pack for. Named in the report, never passed over.
UNCHECKED = {
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".vue": "Vue", ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".go": "Go",
    ".rb": "Ruby", ".rs": "Rust", ".swift": "Swift", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++",
    ".hpp": "C++", ".scala": "Scala", ".pl": "Perl", ".sh": "Shell", ".ps1": "PowerShell",
}
MAX_BYTES = 2_000_000
PARALLEL_FROM = 200


@dataclass
class Place:
    path: str
    line: int
    call: str
    goes_to: str


@dataclass
class FileResult:
    path: str
    language: str = ""
    findings: list[Finding] = field(default_factory=list)
    places: list[Place] = field(default_factory=list)
    handlers: int = 0
    not_judged: int = 0
    partly_read: bool = False
    problem: str = ""


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    places: list[Place] = field(default_factory=list)
    languages: Counter = field(default_factory=Counter)
    frameworks: list[str] = field(default_factory=list)
    handlers: int = 0
    not_judged: int = 0
    unchecked: Counter = field(default_factory=Counter)
    partly_read: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    skipped_folders: list[str] = field(default_factory=list)


@cache
def _rules(names: tuple[str, ...]):
    return load_rules(list(names))


def scan_source(path: str, source: bytes, frameworks: tuple[str, ...] = ()) -> FileResult:
    pack = BY_EXTENSION[Path(path).suffix.lower()]
    # Framework packs so far belong to PHP.
    extra = frameworks if pack.rule_pack == "php" else ()
    facts = pack.read(source, _rules((*extra, pack.rule_pack)))
    return FileResult(
        path=path,
        language=pack.name,
        findings=find(path, facts),
        places=[Place(path, r.line, r.call, r.goes_to) for r in facts.reports],
        handlers=len(facts.handlers),
        not_judged=sum(1 for r in facts.reports if r.scored and r.message is not None and not can_judge(r)),
        partly_read=facts.has_syntax_errors,
    )


def _scan_file(job: tuple[str, str, tuple[str, ...]]) -> FileResult:
    full, shown, frameworks = job
    try:
        if os.path.getsize(full) > MAX_BYTES:
            return FileResult(shown, problem=f"{shown}: larger than {MAX_BYTES:,} bytes")
        return scan_source(shown, Path(full).read_bytes(), frameworks)
    except OSError as error:
        return FileResult(shown, problem=f"{shown}: could not be read ({error.strerror})")
    except Exception as error:  # noqa: BLE001 - one odd file must not end the scan, and it is named
        return FileResult(shown, problem=f"{shown}: could not be checked ({type(error).__name__}: {error})")


def _is_drupal(folder: Path, names: list[str]) -> bool:
    if any(name.endswith(".info.yml") for name in names):
        return True
    if any(name.endswith(".info") for name in names) and any(name.endswith(".module") for name in names):
        return True
    if "composer.json" not in names:
        return False
    try:
        data = json.loads((folder / "composer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):  # error-scan: ok an unreadable composer.json only means no Drupal clue here
        return False
    if not isinstance(data, dict):
        return False
    required = data.get("require")
    return str(data.get("type", "")).startswith("drupal-") or (
        isinstance(required, dict) and any(str(name).startswith("drupal/") for name in required)
    )


def scan(root: Path, exclude: list[str] | None = None, jobs: int | None = None) -> ScanResult:
    """Scans a folder or one file. The code scanned is read and never run."""
    result = ScanResult()
    work: list[tuple[str, str, tuple[str, ...]]] = []
    exclude = exclude or []

    def left_out(shown: str) -> bool:
        return any(fnmatch.fnmatch(shown, p) or fnmatch.fnmatch(shown, p.rstrip("/") + "/*") for p in exclude)

    def cannot_open(error: OSError) -> None:
        result.problems.append(f"{error.filename}: could not be opened ({error.strerror})")

    if root.is_file():
        near = [p for p in root.resolve().parents if p.is_dir()][:4]
        drupal = any(_is_drupal(p, os.listdir(p)) for p in near if os.access(p, os.R_OK))
        if root.suffix.lower() in BY_EXTENSION:
            work.append((str(root), root.name, ("drupal",) if drupal else ()))
        else:
            result.unchecked[UNCHECKED.get(root.suffix.lower(), root.suffix or root.name)] += 1
    else:
        drupal_roots: set[Path] = set()
        for folder, folders, names in os.walk(root, onerror=cannot_open):
            here = Path(folder)
            if here.parent in drupal_roots or _is_drupal(here, names):
                drupal_roots.add(here)
            kept = []
            for name in sorted(folders):
                shown = (here / name).relative_to(root).as_posix()
                core = name == "core" and (here / name / "lib" / "Drupal.php").is_file()
                if name.startswith(".") or name in SKIPPED_FOLDERS or core or left_out(shown):
                    result.skipped_folders.append(shown)
                else:
                    kept.append(name)
            folders[:] = kept
            for name in sorted(names):
                full = here / name
                shown = full.relative_to(root).as_posix()
                suffix = full.suffix.lower()
                if full.is_symlink() or not full.is_file() or left_out(shown):
                    continue
                if suffix in BY_EXTENSION:
                    work.append((str(full), shown, ("drupal",) if here in drupal_roots else ()))
                elif suffix in UNCHECKED:
                    result.unchecked[UNCHECKED[suffix]] += 1

    if any(frameworks for _, _, frameworks in work):
        result.frameworks.append("Drupal")
    workers = jobs or min(4, os.cpu_count() or 1)
    if workers > 1 and len(work) >= PARALLEL_FROM:
        with ProcessPoolExecutor(workers) as pool:
            files = list(pool.map(_scan_file, work, chunksize=16))
    else:
        files = [_scan_file(job) for job in work]
    for file in files:
        if file.problem:
            result.problems.append(file.problem)
            continue
        result.languages[file.language] += 1
        result.findings += file.findings
        result.places += file.places
        result.handlers += file.handlers
        result.not_judged += file.not_judged
        if file.partly_read:
            result.partly_read.append(file.path)
    return result
