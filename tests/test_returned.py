"""Messages whose text, or a part of it, is what a function gives back."""

import json
import time

import pytest

from error_message_scanner import baseline
from error_message_scanner.cli import main
from error_message_scanner.scan import scan, scan_source
from error_message_scanner.scoring import tells_why

BACKUP = """<?php
namespace App;
class Backup {
  public function open() {
    if ($reason = $this->whyNot()) {
      throw new \\RuntimeException('Backups are unavailable: ' . $reason);
    }
  }
  private function whyNot(): ?string {
    if ($this->path === '') {
      return 'no folder is configured. Set backup_path in the settings.';
    }
    if (!$this->there) {
      return sprintf('the folder %s is not there. Create it.', $this->path);
    }
    return NULL;
  }
}
"""


def messages(path, code):
    return scan_source(path, code.encode()).messages


def filled(path, code):
    return [(one.value, one.text, one.line) for m in messages(path, code) for one in m.filled]


def put(folder, files):
    for name, code in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(code)


def test_a_reason_from_a_function_counts_as_the_reason():
    result = scan_source("a.php", BACKUP.encode())
    assert result.findings == []
    [one] = result.messages
    assert (one.status, one.missing) == ("good", [])
    assert [(f.value, f.line, f.path) for f in one.filled] == [("$reason", 11, "a.php"), ("$reason", 14, "a.php")]


@pytest.mark.parametrize(
    "path, code, text",
    [
        ("a.py", "def why():\n return 'The disk is full'\ndef f():\n raise ValueError(why())", "The disk is full"),
        ("a.py", "class A:\n def why(self):\n  return 'The disk is full'\n def f(self):\n  m = self.why()\n"
         "  raise ValueError(m)", "The disk is full"),
        ("a.js", "const why = () => 'The disk is full';\nfunction f() { throw new Error(why()); }", "The disk is full"),
        ("a.ts", "async function why(): Promise<string> { return 'The disk is full'; }\n"
         "async function f() { throw new Error(await why()); }", "The disk is full"),
        ("a.js", "class A { why() { return 'The disk is full'; } f() { throw new Error(this.why()); } }",
         "The disk is full"),
        ("A.java", 'class A { String why() { return "The disk is full"; }\n'
         " void f() { throw new IllegalStateException(why()); } }", "The disk is full"),
        ("a.php", "<?php function why() { return 'The disk is full'; }\nfunction f() { throw new E(why()); }",
         "The disk is full"),
        ("a.php", "<?php class A { static function why() { return 'The disk is full'; }\n"
         "function f() { throw new E(self::why()); } }", "The disk is full"),
        # Through a second function.
        ("a.py", "def a():\n return b()\ndef b():\n return 'The disk is full'\ndef f():\n raise ValueError(a())",
         "The disk is full"),
    ],
)
def test_a_text_that_a_function_gives_back_is_judged(path, code, text):
    assert text in [m.text for m in messages(path, code)]


@pytest.mark.parametrize(
    "path, code",
    [
        # What it gives back depends on what it was given, or is not a text.
        ("a.py", "def why(x):\n return x\ndef f():\n raise ValueError(why('The disk is full'))"),
        ("a.py", "def why():\n return 7\ndef f():\n raise ValueError(why())"),
        ("a.py", "def why():\n return 'disk'\ndef f():\n raise ValueError(why())"),
        # It calls itself.
        ("a.py", "def why():\n return why()\ndef f():\n raise ValueError(why())"),
        # Another one of that name is meant, or nobody can say which.
        ("a.py", "def why():\n return 'The disk is full'\ndef f(why):\n raise ValueError(why())"),
        ("a.py", "def why():\n return 'The disk is full'\ndef f(x):\n raise ValueError(x.why())"),
        ("a.py", "def why():\n return 'The disk is full'\ndef why():\n return 'The disk is gone'\n"
         "def f():\n raise ValueError(why())"),
        # What the caller puts into it is not in the text that comes back.
        ("a.py", "def why(x):\n return 'Not saved ' + x\ndef f():\n raise ValueError(why('the disk is full'))"),
        ("a.js", "function why(a, x) { const b = tidy(x); return 'Not saved ' + b; }\n"
         "function f() { throw new Error(why(1, 'the disk is full')); }"),
        # A function without a name in it gives something back to somebody else.
        ("a.js", "function why() { run(() => 'The disk is full'); return x; }\n"
         "function f() { throw new Error(why()); }"),
    ],
)
def test_what_is_not_sure_stays_not_known(path, code):
    assert [m.text for m in messages(path, code)] == [None]


