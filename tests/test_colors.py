"""Color makes the report easier to read and never changes what it says."""

import re
import sys
import time

import pytest

from error_message_scanner import colors
from error_message_scanner.cli import main
from error_message_scanner.colors import CODE, PAGES, STYLES, Paint
from error_message_scanner.languages import PACKS

CODES = re.compile(r"\x1b\[[0-9;]*m")
FILES = {
    "a.py": "def f():\n    try:\n        g()\n    except Exception:\n        pass\n"
            "    raise ValueError('Failed')\nraise ValueError(text)\n",
    "b.php": "<?php function loadOrder($id) { try { f(); } catch (Exception $e) { echo $e->getMessage(); } "
             "@unlink($id); }",
    "c.js": "function saveOrder(id) { try { f() } catch (e) { throw new Error(`Failed\n for ${id}`) } }\n",
    "d.html": "<div role=\"alert\">Failed</div><script>alert('Failed')</script>",
    "e.sh": "#!/bin/bash\nrm x 2>/dev/null || true\nif [ -z \"$1\" ]; then echo 'Failed' >&2; exit 1; fi\n",
    "f.java": "class A { void f() { try { g(); } catch (Exception e) { } throw new X(\"Failed\"); } }",
    "g.vue": "<template><p role=\"alert\">Failed</p></template><script>try { f() } catch (e) { }</script>",
    "g.svelte": "{#await a}x{:catch e}{/await}",
    "h.html.twig": "<div role=\"alert\">Failed</div>",
    "i.ts": "try { f() } catch (e: unknown) { }",
    "broken.py": "def f(:\n",
}
HOSTILE = {
    "a.js": "throw new Error('Failed \x1b[31m \x9b31m ::error::x " + "z" * 200 + " ##[error]')\n",
    "b.py": "raise ValueError('''Failed\n\x1b]0;title\x07\n::error::owned\n##vso[task]\n''')\n",
    "\x1b[31mc.py": "raise ValueError('Failed')\n",
}


