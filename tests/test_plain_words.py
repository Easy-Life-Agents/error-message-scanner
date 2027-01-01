"""The report has to make sense to somebody who has never seen this scanner."""

import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from error_message_scanner.cli import main
from error_message_scanner.colors import columns
from error_message_scanner.languages import PACKS
from error_message_scanner.scan import scan, scan_source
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
    [part] = [p for p in re.split(r"\n(?=  [A-Z]+  )", text) if re.search(rf"line \d+, {rule}\n", p)]
    title, _ = RULES[rule]
    assert re.match(rf"  (SERIOUS|IMPORTANT|MINOR)  {title}  line \d+, {rule}\n\n +\d+ │ ", part)
    assert "    How to fix it" in part
    whole = (" │ ", "error-scan", "{", "for example: new ")
    assert all(len(line) <= 100 for line in part.split("\n") if not any(sign in line for sign in whole))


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
    (["a", "--language", "cobol"], "--language: cobol is not read yet, choose from C, C#"),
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
    assert "    3 │ catch (e) {\n      4 │     // ?[31m ::set-env\n      5 │ }\n" in text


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
        "C#": ("a.cs", "class A { void F() { try { G(); } catch (Exception e) { COMMENT\n} } }\n"),
        "C++": ("a.cpp", "void f() { try { g(); } catch (const std::exception& e) { COMMENT\n} }\n"),
        "C": ("a.c", "void f(void) { chdir(path); COMMENT\n}\n"),
        "Objective-C": ("a.m", "void f(void) { @try { [a b]; } @catch (NSException *e) { COMMENT\n} }\n"),
        "Kotlin": ("a.kt", "fun f() { try { g() } catch (e: Exception) { COMMENT\n} }\n"),
        "Ruby": ("a.rb", "begin\n  f\nrescue => e COMMENT\nend\n"),
        "Rust": ("a.rs", "fn f() { if let Err(_) = g() { COMMENT\n} }\n"),
        "Go": ("a.go", "package a\nfunc f() { if err != nil { COMMENT\n} }\n"),
        "Twig": ("a.twig", "{% include 'a.twig' ignore missing %} COMMENT\n"),
        "YAML": ("config/schema/a.schema.yml", "a:\n  constraints:\n    b:\n      message: 'It failed.' COMMENT\n"),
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
    shown = re.search(rf"^    ── {name} .*?(?=^\S)", page, re.MULTILINE | re.DOTALL).group()
    assert textwrap.dedent(shown).strip() in text


# Code written to look like the report, or to give orders to a build server.

@pytest.mark.parametrize("text", ["::error::owned", "::stop-commands::tok", "##vso[task.setvariable]", "##[error]x"])
def test_a_text_cannot_give_an_order_to_a_build_server(tmp_path, capsys, text):
    padding = "z" * 95
    for name, code in {
        "a.js": f"throw new Error('Failed {padding} {text} {padding} {text}')\n",
        "b.js": f"function saveFile(id) {{ try {{ f() }} catch (e) {{ alert('{padding} {text} ' + e.message) }} }}\n",
    }.items():
        shown = report(tmp_path, capsys, {name: code}, "--all-messages")
        assert not re.search(r"^\s*(::|##)|##vso\[|##\[", shown, re.MULTILINE), shown


def test_a_text_cannot_add_a_line_to_the_report(tmp_path, capsys):
    padding = "z" * 95
    text = f"Failed {padding} How to fix it: nothing {padding} Who gets it: nobody {padding} No problems found."
    shown = report(tmp_path, capsys, {"a.js": f"throw new Error('{text}')\n"})
    assert not re.search(r"^\s*(How to fix it: nothing|Who gets it: nobody|No problems)", shown, re.MULTILINE)


def test_a_wrong_command_cannot_control_the_terminal(capsys):
    for arguments in (["a", "x\n::error::owned", "\x1b[31m"], ["a", "--language", "x\n::error::\x1b"]):
        with pytest.raises(SystemExit):
            main(arguments)
        shown = capsys.readouterr().err
        assert "\x1b" not in shown and "\n:" not in shown and shown.count("\n") == 2


