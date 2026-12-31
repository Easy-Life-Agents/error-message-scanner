"""The better message is a whole one, made of what the code says, or there is none."""

import json
import re
import time

import pytest

from error_message_scanner.scan import scan_source


def suggested(path, code, frameworks=()):
    return [f.suggested_message for f in scan_source(path, code.encode(), frameworks).findings]


def php(body, *frameworks):
    return suggested("a.php", "<?php " + body, frameworks)


def drupal(body):
    return php(body, "drupal")


def test_the_words_of_the_author_are_kept_and_the_tested_value_is_named():
    code = (
        "function validateForm($form, $form_state) { $ip = trim($form_state->getValue('ip')); "
        "if ($this->manager->isBanned($ip)) "
        "{ $form_state->setErrorByName('ip', $this->t('This IP address is already banned.')); } }"
    )
    assert drupal(code) == ["The IP address {$ip} is already banned. Choose a different one."]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        # Beside the words for it.
        (
            "function f($method) { throw new X('The specified method does not exist.'); }",
            "The specified method {$method} does not exist. Check that it exists and that its name is right.",
        ),
        # In brackets, when the sentence has no place for it.
        (
            "function f($name) { throw new X('Unable to find component'); }",
            "Unable to find component (name: {$name}). Check that it exists and that its name is right.",
        ),
        # A name that the message has already is not named twice.
        (
            "function f($directory) { throw new X('Cannot create directory @directory.'); }",
            "Cannot create directory @directory. Check the permissions.",
        ),
        # The reason is kept when the message has nothing else.
        (
            "function loadNode($nid) { throw new X('Not found'); }",
            "Could not load the node {$nid}: not found. Check that it exists and that its name is right.",
        ),
        ("throw new X('The field is required.');", "The field is required. Give it a value."),
        ("function f($id) { throw new X('The file can\\'t be read, it is too large'); }",
         "The file can't be read, it is too large. Use a smaller one."),
    ],
)
def test_php(body, message):
    assert php(body) == [message]


def test_the_cause_goes_into_a_log_and_never_on_the_screen():
    code = (
        "function saveOrder($order_id) {{ try {{ f(); }} catch (\\Exception $e) "
        "{{ \\Drupal::logger('x')->error('Failed: @m', ['@m' => $e->getMessage()]); "
        "\\Drupal::messenger()->addError({}); }} }}"
    )
    [screen] = [m for m in drupal(code.format("'Error: ' . $e->getMessage()")) if "log" in m]
    assert screen == "Could not save the order {$order_id}. See the log for the cause."


@pytest.mark.parametrize(
    "body",
    [
        # Nothing here tells what failed.
        "throw new X('Failed');",
        "function run($id) { throw new X('Error'); }",
        "function submitForm($id) { throw new X('Error'); }",
        # A value that has nothing to do with the message.
        "function f($uid) { throw new X('The colour could not be mixed'); }",
        # The value was tested and is not there.
        "function f($name) { if (!$name) { throw new X('Broken component'); } }",
        "function f($name) { if (empty($name)) { throw new X('Broken component'); } }",
        "function f($name) { if ($name === NULL) { throw new X('Broken component'); } }",
        # An object cannot be read.
        "function f($node) { throw new X('The node could not be moved'); }",
        # The words are in another call.
        "function saveCard($card_id) { throw new X(strtr('Unable to get @a from @b', $list)); }",
        # Advice alone does not make it better.
        "throw new X('Invalid option');",
        # Markup is not a plain message.
        "function f($name) { throw new X('<em>Unknown</em> name'); }",
    ],
)
def test_nothing_is_suggested_without_enough_to_go_on(body):
    assert set(php(body)) <= {""}


@pytest.mark.parametrize("name", ["$password", "$api_key", "$email", "$user_name", "$auth_token_id", "$client_ip"])
def test_private_values_are_never_named(name):
    code = f"function loadThing({name}) {{ if (f({name})) {{ throw new X('Unknown thing'); }} }}"
    assert all(name not in message for message in php(code))