@pytest.fixture(autouse=True)
def terminal(monkeypatch):
    for name in ("NO_COLOR", "COLORTERM", "WT_SESSION", "CI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


def report(folder, capsys, *options):
    code = main([str(folder), *options])
    return code, capsys.readouterr().out


def write(folder, files):
    for name, code in files.items():
        (folder / name).write_text(code)


def test_every_language_has_colors():
    assert {pack.name for pack in PACKS} == {*CODE, *PAGES}


@pytest.mark.parametrize("files", [FILES, HOSTILE])
@pytest.mark.parametrize("exact", [True, False])
def test_the_report_says_the_same_with_and_without_color(tmp_path, capsys, monkeypatch, files, exact):
    if exact:
        monkeypatch.setenv("COLORTERM", "truecolor")
    write(tmp_path, files)
    lists = ("--all-messages",)
    plain, colored = (report(tmp_path, capsys, *lists, "--color", choice) for choice in ("never", "always"))
    assert plain[1].startswith(tuple(f"━━ {pack.name} ━━━" for pack in PACKS))
    assert "\x1b" not in plain[1] and "\x1b[" in colored[1]
    assert (plain[0], plain[1]) == (colored[0], CODES.sub("", colored[1]))
    # Only the codes of this scanner are there, and each line ends without a color.
    allowed = {f"\x1b[{code}m" for code in Paint(True).codes.values()} | {"\x1b[0m"}
    for line in colored[1].split("\n"):
        codes = CODES.findall(line)
        assert set(codes) <= allowed
        assert codes[1::2] == ["\x1b[0m"] * (len(codes) // 2) and len(codes) % 2 == 0 and "\x1b[0m" not in codes[::2]


@pytest.mark.parametrize("color, near", STYLES.values(), ids=STYLES)
def test_the_near_color_is_near(color, near):
    if near < 232:
        steps = [0, 95, 135, 175, 215, 255]
        place = near - 16
        shown = (steps[place // 36], steps[place // 6 % 6], steps[place % 6])
        assert all(abs(a - b) <= 40 for a, b in zip(color, shown, strict=True))


class Screen:
    def __init__(self, real, tty):
        self.real, self.tty = real, tty

    def __getattr__(self, name):
        return getattr(self.real, name)

    def isatty(self):
        return self.tty


@pytest.mark.parametrize("tty, setting, choice, expected", [
    (True, {}, "auto", True),
    (False, {}, "auto", False),
    (True, {"NO_COLOR": "1"}, "auto", False),
    (True, {"NO_COLOR": ""}, "auto", True),
    (True, {"TERM": "dumb"}, "auto", False),
    (True, {"CI": "true"}, "auto", False),
    (True, {"CI": "true"}, "always", True),
    (True, {}, "never", False),
    (False, {"NO_COLOR": "1"}, "always", True),
])
def test_when_there_is_color(tmp_path, capsys, monkeypatch, tty, setting, choice, expected):
    for name, value in setting.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "stdout", Screen(sys.stdout, tty))
    write(tmp_path, {"a.py": FILES["a.py"]})
    assert ("\x1b[" in report(tmp_path, capsys, "--color", choice)[1]) is expected


def test_no_color_without_an_output(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    assert not colors.wanted("auto")


def test_json_and_a_baseline_have_no_color(tmp_path, capsys):
    write(tmp_path, {"a.py": FILES["a.py"]})
    assert "\\u001b" not in (shown := report(tmp_path, capsys, "--color", "always", "--format", "json")[1])
    assert "\x1b" not in shown
    file = tmp_path / "known.json"
    assert "\x1b" not in report(tmp_path, capsys, "--color", "always", "--write-baseline", str(file))[1]
    assert "\\u001b" not in file.read_text() and "\x1b" not in file.read_text()


@pytest.mark.parametrize("language, code, styles", [
    ("Python", "raise ValueError('a # b')  # why", ["control", "type", "text", "comment"]),
    ("Python", "f('it''s', 12)", ["function", "text", "text", "number"]),
    ("Rust", "bail!(\"a // b\", 5); // why", ["function", "text", "number", "comment"]),
    ("YAML", "message: 'a # b' # why", ["variable", "text", "comment"]),
    ("Rust", "return Err(Oops::Gone)", ["control", "type", "type", "type"]),
    ("Ruby", "raise Oops, \"#{id} # b\" # why", ["control", "type", "text", "comment"]),
    ("Ruby", "load_it(@name, :all, nil) unless done?",
     ["function", "variable", "variable", "keyword", "control", "variable"]),
    ("PHP", "@unlink($file); # why", ["function", "variable", "comment"]),
    ("PHP", "throw new Oops(\"a \\\" b\", null)", ["control", "keyword", "type", "text", "keyword"]),
    ("JavaScript", "alert(`a\nb`) // c", ["function", "text", "text", "comment"]),
    ("Java", "return a; /* b\nc */", ["control", "variable", "comment", "comment"]),
    ("Shell", "rm \"$a\" ${b} # why", ["function", "text", "variable", "comment"]),
    ("Shell", "exit 1", ["function"]),
    ("Shell", "echo 'a' 2>/dev/null || true", ["function", "text", "function"]),
    ("Shell", "if test; then", ["control", "control"]),
    ("HTML", "<div role=\"alert\">it's bad</div>", ["keyword", "variable", "text", "keyword"]),
    ("HTML", "alert('a')", ["function", "text"]),
    ("Twig", "{% if a %}{# why #}", ["control", "comment"]),
    ("Svelte", "{:catch e}", ["control"]),
    ("Python", "raise ValueError('cut...", ["control", "type", "text"]),
    ("Python", "re.match(p) or session.delete(x)",
     ["variable", "function", "variable", "keyword", "variable", "function", "variable"]),
    ("PHP", "return NULL; Throw New Oops(FALSE)", ["control", "keyword", "control", "keyword", "type", "keyword"]),
    ("PHP", "self::new()", ["keyword", "function"]),
    ("JavaScript", "p.catch(...null)", ["variable", "function", "keyword"]),
    ("JavaScript", "f(/['\"]\\/[/]/g, 'b'); return", ["function", "regex", "text", "control"]),
    ("JavaScript", "a / b / c", ["variable", "variable", "variable"]),
    ("JavaScript", "<p>Don't</p>; return", ["variable", "type", "variable", "variable", "control"]),
    ("Java", "long a = 1; char b;", ["keyword", "variable", "number", "keyword", "variable"]),
    ("TypeScript", "a: any", ["variable", "keyword"]),
    ("PHP", "any(long)", ["function", "variable"]),
])
def test_the_parts_of_the_code_have_their_own_colors(language, code, styles):
    paint = Paint(True)
    names = {f"\x1b[{value}m": name for name, value in paint.codes.items()}
    shown = "\n".join(paint.code(language, code.split("\n")))
    assert [names[c] for c in CODES.findall(shown) if c != "\x1b[0m"] == styles


@pytest.mark.parametrize("piece", [
    "'", '"', "`", "'''", "/*", "\\", "'\\", "$", "${", "<", "<!--", "{#", "{%", "a", "a(", " ", "#", "1",
])
def test_coloring_is_quick(piece):
    lines = [(piece * 160)[:160]] * 6
    start = time.process_time()
    for language in (*CODE, *PAGES):
        for _ in range(20):
            assert CODES.sub("", "\n".join(Paint(True).code(language, lines))) == "\n".join(lines)
    assert time.process_time() - start < 5


def test_a_line_that_was_cut_does_not_color_the_next_one():
    paint = Paint(True)
    cut = ("f(`" + "z" * 200)[:157] + "..."
    assert paint.code("JavaScript", [cut, "return"])[1] == paint("control", "return")
    assert paint.code("JavaScript", ["f(`a", "return"])[1] == paint("text", "return")


@pytest.mark.parametrize("setting, value, red, purple, green, orange", [
    (None, None, "38;5;203", "38;5;176", "38;5;65", "38;5;173"),
    ("COLORTERM", "truecolor", "38;2;241;76;76", "38;2;197;134;192", "38;2;106;153;85", "38;2;206;145;120"),
    ("WT_SESSION", "x", "38;2;241;76;76", "38;2;197;134;192", "38;2;106;153;85", "38;2;206;145;120"),
])
def test_the_whole_report_has_its_colors(tmp_path, capsys, monkeypatch, setting, value, red, purple, green, orange):
    if setting:
        monkeypatch.setenv(setting, value)
    write(tmp_path, {"a.py": FILES["a.py"]})
    text = report(tmp_path, capsys, "--all-messages", "--color", "always")[1]
    assert " \x1b[1ma.py\x1b[0m " in text
    assert f"\n  \x1b[1;{red}mSERIOUS\x1b[0m  \x1b[1mHidden error\x1b[0m  " in text
    assert f" \x1b[{purple}mexcept\x1b[0m " in text and f"     \x1b[{purple}mpass\x1b[0m\n" in text
    assert f"here: \x1b[{green}m# error-scan: ok <your reason>\x1b[0m\n" in text
    assert f"(\x1b[{orange}m'Failed'\x1b[0m)" in text and 'The message is "Failed".' in text


def test_how_bad_it_is_has_its_own_color(tmp_path, capsys):
    write(tmp_path, FILES)
    text = report(tmp_path, capsys, "--color", "always")[1]
    codes = Paint(True).codes
    assert len({codes[f"bold {severity}"] for severity in ("high", "medium", "low")}) == 3
    for word, style in (("SERIOUS", "bold high"), ("IMPORTANT", "bold medium")):
        assert set(re.findall(rf"\x1b\[([\d;]+)m{word}\x1b", text)) == {codes[style]}


@pytest.mark.parametrize("settings, expected", [({}, False), ({"WT_SESSION": "x"}, True)])
def test_an_old_windows_console_gets_no_codes(monkeypatch, settings, expected):
    class Windows:
        name = "nt"
        environ = settings

    monkeypatch.setattr(colors, "os", Windows)
    monkeypatch.setattr(sys, "stdout", Screen(sys.stdout, True))
    assert colors.wanted("auto") is expected
