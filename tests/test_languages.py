import json
import re

import pytest

from error_message_scanner.cli import main

SILENT_PHP = "<?php\ntry { f(); } catch (\\Exception $e) {}\nthrow new Foo('Failed');\n"
PYTHON = "raise ValueError('Failed')\nraise ValueError(text)\n"


@pytest.fixture
def mixed(tmp_path):
    (tmp_path / "x.info.yml").write_text("type: module\n")
    for name in ("a.php", "b.php"):
        (tmp_path / name).write_text(SILENT_PHP)
    (tmp_path / "c.py").write_text(PYTHON)
    (tmp_path / "d.scala").write_text("x")
    return tmp_path


def run(capsys, *arguments):
    code = main([str(a) for a in arguments])
    return code, capsys.readouterr().out


def run_json(capsys, *arguments):
    code, text = run(capsys, *arguments, "--format", "json")
    return code, json.loads(text)


def test_the_report_has_one_part_for_each_language(mixed, capsys):
    _, text = run(capsys, mixed, "--all-messages")
    php, python = text.index("━━ PHP ━━━"), text.index("━━ Python ━━━")
    assert php < python < text.index("All languages: 3 files checked. 5 problems found: 2 serious and 3 important.")
    assert re.findall(r"━━ (.+?) ━+ (.+) ━━\n", text) == [("PHP", "4 problems"), ("Python", "1 problem")]
    for name in ("a.php", "b.php"):
        assert name in text[php:python]
        assert name not in text[python:]
    assert "c.py" not in text[php:python]
    assert re.search(r"── PHP: 2 files checked ─+\n\n    Platform rules used: Drupal\n", text)
    assert re.search(r"── Python: 1 file checked ─+\n\n    1 problem found: 1 important\.\n", text)
    assert "    2 error messages:\n        1 with a problem\n        1 could not be judged\n" in text[python:]
    assert text.endswith("Not checked: 1 Scala file. This scanner does not read Scala yet.\n")


def test_the_limit_is_for_each_language(mixed, capsys):
    _, text = run(capsys, mixed, "--limit", "1")
    assert "3 more not shown" in text
    two = run(capsys, mixed, "--limit", "2")[1]
    assert "\n2 more not shown." in two and re.search(r"── a\.php ─+ 1 of 2 problems ──\n", two)
    assert "  IMPORTANT  Message that says too little  line 1, vague-message" in text
    assert re.search(r"── a\.php ─+ 1 of 2 problems ──\n", text)


def test_one_language_needs_no_total(tmp_path, capsys):
    (tmp_path / "c.py").write_text(PYTHON)
    assert "All languages" not in run(capsys, tmp_path)[1]


def test_everything_in_the_json_names_its_language(mixed, capsys):
    _, shown = run_json(capsys, mixed, "--all-messages")
    for key in ("findings", "reported_at", "messages"):
        assert {item["path"][-3:]: item["language"] for item in shown[key]} == {"php": "PHP", ".py": "Python"}, key
    assert shown["languages"] == [
        {
            "name": "PHP", "files": 2, "platforms": ["Drupal"], "catches": 2,
            "findings": {"high": 2, "medium": 2, "low": 0},
            "messages": {"good": 0, "problem": 2, "not-judged": 0},
        },
        {
            "name": "Python", "files": 1, "platforms": [], "catches": 0,
            "findings": {"high": 0, "medium": 1, "low": 0},
            "messages": {"good": 0, "problem": 1, "not-judged": 1},
        },
    ]
    assert shown["messages_not_judged"] == 1
    assert shown["catches"] == 2


def test_the_counts_leave_out_what_the_baseline_hides(mixed, tmp_path, capsys):
    base = tmp_path / "base.json"
    run(capsys, mixed, "--write-baseline", base)
    _, shown = run_json(capsys, mixed, "--baseline", base)
    assert [sum(entry["findings"].values()) for entry in shown["languages"]] == [0, 0]
    assert shown["in_baseline"] == 5


def test_one_language_can_be_chosen(mixed, capsys):
    code, shown = run_json(capsys, mixed, "--language", "python")
    assert code == 1
    assert [entry["name"] for entry in shown["languages"]] == ["Python"]
    assert {f["language"] for f in shown["findings"]} == {"Python"}
    assert shown["languages_left_out"] == {"PHP": 2}
    assert [entry["name"] for entry in shown["languages_not_supported"]] == ["Scala"]
    text = run(capsys, mixed, "--language", "Python")[1]
    assert "Not checked: 2 PHP files, because --language asks for something else." in text
    both = run_json(capsys, mixed, "--language", "PHP", "--language", "Python")[1]
    assert len(both["languages"]) == 2


def test_choosing_a_language_that_is_not_here_is_not_a_clean_scan(tmp_path, capsys):
    (tmp_path / "c.py").write_text("x = 1\n")
    code, text = run(capsys, tmp_path, "--language", "PHP")
    assert code == 2
    assert "No code was checked." in text and "The whole scan" not in text


def test_choosing_a_language_that_is_not_read_is_explained(tmp_path, capsys):
    with pytest.raises(SystemExit) as stopped:
        main([str(tmp_path), "--language", "Scala"])
    assert stopped.value.code == 2
    told = "Scala is not read yet, choose from C, C#, C++, Go, HTML, Java, JavaScript, "
    told += "Kotlin, Objective-C, PHP, Python, Ruby, Rust, Shell"
    assert told in capsys.readouterr().err
