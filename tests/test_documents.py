"""The lists people read say what the program really does."""

import json
import re
from pathlib import Path

import pytest

from error_message_scanner.languages import PACKS
from error_message_scanner.scan import UNCHECKED, scan_source

ROOT = Path(__file__).resolve().parent.parent
READ = {pack.name for pack in PACKS}


def table(file, heading):
    """The first column of the first table under a heading."""
    text = (ROOT / file).read_text(encoding="utf-8").split(f"\n{heading}\n", 1)[1]
    rows = re.search(r"^\|.*\n\|[-|]+\n((?:\|.*\n)+)", text, re.MULTILINE).group(1)
    return [row.split("|")[1].strip().strip("`") for row in rows.splitlines()]


@pytest.mark.parametrize("file", ["README.md", "tools/composer/README.md"])
def test_the_languages_listed_are_those_that_are_read(file):
    listed = table(file, "## Languages")
    assert set(listed) == READ and len(listed) == len(READ)


def test_the_composer_package_names_every_language():
    package = json.loads((ROOT / "tools/composer/composer.json").read_text(encoding="utf-8"))
    assert [name for name in READ if name.lower() not in package["description"].lower()] == []


def test_a_language_that_comes_next_is_named_in_a_scan_until_it_is_read():
    coming = table("README.md", "### Next")
    assert coming and not READ & set(coming) and set(coming) <= set(UNCHECKED.values())


def test_the_messages_called_good_in_the_standard_are_good_ones():
    text = (ROOT / "STANDARD.md").read_text(encoding="utf-8")
    good = re.findall(r"^\| `[^`]+` \| `([^`]+)` \|$", text, re.MULTILINE)
    bad = re.findall(r"^\| `([^`]+)` \| `[^`]+` \|$", text, re.MULTILINE)
    assert len(good) == len(bad) == 4
    for message in good:
        assert scan_source("a.py", f"raise ValueError({message!r})\n".encode()).findings == [], message
    for message in bad:
        assert scan_source("a.py", f"raise ValueError({message!r})\n".encode()).findings, message


@pytest.mark.parametrize("language, name", [("python", "a.py"), ("php", "a.php")])
def test_the_code_in_the_standard_has_no_findings(language, name):
    code = (ROOT / "STANDARD.md").read_text(encoding="utf-8").split(f"```{language}\n")[1].split("```")[0]
    result = scan_source(name, (code if language == "python" else f"<?php\n{code}").encode())
    assert result.findings == [] and [m.status for m in result.messages] == ["good"]


def test_each_rule_of_the_scanner_stands_in_the_standard():
    rules = set(table("README.md", "## Use"))
    named = set(re.findall(r"[a-z]+(?:-[a-z]+)+", " ".join(table("STANDARD.md", "### Rules of the scanner"))))
    assert named and rules == named
