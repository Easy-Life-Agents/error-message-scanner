import json
import os
import subprocess
import sys
import time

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
    assert result.statuses["not-judged"] == 1


def test_suggestion_uses_names_and_never_private_ones():
    code = (
        "def save_invoice(self, password, email, invoice_id):\n"
        "  try:\n    f()\n  except OSError as exc:\n    log.error('Failed')\n"
    )
    [finding] = python(code).findings
    assert finding.suggestion == finding.suggested_message == "Could not save the invoice {invoice_id}: {exc}."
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
    (tmp_path / "a.rb").write_text("x")
    (tmp_path / "b.py").write_text("def (:\n")
    (tmp_path / "big.py").write_bytes(b"#" * 2_000_001)
    result = scan(tmp_path)
    assert result.findings == []
    assert result.unchecked == {"Ruby": 1}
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
    assert "a.py, line 1   IMPORTANT   Message that says too little (vague-message)" in done.stdout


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

    def find(path, facts, language):
        if path == "a.py":
            raise KeyError("odd")
        return real(path, facts, language)

    monkeypatch.setattr(scan_module, "find", find)
    result = scan(tmp_path)
    assert result.problems == ["a.py: could not be checked (KeyError: 'odd')"]
    assert len(result.findings) == 1


def drupal(body):
    return php(body, "drupal")


@pytest.mark.parametrize("name", ["password_hash", "passwords", "passwordHash", "api_key", "auth_token"])
def test_private_names_in_any_form_are_not_suggested(name):
    [finding] = python(f"def reset({name}):\n  raise ValueError('Failed')\n").findings
    assert name not in finding.suggestion


@pytest.mark.parametrize("factory", ["$this->loggerFactory", "\\Drupal::service('logger.factory')"])
def test_drupal_logger_factory_is_a_log(factory):
    result = drupal("try { f(); } catch (\\Exception $e) { " + factory + "->get('x')->error('Failed'); }")
    assert rules(result) == ["vague-message"]
    assert [p.goes_to for p in result.places] == ["log"]


def test_drupal_rules_apply_from_a_subfolder_or_a_deep_file(tmp_path):
    deep = tmp_path / "src" / "Plugin" / "Field" / "FieldFormatter"
    deep.mkdir(parents=True)
    (tmp_path / "x.info.yml").write_text("type: module\n")
    (deep / "A.php").write_text("<?php $this->messenger()->addError('Failed');")
    for root in (tmp_path, tmp_path / "src", deep / "A.php"):
        assert len(scan(root).findings) == 1, root


def test_a_nested_catch_does_not_answer_for_the_outer_one():
    code = (
        "try:\n  f()\nexcept Exception{}:\n  try:\n    c()\n  except OSError as e:\n"
        "    log.error('Could not clean %s: %s, check it', p, {})\n"
    )
    assert rules(python(code.format("", "e"))) == ["silent-catch"]
    assert rules(python(code.format(" as outer", "outer"))) == []


def test_php_echo_in_a_catch_is_shown_to_a_person():
    code = "try { f(); } catch (\\Exception $e) { echo %s; }"
    assert rules(php(code % "'Could not save invoice'")) == ["weak-message"]
    assert rules(php(code % "$e->getMessage()")) == ["raw-error-on-screen"]


def test_a_reason_covers_only_what_it_was_written_for():
    assert [f.line for f in php("@unlink($a); // error-scan: ok optional\n@unlink($b);").findings] == [3]
    assert php("// error-scan: ok optional\n@unlink($b);").findings == []
    assert php("/*\n * error-scan: ok optional\n */\n@unlink($b);").findings == []
    inner = "try { f(); } catch (\\Exception $e) {\n$x = 1;\n@unlink($a); // error-scan: ok optional\n}"
    assert rules(php(inner)) == ["silent-catch"]
    catch = "try:\n  f()\nexcept Exception:\n  # error-scan: ok the cache is\n  # optional here\n  x = None\n"
    assert python(catch).findings == []


