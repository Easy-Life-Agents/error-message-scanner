import json
import os
import subprocess
import sys

import pytest

import error_message_scanner.scan as scan_module
from error_message_scanner.cli import main
from error_message_scanner.scan import scan, scan_source


def python(code):
    return scan_source("a.py", code.encode())


def php(code, *frameworks):
    return scan_source("a.php", ("<?php\n" + code).encode(), frameworks)


def rules(result):
    return [f.rule for f in result.findings]


@pytest.mark.parametrize(
    "code, expected",
    [
        ("try:\n  f()\nexcept:\n  pass\n", ("silent-catch", "high")),
        ("try:\n  f()\nexcept Exception:\n  x = None\n", ("silent-catch", "high")),
        ("try:\n  f()\nexcept (OSError, Exception) as e:\n  ...\n", ("silent-catch", "high")),
        ("try:\n  f()\nexcept KeyError:\n  pass\n", ("silent-catch", "medium")),
        ("with contextlib.suppress(Exception):\n  f()\n", ("suppressed-error", "medium")),
        ("raise ValueError\n", ("no-message", "medium")),
        ("raise RuntimeError('Something went wrong')\n", ("vague-message", "medium")),
        ("raise RuntimeError('Name is required')\n", ("weak-message", "low")),
        ("try:\n  f()\nexcept OSError as e:\n  raise X('Could not open file_a, check it') from None\n",
         ("lost-cause", "medium")),
        ("try:\n  f()\nexcept OSError as e:\n  log.error(e)\n", ("vague-message", "medium")),
        ("try:\n  f()\nexcept OSError as e:\n  raise HTTPException(500, detail=f'Save failed {e}')\n",
         ("raw-error-on-screen", "medium")),
        ("try:\n  f()\nexcept OSError as e:\n  why = str(e)\n  sys.exit(f'Save failed {why}')\n",
         ("raw-error-on-screen", "medium")),
    ],
)
def test_python_findings(code, expected):
    found = python(code).findings
    assert [(f.rule, f.severity) for f in found] == [expected]


@pytest.mark.parametrize(
    "code",
    [
        "try:\n  f()\nexcept KeyError:\n  x = None\n",
        "try:\n  f()\nexcept Exception:\n  raise\n",
        "try:\n  f()\nexcept Exception:\n  logger.exception('Could not save invoice %s', number)\n",
        "try:\n  f()\nexcept Exception:\n  log.error('Could not save invoice %s', number, exc_info=True)\n",
        "try:\n  f()\nexcept Exception as e:\n  result.append(str(e))\n",
        "try:\n  f()\nexcept Exception:\n  print('no')\n",
        "try:\n  f()\nexcept OSError as e:\n  raise X(f'Could not open {path}') from e\n",
        "raise ValueError('The port {} is not free, choose another'.format(port))\n",
        "raise NotImplementedError\n",
        "sys.exit(1)\n",
    ],
)
def test_python_left_alone(code):
    assert python(code).findings == []


def test_reason_is_needed_to_accept_silence():
    code = "try:\n  f()\nexcept Exception:\n  pass  # error-scan: ok{}\n"
    assert rules(python(code.format(" the cache is optional"))) == []
    assert rules(python(code.format(""))) == ["silent-catch"]


def test_text_in_a_variable_is_counted_and_not_judged():
    result = python("raise ValueError(message)\n")
    assert result.findings == []
    assert result.not_judged == 1


def test_suggestion_uses_names_and_never_private_ones():
    code = (
        "def save_invoice(self, password, email, invoice_id):\n"
        "  try:\n    f()\n  except OSError as exc:\n    log.error('Failed')\n"
    )
    [finding] = python(code).findings
    assert finding.suggestion == "Could not save invoice {invoice_id}: {exc}. [what to do next]"
    assert "password" not in finding.suggestion