def test_a_part_that_is_held_in_a_variable_is_shown():
    code = "def f(x):\n if x:\n  why = 'the disk is full'\n else:\n  why = 'it is locked'\n"
    code += " raise E(f'Not saved: {why}')"
    assert filled("a.py", code) == [("why", "the disk is full", 3), ("why", "it is locked", 5)]
    assert filled("a.js", "function f() { const why = 'the disk is full'; log.error(`Not saved: ${why}`); }") == [
        ("why", "the disk is full", 1)
    ]
    assert filled("a.py", "def f():\n kind = 'order'\n raise E(f'Not saved: {kind}')") == []


def test_only_what_every_text_lacks_is_missing():
    code = (
        "def why(x):\n if x:\n  return 'it is locked'\n return 'the disk is full'\n"
        "def f(x):\n raise ValueError('Backup failed, ' + why(x))"
    )
    [one] = messages("a.py", code)
    assert one.missing == ["what to do next"]
    # One of the two says it, so the message does not always lack it.
    [one] = messages("a.py", code.replace("'it is locked'", "'it is locked. Try again in a minute.'"))
    assert one.missing == []


def test_a_value_named_after_the_cause_is_the_cause():
    [one] = messages("a.php", "<?php function f($reason) { log_it(); throw new E(\"Order 7 was refused: $reason\"); }")
    assert "the cause" not in one.missing
    telling = "$reason", "result.error", "curl_error($ch)", "$this->lastError", "e.getMessage()"
    for value in (*telling, "json_last_error_msg()"):
        assert tells_why(value), value
    for value in ("$id", "error_count", "len(errors)", "errors.length", "$reason_id", "", "()"):
        assert not tells_why(value), value


def test_the_text_of_an_error_is_no_reason_for_a_person():
    for value, lacks in (("e.message", True), ("reason", False)):
        [one] = messages("a.js", f"function f(e, reason) {{ toast.error('Saving failed: ' + {value}); }}")
        assert one.goes_to == "screen" and ("the cause" in one.missing) == lacks, value


def test_a_function_in_another_file_is_followed(tmp_path):
    put(tmp_path, {
        "app/why.py": "def why():\n    return 'The disk is full'\n",
        "app/a.py": "from app.why import why\n\ndef f():\n    raise ValueError(why())\n",
        "app/b.py": "from app.why import why as w\n\ndef f():\n    raise ValueError(f'Not saved, {w()}')\n",
        "app/Base.php": "<?php\nnamespace App;\nclass Base {\n  function why() { return 'The disk is full'; }\n}\n",
        "app/Own.php": "<?php\nnamespace App;\nclass Own extends Base {\n"
        "  function f() { throw new E($this->why()); }\n}\n",
        "app/Use.php": "<?php\nnamespace App;\nfunction f() { throw new E(\"Not saved: \" . Base::why()); }\n",
    })
    found = {m.path: m for m in scan(tmp_path, all_messages=True).messages}
    assert (found["app/a.py"].text, found["app/a.py"].written_path) == ("The disk is full", "app/why.py")
    assert (found["app/Own.php"].text, found["app/Own.php"].written_line) == ("The disk is full", 4)
    for path, home in (("app/b.py", "app/why.py"), ("app/Use.php", "app/Base.php")):
        assert [(one.text, one.path) for one in found[path].filled] == [("The disk is full", home)]


