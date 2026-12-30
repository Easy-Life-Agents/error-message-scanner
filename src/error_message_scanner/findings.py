"""Turns the facts of one file into findings."""

from __future__ import annotations

import hashlib
from collections import Counter

from .model import FileFacts, Finding, Function, Handler
from .scoring import can_judge, missing_points, shows_raw_error, suggest

GENERIC_EXCEPTIONS = {"Exception", "BaseException", "RuntimeError", "ValueError", "TypeError", "ErrorException"}


def _is_silent(handler: Handler) -> bool:
    if handler.reports or handler.raises or handler.uses_error:
        return False
    return handler.empty or handler.broad


def _last_line(line: int, source: str) -> int:
    return line + source.count("\n")


def find(path: str, facts: FileFacts) -> list[Finding]:
    findings: list[Finding] = []

    def add(
        rule: str, severity: str, line: int, source: str, function: Function | None, problem: str, **more
    ) -> None:
        # A catch has been asked about already. A reason inside it may be for one line only.
        if rule == "silent-catch" or facts.accepted.isdisjoint(range(line, _last_line(line, source) + 1)):
            name = function.name if function else ""
            findings.append(Finding(rule, severity, path, line, name, source, problem, **more))

    for handler in facts.handlers:
        where = (handler.line, handler.source, handler.function)
        if _is_silent(handler):
            if handler.accepted or handler.line in facts.accepted:
                continue
            caught = "Every kind of error is" if handler.broad else "This error is"
            add(
                "silent-catch", "high" if handler.broad else "medium", *where,
                f"{caught} caught here and nothing is reported.",
                suggestion="Log it with its cause, pass it on, or add a comment: error-scan: ok <reason>",
            )
        elif not any(r.has_cause for r in handler.reports):
            for line, source in handler.unchained:
                add(
                    "lost-cause",
                    # Python only drops the cause when told to with `from None`.
                    "medium" if path.endswith((".py", ".pyw")) else "high",
                    line, source, handler.function,
                    "A new error is raised here and the one that caused it is dropped.",
                    suggestion="Pass the caught error along as the cause of the new one.",
                )

    for hidden in facts.suppressions:
        add(
            "suppressed-error", "medium", hidden.line, hidden.source, hidden.function,
            "Any error from this call is hidden.",
            suggestion="Check the result and report a failure, or add a comment: error-scan: ok <reason>",
        )

    for report in facts.reports:
        where = (report.line, report.source, report.function)
        if report.message is None:
            raised = report.call.rpartition(" ")[2]
            if report.scored and report.call.startswith(("raise ", "throw ")) and raised in GENERIC_EXCEPTIONS:
                add(
                    "no-message", "medium", *where, f"{raised} is raised with no message.",
                    suggestion=suggest(report), goes_to=report.goes_to, score=0,
                )
            continue
        if report.scored and shows_raw_error(report):
            technical = any(h.technical for h in report.handler.chain())
            add(
                "raw-error-on-screen", "medium" if technical else "low", *where,
                "The text of a caught error is shown to a person as it is.",
                suggestion=suggest(report), goes_to=report.goes_to,
            )
            continue
        if not can_judge(report):
            continue
        missing = missing_points(report)
        score = 4 - len(missing)
        if score <= 2:
            add(
                "vague-message" if score <= 1 else "weak-message", "medium" if score <= 1 else "low", *where,
                f'"{report.message.text.strip()}" does not say {_join(missing)}.',
                suggestion=suggest(report), goes_to=report.goes_to, score=score, missing=missing,
            )
    _add_fingerprints(findings)
    return sorted(findings, key=lambda f: f.line)


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]


def _add_fingerprints(findings: list[Finding]) -> None:
    """Names a finding by what it is, not by its line, so moved code keeps its name."""
    seen: Counter[str] = Counter()
    for finding in findings:
        source = " ".join(finding.source.split())
        key = "\0".join((finding.rule, finding.path, finding.function, source))
        seen[key] += 1
        finding.fingerprint = hashlib.sha256(f"{key}\0{seen[key]}".encode()).hexdigest()[:20]
