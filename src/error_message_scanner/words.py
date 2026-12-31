"""The words the reports use, for a reader who has never seen this scanner."""

from __future__ import annotations

import re

from .scoring import ACTION, CAUSE, ITEM, NEXT

# Each kind of finding: what to call it, and what it means.
RULES = {
    "silent-catch": ("Hidden error", "An error is caught, and nobody is told that it happened."),
    "lost-cause": ("Lost cause", "A new error takes the place of the first one, and what really went wrong is lost."),
    "suppressed-error": ("Error switched off", "Errors are switched off here, so nobody is told when this fails."),
    "no-message": ("Error without a message", "The program reports an error and does not say what went wrong."),
    "vague-message": ("Message that says too little", "Whoever reads the message cannot tell what went wrong."),
    "weak-message": ("Message that could say more", "The message says what went wrong and leaves out what would help."),
    "raw-error-on-screen": (
        "Technical text shown to a person",
        "The text of an error is meant for programmers, and here a person using the program gets to see it.",
    ),
}
# How bad it is, in the order of `--fail-on`.
LEVELS = {
    "high": ("SERIOUS", "an error, or what caused it, is lost, so nobody can find out what went wrong"),
    "medium": ("IMPORTANT", "an error is hard to notice or hard to understand"),
    "low": ("MINOR", "the message helps, and could help more"),
}
LEFT_OUT = {
    ACTION: "what the program was doing",
    ITEM: "which item it is about",
    CAUSE: "why it failed",
    NEXT: "what to do next",
}
EXAMPLE = "Could not save invoice 412: the database is locked. Try again in a minute."
SIGNS = {"Python": "# {}", "Shell": "# {}", "PHP": "// {}", "JavaScript": "// {}", "TypeScript": "// {}",
         "Java": "// {}", "Twig": "{{# {} #}}"}
NAME = re.compile(r"\$?[^\W\d]\w{0,39}")


def join(parts: list[str], last: str = "or") -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" {last} " + parts[-1]


def left_out(missing: list[str], last: str = "or") -> str:
    return join([LEFT_OUT[point] for point in missing], last)


def on_purpose(language: str) -> str:
    """How to say that a finding is meant, in a comment of the language."""
    comment = SIGNS.get(language, "{}").format("error-scan: ok <your reason>")
    return f"If this is on purpose, say why in a comment here: {comment}"


def silent_catch(broad: bool, language: str, better: str) -> tuple[str, str]:
    """What is wrong with a catch that says nothing, and the ways to fix it, one on each line."""
    what = "If anything goes wrong here" if broad else "If this error happens"
    log = f"Write the error in the log, for example: {better}" if better else (
        "Write the error in the log, and say what the program was doing."
    )
    return f"{what}, nobody is told: there is no message and nothing in the log.", "\n".join(
        (log, "Let the error continue, so that the code that called this can deal with it.", on_purpose(language))
    )


def lost_cause(language: str, names: set[str]) -> tuple[str, str]:
    name = next((n for n in sorted(names) if NAME.fullmatch(n)), "$error" if language == "PHP" else "error")
    keep = {
        "Python": "Take out `from None`, so that the first error is kept.",
        "PHP": f"Give the first error to the new one as its third argument: new ...($message, 0, {name})",
        "Java": f"Give the first error to the new one as its last argument: new ...(message, {name})",
    }.get(language, f"Give the first error to the new one: new Error(message, {{ cause: {name} }})")
    return (
        "A new error is raised here and the first one is thrown away. Whoever reads the new one cannot see what really "
        "went wrong.",
        f"{keep}\n{on_purpose(language)}",
    )


def switched_off(language: str) -> tuple[str, str]:
    how = {"PHP": "The @ sign switches off errors here", "Python": "`suppress` switches off errors here"}
    out = {"PHP": "Take out the @ sign, check the result", "Python": "Catch the error instead"}
    return (
        f"{how.get(language, 'Errors are switched off here')}. If this fails, nobody is told.",
        f"{out.get(language, 'Check the result')}, and write in the log what failed.\n{on_purpose(language)}",
    )


NOT_CHECKED_COMMAND = (
    "The error text of this command is thrown away, and nothing checks whether it worked. If it fails, nobody is told.",
    "Let the error text through, by taking out the part that throws it away.\n"
    f"Check whether the command worked, and say what failed when it did not.\n{on_purpose('Shell')}",
)
MISSING_TEMPLATE = (
    "If this template is missing, that part of the page is left out and nobody is told.",
    f"Take out `ignore missing`, so that a missing template is noticed.\n{on_purpose('Twig')}",
)