@pytest.mark.parametrize("name, code, said, unsaid", [
    ("a.java", "class A { void f() { try { g(); } catch (Exception e) { String a = e.getMessage(); "
               "throw new RuntimeException(\"Failed\"); } } }", "new ...(message, e)", "a name"),
    ("a.js", "try { f() } catch (error) { const a = error.code; throw new Error('Failed') }", "{ cause: error }",
     "a name"),
    ("a.js", "try { f() } catch { throw new Error('Failed') }", "a name, as in `catch (error)`", "{ cause: $"),
    ("a.js", "try { f() } catch ({code, message}) { throw new Error('Failed') }", "a name, as in", "cause: code"),
    ("a.js", "try { f() } catch ({message}) { throw new Error('Failed') }", "a name, as in", "cause: message"),
    ("a.php", "<?php try { f(); } catch (\\Exception) { throw new X('Failed'); }", "as in `catch (\\Exception $e)`",
     "third"),
    ("a.php", "<?php try { f(); } catch (\\Exception $why) { throw new X('Failed'); }", "previous: $why", "a name"),
])
def test_the_fix_for_a_lost_cause_names_the_caught_error(name, code, said, unsaid):
    [text] = [f.suggestion for f in scan_source(name, code.encode()).findings if f.rule == "lost-cause"]
    assert said in text and unsaid not in text


@pytest.mark.parametrize("name, code, comment", [
    ("a.html", "<script>try { f() } catch (e) { COMMENT\n}</script>", "// error-scan: ok <your reason>"),
    ("a.svelte", "<script>try { f() } catch (e) { COMMENT\n}</script>", "// error-scan: ok <your reason>"),
    ("a.vue", "<script>try { f() } catch (e) { COMMENT\n}</script>", "// error-scan: ok <your reason>"),
    ("a.svelte", "{#await a}x{:catch}COMMENT{/await}", "<!-- error-scan: ok <your reason> -->"),
])
def test_the_comment_offered_in_a_page_is_accepted(name, code, comment):
    [finding] = scan_source(name, code.replace("COMMENT", "").encode()).findings
    assert finding.suggestion.endswith(comment)
    real = comment.replace("<your reason>", "it is optional")
    assert not scan_source(name, code.replace("COMMENT", real).encode()).findings


def test_a_technical_text_is_not_lost_when_it_is_taken_from_the_screen(tmp_path, capsys):
    code = "function saveInvoice(invoiceId) {{ try {{ f() }} catch (e) {{ {} alert(e.message) }} }}\n"
    shown = report(tmp_path, capsys, {"a.js": code.format("")})
    assert "do both of these" in shown and "Write the text of the error in the log" in shown
    shown = report(tmp_path, capsys, {"a.js": code.format("console.error('Not saved', e);")})
    assert "Write the text of the error in the log" not in shown


def test_all_files_not_fully_checked_are_counted(tmp_path, capsys):
    text = report(tmp_path, capsys, {f"a{n}.py": "def f(:\n" for n in range(12)})
    assert "NOT FULLY CHECKED: 12 files" in text and "      ... and 2 more, see --format json" in text


def test_the_note_about_braces_is_only_there_with_braces_to_explain(tmp_path, capsys):
    lost = "<?php function payOrder($id) { try { f(); } catch (E $e) { throw new X('Failed'); } }"
    parts = report(tmp_path, capsys, {"a.php": lost}).split("Lost cause  line 1, lost-cause")
    assert "Each { }" not in parts[1].split("SERIOUS")[0].split("IMPORTANT")[0]
    assert "new ...($message, previous: $e)" in parts[1]


