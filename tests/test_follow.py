"""Messages whose text is not in the call that reports it."""

import json
import time

import pytest

from error_message_scanner.output import as_json
from error_message_scanner.scan import scan, scan_source

FUNCTION = "def f(x, y):\n"


def texts(path, code):
    """The texts judged, with None for each one that is not known."""
    return [m.text for m in scan_source(path, code.encode()).messages]


def folder(tmp_path, files, **options):
    for name, code in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(code)
    return scan(tmp_path, all_messages=True, **options)


def said(result, path):
    return [(m.line, m.text, m.written_path, m.written_line) for m in result.messages if m.path == path]


@pytest.mark.parametrize(
    "body, expected",
    [
        ("m = 'One bad thing'\n raise ValueError(m)", ["One bad thing"]),
        ("m = 'One bad thing'\n m = 'Two bad things'\n raise ValueError(m)", ["Two bad things"]),
        ("m = 'One bad thing'\n if x: m = 'Two bad things'\n raise ValueError(m)", ["One bad thing", "Two bad things"]),
        ("m = 'Zero'\n if x: m = 'One bad'\n else: m = 'Two bad'\n raise ValueError(m)", ["One bad", "Two bad"]),
        ("m = 'Zero bad'\n if x: m = 'One bad'\n elif y: m = 'Two bad'\n raise E(m)",
         ["One bad", "Two bad", "Zero bad"]),
        ("if x:\n  m = 'One bad'\n  return m\n else: m = 'Two bad'\n raise ValueError(m)", ["Two bad"]),
        ("if x: m = 'One bad'\n else: raise ValueError(m)", [None]),
        ("raise ValueError(m)\n m = 'Set too late'", [None]),
        ("m = 'First bad'\n for i in x:\n  if i: raise ValueError(m)\n  m = 'Later bad'", ["First bad", "Later bad"]),
        ("m = 'Not all of it'\n m += x.read()\n raise ValueError(m)", [None]),
        ("m = 'Not this one'\n m = x.read()\n raise ValueError(m)", [None]),
        ("m = 'One bad thing'\n if x: m = y.read()\n raise ValueError(m)", ["One bad thing", None]),
        ("m = 'Not this one'\n for m in x: raise ValueError(m)", [None]),
        ("m, n = x\n raise ValueError(m)", [None]),
        ("m = ''\n if x: m = 'One bad thing'\n raise ValueError(m)", ["One bad thing"]),
        ("m = 'No port %s here'\n raise ValueError(m % x)", ["No port %s here"]),
        ("m = 'No port {} here'\n raise ValueError(m.format(x))", ["No port {} here"]),
        ("raise ValueError('One bad' if x else 'Two bad')", ["One bad", "Two bad"]),
        ("raise ValueError(x or 'One bad thing')", ["One bad thing", None]),
        ("raise HttpProblem(500, 'One bad thing')", ["One bad thing"]),
        ("raise HttpProblem(500, 'a_code')", [None]),
        ("m = 'errors.save_failed'\n raise ValueError(m)", [None]),
        ("k = 'port'\n raise KeyError(k)", [None]),
        ("m = n = 'One bad thing'\n n = m\n raise ValueError(x)", [None]),
        ("a = 'One bad thing'\n b = a\n raise ValueError(b)", ["One bad thing"]),
        ("a = b\n b = a\n raise ValueError(b)", [None]),
    ],
)
def test_a_variable_is_followed_to_what_it_can_hold(body, expected):
    found = texts("a.py", FUNCTION + " " + body + "\n")
    assert sorted(found, key=str) == sorted(expected, key=str)


