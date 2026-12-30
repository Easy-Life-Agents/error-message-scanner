import json
import time

import pytest

from error_message_scanner.cli import main
from error_message_scanner.scan import scan, scan_source


def messages(name, code, *frameworks):
    start = "<?php\n" if name.endswith(".php") else ""
    return scan_source(name, (start + code).encode(), frameworks).messages


def run(capsys, *arguments):
    code = main([str(a) for a in arguments])
    return code, capsys.readouterr().out


def run_json(capsys, *arguments):
    code, text = run(capsys, *arguments, "--format", "json")
    return code, json.loads(text)


@pytest.mark.parametrize(
    "name, code, text, call, level, goes_to",
    [
        ("a.py", "raise KeyError('No port 80')", "No port 80", "raise KeyError", None, "caller"),
        ("a.py", "logger.error('No port %s', p)", "No port %s", "logger.error", "error", "log"),
        ("a.py", "logger.warning('Low')", "Low", "logger.warning", "warning", "log"),
        ("a.py", "logger.exception('Low')", "Low", "logger.exception", "error", "log"),
        ("a.py", "logging.fatal('Low')", "Low", "logging.fatal", "critical", "log"),
        ("a.py", "raise HTTPException(404, 'No page 5')", "No page 5", "raise HTTPException", None, "screen"),
        ("a.php", "throw new \\RuntimeException('No port 80');", "No port 80", "throw RuntimeException", None,
         "caller"),
        ("a.php", "throw new Foo(sprintf('No port %d', $p));", "No port %d", "throw Foo", None, "caller"),
        ("a.php", "throw new Foo('No port ' . $p\n . ' here');", "No port {$p} here", "throw Foo", None, "caller"),
        ("a.php", "$log->emergency('Low');", "Low", "$log->emergency", "emergency", "log"),
        ("a.php", "trigger_error('Low', E_USER_WARNING);", "Low", "trigger_error", "warning", "log"),
        ("a.php", "syslog(LOG_CRIT, 'Low');", "Low", "syslog", "critical", "log"),
        ("a.php", "$this->context->addViolation('Low');", "Low", "$this->context->addViolation", None, "screen"),
        ("a.php", "class A extends Constraint { public string $tooLongMessage = 'Low'; }", "Low",
         "A::$tooLongMessage", None, "screen"),
        ("a.php", "class A extends Constraint { function __construct(public $message = 'Low') {} }", "Low",
         "A::$message", None, "screen"),
    ],
)
def test_each_kind_of_call_is_found_once(name, code, text, call, level, goes_to):
    [found] = messages(name, code + "\n")
    assert (found.text, found.call, found.level, found.goes_to) == (text, call, level, goes_to)
    assert found.line == (2 if name.endswith(".php") else 1)
    assert found.language == ("PHP" if name.endswith(".php") else "Python")


@pytest.mark.parametrize(
    "code, text, level",
    [
        ("$this->messenger()->addError($this->t('No node @id', ['@id' => $id]));", "No node @id", "error"),
        ("$this->messenger()->addWarning(new TranslatableMarkup('Low'));", "Low", "warning"),
        ("$this->messenger()->addMessage(t('Low'), 'error');", "Low", "error"),
        ("$form_state->setErrorByName('a', t('Low'));", "Low", "error"),
        ("$form_state->setError($e, t('Low'));", "Low", "error"),
        ("\\Drupal::logger('x')->error('Low');", "Low", "error"),
        ("watchdog('x', 'Low', array(), WATCHDOG_ALERT);", "Low", "alert"),
    ],
)
def test_each_kind_of_drupal_call_is_found_once(code, text, level):
    [found] = messages("a.php", code, "drupal")
    assert (found.text, found.level) == (text, level)


@pytest.mark.parametrize(
    "name, code",
    [
        ("a.py", "logger.info('Started')\nlogger.debug('x')\nprint('x')\nsys.exit(1)\n"),
        ("a.php", "$log->notice('x'); $log->info('x');"),
        ("a.php", "@trigger_error('a() is deprecated', E_USER_DEPRECATED);"),
        ("a.php", "@trigger_error('a() is deprecated');"),
        ("a.php", "class A { public $message = 'Low'; }"),
        ("a.php", "class A extends Constraint { public $service = 'x'; public $message; }"),
    ],
)
def test_what_is_not_an_error_message_is_left_out(name, code):
    assert messages(name, code) == []
    assert scan_source(name, code.encode()).findings == []


def test_statuses():
    code = (
        "raise ValueError('The port {} is not free, choose another'.format(port))\n"
        "raise ValueError('Failed')\n"
        "raise ValueError(text)\n"
        "raise ValueError\n"
        "raise NotImplementedError\n"
        "raise ValueError('Failed')  # error-scan: ok never shown\n"
    )
    good, vague, held, empty, named, accepted = messages("a.py", code)
    assert (good.status, good.reason, good.findings, good.score) == ("good", None, [], 4)
    assert (vague.status, vague.reason, vague.score, len(vague.findings)) == ("problem", None, 0, 1)
    assert (held.status, held.text, held.score) == ("not-judged", None, None)
    assert held.reason
    assert (empty.status, empty.text) == ("problem", None)
    assert named.status == accepted.status == "not-judged"
    assert "reason" in accepted.reason