def test_the_test_before_an_else_does_not_count():
    code = "if (f($path)) {{ g(); }} {} {{ throw new X('The path is invalid'); }}"
    assert "{$path}" not in php(code.format("else"))[0]
    other = php(code.format("elseif (h($folder))"))
    assert "{$path}" not in other[0]


@pytest.mark.parametrize(
    ("path", "code", "message"),
    [
        ("a.py", "def f(path):\n  if g(path):\n    raise ValueError('The path is invalid')\n",
         "The path {path} is invalid. Check its value."),
        ("a.py", "def f(a):\n  if g(path):\n    pass\n  else:\n    raise ValueError('The path is invalid')\n", ""),
        ("a.js", "if (g(path)) { throw new Error('The path is invalid') }",
         "The path {path} is invalid. Check its value."),
        ("a.js", "if (g(path)) { h() } else { throw new Error('The path is invalid') }", ""),
        ("A.java", 'class A { void f(String path) { if (g(path)) { throw new X("The path is invalid"); } } }',
         "The path {path} is invalid. Check its value."),
    ],
)
def test_other_languages(path, code, message):
    assert suggested(path, code) == [message]


def test_a_silent_catch_gets_a_message_to_log():
    code = "function loadOrder($order_id) { try { f(); } catch (\\Exception $e) { } }"
    assert php(code) == ["Could not load the order {$order_id}: {$e->getMessage()}."]


def test_the_text_of_an_error_is_not_left_on_the_screen():
    code = (
        "try { f(); } catch (\\Exception $e) "
        "{ \\Drupal::messenger()->addError(t('The run has not started: @m', ['@m' => $e->getMessage()])); }"
    )
    assert drupal(code) == [""]


@pytest.mark.parametrize(
    "text", ["The file %file could not be saved. An unknown error has occurred.", "The feed @feed could not be read."]
)
def test_no_advice_that_is_a_guess(text):
    assert drupal(f"\\Drupal::messenger()->addError(t('{text}'));") == [""]


def test_there_are_no_blanks_in_any_suggestion():
    code = (
        "throw new Exception(); throw new X('Failed'); try { f(); } catch (\\Exception $e) { echo $e->getMessage(); }"
    )
    for finding in scan_source("a.php", ("<?php " + code).encode()).findings:
        assert finding.suggestion
        assert not re.search(r"\[[a-z ]+\]", finding.suggestion + finding.suggested_message)


def test_a_suggestion_would_pass_the_scan():
    code = "def f(path):\n  if g(path):\n    raise ValueError('The path is invalid')\n"
    [message] = suggested("a.py", code)
    again = f"def f(path):\n  raise ValueError(f{json.dumps(message)})\n"
    assert suggested("a.py", again) == []


@pytest.mark.parametrize(
    "code",
    [
        "throw new X('" + "a " * 100_000 + "');",
        "throw new X('" + "This " * 60 + "');",
        "if (" + "!" * 100 + "$path) { throw new X('Bad path'); }",
        "function f($name) {" + "if (g($name)) {" * 2_000 + "throw new X('Bad path');" * 500 + "}" * 2_001,
        "throw new X('" + "\\'" * 100_000 + "');",
        "throw new X('" + "{" * 290 + "');",
    ],
)
def test_odd_code_does_not_slow_it_down(code):
    begun = time.process_time()
    php(code)
    assert time.process_time() - begun < 5


@pytest.mark.parametrize(
    "path, code, unwanted",
    [
        ("a.py", "def f():\n    raise ValueError('Too many failed login attempts from your address.')\n", "smaller"),
        ("a.py", "def f():\n    raise ValueError('idna library is required for other IDs')\n", "Give it a value"),
        ("a.php", "<?php function f($revision) { throw new X('The revision is invalid'); }", "{$revision}"),
    ],
)
def test_advice_that_would_be_wrong_is_not_given(path, code, unwanted):
    assert all(unwanted not in f.suggested_message for f in scan_source(path, code.encode()).findings)


def test_the_value_that_the_text_names_is_shown_and_not_the_one_tested():
    code = "def f(path, name):\n    if path:\n        raise ValueError('The name is invalid')\n"
    [finding] = scan_source("a.py", code.encode()).findings
    assert finding.suggested_message == "The name {name} is invalid. Check its value."
