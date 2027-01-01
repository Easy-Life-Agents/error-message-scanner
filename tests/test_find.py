"""A search: where a message comes from, how it gets there, and what is at a place that a log names."""

import io
import json
import re
import time

import pytest

from error_message_scanner import find
from error_message_scanner.cli import main
from error_message_scanner.find import place_of
from error_message_scanner.search import EXACT, PART, Search, same_file


def put(folder, files):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)


def ask(capsys, folder, *arguments, code=0):
    assert main([str(folder), *arguments, "--format", "json"]) == code
    return json.loads(capsys.readouterr().out)


def fits(seen, text):
    hits = Search((seen,)).hits(text)
    return hits[0].match if hits else None


@pytest.mark.parametrize("seen, text, match", [
    ("Could not save the order", "Could not save the order", EXACT),
    ("could not  save the order.", "Could not save the order", EXACT),
    ("save the ord", "Could not save the order", PART),
    ("2026-12-31 ERROR shop: Could not save order 12: disk full", "Could not save order {id}: {reason}", PART),
    ("Could not save order 12: disk full", "Could not save order %s: %s", PART),
    ("Could not save order 12: disk full", "Could not save order @id: @reason", PART),
    ("Order 12 of Ann was not sent", "Order {f({'a': 1})} of {name} was not sent", PART),
    ("Order 12 was not sent", "Order {id} was paid", None),
    ("Could not save the order", "{message}", None),
    # The rest can be put after it somewhere else. It comes last, as it fits with few letters.
    ("Could not save the order", "Could not", PART),
    ("The order", "order", None),
    ("not sent was Order 12", "Order {id} was not sent", None),
    ("invoice 412: the database is locked", "Could not save invoice {id}: the database is locked", PART),
    ("412: the database is locked", "Could not save invoice {id}: the database is locked", PART),
    ("Could not save invoice 412: the data", "Could not save invoice {id}: the data is gone", PART),
    ("Could not save invoice 412: the", "Could not save invoice {id}: the database is locked", PART),
    ("the order of the day was a long one and nothing else happened", "Could not load the order of the day", None),
    ("app.js:4 Expected '{' after the class name", "Expected '{' after the class name", PART),
    ("Could not charge 1,200 cents to the card", "Could not charge %,d cents to the card", PART),
    ("The disk ab     is full now", "The disk %-6s is full now", PART),
    ("10:02 Could not save the order", "Could not save the order\\n", PART),
    ("Can\u2019t save the order", "Can\\u2019t save the order", EXACT),
    ("Can't save the order", "Can t save the order", EXACT),
    ("x" * 3000 + " Could not save invoice 412", "Could not save invoice {id}", PART),
])
def test_a_text_fits_with_other_values_in_it(seen, text, match):
    assert fits(seen, text) == match


def test_the_place_the_text_and_the_way_of_a_message_are_found(tmp_path, capsys):
    put(tmp_path, {
        "a.py": "from b import fail\n\n\ndef pay(order):\n    fail(f'Order {order} was not paid')\n",
        "b.py": "def fail(text):\n    raise RuntimeError(text)\n",
        "c.py": "from a import pay\n\n\ndef checkout():\n    pay(12)\n",
    })
    shown = ask(capsys, tmp_path, "--find", "RuntimeError: Order 12 was not paid")
    one, = shown["found"]
    assert (one["kind"], one["match"], one["path"], one["line"], one["function"]) == (
        "message", "part", "a.py", 5, "pay",
    )
    assert [(step["path"], step["line"]) for step in one["passed_through"]] == [("a.py", 5), ("b.py", 2)]
    assert one["called_from"] == [{"folder": str(tmp_path), "path": "c.py", "line": 5, "function": "checkout"}]
    assert one["findings"] == [finding["fingerprint"] for finding in shown["findings"]]
    assert shown["looked_for"][0]["places"] == 1 and shown["found_more"] == 0
    assert not {"hits", "leads_to"} & one.keys()


