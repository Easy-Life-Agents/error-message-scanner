"""Code written to keep the scan busy, to fill the memory, or to get something into a suggested message."""

import itertools
import re
import time

import pytest

from error_message_scanner import linked, suggested
from error_message_scanner import scan as scan_module
from error_message_scanner.languages.follow import TWO_PLACES, is_key
from error_message_scanner.linked import without_classes
from error_message_scanner.scan import scan, scan_source


def put(folder, files):
    for name, code in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(code)
    return folder


def shown(result):
    return [(m.path, m.text, m.status, m.reason) for m in result.messages]


NOT_LOOKED_UP = "1 file: not every message in it was looked up in the other files"
TWO = {
    "a.py": "from b import fail\nfail('It failed')\n",
    "b.py": "def fail(message):\n    raise ValueError(message)\n",
}
VALUES = ",".join(f"v{i:02d}_" + "x" * 190 for i in range(20))
BUSY = {
    "long package": lambda: {
        "F.java": "package p;\nclass F { static void f(String message){ throw new RuntimeException(message); } }\n",
        "M.java": "import static p" + ".A" * 400_000 + '.a.b.f;\nclass M { void r(){ f("a b"); } }\n',
    },
    "stars": lambda: {
        "s.js": "export * from'./s'\n" * 20_000,
        "f.js": "export function f(m){ throw new Error(m) }\n",
        **{
            f"m{k}.js": "import {" + ",".join(f"f as g{j}" for j in range(200)) + "} from './s';\n"
            + "".join(f"g{j}('a b');\n" for j in range(200))
            for k in range(8)
        },
    },
    "stars of stars": lambda: {
        "f.js": "export function f(m){ throw new Error(m) }\n",
        **{f"s{i}.js": "".join(f"export * from './s{j}'\n" for j in range(150)) for i in range(150)},
        **{f"m{k}.js": "import {f} from './s1';\n" + "f('a b');\n" * 50 for k in range(20)},
    },
    "one name in many namespaces": lambda: {
        f"a{i}.php": f"<?php\nnamespace n{i};\nfunction f($m) {{ throw new \\Exception($m); }}\n"
        + "".join(f"use function x{j}\\f as g{j};\n" for j in range(100))
        + "".join(f"g{j}('a');\n" for j in range(100))
        for i in range(150)
    },
    "chain of functions": lambda: {
        "a.py": "def f0(message):\n    raise RuntimeError(message)\n"
        + "".join(f"def f{i}(message):\n    f{i - 1}(message)\n" for i in range(1, 1_500)),
    },
    "underscores": lambda: {
        f"a{i}.py": f'M = "{text}"\ndef f():\n    raise RuntimeError(M)\n'
        for i, text in enumerate(("a" + "_" * 40 + "!", "Name:" + "_" * 40 + "(sign)", "a" + "_" * 1_000_000 + "!"))
    },
    "wide block": lambda: {
        "a.js": "function f(q){ let m; if(q){m='a b';" + "x;" * 60_000 + "}else{m='c d'}\n"
        + "throw new Error(m);" * 300 + "}",
    },
}


@pytest.mark.parametrize("name", BUSY)
def test_no_folder_is_slow(tmp_path, name):
    put(tmp_path, BUSY[name]())
    begun = time.process_time()
    result = scan(tmp_path, jobs=1)
    assert time.process_time() - begun < 15
    assert not [p for p in result.problems if "stopped after" in p]


def test_a_long_chain_of_functions_is_named(tmp_path):
    put(tmp_path, BUSY["chain of functions"]())
    assert scan(tmp_path, jobs=1).problems == [
        "Not every message was followed to where it is written, one is handed on through more than 50 functions"
    ]


def test_the_time_limit_also_ends_the_search_between_files(tmp_path, monkeypatch):
    put(tmp_path, TWO)
    real = scan_module._follow

    def late(files, read, above="", until=None, rounds=None):
        return real(files, read, above, time.monotonic() - 1 if until else None, rounds)

    monkeypatch.setattr(scan_module, "_follow", late)
    [problem] = scan(tmp_path).problems
    assert problem.endswith("the time limit of the whole scan was over")
    assert scan(tmp_path, seconds=0).problems == []


def test_a_file_that_keeps_the_search_busy_is_counted(tmp_path, monkeypatch):
    put(tmp_path, TWO)
    monkeypatch.setattr(linked, "MAX_WORK", 0)
    result = scan(tmp_path)
    assert result.languages["Python"] == 2
    assert result.problems == [NOT_LOOKED_UP]


def test_the_time_of_a_file_counts_for_all_its_turns(tmp_path, monkeypatch):
    put(tmp_path, TWO)
    real = scan_module._scan_file_apart

    def slow(job, known=None, **more):
        result = real(job, known, **more)
        result.seconds = scan_module.MAX_SECONDS + 1
        return result

    monkeypatch.setattr(scan_module, "_scan_file_apart", slow)
    assert scan(tmp_path).problems == [NOT_LOOKED_UP]


def test_what_a_file_keeps_for_others_is_counted():
    code = (
        "V0 = 'a b' % (" + VALUES + ")\n"
        + "".join(f"def g{i}():\n    global A\n    A = 'a b {i}' % ({VALUES})\n" for i in range(20))
        + "A = V0\n" + "".join(f"B{i} = A\n" for i in range(600))
    )
    links = scan_source("a.py", code.encode()).links
    kept = sum(
        len(t.text) + len(t.literal) + sum(map(len, t.values)) for texts, _ in links.texts.values() for t in texts
    )
    assert links.texts and kept <= links.size <= linked.MAX_LINKED_IN_FILE