def test_screen_message_may_leave_the_cause_to_the_log():
    code = (
        "try:\n  f()\nexcept OSError as e:\n  log.error('Could not save invoice %s: %s', n, e)\n"
        "  raise HTTPException(500, f'Could not save invoice {n}. Try again.')\n"
    )
    assert python(code).findings == []


@pytest.mark.parametrize(
    "code, expected",
    [
        ("try { f(); } catch (\\Exception $e) {}", ("silent-catch", "high")),
        ("try { f(); } catch (\\Throwable $e) { return FALSE; }", ("silent-catch", "high")),
        ("try { f(); } catch (FooException $e) { // nothing\n }", ("silent-catch", "medium")),
        ("@unlink($file);", ("suppressed-error", "medium")),
        ("throw new \\Exception();", ("no-message", "medium")),
        ("throw new Foo('Error');", ("vague-message", "medium")),
        ("die('Error');", ("vague-message", "medium")),
        ("try { f(); } catch (Foo $e) { throw new Bar('Could not open ' . $p . ', check it'); }",
         ("lost-cause", "high")),
    ],
)
def test_php_findings(code, expected):
    found = php(code).findings
    assert [(f.rule, f.severity) for f in found if f.severity != "low"] == [expected]


def test_php_left_alone():
    code = "try { f(); } catch (Foo $e) { throw new Bar('Could not open ' . $p, 0, $e); }"
    assert php(code).findings == []
    assert php("$log->error(sprintf('Could not open %s: it is missing', $p));").findings == []


@pytest.mark.parametrize(
    "code, rule, goes_to",
    [
        ("\\Drupal::messenger()->addError(t('Error'));", "vague-message", "screen"),
        ("$this->messenger()->addError($this->t('Something went wrong'));", "vague-message", "screen"),
        ("$this->messenger->addMessage('Failed', 'error');", "vague-message", "screen"),
        ("$form_state->setErrorByName('name', $this->t('Invalid'));", "vague-message", "screen"),
        ("\\Drupal::logger('x')->error('Failed');", "vague-message", "log"),
        ("$this->getLogger('x')->error('Failed');", "vague-message", "log"),
        ("watchdog('x', 'Failed');", "vague-message", "log"),
        ("drupal_set_message(t('Failed'), 'error');", "vague-message", "screen"),
        ("try { f(); } catch (Foo $e) { $this->messenger()->addError(t('No: @m', ['@m' => $e->getMessage()])); }",
         "raw-error-on-screen", "screen"),
    ],
)
def test_drupal_findings(code, rule, goes_to):
    assert [(f.rule, f.goes_to) for f in php(code, "drupal").findings] == [(rule, goes_to)]


def test_drupal_left_alone():
    code = (
        "try { f(); } catch (\\Exception $e) {"
        " $this->logger->error('Could not save node @id: @m', ['@id' => $id, '@m' => $e->getMessage()]);"
        " $this->messenger()->addError($this->t('Could not save node @id. Try again.', ['@id' => $id])); }"
        "try { f(); } catch (\\Exception $e) { Error::logException($this->logger, $e); }"
        "$this->messenger()->addMessage($this->t('Saved'));"
    )
    assert php(code, "drupal").findings == []


def test_drupal_rules_apply_only_inside_drupal_code(tmp_path):
    for name in ("mine", "other"):
        (tmp_path / name / "src").mkdir(parents=True)
        (tmp_path / name / "src" / "A.php").write_text("<?php $x->messenger()->addError('Failed');")
    (tmp_path / "mine" / "mine.info.yml").write_text("type: module\n")
    result = scan(tmp_path)
    assert [f.path for f in result.findings] == ["mine/src/A.php"]
    assert result.frameworks == ["Drupal"]