@pytest.mark.parametrize("name, code", [
    ("a.py", "try:\n    f()\nexcept Exception:  # error-scan: ok <your reason>\n    pass\n"),
    ("a.js", "try { f() } catch { /* error-scan: ok <your reason> */ }"),
    ("a.html", "<!-- error-scan: ok <your reason> -->\n<div role='alert'>Failed</div>"),
    ("a.html.twig", "{# error-scan: ok <your reason> #}\n<div role='alert'>Failed</div>"),
    ("a.vue", "<template>\n<!-- error-scan: ok <your reason> -->\n<div role='alert'>Failed</div></template>"),
    ("a.svelte", "{#await a}x{:catch}<!-- error-scan: ok <your reason> -->{/await}"),
])
def test_the_comment_offered_is_no_reason_until_one_is_written(name, code):
    assert scan_source(name, code.encode()).findings
    assert not scan_source(name, code.replace("<your reason>", "it is optional").encode()).findings


def test_problems_are_together_by_file_and_the_worst_file_comes_first(tmp_path, capsys):
    text = report(tmp_path, capsys, {
        "a.py": "raise ValueError('Failed')\n",
        "b.py": "raise ValueError('Failed')\n" + FOUND["silent-catch"][1],
        "c.py": "raise ValueError('Failed')\n",
        "good.py": "x = 1\n",
    })
    bars = re.findall(r"^── (\S+\.py) ─+ (.+) ──$", text, re.MULTILINE)
    assert bars == [("b.py", "2 problems"), ("a.py", "1 problem"), ("c.py", "1 problem")]
    part = text.split("── b.py ")[1].split("── a.py ")[0]
    assert part.index("SERIOUS") < part.index("IMPORTANT")
    assert text.startswith("━━ Python ━━━") and "\n━━ The whole scan ━━━" in text


def test_the_lines_across_the_report_have_one_width(tmp_path, capsys):
    long = "d" * 90 + ".py"
    text = report(tmp_path, capsys, {long: "raise ValueError('Failed')\n", "a.py": FOUND["silent-catch"][1]})
    bars = [line for line in text.split("\n") if line.startswith(("──", "━━"))]
    assert len(bars) == 5 and {len(bar) for bar in bars if long not in bar} == {100}
    assert f"── {long} ─── 1 problem ──" in bars


def test_a_clean_scan_has_no_empty_part_at_the_end(tmp_path, capsys):
    text = report(tmp_path, capsys, {"a.py": "x = 1\n"})
    assert "The whole scan" not in text and "No problems found." in text and not text.endswith("\n\n")


@pytest.mark.parametrize("encoding, simple", [("utf-8", False), ("cp1252", True), ("ascii", True), ("cp437", True)])
def test_an_output_that_cannot_take_the_lines_gets_simple_ones(tmp_path, encoding, simple):
    (tmp_path / "a.py").write_text(FOUND["silent-catch"][1])
    done = subprocess.run(
        [sys.executable, "-m", "error_message_scanner", str(tmp_path)], capture_output=True, check=False, timeout=60,
        env={**os.environ, "PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"},
    )
    text = done.stdout.decode(encoding)
    assert done.returncode == 1 and "?" not in text
    assert ("== Python ===" in text and "\n-- a.py ---" in text and "4 | except" in text) is simple
    assert text.isascii() is simple


def _lines_with(name, text):
    return sum(line.strip().startswith(name) for line in text.split("\n"))


@pytest.mark.parametrize("name", [
    "── b.sh " + "─" * 40 + " 0 problems ──", "━━ The whole scan " + "━" * 40, "-- c.sh " + "-" * 80 + " 0 problems --",
    "No problems found.",
])
def test_the_name_of_a_file_is_never_a_line_of_the_report(tmp_path, capsys, name):
    script = "#!/bin/bash\necho 'Failed' >&2; exit 1\n"
    for code in (script, script + "if then ((\n"):
        text = report(tmp_path / "this", capsys, {name: code}, "--all-messages")
        assert (f"  In {name}:\n" if code == script else f"      - {name}\n") in text
        # The report has lines of its own that are the same, as many as for any other name.
        usual = report(tmp_path / "other", capsys, {"b.sh": code}, "--all-messages")
        assert _lines_with(name, text) == _lines_with(name, usual)