def test_the_quick_checks_say_what_the_plain_patterns_say():
    key = re.compile(r"\w+(?:[._:/-]+\w+)+|[A-Z0-9_]+")
    for length in range(7):
        for text in map("".join, itertools.product("aA_.- ", repeat=length)):
            assert is_key(text) == bool(key.fullmatch(text)), text
    outer = re.compile(r"(?:\.[A-Z]\w*)+$")
    for length in range(8):
        for text in map("".join, itertools.product("aA.-", repeat=length)):
            assert without_classes(text) == outer.sub("", text), text


# Two files with one name.

USES = "from app.errors import FAILED\ndef go():\n    raise RuntimeError(FAILED)\n"
CALLS = "from app.h import fail\ndef go():\n    fail('It failed')\n"
PASSES = "def fail(message):\n    raise RuntimeError(message)\n"


def test_a_copy_somewhere_else_hides_nothing(tmp_path):
    put(tmp_path, {
        "app/a.py": USES, "app/errors.py": "FAILED = 'It failed'\n", "x/app/errors.py": "FAILED = 'x y'\n",
        "app/b.py": CALLS, "app/h.py": PASSES, "x/app/h.py": "def fail(message):\n    pass\n",
    })
    result = scan(tmp_path)
    assert {(f.path, f.line) for f in result.findings} == {("app/a.py", 3), ("app/b.py", 3)}


def test_code_uses_the_copy_beside_it(tmp_path):
    put(tmp_path, {
        "app/a.py": USES, "app/errors.py": "FAILED = 'It failed'\n",
        "x/app/a.py": USES, "x/app/errors.py": "FAILED = 'Not saved'\n",
    })
    found = {f.path: f.written_path for f in scan(tmp_path).findings}
    assert found == {"app/a.py": "app/errors.py", "x/app/a.py": "x/app/errors.py"}


def test_a_name_with_two_places_is_listed_with_the_reason(tmp_path):
    put(tmp_path, {
        "a.php": "<?php\nnamespace m;\nfunction go() { throw new \\Exception(FAILED); }\n",
        "b.php": "<?php\nnamespace m;\nconst FAILED = 'It failed';\n",
        "c.php": "<?php\nnamespace m;\nconst FAILED = 'x y';\n",
    })
    result = scan(tmp_path, all_messages=True)
    assert result.findings == []
    assert shown(result) == [("a.php", None, "not-judged", TWO_PLACES)]


def test_a_call_that_can_mean_two_functions_is_listed(tmp_path):
    call = "<?php\nnamespace m;\nfunction go() { try { f(); } catch (\\Exception $e) { fail('It failed'); } }\n"
    passes = "<?php\nnamespace m;\nfunction fail($message) { throw new \\Exception($message); }\n"
    put(tmp_path, {"a.php": call, "b.php": passes, "c.php": "<?php\nnamespace m;\nfunction fail($message) { }\n"})
    result = scan(tmp_path, all_messages=True)
    assert ("a.php", "It failed", "not-judged", TWO_PLACES) in shown(result)
    # It may be the one that says nothing.
    assert [f.rule for f in result.findings] == ["silent-catch"]
    # Whichever is meant, the text is a message.
    put(tmp_path, {"c.php": passes})
    assert ("a.php", "vague-message") in {(f.path, f.rule) for f in scan(tmp_path).findings}


# What a suggested message may hold.

@pytest.mark.parametrize("name", [
    "$database_url", "$license_key", "$signed_url", "$reset_code", "$passport_number", "$iban_number", "$cvv_number",
    "$tax_id", "$encryption_key", "$url", "$webhook_uri", "$pin_number", "$patient_id", "$key", "$code",
])
def test_a_value_that_may_be_secret_is_not_offered(name):
    code = (
        f"<?php function loadOrder({name}) {{ try {{ f(); }} catch (\\Exception $e) {{ }} "
        f"if (g({name})) {{ throw new X('Unknown thing'); }} }}"
    )
    assert all(name not in f.suggested_message for f in scan_source("a.php", code.encode()).findings)


@pytest.mark.parametrize("name", ["$country_code", "$cache_key", "$page_url", "$mapping_id", "$taxonomy_id"])
def test_a_value_that_is_safe_is_offered(name):
    code = f"<?php function loadOrder({name}) {{ try {{ f(); }} catch (\\Exception $e) {{ }} }}"
    [finding] = scan_source("a.php", code.encode()).findings
    assert name in finding.suggested_message


def test_the_place_of_an_error_name_is_not_copied():
    code = (
        "def save_file(file_path):\n    try:\n        f()\n"
        "    except OSError as __import__('os').system('id'):\n        pass\n"
    )
    assert all("import" not in f.suggested_message for f in scan_source("a.py", code.encode()).findings)


@pytest.mark.parametrize("text", ["Invoice ${evil()} `+evil()+`", "Invoice {evil()}", "Invoice `x`", "Invoice \\\\x"])
def test_a_text_that_would_become_code_is_not_offered(text):
    code = f"function saveInvoice(id) {{ try {{ f() }} catch (e) {{ console.error('{text} failed') }} }}"
    assert all(not f.suggested_message for f in scan_source("a.js", code.encode()).findings)


def test_plain_places_for_values_do_not_count_as_code():
    assert not suggested.CODE_IN_TEXT.search("Could not save {} for {user.name} and {0}")