def test_a_message_keeps_its_name_when_lines_move():
    code = "raise ValueError('Failed')\n"
    [before], [after] = messages("a.py", code), messages("a.py", "x = 1\n" + code)
    assert before.fingerprint == after.fingerprint
    twice = messages("a.py", code * 2)
    assert twice[0].fingerprint != twice[1].fingerprint


def test_a_silent_catch_is_a_finding_and_not_a_message(tmp_path, capsys):
    (tmp_path / "a.py").write_text("try:\n  f()\nexcept Exception:\n  pass\n")
    _, shown = run_json(capsys, tmp_path, "--all-messages")
    assert shown["messages"] == []
    assert [f["rule"] for f in shown["findings"]] == ["silent-catch"]


MIXED = (
    "raise ValueError('Failed')\nraise ValueError(text)\nraise Foo\n"
    "raise ValueError('The port {} is not free, choose another'.format(port))\n"
    "try:\n  f()\nexcept OSError as e:\n  raise X('Could not open file_a, check it') from None\n"
)


def test_the_numbers_agree(tmp_path, capsys):
    (tmp_path / "a.py").write_text(MIXED)
    _, shown = run_json(capsys, tmp_path, "--all-messages")
    judged = [m["status"] for m in shown["messages"]]
    assert judged.count("not-judged") == shown["messages_not_judged"] == 2
    assert all(m["reason"] for m in shown["messages"] if m["status"] == "not-judged")
    pointed = {name for m in shown["messages"] for name in m["findings"]}
    assert pointed == {f["fingerprint"] for f in shown["findings"]}


def test_without_the_option_only_the_message_list_is_gone(tmp_path, capsys):
    (tmp_path / "a.py").write_text(MIXED)
    plain_code, plain = run_json(capsys, tmp_path)
    full_code, full = run_json(capsys, tmp_path, "--all-messages")
    assert full.pop("messages")
    assert plain == full
    assert plain_code == full_code == 1
    assert plain["format_version"] == 1


def test_a_baseline_hides_findings_and_not_messages(tmp_path, capsys):
    code = tmp_path / "code"
    code.mkdir()
    (code / "a.py").write_text("raise ValueError('Failed')\n")
    run(capsys, code, "--write-baseline", tmp_path / "b.json")
    exit_code, shown = run_json(capsys, code, "--all-messages", "--baseline", tmp_path / "b.json")
    assert (exit_code, shown["findings"], len(shown["messages"])) == (0, [], 1)


def test_good_messages_never_fail_the_scan(tmp_path, capsys):
    (tmp_path / "a.py").write_text("raise ValueError(f'The port {port} is not free, choose another')\n")
    code, text = run(capsys, tmp_path, "--all-messages")
    assert code == 0
    assert "Error messages: 1 (1 good, 0 with a problem, 0 not judged)" in text


@pytest.mark.parametrize(
    "name, code", [("a.py", "raise ValueError('Failed')\n"), ("a.php", "<?php throw new Foo('Failed');")]
)
def test_plain_code_with_no_framework_is_enough(tmp_path, name, code):
    (tmp_path / name).write_text(code)
    result = scan(tmp_path, all_messages=True)
    assert [m.text for m in result.messages] == ["Failed"]
    assert result.frameworks == []


def test_unsupported_languages_are_named(tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1\n")
    for number in range(7):
        (tmp_path / f"{number}.js").write_text("x")
    (tmp_path / "A.java").write_text("x")
    (tmp_path / "odd").write_text("#!/opt/bin/strange\n")
    (tmp_path / "tool").write_text("#!/usr/bin/env -S bash -e\n")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "notes.txt").write_text("hello")
    code, shown = run_json(capsys, tmp_path)
    assert code == 0
    assert shown["languages"] == [{"name": "Python", "files": 1}]
    found = {entry["name"]: entry for entry in shown["languages_not_supported"]}
    assert {name: entry["files"] for name, entry in found.items()} == {
        "JavaScript": 7, "Java": 1, "Shell": 1, "unknown": 1,
    }
    assert len(found["JavaScript"]["examples"]) == 5
    _, text = run(capsys, tmp_path)
    assert "Not checked: 7 JavaScript files. This scanner does not read JavaScript yet." in text
    assert "Not checked: 1 Java file. This scanner does not read Java yet." in text


def test_scripts_with_no_extension_are_read(tmp_path):
    (tmp_path / "tool").write_text("#!/usr/bin/env python3.12\nraise ValueError\n")
    (tmp_path / "page").write_text("<?php throw new Exception();")
    assert [f.path for f in scan(tmp_path).findings] == ["page", "tool"]


def test_only_unsupported_code_is_not_a_clean_scan(tmp_path, capsys):
    (tmp_path / "a.js").write_text("x")
    assert run(capsys, tmp_path)[0] == 2
    assert run(capsys, tmp_path, "--fail-on", "never")[0] == 2
    assert run(capsys, tmp_path / "a.js")[0] == 2
    (tmp_path / "a.js").unlink()
    assert run(capsys, tmp_path)[0] == 0


def test_an_odd_file_does_not_slow_the_list():
    code = "raise ValueError('" + "a" * 60_000 + "')\n" + "raise ValueError('Failed')\n" * 5_000
    started = time.monotonic()
    assert len(messages("a.py", code)) == 5_001
    assert time.monotonic() - started < 10