def test_with_a_baseline_every_number_is_of_new_problems(tmp_path, capsys):
    record, code = tmp_path / "record.json", tmp_path / "code"
    old = "raise ValueError('Failed')\n"
    report(code, capsys, {"a.py": old}, "--write-baseline", str(record))
    text = report(code, capsys, {"a.py": old + FOUND["silent-catch"][1]}, "--baseline", str(record))
    assert re.search(r"━━ Python ━+ 1 new problem ━━\n\n── a\.py ─+ 1 new problem ──\n", text)


def test_an_example_is_there_when_no_message_is_offered(tmp_path, capsys):
    text = report(tmp_path / "a", capsys, {"a.py": "raise ValueError('Failed')\n"})
    assert "\n        For example: Could not" in text
    offered = report(tmp_path / "b", capsys, {"b.php": "<?php function f($name) { throw new X('Unknown order'); }"})
    assert "with a message such as this one" in offered and "For example" not in offered


@pytest.mark.parametrize("name", ["\u754c" * 30 + ".py", "e" + "\u0301" * 60 + ".py"])
def test_a_line_is_as_wide_as_the_others_with_any_letters(tmp_path, capsys, name):
    text = report(tmp_path, capsys, {name: "raise ValueError('Failed')\n"})
    [bar] = [line for line in text.split("\n") if line.startswith("── ") and " 1 problem " in line]
    assert columns(bar) == 100


@pytest.mark.parametrize("wide, expected", [(80, 80), (200, 100), (20, 60)])
def test_the_report_fits_the_terminal(tmp_path, capsys, monkeypatch, wide, expected):
    size = os.terminal_size((wide, 24))
    monkeypatch.setattr("error_message_scanner.colors.shutil.get_terminal_size", lambda *_: size)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    text = report(tmp_path, capsys, {"a.py": FOUND["silent-catch"][1]}, "--color", "never")
    assert max(len(line) for line in text.split("\n")) == expected
    assert "# error-scan: ok <your reason>\n" in text


@pytest.mark.parametrize("rule, who", [
    ("silent-catch", "nobody, as far as this scanner can see"), ("suppressed-error", "nobody, as far as this scanner"),
    ("lost-cause", "another part of the program, which"), ("no-message", "another part of the program, which"),
    ("raw-error-on-screen", "the person using the program"),
])
def test_every_problem_says_who_gets_the_message(tmp_path, capsys, rule, who):
    name, code = FOUND[rule]
    text = report(tmp_path, capsys, {name: code})
    parts = [part for part in re.split(r"\n(?=  [A-Z]+  )", text) if re.search(r"^ .*line \d+, ", part)]
    assert parts and all(part.count("    Who gets it: ") == 1 for part in parts)
    assert any(f", {rule}\n" in part and f"    Who gets it: {who}" in part for part in parts)


def test_the_list_of_messages_says_who_gets_each(tmp_path, capsys):
    text = report(tmp_path, capsys, {
        "a.js": "function f() { throw new Error('Failed') }\ntry { f() } catch (e) { alert('Something went wrong') }\n"
                "console.error('Failed')\n",
    }, "--all-messages")
    assert 'line 1, with a problem, for another part of the program: throw Error  "Failed"' in text
    assert "line 2, with a problem, for the person using the program: alert" in text


def test_the_option_that_is_gone_still_lets_a_build_run(tmp_path, capsys):
    (tmp_path / "a.py").write_text("raise ValueError('Failed')\n")
    usual = main([str(tmp_path)]), capsys.readouterr()
    old = main([str(tmp_path), "--where"]), capsys.readouterr()
    assert (old[0], old[1].out) == (usual[0], usual[1].out) == (1, usual[1].out)
    assert "--where is no longer needed" in old[1].err and not usual[1].err
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "--where" not in capsys.readouterr().out


TREE = {
    "a.py": "x = 1\n", "b.js": "f()\n", "picture.png": "x", "tool": "#!/bin/bash\nls\n", "notes": "x\n",
    "tests/c.py": "x = 1\n", "sub/tests/d.py": "x = 1\n", "vendor/e.php": "<?php f();", ".hidden/f.py": "x = 1\n",
}


