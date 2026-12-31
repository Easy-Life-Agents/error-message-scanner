"""A text is only given to a report when the code says that it is that one."""

import pytest

from error_message_scanner.output import as_json
from error_message_scanner.scan import scan, scan_source


def folder(tmp_path, files, **options):
    for name, code in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(code)
    return scan(tmp_path, all_messages=True, **options)


def texts(path, code):
    return sorted((m.text for m in scan_source(path, code.encode()).messages), key=str)


FAIL = "def fail(message):\n    raise ValueError(message)\n"
JS_FAIL = "export function fail(message) { throw new Error(message); }\nexport const SAVE = 'Save failed now';\n"

NOT_THE_SAME = {
    "a parameter named as an object elsewhere": {
        "a.js": "function f(options) { throw new Error(options.message); }",
        "b.js": "const options = {message: 'Save failed now'};",
    },
    "a variable named as an object elsewhere": {
        "a.js": "async function f() { const result = await load(); throw new Error(result.message); }",
        "b.js": "const result = {message: 'Save failed now'};",
    },
    "a parameter that hides an object of the file": {
        "a.js": "const options = {message: 'Save failed now'};\n"
            "function f(options) { throw new Error(options.message); }",
    },
    "a variable of the file named as an object elsewhere": {
        "a.js": "const config = load();\nfunction f() { throw new Error(config.message); }",
        "b.js": "const config = {message: 'Save failed now'};",
    },
    "a parameter that hides a module": {
        "errors.py": "SAVE = 'Save failed now'\n",
        "a.py": "import errors\ndef f(errors):\n    raise ValueError(errors.SAVE)\n",
    },
    "a parameter that hides a class": {
        "a.js": "class Errors { static fail(message) { throw new Error(message); } }\n"
                "function f(Errors) { Errors.fail('Only a label here'); }",
    },
    "a module with the same last word": {
        "app/errors.py": f"SAVE = 'Save failed now'\n{FAIL}",
        "app/b.py": "from library.errors import SAVE, fail\nfail('Only a label here')\nraise ValueError(SAVE)\n",
    },
    "a library with the same last word": {
        "src/errors.js": JS_FAIL,
        "src/b.js": "import {SAVE, fail} from 'library/errors';\nfail('Only a label here');\n"
            "throw new Error(`${SAVE}`);",
    },
    "a package named as a file": {
        "src/errors.js": JS_FAIL,
        "src/b.js": "import {fail} from 'errors';\nfail('Only a label here');",
    },
    "a file beside this one that is not there": {
        "src/x/errors.js": JS_FAIL,
        "src/y/b.js": "import {SAVE, fail} from './errors';\nfail('Only a label here');\nthrow new Error(SAVE + '');",
    },
    "a class of a library that a project has one named as": {
        "base.py": f"class TestCase:\n    S = 'Save failed now'\n    def fail(self, message):\n"
            f"        raise E(message)\n{FAIL}",
        "a.py": "import unittest\nclass A(unittest.TestCase):\n    def f(self):\n"
            "        self.fail('Only a label here')\n"
                "        raise ValueError(self.S)\n",
    },
    "a class that a star may bring in": {
        "texts.py": "class Texts:\n    S = 'Save failed now'\n",
        "a.py": "from library import *\nraise ValueError(Texts.S)\n",
    },
    "a class of another namespace": {
        "Errors.php": "<?php\nnamespace A;\nconst S = 'Save failed now';\nclass Errors {\n"
            " const S = 'Save failed now';\n"
                      " static function fail($message) { throw new E($message); }\n}\n",
        "b.php": "<?php\nnamespace B;\nfunction f() { throw new E(Errors::S); }\n"
            "function g() { throw new E(\\V\\Errors::S); }\n"
                 "function h() { throw new E(S); }\nErrors::fail('Only a label here');\n",
    },
    "a class of another package": {
        "a/Errors.java": 'package a; class Errors { static final String S = "Save failed now";\n'
                         " static void fail(String message) { throw new E(message); } }",
        "b/B.java": "package b; import com.lib.*; class B { void f() { throw new E(Errors.S); }\n"
                    ' void g() { Errors.fail("Only a label here"); } }',
    },
    "arguments whose number is not known": {
        "a.py": "def fail(code, message):\n    raise ValueError(message)\nfail(*pair, 'Only a label here')\n",
        "a.js": "function fail(code, message) { throw new Error(message); }\nfail(...pair, 'Only a label here');",
        "a.php": "<?php function fail($code, $message) { throw new E($message); }\n"
            "fail(...$pair, ...['Only a label']);",
    },
    "a function inside another one": {
        "a.py": "from library import report\ndef g():\n    def report(message):\n        raise ValueError(message)\n"
                "def h():\n    report('Only a label here')\n",
        "a.js": "function g() { function tell(message) { throw new Error(message); } }\n"
                "function h() { tell('Only a label here'); }",
        "b.js": "helper.show = function(message) { throw new Error(message); };\nshow('Only a label here');",
    },
}