def test_the_reports_show_what_a_value_can_say(tmp_path, capsys):
    put(tmp_path, {
        "why.py": "def kind():\n    return 'the order'\n",
        "a.py": "from why import kind\n\ndef f():\n    raise ValueError(f'Save failed: {kind()}')\n",
    })
    main([str(tmp_path), "--all-messages"])
    shown = capsys.readouterr().out
    assert "What {kind()} can say:\n      • why.py, line 2: the order" in shown
    main([str(tmp_path), "--format", "json"])
    [finding] = json.loads(capsys.readouterr().out)["findings"]
    assert finding["filled"] == [{"value": "kind()", "text": "the order", "path": "why.py", "line": 2}]
    assert "vague_fingerprint" not in finding
    main([str(tmp_path), "--find", "the order"])
    shown = capsys.readouterr().out
    assert "raise ValueError" in shown and "What {kind()} can say:" in shown


def test_a_scan_with_a_cache_says_the_same(tmp_path, capsys):
    put(tmp_path, {
        "code/why.py": "def kind():\n    return 'the order'\n",
        "code/a.py": "from why import kind\n\ndef f():\n    raise ValueError(f'Save failed: {kind()}')\n",
    })
    shown = []
    for more in ([], ["--cache", str(tmp_path / "cache")], ["--cache", str(tmp_path / "cache")]):
        main([str(tmp_path / "code"), "--format", "json", *more])
        shown.append(capsys.readouterr().out)
    assert shown[0] == shown[1] == shown[2] and "the order" in shown[0]


def test_a_problem_that_got_smaller_is_not_new_for_an_old_baseline(tmp_path):
    vague = scan_source("a.py", b"def f(x):\n raise ValueError('Failed: ' + x)").findings
    weak = scan_source("a.py", b"def f(x):\n raise ValueError('Backup of it: ' + x)").findings
    assert [one.rule for one in vague + weak] == ["vague-message", "weak-message"]
    known = baseline.Baseline({weak[0].vague_fingerprint}, True)
    assert known.has(weak[0]) and not known.has(vague[0])


def test_functions_that_call_each_other_end_soon():
    many = "".join(f"def f{n}(x):\n if x: return f{n + 1}(x)\n return f{n + 2}(x)\n" for n in range(3000))
    begun = time.process_time()
    messages("a.py", many + "def g(x):\n raise ValueError(f0(x))\n" + " raise ValueError('a b ' + f1(x))\n" * 2000)
    assert time.process_time() - begun < 10


def test_long_texts_given_back_cannot_make_a_huge_report():
    code = "def why():\n return '" + "a b" * 100_000 + "'\ndef f():\n" + " raise ValueError('Bad: ' + why())\n" * 20_000
    found = scan_source("a.py", code.encode())
    assert sum(len(one.text) for m in found.messages for one in m.filled) < 40_000_000


def test_a_raw_error_handed_to_a_function_stays_a_raw_error():
    code = (
        "function box(title, body) { return '<h2>' + title + '</h2> <p>' + body + '</p>'; }\n"
        "load().catch(function (err) { root.innerHTML = box('Your account', err.message); });"
    )
    assert "raw-error-on-screen" in [one.rule for one in scan_source("a.js", code.encode()).findings]


@pytest.mark.parametrize("first, second", [(0, 1), (1, 0)])
def test_a_method_with_an_unknown_text_is_not_taken_for_one_of_the_same_name(tmp_path, first, second):
    both = (
        "public static String text(int code) { return lookup(code); }",
        'public static String text() { return "Could not save the order"; }',
    )
    (tmp_path / "Texts.java").write_text(f"public class Texts {{\n{both[first]}\n{both[second]}\n}}\n")
    use = "public class Use { void a() { throw new IllegalStateException(Texts.text(5)); } }\n"
    (tmp_path / "Use.java").write_text(use)
    assert [m.text for m in scan(tmp_path, all_messages=True).messages] == [None]