@pytest.mark.parametrize(
    "path, code, expected",
    [
        ("a.js", "const M = 'Save failed now'; function f() { throw new Error(M); }", ["Save failed now"]),
        ("a.js", "function f(x) { let m; if (x) { let m = 'Inner text'; } throw new Error(m); }", [None]),
        ("a.js", "function f() { throw new Error(m); } function g() { const m = 'Not this one'; }", [None]),
        ("a.js", "function f(x) { throw new Error(x.detail || 'Save failed now'); }", ["Save failed now", None]),
        ("a.js", "function f(x) { const m = `No ${x} here`; throw new Error(m); }", ["No {x} here"]),
        ("a.js", "function f(k) { const m = 'errors.save'; throw new Error(t(m)); }", [None]),
        ("a.js", "class A { m = 'Save failed now'; f() { throw new Error(this.m); } }", ["Save failed now"]),
        ("a.js", "const M = Object.freeze({a: 'Save failed now'}); function f() { throw new Error(M.a); }",
         ["Save failed now"]),
        ("a.ts", "enum M { A = 'Save failed now' } function f() { throw new Error(M.A as string); }",
         ["Save failed now"]),
        ("a.js", "function f(x) { switch (x) { case 1: m = 'One bad'; break; case 2: throw new Error(m); } }", [None]),
        ("A.java", 'class A { static final String M = "Save failed now"; void f() { throw new E(M); } }',
         ["Save failed now"]),
        ("A.java", 'class A { String m; void g() { m = "Save failed now"; } void f() { throw new E(m); } }',
         ["Save failed now"]),
        ("A.java", 'class A { void f(int x) { String m = "No %d here"; throw new E(String.format(m, x)); } }',
         ["No %d here"]),
        ("a.php", "<?php function f($x) { $m = $x ? 'One bad' : 'Two bad'; throw new E($m); }", ["One bad", "Two bad"]),
        ("a.php", "<?php $m = 'Not seen inside'; function f() { throw new E($m); }", [None]),
        ("a.php", "<?php function f() { $m = 'Save failed now'; return function() { throw new E($m); }; }", [None]),
        ("a.php", "<?php function f() { $m = 'Save failed now'; return function() use ($m) { throw new E($m); }; }",
         ["Save failed now"]),
        ("a.php", "<?php class A { const M = 'Save failed now'; function f() { throw new E(self::M); } }",
         ["Save failed now"]),
        ("a.php", "<?php function f($all) { foreach ($all as $m) { throw new E($m); } }", [None]),
        ("a.php", "<?php class A { private $m = 'Save failed now'; function f() { throw new E(sprintf($this->m)); } }",
         ["Save failed now"]),
        ("a.svelte", "<script>const M = 'Save failed now'; function f() { throw new Error(M); }</script>",
         ["Save failed now"]),
        ("a.html", "<script>function fail(message) { throw new Error(message); }\nfail('Save failed now');</script>",
         [None, "Save failed now"]),
    ],
)
def test_each_language_follows_its_own_names(path, code, expected):
    assert texts(path, code) == expected


def test_a_reason_covers_a_text_where_it_is_written():
    code = "def f():\n    m = 'Failed'  # error-scan: ok the caller adds more\n    raise ValueError(m)\n"
    assert scan_source("a.py", code.encode()).findings == []


PASSES = {
    "py": {
        "errors.py": "def fail(message):\n    raise ValueError(message)\n\ndef deeper(text):\n    fail(text)\n",
        "a.py": "from .errors import fail as stop, deeper\n\nstop('Save failed')\ndeeper('Open failed')\n",
    },
    "ts": {
        "errors.service.ts": (
            "export function fail(message: string) { throw new Error(message); }\n"
            "export const deeper = (text: string) => fail(text);\n"
        ),
        "a.ts": (
            "import { fail as stop, deeper } from './errors.service';\n\nstop('Save failed');\ndeeper('Open failed');\n"
        ),
    },
    "php": {
        "Errors.php": (
            "<?php\nnamespace A\\B;\nclass Errors {\n static function fail($message) { throw new E($message); }\n"
            " static function deeper($message) { self::fail($message); }\n}\n"
        ),
        "a.php": "<?php\nuse A\\B\\Errors;\nErrors::fail('Save failed');\nErrors::deeper('Open failed');\n",
    },
    "java": {
        "Errors.java": (
            "package a.b; class Errors {\n static void fail(String message) { throw new E(message); }\n"
            " static void fail(String message, int code) { log(code); }\n"
            " static void deeper(String message) { fail(message); }\n}\n"
        ),
        "a.java": (
            'import a.b.Errors; class U { void f() {\n\nErrors.fail("Save failed");\nErrors.deeper("Open failed");\n'
            'Errors.fail("Not a message", 5); } }\n'
        ),
    },
}


@pytest.mark.parametrize("language", PASSES)
def test_a_text_given_to_a_function_is_judged_where_it_is_given(tmp_path, language):
    result = folder(tmp_path, PASSES[language])
    assert said(result, f"a.{language}") == [(3, "Save failed", "", None), (4, "Open failed", "", None)]
    assert {f.path for f in result.findings} == {f"a.{language}"}
    # The place that reports it is the one in the function, and is counted once.
    assert [p.path for p in result.places] == [next(iter(PASSES[language]))]


def test_a_text_goes_through_as_many_functions_as_there_are(tmp_path):
    chain = "\n".join(f"def f{n}(message):\n    f{n - 1}(message)" for n in range(1, 30))
    result = folder(tmp_path, {"a.py": f"def f0(message):\n    raise E(message)\n{chain}\nf29('Save failed')\n"})
    assert "Save failed" in [m.text for m in result.messages]


def test_a_text_in_another_file_says_where_it_is(tmp_path):
    files = {
        "app/texts.py": "\nSAVE = 'Save failed'\n",
        "app/a.py": "from .texts import SAVE\nraise ValueError(SAVE)\n",
    }
    result = folder(tmp_path, files)
    assert said(result, "app/a.py") == [(2, "Save failed", "app/texts.py", 2)]
    assert (result.findings[0].written_path, result.findings[0].written_line) == ("app/texts.py", 2)