@pytest.mark.parametrize("case", NOT_THE_SAME)
def test_two_things_with_one_name_are_not_taken_for_each_other(tmp_path, case):
    assert [m.text for m in folder(tmp_path, NOT_THE_SAME[case]).messages if m.text] == []


THE_SAME = {
    "handed on by a package": {
        "app/errors/__init__.py": "from .texts import SAVE\nfrom .calls import *\n",
        "app/errors/texts.py": "SAVE = 'Save failed now'\n",
        "app/errors/calls.py": FAIL,
        "app/a.py": "from app.errors import SAVE, fail\nfail('Open failed now')\nraise ValueError(SAVE)\n",
    },
    "handed on by an index": {
        "src/errors/index.js": "export {SAVE as KEPT} from './texts';\nexport * from './calls';",
        "src/errors/texts.js": "export const SAVE = 'Save failed now';",
        "src/errors/calls.js": "export function fail(message) { throw new Error(message); }",
        "src/a.js": "import {KEPT, fail} from '@/errors';\nfail('Open failed now');\n"
                    "function f() { throw new Error(KEPT); }",
    },
    "a module by its name": {
        "app/errors.py": f"SAVE = 'Save failed now'\n{FAIL}",
        "app/x/a.py": "from .. import errors\nerrors.fail('Open failed now')\nraise ValueError(errors.SAVE)\n",
    },
    "the namespace of the file": {
        "Errors.php": "<?php\nnamespace A\\B;\nclass Errors {\n const S = 'Save failed now';\n"
                      " static function fail($message) { throw new E($message); }\n}\n",
        "b.php": "<?php\nnamespace A;\nfunction f() { throw new E(B\\Errors::S); }\n"
            "\\A\\B\\Errors::fail('Open failed now');\n",
    },
    "a function without a namespace": {
        "a.module": "<?php\nconst S = 'Save failed now';\nfunction fail($message) { throw new E($message); }\n",
        "b.php": "<?php\nnamespace A;\nfunction f() { throw new E(S); }\nfail('Open failed now');\n",
    },
    "the package of the file": {
        "a/Errors.java": 'package a; class Errors { static final String S = "Save failed now";\n'
                         " static void fail(String message) { throw new E(message); } }",
        "a/B.java": 'package a; class B { void f() { throw new E(Errors.S); }\n'
            ' void g() { Errors.fail("Open failed now"); } }',
    },
    "a function inside another one, called in there": {
        "a.js": "const S = 'Save failed now';\nfunction g() { tell('Open failed now'); throw new Error(S);\n"
                "function tell(message) { throw new Error(message); } }",
    },
}


@pytest.mark.parametrize("case", THE_SAME)
def test_a_name_is_followed_to_where_the_code_says(tmp_path, case):
    result = folder(tmp_path, THE_SAME[case])
    assert sorted(m.text for m in result.messages if m.text) == ["Open failed now", "Save failed now"]


def test_a_folder_scanned_from_inside_its_package(tmp_path):
    folder(tmp_path, {"app/errors.py": FAIL, "app/a.py": "from app.errors import fail\nfail('Save failed now')\n"})
    assert "Save failed now" in [m.text for m in scan(tmp_path / "app", all_messages=True).messages]


ONE, TWO, ZERO = "Alpha bad thing", "Beta bad thing", "Zero bad thing"


