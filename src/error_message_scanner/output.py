"""Writes a scan result as text or JSON."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict

from .model import CALLER, CONSOLE, LOG, SCREEN, SEVERITIES, Finding
from .scan import ScanResult

PLACES = {
    SCREEN: "a person sees it",
    LOG: "a log",
    CALLER: "passed to the calling code",
    CONSOLE: "the console",
}


def _clean(text: str, limit: int = 160) -> str:
    """One printable line. Scanned code must not send control codes to a terminal."""
    line = " ".join(text.split())
    line = "".join(c if c.isprintable() else "?" for c in line)
    return line if len(line) <= limit else line[: limit - 3] + "..."


def as_text(
    result: ScanResult, findings: list[Finding], known: int, limit: int, where: bool
) -> str:
    lines: list[str] = []
    order = {name: -i for i, name in enumerate(SEVERITIES)}
    findings = sorted(findings, key=lambda f: (order[f.severity], f.path, f.line))
    for finding in findings[:limit] if limit else findings:
        lines.append(f"{_clean(finding.path)}:{finding.line}  {finding.severity}  {finding.rule}")
        lines.append(f"    {_clean(finding.problem, 300)}")
        if finding.goes_to:
            lines.append(f"    Goes to: {PLACES[finding.goes_to]}")
        lines.append(f"    Try: {_clean(finding.suggestion, 300)}")
        lines.append("")
    if limit and len(findings) > limit:
        lines += [f"{len(findings) - limit} more not shown. Use --limit 0 to see all of them.", ""]
    if where:
        lines.append("Every place an error is reported:")
        lines += [f"    {_clean(p.path)}:{p.line}  {PLACES[p.goes_to]}  {_clean(p.call, 80)}" for p in result.places]
        lines.append("")

    checked = ", ".join(f"{name} {count}" for name, count in result.languages.most_common()) or "none"
    lines.append(f"Files checked: {checked}")
    if result.frameworks:
        lines.append(f"Platform rules used: {', '.join(result.frameworks)}")
    goes = Counter(p.goes_to for p in result.places)
    lines.append(f"Places that catch an error: {result.handlers}")
    lines.append(f"Places that report one: {len(result.places)}")
    lines += [f"    {words}: {goes[key]}" for key, words in PLACES.items() if goes[key]]
    counts = Counter(f.severity for f in findings)
    lines.append("Findings: " + ", ".join(f"{counts[s]} {s}" for s in reversed(SEVERITIES)))
    if known:
        lines.append(f"Already in the baseline, not shown: {known}")
    if result.not_judged:
        lines.append(f"Messages not judged, because the text is held in a variable: {result.not_judged}")
    if result.unchecked:
        names = ", ".join(f"{_clean(name)} {count}" for name, count in result.unchecked.most_common())
        lines.append(f"NOT CHECKED, no language pack: {names}")
    if result.partly_read:
        lines.append(f"Read only in part, the syntax was not understood: {len(result.partly_read)}")
        lines += [f"    {_clean(path)}" for path in result.partly_read[:10]]
    if result.skipped_folders:
        lines.append(f"Folders left out: {len(result.skipped_folders)} (--format json lists them)")
    if result.links:
        lines.append(f"NOT CHECKED, links are not followed: {len(result.links)}")
        lines += [f"    {_clean(path)}" for path in result.links[:10]]
    lines += [f"NOT CHECKED: {_clean(problem)}" for problem in result.problems]
    return "\n".join(lines) + "\n"


def as_json(result: ScanResult, findings: list[Finding], known: int) -> str:
    return json.dumps(
        {
            "findings": [asdict(f) for f in findings],
            "in_baseline": known,
            "reported_at": [asdict(p) for p in result.places],
            "files_checked": dict(result.languages),
            "platforms": result.frameworks,
            "catches": result.handlers,
            "messages_not_judged": result.not_judged,
            "not_checked": dict(result.unchecked),
            "partly_read": result.partly_read,
            "folders_left_out": result.skipped_folders,
            "links_not_followed": result.links,
            "problems": result.problems,
        },
        indent=2,
    ) + "\n"