def test_a_text_that_is_no_error_message_is_found_and_said_to_be_one(tmp_path, capsys):
    put(tmp_path, {
        "a.py": "def why():\n    return 'The disk of the server is full'\n",
        "b.js": "const why = 'The disk of ' + name + ' is full'\n",
        "c.php": "<?php\n$why = 'The disk of ' . $name . ' is full';\n",
        "d.sh": "why='The disk of the server is full'\n",
        "e.html": "<p>The disk of the server is full</p>\n<!-- The disk of the server is full -->\n",
    })
    found = ask(capsys, tmp_path, "--find", "The disk of the server is full")["found"]
    assert {(one["path"], one["line"], one["kind"]) for one in found} == {
        ("a.py", 2, "text"), ("b.js", 1, "text"), ("c.php", 2, "text"), ("d.sh", 1, "text"), ("e.html", 1, "text"),
    }
    assert all(one["status"] is None for one in found)


def test_an_error_message_comes_before_another_text_and_a_test_comes_last(tmp_path, capsys):
    put(tmp_path, {
        "a.py": "TEXT = ['The disk of the server is full']\n",
        "b.py": "raise OSError('The disk of the server is full now')\n",
        "tests/test_a.py": "raise OSError('The disk of the server is full')\n",
        "latest.py": "raise OSError('The disk of the server is full')\n",
    })
    found = ask(capsys, tmp_path, "--find", "The disk of the server is full")["found"]
    assert [one["path"] for one in found] == ["latest.py", "a.py", "b.py", "tests/test_a.py"]


def test_a_message_is_given_once_and_not_as_a_text_as_well(tmp_path, capsys):
    put(tmp_path, {"a.py": "TEXT = 'The disk is full'\n\n\ndef f():\n    raise OSError(TEXT)\n"})
    found = ask(capsys, tmp_path, "--find", "The disk is full")["found"]
    assert [(one["kind"], one["line"], one["written_line"]) for one in found] == [("message", 5, 1)]


def test_what_is_at_a_line(tmp_path, capsys):
    put(tmp_path, {
        "src/a.py": "def f():\n    try:\n        g()\n    except Exception:\n        pass\n    h()\n"
                    "    raise OSError('No')\n",
    })
    places = ["src/a.py:5", "src/a.py:6", f"{tmp_path}/src/a.py:7", "/var/www/shop/src/a.py:7:9", "src/a.py:99",
              "src/b.py:1"]
    shown = ask(capsys, tmp_path, *(part for place in places for part in ("--find-at", place)))
    assert [(one["looked_for"], one["kind"], one["line"], one["function"]) for one in shown["found"]] == [
        (0, "problem", 4, "f"), (1, "place", 6, "f"), (2, "message", 7, "f"), (3, "message", 7, "f"),
    ]
    assert shown["found"][0]["findings"] and shown["found"][1]["source"] == "h()"
    assert [bool(one["note"]) for one in shown["looked_for"]] == [False] * 4 + [True] * 2
    assert "no line 99" in shown["looked_for"][4]["note"] and "No file" in shown["looked_for"][5]["note"]


def test_a_path_of_another_computer():
    paths = ["core/index.php", "src/a/Order.php", "src/b/Order.php", "main.py"]
    assert same_file("/srv/shop/src/a/Order.php", paths) == ["src/a/Order.php"]
    assert same_file("C:\\shop\\src\\b\\Order.php", paths) == ["src/b/Order.php"]
    assert same_file("Order.php", paths) == ["src/a/Order.php", "src/b/Order.php"]
    assert same_file("/srv/app/main.py", paths) == ["main.py"]
    assert same_file("/srv/other/index.php", paths) == []


def test_a_place_is_a_file_and_a_line():
    assert place_of("a b.py:3") == ("a b.py", 3) and place_of("C:\\a.py:3:7") == ("C:\\a.py", 3)
    assert place_of("a.py") is place_of("a.py:0") is place_of(":3") is place_of("a.py:x") is None