def test_links_are_named_as_not_checked(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "a.py").write_text("raise ValueError\n")
    site = tmp_path / "site"
    site.mkdir()
    (site / "link").symlink_to(tmp_path / "real")
    (site / "b.py").symlink_to(tmp_path / "real" / "a.py")
    assert sorted(scan(site).links) == ["b.py", "link"]


def test_an_error_code_does_not_name_the_item():
    assert rules(php("throw new Foo('Save failed', 500);")) == ["vague-message"]
    assert rules(php("try { f(); } catch (Foo $e) { throw new Bar('Failed', 0, $e); }")) == ["vague-message"]
    assert rules(php("trigger_error('Failed', E_USER_ERROR);")) == ["vague-message"]


def test_a_status_message_about_errors_is_not_an_error():
    assert drupal("$this->messenger()->addMessage($this->t('Error log cleared'));").places == []


def test_names_ending_in_log_are_not_loggers():
    assert php("$this->dialog->error('Failed'); $catalog->warning('x'); $blogger->error('x');").places == []
    names = ("$log", "$this->auditLog", "$app_log", "$this->logger", "$mylogger", "\\Log")
    assert len(php("".join(f"{n}->error('Failed');" for n in names)).places) == len(names)


def test_types_without_parentheses_are_all_read():
    assert rules(python("try:\n  f()\nexcept KeyError, Exception:\n  x = None\n")) == ["silent-catch"]


def test_every_dropped_cause_is_reported():
    code = (
        "try:\n  f()\nexcept OSError:\n  if a:\n"
        "    raise X('Could not open file_a, check it') from None  # error-scan: ok shown above\n"
        "  raise X('Could not open file_b, check it') from None\n"
    )
    assert [(f.rule, f.line) for f in python(code).findings] == [("lost-cause", 6)]


def test_an_error_made_by_a_factory_is_checked_for_its_cause():
    code = "try { f(); } catch (\\Exception $e) { throw Foo::make('Could not open'%s); }"
    assert rules(php(code % "")) == ["lost-cause"]
    assert php(code % ", $e").findings == []
    assert len(php(code % "").places) == 1


def test_messages_passed_by_name_are_read():
    assert php("throw new \\Exception(message: 'Could not open file a.txt, check it');").findings == []
    assert rules(python("logger.error(msg='Failed')\n")) == ["vague-message"]


def test_plural_text_is_judged():
    found = drupal("$this->messenger()->addError($this->formatPlural($n, 'Error', 'Errors'));")
    assert rules(found) == ["vague-message"]


def test_php_templates_are_checked(tmp_path):
    (tmp_path / "x.phtml").write_text("<p><?php throw new Exception(); ?></p>")
    assert rules(scan(tmp_path)) == ["no-message"]


def test_exclude_example_in_the_help_covers_the_top_folder(tmp_path):
    (tmp_path / "tests").mkdir()
    for name in ("test_b.py", "tests/test_a.py", "c.py"):
        (tmp_path / name).write_text("raise ValueError\n")
    assert [f.path for f in scan(tmp_path, ["*/test_*.py"]).findings] == ["c.py"]


def test_code_that_was_not_understood_is_an_unfinished_scan(tmp_path, capsys):
    (tmp_path / "a.py").write_text("raise ValueError('Failed')\n", encoding="utf-16")
    assert main([str(tmp_path)]) == 2
    assert main([str(tmp_path), "--write-baseline", str(tmp_path / "b.json")]) == 2
    assert "a.py" in capsys.readouterr().err
    assert main([str(tmp_path), "--allow-partial"]) == 0


@pytest.mark.parametrize(
    "code",
    ["raise ValueError('" + "a" * 60_000 + "')\n", "# error-scan: ok x\n" * 6_000, "x = 1  # note\n" * 6_000],
)
def test_odd_files_do_not_slow_the_scan(code):
    started = time.monotonic()
    python(code)
    assert time.monotonic() - started < 5