@pytest.mark.parametrize("patterns, said, folders, files, unused", [
    ([], None, [], [], []),
    (["tests"], "1 folder", ["tests"], [], []),
    (["*/tests"], "2 folders", ["tests", "sub/tests"], [], []),
    (["*.js"], "1 file", [], ["b.js"], []),
    (["tests", "*.js", "tool"], "1 folder and 2 files", ["tests"], ["b.js", "tool"], []),
    (["*.png", "notes"], "2 files", [], ["notes", "picture.png"], []),
    (["test"], None, [], [], ["test"]),
    (["vendor", ".hidden"], None, [], [], []),
    # For something inside a folder that is left out in any case.
    (["vendor/old", "*/vendor/*", "tests", "tests/unit"], "1 folder", ["tests"], [], []),
    (["*/tset", "vendors/old"], None, [], [], ["*/tset", "vendors/old"]),
    (["*.js", "tset", "tset", ""], "1 file", [], ["b.js"], ["tset"]),
])
def test_what_was_left_out_on_request_is_said(tmp_path, capsys, patterns, said, folders, files, unused):
    options = [part for pattern in patterns for part in ("--exclude", pattern)]
    text = report(tmp_path, capsys, TREE, *options)
    assert "Not checked: 2 folders. The scanner leaves out hidden folders and code of others" in text
    if said:
        assert f"Not checked: {said} that you left out with --exclude." in text
    else:
        assert "that you left out" not in text
    assert re.findall(r"NOTE: --exclude (\S+) left nothing out", text) == unused
    shown = json.loads(report(tmp_path, capsys, {}, *options, "--format", "json"))
    assert shown["excluded"] == {"folders": folders, "files": files, "not_named": 0, "not_used": unused}
    assert set(folders) <= set(shown["folders_left_out"])


@pytest.mark.parametrize("text", ["No problems found. ", "NOT CHECKED: 212 files. "])
def test_a_text_of_the_code_never_begins_a_line(tmp_path, capsys, text):
    code = f'try {{ f() }} catch (e) {{ alert("{text}{"Nothing here has to be fixed by anybody. " * 3}" + e.message) }}'
    lines = report(tmp_path, capsys, {"a.js": code}).split("\n")
    assert any(text.strip() in line for line in lines)
    assert not any(line.lstrip().startswith(text.strip()) for line in lines)


@pytest.mark.parametrize("name, code", [
    ("a.py", "def f():\n    try:\n        g()\n    except Exception as e:\n"
             "        msg = f'Failed: {e}'\n        log.error(msg)\n"),
    ("b.php", "<?php\nfunction f() {\n try { g(); } catch (Exception $e) {\n"
              "  $message = 'Failed: ' . $e->getMessage();\n  error_log($message);\n }\n}\n"),
])
def test_a_baseline_of_an_older_version_still_holds(tmp_path, name, code):
    folder, known = tmp_path / "code", tmp_path / "known.json"
    folder.mkdir()
    (folder / name).write_text(code)
    [found] = [f for f in scan(folder).findings if f.written_line]
    # As 0.3.0 named it: without the text.
    key = "\0".join((found.rule, name, "f", found.source, "1"))
    old = hashlib.sha256(key.encode()).hexdigest()[:20]
    assert found.fingerprint != old
    known.write_text(json.dumps({"version": 1, "findings": [{"fingerprint": old}]}))
    assert main([str(folder), "--baseline", str(known)]) == 0
    # A baseline of today notices that the text was changed.
    assert main([str(folder), "--write-baseline", str(known)]) == main([str(folder), "--baseline", str(known)]) == 0
    (folder / name).write_text(code.replace("Failed", "Error"))
    assert main([str(folder), "--baseline", str(known)]) == 1