def test_folder_scan_says_what_it_did_not_check(tmp_path):
    (tmp_path / ".libraries").mkdir()
    (tmp_path / ".libraries" / "a.py").write_text("raise ValueError\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "a.py").write_text("raise ValueError\n")
    (tmp_path / "a.js").write_text("x")
    (tmp_path / "b.py").write_text("def (:\n")
    (tmp_path / "big.py").write_bytes(b"#" * 2_000_001)
    result = scan(tmp_path)
    assert result.findings == []
    assert result.unchecked == {"JavaScript": 1}
    assert result.partly_read == ["b.py"]
    assert result.skipped_folders == [".libraries", "vendor"]
    assert len(result.problems) == 1


def test_deeply_nested_code_does_not_crash():
    assert python("x = " + "(" * 3000 + "1" + ")" * 3000 + "\n") is not None
    php("throw new Foo(" + " . ".join(["'a'"] * 3000) + ");")


def test_baseline_survives_moved_lines_and_catches_new_ones(tmp_path, capsys):
    code = tmp_path / "code"
    code.mkdir()
    base = tmp_path / "base.json"
    bad = "try:\n  f()\nexcept Exception:\n  pass\n"
    (code / "a.py").write_text(bad)
    assert main([str(code), "--write-baseline", str(base)]) == 0
    (code / "a.py").write_text("\n\nx = 1\n" + bad)
    assert main([str(code), "--baseline", str(base)]) == 0
    (code / "a.py").write_text(bad + bad)
    capsys.readouterr()
    assert main([str(code), "--baseline", str(base), "--format", "json"]) == 1
    shown = json.loads(capsys.readouterr().out)
    assert len(shown["findings"]) == 1
    assert shown["in_baseline"] == 1


def test_bad_input_is_explained(tmp_path, capsys):
    assert main([str(tmp_path / "gone")]) == 2
    assert "Check the path" in capsys.readouterr().err
    (tmp_path / "base.json").write_text("[]")
    assert main([str(tmp_path), "--baseline", str(tmp_path / "base.json")]) == 2
    assert "not a baseline file" in capsys.readouterr().err


def test_control_codes_in_scanned_code_are_not_printed(tmp_path, capsys):
    (tmp_path / "a.py").write_text("raise ValueError('\x1b[31mfailed')\n")
    main([str(tmp_path)])
    assert "\x1b" not in capsys.readouterr().out


def test_runs_as_a_command(tmp_path):
    (tmp_path / "a.py").write_text("raise ValueError('Failed')\n")
    done = subprocess.run(
        [sys.executable, "-m", "error_message_scanner", str(tmp_path), "--where"], capture_output=True, text=True,
        check=False, timeout=60,
    )
    assert done.returncode == 1, done.stderr
    assert "a.py:1  medium  vague-message" in done.stdout


@pytest.mark.parametrize(
    "text",
    ["That zone could not be found.",
     "Give this calendar a name.", "finished has to be true or false.", "Start an outside link with https://."],
)
def test_a_plain_instruction_is_not_called_vague(text):
    assert "vague-message" not in rules(python(f"raise ValueError('{text}')\n"))


def test_a_programs_own_error_shown_to_a_person_is_a_low_finding():
    code = "try:\n  f()\nexcept {} as e:\n  raise HTTPException(400, str(e))\n"
    severities = [python(code.format(name)).findings[0].severity for name in ("ListingError", "OSError")]
    assert severities == ["low", "medium"]


def test_an_exit_with_a_number_is_not_a_report():
    assert python("sys.exit(1)\n").places == []
    assert php("exit(1);").places == []


def test_except_star_is_read():
    assert rules(python("try:\n  f()\nexcept* Exception:\n  pass\n")) == ["silent-catch"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_pipe_named_like_code_does_not_hang_the_scan(tmp_path):
    os.mkfifo(tmp_path / "a.py")
    assert scan(tmp_path).languages == {}


def test_one_failing_file_is_named_and_the_rest_are_scanned(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("raise ValueError\n")
    real = scan_module.find

    def find(path, facts):
        if path == "a.py":
            raise KeyError("odd")
        return real(path, facts)

    monkeypatch.setattr(scan_module, "find", find)
    result = scan(tmp_path)
    assert result.problems == ["a.py: could not be checked (KeyError: 'odd')"]
    assert len(result.findings) == 1
