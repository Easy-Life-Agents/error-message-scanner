"""C#: what catches, throws, reports and shows an error, and where its text is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def read(body, more=""):
    """Scans the lines of one method."""
    return scan_source("a.cs", f"class Orders {{\n{more}\n  void Save(int id) {{\n{body}\n  }}\n}}\n".encode())


def rules(body, more=""):
    return [finding.rule for finding in read(body, more).findings]


def texts(body, more=""):
    return [message.text for message in read(body, more).messages]


def project(folder, files):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True)


@pytest.mark.parametrize("body, found", [
    ("try { Go(); } catch (Exception e) { }", ["silent-catch"]),
    ("try { Go(); } catch { }", ["silent-catch"]),
    ("try { Go(); } catch (Exception) { done = false; }", ["silent-catch"]),
    ("try { Go(); } catch (Exception e) { throw; }", []),
    ("try { Go(); } catch (OperationCanceledException) { }", []),
    ("try { Go(); } catch (Exception) { // error-scan: ok the cache is optional\n }", []),
])
def test_an_error_that_is_hidden(body, found):
    assert rules(body) == found


def test_a_method_named_try_may_answer_no():
    code = "class A {{ bool {}() {{\n  try {{ Go(); return true; }} catch (Exception) {{ return false; }}\n}} }}\n"
    assert not scan_source("a.cs", code.format("TryRead").encode()).findings
    assert [f.rule for f in scan_source("a.cs", code.format("Read").encode()).findings] == ["silent-catch"]


def test_the_cause_of_an_error_is_kept():
    new = 'throw new IOException($"Order {id} was not saved: the disk is full. Free some space."'
    assert rules(f"try {{ Go(); }} catch (Exception e) {{ {new}); }}") == ["lost-cause"]
    assert rules(f"try {{ Go(); }} catch (Exception e) {{ {new}, e); }}") == []


def test_an_error_thrown_again_by_its_name_loses_its_place():
    one, = read("try { Go(); } catch (Exception e) { Log(e); throw e; }").findings
    assert one.rule == "lost-cause" and "throw;" in one.suggestion


@pytest.mark.parametrize("line, text", [
    ('throw new InvalidOperationException("Failed");', "Failed"),
    ('throw new InvalidOperationException($"Order {id} failed");', "Order {id} failed"),
    ('throw new InvalidOperationException($"Order {id:D5} failed");', None),
    ('throw new InvalidOperationException(@"The ""big"" order failed");', 'The "big" order failed'),
    ('throw new InvalidOperationException("""The "big" order failed""");', 'The "big" order failed'),
    ('throw new InvalidOperationException("Order " + id + " failed");', "Order {id} failed"),
    ('throw new InvalidOperationException(string.Format("Order {0} failed", id));', None),
    ('_logger.LogError(ex, "Order {Id} failed", id);', "Order {Id} failed"),
    ('_logger?.LogError("Order {Id} failed", id);', "Order {Id} failed"),
    ('Log.Error(ex, "Order {Id} failed", id);', "Order {Id} failed"),
    ('Console.Error.WriteLine("Order failed");', "Order failed"),
    ('try { Go(); } catch (Exception e) { MessageBox.Show("Order failed"); throw; }', "Order failed"),
    ('ModelState.AddModelError("Id", "Order failed");', "Order failed"),
])
def test_the_text_of_a_message(line, text):
    found = texts(line)
    assert len(found) == 1
    assert found[0] == text if text is not None else ("Order" in found[0] and "failed" in found[0])


def test_what_is_only_noted_is_no_error():
    assert not read('_logger.LogInformation("Failed");').findings


def test_a_vague_message_and_a_good_one():
    assert rules('throw new InvalidOperationException("Failed");') == ["vague-message"]
    assert rules('throw new IOException($"Order {id} was not saved: the disk is full. Free some space.");') == []


@pytest.mark.parametrize("line", ["return BadRequest(e.Message);", "MessageBox.Show(e.Message);"])
def test_the_raw_error_on_a_screen(line):
    assert rules(f"try {{ Go(); }} catch (Exception e) {{ {line} }}") == ["raw-error-on-screen"]


@pytest.mark.parametrize("body, more", [
    ('var text = "Failed"; throw new IOException(text);', ""),
    ("throw new IOException(Text);", '  const string Text = "Failed";'),
    ("throw new IOException(Text);", '  string Text => "Failed";'),
    ("throw new IOException(Why());", '  string Why() { return "It failed"; }'),
    ("throw new IOException(Why());", '  string Why() => "It failed";'),
    ('Fail("Failed");', "  void Fail(string text, int code = 1) { throw new IOException(text); }"),
    ('Fail("Failed"); void Fail(string text) { throw new IOException(text); }', ""),
])
def test_a_text_kept_somewhere_else_in_the_file(body, more):
    assert {"Failed", "It failed"} & set(texts(body, more))
    assert "vague-message" in rules(body, more)


@pytest.mark.parametrize("files", [
    {"T.cs": 'namespace Shop.Texts;\nclass T { public const string Bad = "It failed"; }\n',
     "A.cs": "using Shop.Texts;\nclass A { void F() { throw new IOException(T.Bad); } }\n"},
    {"T.cs": 'namespace Shop.Texts;\nclass T { public const string Bad = "It failed"; }\n',
     "A.cs": "using X = Shop.Texts.T;\nclass A { void F() { throw new IOException(X.Bad); } }\n"},
    {"T.cs": 'namespace S { partial class A { const string Bad = "It failed"; } }\n',
     "A.cs": "namespace S { partial class A { void F() { throw new IOException(Bad); } } }\n"},
    {"T.cs": 'namespace S { class P { protected const string Bad = "It failed"; } }\n',
     "A.cs": "namespace S { class A : P { void F() { throw new IOException(Bad); } } }\n"},
    {"T.cs": "namespace S { static class T { static void Fail(string text) { throw new IOException(text); } } }\n",
     "A.cs": 'namespace S { class A { void F() { T.Fail("It failed"); } } }\n'},
])
def test_a_text_in_another_file(tmp_path, files):
    assert "It failed" in [message.text for message in project(tmp_path, files).messages]


def test_a_class_of_the_same_name_that_is_not_in_use_is_not_meant(tmp_path):
    found = project(tmp_path, {
        "T.cs": 'namespace Other { class T { public const string Bad = "It failed"; } }\n',
        "A.cs": "namespace S { class A { void F() { throw new IOException(T.Bad); } } }\n",
    })
    assert "It failed" not in [message.text for message in found.messages]


def test_the_text_an_error_class_gives_its_parent():
    code = 'class Gone : Exception {\n  public Gone(int id) : base("It failed") { }\n}\n'
    assert [m.text for m in scan_source("a.cs", code.encode()).messages] == ["It failed"]


def test_the_text_of_a_rule_on_a_field():
    code = 'class A {\n  [Required(ErrorMessage = "Invalid")]\n  public string Name { get; set; }\n}\n'
    assert [m.text for m in scan_source("a.cs", code.encode()).messages] == ["Invalid"]


def test_the_name_of_an_argument_says_which_one():
    said = [one.missing for one in read('throw new ArgumentException("It is wrong", nameof(id));').findings]
    assert all("item" not in missing for missing in said)


def test_razor_is_named_as_not_read(tmp_path):
    found = project(tmp_path, {"a.cs": "class A {}\n", "b.cshtml": "<p>", "c.razor": "<p>"})
    assert found.unchecked == {"Razor": 2} and found.languages == {"C#": 1}


def test_a_broken_file_is_read_in_part():
    found = scan_source("a.cs", b'class A { void F() { try { G(); } catch (Exception e) { } } void ( {{{ "\n')
    assert found.partly_read and "silent-catch" in [one.rule for one in found.findings]


@pytest.mark.parametrize("code", [
    "namespace A { " * 3000 + "class B { }" + "}" * 3000,
    "class A { void F() { throw new E(" + "a ?? " * 20_000 + "b); } }",
    'class A { void F() { throw new E($"' + "{a}" * 40_000 + '"); } }',
    'class A { void F() { throw new E("a"' + ".FormatWith(b)" * 10_000 + "); } }",
], ids=["namespaces", "choices", "values", "formats"])
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.cs", code.encode())
    assert time.process_time() - begun < 5


@pytest.mark.parametrize("parent", ["IOException", "System.IO.IOException", "InvalidOperationException"])
def test_an_error_class_whose_parent_begins_with_an_i(parent):
    code = f'class NotStored : {parent} {{ public NotStored(int id) : base("Save failed") {{ }} }}'
    assert [m.text for m in scan_source("a.cs", code.encode()).messages] == ["Save failed"]


def test_named_arguments_count_when_a_method_is_looked_up():
    more = '  static string For(int id) { return "It failed"; }\n  static string For() { return "Other"; }'
    assert texts("throw new IOException(For(id: 5));", more) == ["It failed"]