@pytest.mark.parametrize(
    "files",
    [
        # From a library that is not here.
        {"texts.py": "SAVE = 'Save failed'\n", "a.py": "from library import SAVE\nraise ValueError(SAVE)\n"},
        {"texts.py": "SAVE = 'Save failed'\n", "a.py": "raise ValueError(SAVE)\n"},
        {"x/texts.py": "S = 'Save failed'\n", "y/texts.py": "S = 'Open failed'\n",
         "a.py": "from texts import S\nraise ValueError(S)\n"},
        {"b.py": "def fail(message):\n    raise E(message)\n", "a.py": "def g(fail):\n    fail('Save failed')\n"},
        {"b.py": "class T:\n    S = 'Save failed'\nclass T:\n    S = 'Open failed'\nraise ValueError(T.S)\n"},
        {"b.py": "def find(name):\n    raise NotFound(name)\nfind('the user')\n"},
        {"b.js": "const api = {fail(message) { throw new Error(message); }};\nfail('Save failed');\n"},
    ],
)
def test_a_name_that_may_mean_something_else_is_not_followed(tmp_path, files):
    assert [m.text for m in folder(tmp_path, files).messages if m.text] == []


def test_the_message_of_a_constraint_is_not_counted_twice(tmp_path):
    files = {
        "src/NameConstraint.php": "<?php\nclass Name extends Constraint {\n public $message = 'Failed';\n}\n",
        "src/NameValidator.php": (
            "<?php\nclass NameValidator {\n function validate($v, $constraint) {\n"
            "  $this->context->addViolation($constraint->message);\n }\n}\n"
        ),
    }
    result = folder(tmp_path, files)
    assert [f.path for f in result.findings] == ["src/NameConstraint.php"]
    used = next(m for m in result.messages if m.path == "src/NameValidator.php")
    assert (used.status, used.text, used.written_line) == ("not-judged", "Failed", 3)


@pytest.mark.parametrize(
    "path, code",
    [
        ("a.py", "class Gone(Exception):\n    def __init__(self, n):\n"
                 "        super().__init__(f'No {n} here, add it')\nraise Gone('port')\n"),
        ("a.php", "<?php class Gone extends \\Exception { function __construct($n) {\n"
                  " parent::__construct(\"No $n here, add it\"); } }\nfunction f() { throw new Gone('port'); }"),
        ("a.js", "class Gone extends Error { constructor(n) {\n super(`No ${n} here, add it`); } }\n"
                 "function f() { throw new Gone('port'); }"),
    ],
)
def test_an_error_that_writes_its_own_text_is_judged_there(path, code):
    result = scan_source(path, code.encode())
    assert [f.rule for f in result.findings if "port" in f.problem] == []
    raised = result.messages[-1]
    assert raised.status == "not-judged" and raised.written_line


def test_a_catch_that_calls_a_function_which_reports_is_not_silent():
    code = "def tell(message):\n    logger.error(message)\ntry:\n    f()\nexcept Exception:\n    tell('Not saved')\n"
    assert "silent-catch" not in [f.rule for f in scan_source("a.py", code.encode()).findings]


def test_two_scans_give_the_same_report(tmp_path):
    files = {f"p{n}/{name}": code for n in range(40) for pair in PASSES.values() for name, code in pair.items()}
    first = folder(tmp_path, files, jobs=1)
    again = scan(tmp_path, all_messages=True, jobs=4)
    apart = scan(tmp_path, all_messages=True, jobs=1, apart=True)
    reports = {as_json(one, one.findings, 0, True) for one in (first, again, apart)}
    assert len(reports) == 1
    assert "written_line" in json.loads(reports.pop())["findings"][0]


@pytest.mark.parametrize(
    "path, code",
    [
        ("a.py", "def f(x):\n" + "".join(f" m = 'Bad thing {n}' if x else m\n" for n in range(3000))
                 + " raise ValueError(m)\n" * 3000),
        ("a.js", "function f() {" + "if (x) {" * 3000 + "throw new Error(m);" * 3000 + "}" * 3000 + "}"),
        ("a.js", "let m;" + "function f() { m = 'Bad thing'; throw new Error(m); }" * 8000),
        ("a.js", "const fail = m => { throw new Error(m) };" + "let a = 'x y'; fail(a);" * 15000),
        ("a.php", "<?php class A {" + "".join(f"const C{n} = self::C{n + 1};" for n in range(20000))
                  + "function f() {" + "throw new E(self::C1);" * 5000 + "} }"),
        ("a.py", "m = '" + "word " * 100000 + "'\n" + "def f():\n raise ValueError(m)\n" * 3000),
    ],
)
def test_a_file_made_to_keep_the_search_busy_ends_soon(path, code):
    began = time.monotonic()
    scan_source(path, code.encode())
    assert time.monotonic() - began < 15


def test_a_text_that_was_followed_gets_a_better_message_too():
    code = "TEXT = 'The path is invalid'\ndef f(path):\n    if g(path):\n        raise ValueError(TEXT)\n"
    [finding] = scan_source("a.py", code.encode()).findings
    assert (finding.suggested_message, finding.written_line) == ("The path {path} is invalid. Check its value.", 1)
