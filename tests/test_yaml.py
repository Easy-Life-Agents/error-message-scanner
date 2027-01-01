"""The error texts in the schema of Drupal's settings, and the other Drupal files that need care to be read."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def schema(code):
    return scan_source("shop.schema.yml", code.encode(), language="YAML")


def texts(code):
    return [message.text for message in schema(code).messages]


def check(lines):
    return f"shop.settings:\n  type: mapping\n  constraints:\n    Regex:\n      pattern: '/^a/'\n{lines}\n"


def put(folder, files):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(code if isinstance(code, bytes) else code.encode())


@pytest.mark.parametrize("line, text", [
    ("      message: 'It is not valid.'", "It is not valid."),
    ('      message: "It is not valid."', "It is not valid."),
    ("      message: It is not valid.", "It is not valid."),
    ("      message: It is not valid. # why", "It is not valid."),
    ("      message: It is\n        not valid.\n      other: 5", "It is not valid."),
    ("      message: >\n        It is\n        not valid.\n      other: 5", "It is not valid."),
    ("      message: |-\n        It is not valid.", "It is not valid."),
    ("      message: 'It is\n        not valid.'", "It is not valid."),
    ("      message: 'It isn''t valid.'", "It isn't valid."),
    ('      message: "It is \\"not\\" valid."', 'It is "not" valid.'),
    ("      'message': 'It is not valid.'", "It is not valid."),
    ("      notInRangeMessage: 'It is not valid.'", "It is not valid."),
    ("    Two: { pattern: '/a/', message: 'It is not valid.' }", "It is not valid."),
    ("    Two: { pattern: '/a/', message: It is not valid. }", "It is not valid."),
    ('    Two: { "message": "It is not valid." }', "It is not valid."),
    ("    - { message: 'It is not valid.' }", "It is not valid."),
    ("    { Two: { message: 'It is not valid.' } }", "It is not valid."),
    ("    Two: [ { message: 'It is not valid.' } ]", "It is not valid."),
    ("    Two: {\n      pattern: '/a/',\n      message: 'It is not valid.',\n    }", "It is not valid."),
    ('      "mess\\u0061ge": "It is \\x6eot valid."', "It is not valid."),
    ("  b: { constraints: { Two: { message: 'It is not valid.' } } }", "It is not valid."),
    ("    AtLeastOneOf:\n      constraints:\n        - Regex:\n            message: 'It is not valid.'",
     "It is not valid."),
    ("      message: 'It is not valid.'\r", "It is not valid."),
])
def test_the_text_of_a_check(line, text):
    [message] = schema(check(line)).messages
    assert (message.text, message.goes_to) == (text, "screen")


@pytest.mark.parametrize("code", [
    "shop.settings:\n  mapping:\n    message:\n      type: text\n      label: 'It is not valid.'",
    "shop.settings:\n  message: 'It is not valid.'",
    "shop.settings:\n  constraints:\n    NotBlank: []\n  message: 'It is not valid.'",
    "shop.settings:\n  constraints:\n    Regex:\n      # message: 'It is not valid.'\n      pattern: 'message: a'",
    "shop.settings:\n  constraints:\n    Regex:\n      about: |\n        message: 'It is not valid.'",
    "shop.settings:\n  constraints:\n    Regex:\n      message: ''\n      message_type: 'a b c'",
    "shop.settings: { message: 'It is not valid.' }",
    "shop.settings:\n  constraints: { Regex: { pattern: 'a message: It is not valid.', label: \"message: 'No'\" } }",
    "", "- a\n- b", "---\n...", "a: [1, 2",
])
def test_what_is_no_text_of_a_check(code):
    assert texts(code) == []


def test_what_is_said_about_it():
    found = schema(check("      message: 'It failed.'"))
    assert [(one.rule, one.line, one.source) for one in found.findings] == [
        ("vague-message", 6, "message: 'It failed.'")
    ]
    named = schema(check("      message: 'The %value path is not valid.'")).messages[0]
    assert "which item" not in named.missing


@pytest.mark.parametrize("line", [
    "      message: 'It failed.' # error-scan: ok it is shown beside the field",
    "      # error-scan: ok it is shown beside the field\n      message: 'It failed.'",
])
def test_a_reason_beside_it(line):
    assert schema(check(line)).findings == []
    assert len(schema(check(line.replace("it is shown beside the field", ""))).findings) == 1


def test_a_text_that_never_ends_is_named():
    result = schema(check("      message: 'It failed.'\n      other: 'a"))
    assert result.partly_read and len(result.messages) == 1


def test_only_the_schema_of_drupal_is_read(tmp_path):
    code = check("      message: 'It failed.'")
    put(tmp_path, {
        "shop.info.yml": "type: module\n", "config/schema/shop.schema.yml": code,
        "config/install/shop.settings.yml": code,
        "shop.schema.yml": code, "config/schema/other.yml": code, "a.yaml": code, "shop.module": "<?php\n",
    })
    result = scan(tmp_path, all_messages=True)
    assert result.languages == {"YAML": 1, "PHP": 1} and not result.unchecked
    assert [one.path for one in result.messages] == ["config/schema/shop.schema.yml"]
    assert scan(tmp_path / "config/schema/shop.schema.yml").languages == {"YAML": 1}
    assert scan(tmp_path, languages=["PHP"]).left_out == {"YAML": 1}


def test_a_php_script_that_is_called_sh(tmp_path):
    put(tmp_path, {
        "a.sh": "#!/usr/bin/env php\n<?php\nthrow new Exception('It failed');\n",
        "b.sh": "#!/bin/bash\necho 'It failed' >&2\n", "c.sh": "echo 'It failed' >&2\n",
        "d.sh": "#!/usr/bin/zsh\necho 'It failed' >&2\n",
    })
    result = scan(tmp_path, all_messages=True)
    assert result.languages == {"PHP": 1, "Shell": 3} and not result.partly_read
    assert [(one.path, one.line) for one in result.messages if one.language == "PHP"] == [("a.sh", 3)]


def test_a_constant_called_static():
    code = "<?php\nclass A {\n  const STATIC = 'It broke';\n  public const Static  = 5;\n" \
           "  function f() { throw new Oops(self::STATIC); }\n}"
    result = scan_source("a.php", code.encode())
    assert not result.partly_read
    assert [(one.text, one.written_line) for one in result.messages] == [("It broke", 3)]


def test_a_null_character_in_php():
    result = scan_source("a.php", b"<?php\n$a = ['\0' => '\0\0'];\nthrow new Oops('It \0 broke');")
    assert not result.partly_read and result.messages[0].line == 3


def test_a_variable_called_using():
    code = "if (a) {\n  // why\n  using = function (b) { throw new Error('It broke'); };\n}\nif (using == 5) {}\n"
    result = scan_source("a.js", code.encode())
    assert not result.partly_read and [(one.text, one.line) for one in result.messages] == [("It broke", 3)]


@pytest.mark.parametrize("name, code", [
    ("a.schema.yml", "constraints:\n" + " message: 'a b'\n" * 30_000),
    ("a.schema.yml", "constraints:\n message: '" * 20_000),
    ("a.schema.yml", "constraints: { " + "message: 'a', " * 30_000),
    ("a.schema.yml", "- " * 200_000),
    ("a.schema.yml", "a: |\n" + "\n" * 300_000),
    ("a.schema.yml", "".join(" " * depth + "a:\n" for depth in range(1_500))),
    ("a.schema.yml", "a" * 500_000 + " :"),
    ("a.php", "<?php " + "class A { const STATIC = 5; }" * 10_000),
    ("a.php", "<?php $a = '" + "\0a" * 100_000 + "';"),
    ("a.js", "using = 5;\n" * 20_000),
])
def test_code_that_is_made_to_be_slow(name, code):
    start = time.process_time()
    assert not scan_source(name, code.encode(), language="YAML" if name.endswith("yml") else None).problem
    assert time.process_time() - start < 8


def test_a_reason_inside_a_text_is_none():
    line = "  constraints: { Regex: { message: 'It failed.%s' } }%s\n"
    assert len(schema("a:\n" + line % (" # error-scan: ok no", "")).findings) == 1
    assert schema("a:\n" + line % ("", " # error-scan: ok it is shown beside the field")).findings == []


def test_a_text_between_braces_that_goes_on_below_is_named():
    assert schema("a:\n  constraints: { Regex: { message: 'It\n    failed.' } }\n").partly_read


def test_half_a_character_can_be_shown():
    assert texts(check('      message: "It is \\ud800 not valid."')) == ["It is ? not valid."]