@pytest.mark.parametrize(
    "path, code, expected",
    [
        ("a.py", f"def f(xs):\n for x in xs:\n  m = '{ONE}'\n  if not x:\n   m = '{TWO}'\n   print(m)\n   continue\n"
                 "  raise ValueError(m)\n", [ONE]),
        ("a.py", f"def f(xs):\n for x in xs:\n  m = '{ONE}'\n  if not x:\n   m = '{TWO}'\n   break\n"
                 "  raise ValueError(m)\n", [ONE]),
        ("a.py", f"def f(xs):\n m = '{ONE}'\n for x in xs:\n  if x:\n   m = '{TWO}'\n   break\n raise ValueError(m)\n",
         [ONE, TWO]),
        ("a.js", f"function f(xs) {{ for (const x of xs) {{ let m; if (x) {{ m = '{ONE}'; continue; }}"
                 " throw new Error(m); } }", [None]),
        ("a.js", f"function f(x) {{ let m = '{ZERO}'; switch (x) {{ case 1: {{ m = '{ONE}'; break; }}"
                 " case 2: throw new Error(m); } }", [ZERO]),
        ("a.php", f"<?php function f($x) {{ $m = '{ZERO}'; switch ($x) {{ case 1: {{ $m = '{ONE}'; break; }}"
                  " case 2: throw new E($m); } }", [ZERO]),
        ("A.java", f'class A {{ void f(int x) {{ String m = "{ZERO}"; switch (x) {{ case 1 -> m = "{ONE}";'
                   " case 2 -> throw new E(m); } } }", [ZERO]),
        ("a.py", f"def f(x):\n m = '{ONE}'\n try:\n  m = '{TWO}'\n  return g(x)\n except KeyError:\n  pass\n"
                 " raise ValueError(m)\n", [TWO]),
        ("a.js", f"function f(x) {{ let m = '{ONE}'; try {{ m = '{TWO}'; return g(x); }} catch (e) {{ h(e); }}"
                 " throw new Error(m); }", [TWO]),
        ("a.py", f"def f(x):\n m = '{ONE}'\n try:\n  g(x)\n  m = '{TWO}'\n except KeyError:\n  pass\n"
                 " raise ValueError(m)\n", [ONE, TWO]),
        ("a.py", f"def f(x):\n if x:\n  m = '{ONE}'\n  return m\n m = '{TWO}'\n raise ValueError(m)\n", [TWO]),
        ("a.py", f"def f(x, y):\n m = '{ZERO}'\n if x:\n  if y: m = '{ONE}'\n  else: m = '{TWO}'\n else: return\n"
                 " raise ValueError(m)\n", [ONE, TWO]),
        ("a.js", f"function f(x) {{ let m = '{ONE}'; do {{ m = '{TWO}'; }} while (x()); throw new Error(m); }}", [TWO]),
        ("A.java", f'class A {{ void f() {{ String m = "{ONE}"; synchronized (this) {{ m = "{TWO}"; }}'
                   " throw new E(m); } }", [TWO]),
        ("a.py", f"def f():\n m = '{ONE}'\n def g():\n  nonlocal m\n  m = '{TWO}'\n g()\n raise ValueError(m)\n",
         [ONE, TWO]),
        ("a.py", f"M = '{ONE}'\ndef g():\n global M\n M = '{TWO}'\ndef f():\n raise ValueError(M)\n", [ONE, TWO]),
        ("a.php", f"<?php function f() {{ $m = '{ONE}'; $g = function() use (&$m) {{ $m = '{TWO}'; }}; $g();"
                  " throw new E($m); }", [ONE, TWO]),
        ("a.php", f"<?php function f() {{ $m = '{ONE}'; $g = function() use ($m) {{ throw new E($m); }};"
                  f" $m = '{TWO}'; $g(); }}", [ONE]),
        ("a.php", f"<?php function f($x) {{ $m = '{ONE}'; $g = function() use ($m, $x) {{ if ($x) {{ $m = '{TWO}'; }}"
                  " throw new E($m); }; }", [ONE, TWO]),
        ("a.php", f"<?php function check($x, &$m) {{ $m = load($x); }}\nfunction f($x) {{ $m = '{ONE}';"
                  " if (!check($x, $m)) { throw new E($m); } }", [ONE, None]),
        ("a.py", f"M = '{ZERO}'\ndef f(x):\n m = '{ONE}'\n match x:\n  case [m]:\n   raise ValueError(m)\n",
         [ONE, None]),
        ("A.java", f'class A {{ String m = "{ONE}"; void f(Object o) {{ if (o instanceof String m) throw new '
            f'E(m); }} }}',
         [None]),
        ("A.java", f'class A {{ String m = "{ONE}"; H h = new H() {{ String m = load(); void f() {{ throw new '
            f'E(m); }} }};'
                   " void g() { throw new E(m); } }", [ONE, None]),
        ("a.js", f"const M = {{a: '{ONE}'}};\nM.a = '{TWO}';\nfunction f() {{ throw new Error(M.a); }}", [ONE, TWO]),
        ("a.py", f"class A:\n def __init__(self, message='{ONE}'):\n  self.message = message\n"
                 f" S = '{TWO}'\n message = '{TWO}'\n def f(self):\n  raise ValueError(self.message)\n", [TWO, None]),
    ],
)
def test_only_the_texts_that_can_be_there_are_given(path, code, expected):
    assert texts(path, code) == sorted(expected, key=str)


