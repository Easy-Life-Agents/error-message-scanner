"""The report has to make sense to somebody who has never seen this scanner."""

import json
import re
import textwrap
from pathlib import Path

import pytest

from error_message_scanner.cli import main
from error_message_scanner.languages import PACKS
from error_message_scanner.scan import scan_source
from error_message_scanner.words import LEVELS, RULES, SIGNS

ROOT = Path(__file__).resolve().parent.parent
FOUND = {
    "silent-catch": ("a.py", "def f():\n    try:\n        g()\n    except Exception:\n        pass\n"),
    "lost-cause": ("a.php", "<?php try { f(); } catch (Exception $e) { throw new RuntimeException('Not saved'); }"),
    "suppressed-error": ("a.php", "<?php @unlink($a);"),
    "no-message": ("a.py", "raise ValueError()\n"),
    "vague-message": ("a.py", "raise ValueError('Failed')\n"),
    "weak-message": ("a.py", "try:\n    f()\nexcept OSError as error:\n    raise ValueError('Save failed')\n"),
    "raw-error-on-screen": ("a.php", "<?php try { f(); } catch (Exception $e) { echo $e->getMessage(); }"),
}


def report(folder, capsys, files, *options):
    for name, code in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(code)
    main([str(folder), *options])
    return capsys.readouterr().out


def test_every_rule_is_explained():
    assert set(RULES) == set(FOUND) and set(LEVELS) == {"high", "medium", "low"}
    for rule, (name, code) in FOUND.items():
        assert rule in [f.rule for f in scan_source(name, code.encode()).findings]


@pytest.mark.parametrize("rule", FOUND)
def test_a_problem_is_shown_with_its_code_what_is_wrong_and_what_to_do(tmp_path, capsys, rule):
    name, code = FOUND[rule]
    text = report(tmp_path, capsys, {name: code})
    [part] = [p for p in re.split(r"\n(?=a\.\w+, line )", text) if f"({rule})" in p]
    title, _ = RULES[rule]
    assert re.match(rf"a\.\w+, line \d+   (SERIOUS|IMPORTANT|MINOR)   {title} \({rule}\)\n\n +\d+ \| ", part)
    assert "    To fix it" in part
    assert all(len(line) <= 100 for line in part.split("\n") if " | " not in line and "error-scan" not in line)


def test_the_words_for_how_bad_it_is_are_explained_when_they_are_used(tmp_path, capsys):
    text = report(tmp_path, capsys, {"a.py": FOUND["silent-catch"][1]})
    meaning = text.split("What the words mean:")[1]
    assert "SERIOUS" in meaning and "MINOR" not in meaning


def test_the_note_about_values_stands_only_where_there_are_some(tmp_path, capsys):
    assert "Each { }" not in report(tmp_path, capsys, {"a.php": FOUND["lost-cause"][1]})


def test_what_a_baseline_holds_back_is_not_called_no_problems(tmp_path, capsys):
    record = tmp_path / "record.json"
    code = tmp_path / "code"
    assert "No problems found." in report(code, capsys, {"a.py": "x = 1\n"})
    saved = report(code, capsys, {"a.py": FOUND["silent-catch"][1]}, "--write-baseline", str(record))
    assert saved.startswith("Saved the problems of today, 1 in all, in ")
    text = report(code, capsys, {}, "--baseline", str(record))
    assert "No new problems found." in text and "Not shown: 1 older problem that" in text


@pytest.mark.parametrize("arguments, said", [
    ([], "Say which folder or file to scan"), (["a", "--limit", "x"], "--limit: 'x' is not a whole number"),
    (["a", "--language", "cobol"], "--language: cobol is not read yet, choose from HTML"),
])
def test_a_wrong_command_is_explained_in_a_sentence(capsys, arguments, said):
    with pytest.raises(SystemExit) as ended:
        main(arguments)
    shown = capsys.readouterr().err
    assert ended.value.code == 2 and shown.startswith(said) and "usage" not in shown and shown.count("\n") == 2


def test_an_unfinished_scan_says_so_at_the_end(tmp_path, capsys):
    text = report(tmp_path, capsys, {"a.py": "def f(:\n"})
    assert text.endswith("so this ends with exit code 2. The lines above say why.\n")


def test_long_and_odd_code_stays_readable(tmp_path, capsys):
    body = "".join(f"        x{i} = 1\n" for i in range(30))
    text = report(tmp_path, capsys, {
        "a.py": f"def f():\n    try:\n        g()\n    except Exception:\n{body}",
        "b.js": "function f() {\n\ttry { g() }\n\tcatch (e) {\n\t\t// \x1b[31m ::set-env\n\t}\n}\n",
    })
    assert "\x1b" not in text and "... and 25 more lines" in text
    assert "    3 | catch (e) {\n    4 |     // ?[31m ::set-env\n    5 | }\n" in text


def test_the_json_says_once_what_each_rule_is(tmp_path, capsys):
    shown = json.loads(report(tmp_path, capsys, {"a.py": FOUND["silent-catch"][1]}, "--format", "json"))
    title, meaning = RULES["silent-catch"]
    assert shown["rules"] == {"silent-catch": {"title": title, "meaning": meaning}}
    assert len(shown["findings"][0]["suggestion"].split("\n")) == 3


def test_a_comment_as_the_report_writes_it_is_accepted():
    code = {
        "Python": ("a.py", "try:\n    f()\nexcept Exception:  COMMENT\n    pass\n"),
        "Shell": ("a.sh", "rm a 2>/dev/null  COMMENT\necho b\n"),
        "PHP": ("a.php", "<?php\n@unlink($a); COMMENT\n"),
        "JavaScript": ("a.js", "try { f() } catch (e) { COMMENT\n}\n"),
        "TypeScript": ("a.ts", "try { f() } catch (e) { COMMENT\n}\n"),
        "Java": ("a.java", "class A { void f() { try { g(); } catch (Exception e) { COMMENT\n} } }\n"),
        "Twig": ("a.twig", "{% include 'a.twig' ignore missing %} COMMENT\n"),
    }
    assert set(code) == set(SIGNS) and set(SIGNS) <= {pack.name for pack in PACKS}
    for language, (name, text) in code.items():
        comment = SIGNS[language].format("error-scan: ok it is optional")
        assert scan_source(name, text.replace("COMMENT", "").encode()).findings, language
        assert not scan_source(name, text.replace("COMMENT", comment).encode()).findings, language


@pytest.mark.parametrize("file, name, code", [
    ("README.md", "src/invoices.py", FOUND["silent-catch"][1].replace("def f", "def go")),
    (
        "tools/composer/README.md", "src/Invoices.php",
        "<?php\nfunction loadInvoice($invoice_id) {\n  try {\n    g();\n  }\n  catch (\\Exception $e) {\n  }\n}\n",
    ),
])
def test_the_example_people_read_first_is_what_is_printed(tmp_path, capsys, file, name, code):
    text = report(tmp_path, capsys, {name: code})
    page = (ROOT / file).read_text(encoding="utf-8")
    shown = re.search(rf"^    {name}, line .*?(?=^\S)", page, re.MULTILINE | re.DOTALL).group()
    assert textwrap.dedent(shown).strip() in text