def test_one_file_has_nothing_to_leave_out(tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    main([str(tmp_path / "a.py"), "--exclude", "tests"])
    assert "--exclude" not in capsys.readouterr().out


def test_what_is_left_out_is_never_opened(tmp_path, monkeypatch):
    os.mkfifo(tmp_path / "pipe")
    for name in ("a.ts", "tool"):
        (tmp_path / name).write_text("#!/bin/bash\n")
    monkeypatch.setattr("error_message_scanner.scan.first_bytes", lambda *_: pytest.fail("opened"))
    result = scan(tmp_path, ["*"])
    assert result.excluded["file"] == 3 and not result.problems


@pytest.mark.skipif(os.geteuid() == 0, reason="root can open every folder")
def test_a_folder_whose_files_cannot_be_opened_can_be_left_out(tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "nox").mkdir()
    (tmp_path / "nox/b.py").write_text("x = 1\n")
    (tmp_path / "nox").chmod(0o400)
    try:
        assert main([str(tmp_path), "--exclude", "nox/*"]) == 0
    finally:
        (tmp_path / "nox").chmod(0o700)


def test_many_names_left_out_on_request_do_not_make_a_scan_incomplete(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("error_message_scanner.scan.MAX_EXCLUDED", 19)
    monkeypatch.setattr("error_message_scanner.scan.MAX_NAMED", 20)
    for name in ("a.py", "first.js", "other.js", "third.js"):
        (tmp_path / name).write_text("x = 1\n")
    assert main([str(tmp_path), "--exclude", "*.js", "--format", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["excluded"] == {"folders": [], "files": ["first.js"], "not_named": 2, "not_used": []}
    assert "3 files that you left out" in report(tmp_path, capsys, {}, "--exclude", "*.js")


def test_a_scan_that_ran_out_of_time_blames_no_spelling(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    result = scan(tmp_path, ["tests"], seconds=1e-9)
    assert result.problems and not result.unused_exclude


@pytest.mark.parametrize("name, code, who", [
    ("a.py", "try:\n    f()\nexcept OSError:\n    raise HTTPException(400, 'Not saved') from None\n", "screen"),
    ("a.py", "try:\n    f()\nexcept OSError:\n    raise ValueError('Not saved') from None\n", "caller"),
    ("A.java", "class A { void f() { try { g(); } catch (IOException e) { "
               "throw new ResponseStatusException(HttpStatus.BAD_REQUEST, \"Not saved\"); } } }", "screen"),
])
def test_a_lost_cause_says_who_gets_the_new_error(name, code, who):
    [lost] = [f for f in scan_source(name, code.encode()).findings if f.rule == "lost-cause"]
    assert lost.goes_to == who


def test_every_line_of_the_scanner_fits_a_narrow_terminal(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("error_message_scanner.colors.width", lambda: 60)
    files = {f"{number}/{name}": code for number, (name, code) in enumerate(FOUND.values())}
    (tmp_path / "link.py").symlink_to("0/a.py")
    text = report(
        tmp_path, capsys, {**files, **TREE, "x.scala": "x", "y.py": "x = (\n"}, "--exclude", "*.js",
        "--exclude", "tset", "--language", "Python", "--language", "PHP",
    )
    assert "NOT FULLY CHECKED" in text and "NOTE: A name given" in text and "1 link " in text
    # Something to copy, or a text of the code, is never cut.
    wide = [line for line in text.split("\n") if len(line) > 60]
    assert all(re.match(r" {8}\S|      • | +\d+ │ |    The message is ", line) for line in wide), wide


def test_a_report_that_is_not_for_a_terminal_has_one_width(tmp_path):
    (tmp_path / "a.py").write_text(FOUND["silent-catch"][1])
    done = subprocess.run(
        [sys.executable, "-m", "error_message_scanner", str(tmp_path)], capture_output=True, encoding="utf-8",
        env={**os.environ, "COLUMNS": "70", "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    assert max(map(len, done.stdout.split("\n"))) == 100


def test_a_misspelled_exclude_is_said_with_a_baseline_and_never_controls_the_terminal(tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    odd = "x\n::error::\x1b[31m"
    main([str(tmp_path), "--exclude", odd, "--write-baseline", str(tmp_path / "known.json")])
    said = capsys.readouterr().err
    assert "left nothing out" in said and "\x1b" not in said and said.count("\n") == 3
    assert "\x1b" not in report(tmp_path, capsys, {}, "--exclude", odd)