def test_a_constant_set_twice_has_its_last_text_in_other_files(tmp_path):
    files = {"t.py": f"M = '{ONE}'\nM = '{TWO}'\n", "a.py": "from t import M\nraise ValueError(M)\n"}
    assert [m.text for m in folder(tmp_path, files).messages] == [TWO]


@pytest.mark.parametrize("name", ["aa.py", "zz.py"])
def test_the_names_and_the_number_of_files_change_nothing(tmp_path, name):
    module = name.removesuffix(".py")
    files = {
        "deep.py": "def deeper(message):\n    raise ValueError(message)\n",
        name: "from deep import deeper\ndef fail(message, hint):\n    if hint:\n        deeper(hint)\n"
              "    raise ValueError(message)\n",
        **{f"c{n}.py": f"from {module} import fail\nfail('Save failed {n} now', 'Try it again soon')\n"
            f"" for n in range(210)},
    }
    first = folder(tmp_path, files, jobs=1)
    for options in ({"jobs": 2}, {"jobs": 1, "apart": True}):
        again = scan(tmp_path, all_messages=True, **options)
        assert as_json(again, again.findings, 0, True) == as_json(first, first.findings, 0, True)
    few = tmp_path / "few"
    result = folder(few, {n: c for n, c in files.items() if not n.startswith("c") or n == "c1.py"})
    # Which of the two is the message is not known, so neither is judged, in a large scan or a small one.
    assert [m.text for m in result.messages if m.path == "c1.py"] == []
    assert [m.text for m in first.messages if m.path == "c1.py"] == []


def test_a_reason_beside_a_text_covers_its_use_in_other_files(tmp_path):
    files = {
        "t.py": "S = 'It failed'  # error-scan: ok the caller adds more\n",
        "a.py": "from t import S\nraise ValueError(S)\n",
    }
    assert folder(tmp_path, files).findings == []


def test_a_new_text_in_another_file_is_a_new_finding(tmp_path):
    names = []
    for text in ("It failed", "Something went wrong"):
        files = {"t.py": f"S = '{text}'\n", "a.py": "from t import S\nraise ValueError(S)\n"}
        names += [f.fingerprint for f in folder(tmp_path, files).findings]
    assert len(set(names)) == 2


def test_words_put_before_a_caught_error_are_read():
    code = ("def f(path):\n    try:\n        g(path)\n    except OSError as err:\n"
            "        m = 'Could not read the file ' + str(err)\n        raise ValueError(m)\n")
    [message] = scan_source("a.py", code.encode()).messages
    assert message.text == "Could not read the file {str(err)}"


def test_an_error_named_with_its_module_is_found(tmp_path):
    files = {
        "errors.py": "class Gone(Exception):\n    def __init__(self, n):\n"
            "        super().__init__(f'No {n} here, add it')\n",
        "a.py": "import errors\nraise errors.Gone('port')\n",
    }
    [raised] = [m for m in folder(tmp_path, files).messages if m.path == "a.py"]
    assert (raised.status, raised.written_path) == ("not-judged", "errors.py")


def test_the_text_of_an_error_in_one_of_two_cases_is_still_shown_as_it_is():
    code = "f().catch(function (err) { box.textContent = x ? 'Book locked' : err.message; });"
    assert [f.rule for f in scan_source("a.js", code.encode()).findings] == ["weak-message", "raw-error-on-screen"]