def test_several_folders_before_and_after_the_options(tmp_path, capsys):
    put(tmp_path, {
        "one/a.py": "def f():\n    raise OSError('The disk is full')\n",
        "two/a.py": "from one.a import f\n\n\ndef g():\n    f()\n",
    })
    one, two = tmp_path / "one", tmp_path / "two"
    assert main([str(one), "--find", "The disk is full", str(two), "--format", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert [(found["folder"], found["path"]) for found in shown["found"]] == [(str(one), "a.py")]
    assert shown["found"][0]["called_from"] == [{"folder": str(two), "path": "a.py", "line": 5, "function": "g"}]
    assert shown["files_checked"] == {"Python": 2}
    assert main([str(one), str(two), "--find-at", f"{two}/a.py:5", "--format", "json"]) == 0
    assert [found["folder"] for found in json.loads(capsys.readouterr().out)["found"]] == [str(two)]


def test_the_report_gives_paths_that_can_be_opened(tmp_path, capsys):
    put(tmp_path, {"a.py": "def f():\n    raise OSError('Failed')\n\n\nf()\n"})
    assert main([str(tmp_path), "--find", "Failed", "--find", "This is nowhere at all"]) == 0
    shown = capsys.readouterr().out
    assert f"{tmp_path}/a.py" in shown and "It is in the function f." in shown and "How to fix it" in shown
    assert f"{tmp_path}/a.py, line 5" in shown and "No text in this code fits it" in shown
    assert main([str(tmp_path / "a.py"), "--find", "Failed"]) == 0
    assert f"── {tmp_path}/a.py ──" in capsys.readouterr().out


def test_a_common_name_is_not_said_to_be_called_everywhere(tmp_path, capsys):
    put(tmp_path, {
        "a.py": "def get():\n    raise OSError('The disk is full')\n\n\ndef own():\n    get()\n",
        **{f"b{number}.py": "x.get()\n" * 60 for number in range(3)},
    })
    one, = ask(capsys, tmp_path, "--find", "The disk is full")["found"]
    assert [(call["path"], call["line"]) for call in one["called_from"]] == [("a.py", 6)]
    assert one["called_from_more"] > 100
    main([str(tmp_path), "--find", "The disk is full"])
    assert "can mean another one" in " ".join(capsys.readouterr().out.split())


def test_the_limit_is_for_each_thing_looked_for(tmp_path, capsys):
    put(tmp_path, {"a.py": "raise OSError('The disk is full')\n" * 5 + "raise OSError('No such printer')\n"})
    shown = ask(capsys, tmp_path, "--find", "The disk is full", "--find", "No such printer", "--limit", "2")
    assert [one["looked_for"] for one in shown["found"]] == [0, 0, 1] and shown["found_more"] == 3
    assert shown["looked_for"][0]["places"] == 5
    assert ask(capsys, tmp_path, "--find", "The disk is full", "--limit", "0")["found_more"] == 0


class Given:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


def test_the_lines_of_another_program(tmp_path, capsys, monkeypatch):
    put(tmp_path, {"a.py": "raise OSError('The disk is full')\n"})
    monkeypatch.setattr("sys.stdin", Given(b"10:02 The disk is full\n\n10:02 The disk is full\n\xff other line\n"))
    shown = ask(capsys, tmp_path, "--find", "-")
    assert [one["places"] for one in shown["looked_for"]] == [1, 0]


@pytest.mark.parametrize("arguments, said", [
    (["--find", " "], "no text"),
    (["--find-at", "a.py"], "a file and a line"),
    (["--find", "a", "--baseline", "b.json"], "--baseline is for a scan"),
    (["--find", "a", "--fail-on", "high"], "--fail-on is for a scan"),
    (["--find", "a", "--all-messages"], "--all-messages is for a scan"),
    (["--find", "-"], "too many"),
    (["x"], "Only one folder"),
])
def test_a_wrong_search_is_explained_and_ends_with_2(tmp_path, capsys, monkeypatch, arguments, said):
    monkeypatch.setattr("sys.stdin", Given(b"".join(b"line %d\n" % n for n in range(find.MOST_LOOKED_FOR + 1))))
    with pytest.raises(SystemExit) as ended:
        main([str(tmp_path), *arguments])
    assert ended.value.code == 2 and said in capsys.readouterr().err


def test_too_much_from_another_program_is_not_read(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", Given(b"a" * 1_000_001))
    with pytest.raises(SystemExit):
        main([str(tmp_path), "--find", "-"])
    assert "too long" in capsys.readouterr().err


def test_a_search_that_could_not_read_everything_ends_with_2(tmp_path, capsys):
    put(tmp_path, {"a.py": "raise OSError('The disk is full')\n", "b.py": "def (\n"})
    assert ask(capsys, tmp_path, "--find", "The disk is full", code=2)["partly_read"] == [
        {"folder": str(tmp_path), "path": "b.py"}
    ]
    assert ask(capsys, tmp_path, "--find", "The disk is full", "--allow-partial")["found"]
    assert main([str(tmp_path), "--find", "The disk is full"]) == 2
    assert "exit code 2" in capsys.readouterr().out


def test_a_searched_text_cannot_add_a_line_or_control_the_terminal(tmp_path, capsys):
    put(tmp_path, {"a.py": "raise OSError('::error::owned by me \\x1b[31m ##[group]x')\n"})
    main([str(tmp_path), "--find", "x\n::error::owned by me \x1b[31m", "--find", "::error::owned by me"])
    shown = capsys.readouterr().out
    assert "\x1b" not in shown and not re.search(r"^\s*(::|##)|##\[", shown, re.MULTILINE)
    assert "##[" not in json.dumps(ask(capsys, tmp_path, "--find", "owned by me")["looked_for"])


def test_many_texts_against_many_searches_end_soon(tmp_path, capsys, monkeypatch):
    put(tmp_path, {"a.js": "x = [" + ",".join(f"'the word {n} of this list'" for n in range(20_000)) + "]\n"})
    lines = b"".join(b"the word %d of another list\n" % n for n in range(find.MOST_LOOKED_FOR))
    monkeypatch.setattr("sys.stdin", Given(lines))
    assert ask(capsys, tmp_path, "--find", "-")["problems"] == []


@pytest.mark.parametrize("name, code, seen, line", [
    ("a.py", "import sys\nsys.stderr.write('Can\\'t save the order\\n')\n", "10:02 Can't save the order", 2),
    ("a.js", "throw new Error('Can\\'t save the order')\n", "Error: Can't save the order", 1),
    ("a.java", "class A { void f() { throw new RuntimeException(\"Can't \\\"save\\\" the order\"); } }\n",
     "Can't \"save\" the order", 1),
    ("a.jsx", "const A = () => (\n  <p>Order {id} isn&rsquo;t here\n    any more</p>\n)\n",
     "Order 4 isn\u2019t here any more", 2),
    ("a.jsx", "const A = () => <div><b>x</b><p>Your orders are gone</p></div>\n", "Your orders are gone", 1),
    ("a.php", "<h1>Shop</h1>\n<?php if ($a): ?>\n<p>Order <?= $id ?> is not here</p>\n<?php endif; ?>\n",
     "Order 4 is not here", 3),
    ("a.php", "<?php\n$a = <<<X\nfirst line\nThe order {$id} is not here\nX;\n",
     "The order 4 is not here", 4),
    ("a.sh", "printf 'Could not copy %s to the backup\\n' \"$file\" >&2\n",
     "Could not copy a.txt to the backup", 1),
    ("a.sh", "cat <<X >&2\nfirst line\nCould not copy $a to the backup\nX\n",
     "Could not copy a.txt to the backup", None),
    ("a.svelte", "{#if empty}\n<p>There is nothing in your cart yet</p>\n{/if}\n",
     "There is nothing in your cart yet", 2),
    ("a.rb", "def empty\n  <<~TEXT\n    There is nothing in your cart yet\n  TEXT\nend\n",
     "There is nothing in your cart yet", 2),
    ("a.rs", "fn empty() {\n    tell(\"There is nothing \\\n        in your cart yet\");\n}\n",
     "There is nothing in your cart yet", 2),
    ("a.vue", "<template>\n<p v-if=\"empty\">There is nothing in your cart yet</p>\n</template>\n",
     "There is nothing in your cart yet", 2),
    ("a.html", "<style>@media print{#nav{display:none}}</style>\n"
     "<p>We can&rsquo;t find it <b>{{ x }}</b> today or ever</p>\n",
     "We can\u2019t find it here today or ever", 2),
])
def test_what_a_person_saw_is_found_however_the_code_writes_it(tmp_path, capsys, name, code, seen, line):
    put(tmp_path, {name: code})
    found = ask(capsys, tmp_path, "--find", seen)["found"]
    assert len(found) == 1 and line in (None, found[0]["line"]), found


def test_a_script_says_that_its_message_is_one(tmp_path, capsys):
    put(tmp_path, {"a.sh": "printf 'Could not copy %s to the backup\\n' \"$file\" >&2\nexit 1\n"})
    one, = ask(capsys, tmp_path, "--find", "Could not copy a.txt to the backup")["found"]
    assert one["kind"] == "message"


def test_a_file_that_is_there_and_was_not_read_is_not_mixed_up_with_another(tmp_path, capsys):
    put(tmp_path, {"src/Order.php": "<?php\nf();\n", "vendor/acme/src/Order.php": "<?php\ng();\n"})
    shown = ask(capsys, tmp_path, "--find-at", "vendor/acme/src/Order.php:2")
    assert shown["found"] == [] and "was not read" in shown["looked_for"][0]["note"]


def test_calls_that_are_written_in_other_ways(tmp_path, capsys):
    put(tmp_path, {
        "a.ts": "export function load(id: string) { throw new Error('The order is gone') }\n",
        "b.ts": "function one() { load<Order>(id) }\n", "c.ts": "function two() { api.load?.(id) }\n",
    })
    one, = ask(capsys, tmp_path, "--find", "The order is gone")["found"]
    assert [(call["path"], call["function"]) for call in one["called_from"]] == [("b.ts", "one"), ("c.ts", "two")]


def test_a_long_line_of_the_same_word_is_not_slow():
    search = Search(("could not find the" + " in the" * 2800,))
    begun = time.process_time()
    for n in range(300):
        search.hits(f"Could not find the {{a}} in the {{b}} of table {n}")
    assert time.process_time() - begun < 5


def test_many_places_and_many_calls_are_not_slow(tmp_path, capsys, monkeypatch):
    put(tmp_path, {
        "a.py": "def f():\n" + "    x = 'The disk of the server is full'\n" * 12_000,
        **{f"b{n}.py": "f()\n" * 5_000 for n in range(5)},
    })
    begun = time.monotonic()
    shown = ask(capsys, tmp_path, "--find", "The disk of the server is full", "--limit", "0")
    assert len(shown["found"]) == 12_000 and time.monotonic() - begun < 25


def test_ranges_of_lines_are_put_together():
    covered = find.Covered()
    for begin, end in ((5, 6), (1, 2), (9, 12), (6, 9), (20, 20)):
        covered.add(begin, end)
    assert list(zip(covered.begins, covered.ends, strict=True)) == [(1, 2), (5, 12), (20, 20)]
    assert covered.has(2, 4) and covered.has(12, 12) and not covered.has(3, 4) and not covered.has(13, 19)
