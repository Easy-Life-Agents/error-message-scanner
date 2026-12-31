import time

import pytest

from error_message_scanner.scan import scan, scan_source


def js(code):
    return scan_source("a.js", code.encode())


def java(body, head="class A"):
    return scan_source("A.java", (head + " { void save(int invoiceId) { " + body + " } }").encode())


def rules(result):
    return [(f.rule, f.severity) for f in result.findings]


SILENT = [("silent-catch", "high")]


@pytest.mark.parametrize(
    "code, expected",
    [
        ("try { f(); } catch (e) {}", SILENT),
        ("try { f(); } catch {}", SILENT),
        ("try { f(); } catch (e) { x = null; }", SILENT),
        ("f().catch(() => {});", SILENT),
        ("f().catch(e => null);", SILENT),
        ("f().then(a, function (e) {});", SILENT),
        ("throw new Error();", [("no-message", "medium")]),
        ("throw new Error('Something went wrong');", [("vague-message", "medium")]),
        ("throw 'Failed';", [("vague-message", "medium")]),
        ("console.error('Failed');", [("vague-message", "medium")]),
        ("try { f(); } catch (e) { console.error(e); }", [("vague-message", "medium")]),
        ("try { f(); } catch (e) { alert(e.message); }", [("raw-error-on-screen", "low")]),
        ("try { f(); } catch (e) { box.textContent = 'Error'; }", [("vague-message", "medium")]),
        ("try { f(); } catch (e) { throw new Error(`Could not open ${path}, check it`); }", [("lost-cause", "high")]),
        ("new Promise((ok, reject) => reject(new Error('Failed')));", [("vague-message", "medium")]),
        ("res.status(500).json({ error: 'Failed' });", [("vague-message", "medium")]),
        ("class A extends Error { constructor() { super('Failed'); } }", [("vague-message", "medium")]),
        ("Drupal.message.add(Drupal.t('Failed'), { type: 'error' });", [("vague-message", "medium")]),
    ],
)
def test_javascript_findings(code, expected):
    assert rules(js(code)) == expected


@pytest.mark.parametrize(
    "code",
    [
        "try { f(); } catch (e) { throw e; }",
        "try { f(); } catch (e) { next(e); }",
        "try { f(); } catch (error) { report({ error }); }",
        "try { f(); } catch ({ message }) { report(message); }",
        "try { f(); } catch (e) { throw new Error(`Could not open ${path}`, { cause: e }); }",
        "try { f(); } catch (e) { console.error(`Could not save invoice ${id}`, e); }",
        "try { f(); } catch (e) { const x = new Error(`Could not open ${p}, check it`); x.cause = e; throw x; }",
        "try { f(); } catch { show('Could not load the list. Try again.'); }",
        "f().catch(e => log(e));",
        "f().catch(console.error);",
        "f().then(a => {});",
        "try { f(); } catch { /* error-scan: ok storage is optional */ }",
        "f().catch(() => {}); // error-scan: ok storage is optional",
        "alert('Saved');",
        "box.textContent = 'Error';",
        "res.json({ error: 'Failed' });",
        "logger.error({ err }, `Could not save invoice ${id}: it is missing`);",
        "class A extends B { constructor() { super('Failed'); } }",
        "Drupal.message.add(Drupal.t('Saved'), { type: 'status' });",
    ],
)
def test_javascript_left_alone(code):
    assert rules(js(code)) == []


@pytest.mark.parametrize(
    "body, expected",
    [
        ("try { f(); } catch (Exception e) { }", SILENT),
        ("try { f(); } catch (IOException | Exception e) { return; }", SILENT),
        ("try { f(); } catch (java.io.IOException e) { // nothing\n }", [("silent-catch", "medium")]),
        ("try { f(); } catch (IOException e) { e.printStackTrace(); }", [("vague-message", "medium")]),
        ("try { f(); } catch (IOException e) { throw new Foo(\"Could not open \" + p + \", check it\"); }",
         [("lost-cause", "high")]),
        ("throw new RuntimeException();", [("no-message", "medium")]),
        ("throw new Foo(\"Error\");", [("vague-message", "medium")]),
        ("log.error(\"Failed\");", [("vague-message", "medium")]),
        ("LOGGER.log(Level.SEVERE, \"Failed\");", [("vague-message", "medium")]),
        ("System.err.println(\"Failed\");", [("vague-message", "medium")]),
        ("x.orElseThrow(() -> new FooException(\"Failed\"));", [("vague-message", "medium")]),
        ("Objects.requireNonNull(x, \"Error\");", [("vague-message", "medium")]),
        ("throw new ResponseStatusException(HttpStatus.NOT_FOUND, \"Error\");", [("vague-message", "medium")]),
        ("try { f(); } catch (SQLException e) { response.sendError(500, e.getMessage()); }",
         [("raw-error-on-screen", "medium")]),
    ],
)
def test_java_findings(body, expected):
    assert rules(java(body)) == expected


@pytest.mark.parametrize(
    "body",
    [
        "try { f(); } catch (Exception e) { throw e; }",
        "try { f(); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }",
        "try { f(); } catch (IOException e) { throw new Foo(String.format(\"Could not open %s\", path), e); }",
        "try { f(); } catch (IOException e) { throw new Foo(\"Could not open %s\".formatted(path), e); }",
        "try { f(); } catch (IOException e) { LOG.error(\"Could not open {}\", path, e); }",
        "try { f(); } catch (IOException e) { Log.e(TAG, \"Could not open \" + path, e); }",
        "LOGGER.log(Level.INFO, \"Done\"); log.info(\"Done\"); System.out.println(\"Done\");",
        "Objects.requireNonNull(x);",
        "try { f(); }\n// error-scan: ok it is closed already\ncatch (Exception e) { }",
    ],
)
def test_java_left_alone(body):
    assert rules(java(body)) == []


def test_java_classes_and_annotations_keep_messages():
    code = (
        "class LostException extends RuntimeException { LostException(int id) { super(\"No invoice \" + id); } }\n"
        "class Form { @Size(min = 1, message = \"Error\") String a; @Size(message = \"{form.size}\") String b; }"
    )
    found = scan_source("A.java", code.encode()).messages
    assert [(m.call, m.text) for m in found] == [("super", "No invoice {id}"), ("@Size message", "Error")]


@pytest.mark.parametrize(
    "result, text, call, level, goes_to",
    [
        (js("logger.warn(err, 'Low')"), "Low", "logger.warn", "warning", "log"),
        (js("console.error('No port ' + p)"), "No port {p}", "console.error", "error", "console"),
        (js("throw new AppError(404, `No page ${n}`)"), "No page {n}", "throw AppError", None, "caller"),
        (java("log.log(Level.WARNING, \"Low\");"), "Low", "log.log", "warning", "log"),
        (java("throw new Foo(\"\"\"\n No port\"\"\");"), "No port", "throw Foo", None, "caller"),
    ],
)
def test_messages_are_read(result, text, call, level, goes_to):
    [found] = result.messages
    assert (found.text, found.call, found.level, found.goes_to) == (text, call, level, goes_to)


def test_a_translated_text_that_is_only_named_is_not_judged():
    [found] = js("throw new Error(t('errors.save_failed'))").messages
    assert (found.status, found.text) == ("not-judged", None)


def test_suggestions_use_the_names_in_the_code():
    code = "const saveInvoice = async (password, invoiceId) => { try { f(); } catch (err) { console.warn(err); } }"
    [finding] = js(code).findings
    assert finding.suggested_message == "Could not save the invoice {invoiceId}: {err.message}."
    [finding] = java("try { f(); } catch (IOException e) { e.printStackTrace(); }").findings
    assert finding.suggested_message == "Could not save the invoice ID {invoiceId}: {e.getMessage()}."


def test_each_language_has_its_part(tmp_path):
    for name, code in {"a.js": "x()", "b.mjs": "x()", "c.jsx": "const a = <b>x</b>;", "A.java": "class A {}"}.items():
        (tmp_path / name).write_text(code)
    (tmp_path / "tool").write_text("#!/usr/bin/env node\nthrow new Error();\n")
    result = scan(tmp_path)
    assert result.languages == {"JavaScript": 4, "Java": 1}
    assert result.partly_read == []
    assert [f.path for f in result.findings] == ["tool"]


def test_deep_code_does_not_crash():
    js("throw new Error(" + " + ".join(["'a'"] * 3000) + ")")
    js("f()" + ".then(a => a)" * 3000)
    java("throw new Foo(" + " + ".join(['"a"'] * 3000) + ");")


def test_a_failed_condition_needs_more_than_a_word():
    assert rules(java('Assert.isTrue(ok, "invalid");')) == [("vague-message", "medium")]


def test_a_null_check_that_names_the_value_is_not_vague():
    found = java('Objects.requireNonNull(user, "user"); Objects.requireNonNull(user, "Failed");')
    assert [(f.rule, "Failed" in f.source) for f in found.findings] == [("vague-message", True)]
    assert [m.text for m in found.messages] == ["user", "Failed"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("a.js", "f()" + ".catch(() => {})" * 5000),
        ("a.js", "f(" + "() => 1, " * 30000 + "1)"),
        ("a.js", "p.then(" + "() => 1, " * 30000 + "1)"),
        ("a.js", "new Error(" * 20000 + "1" + ")" * 20000),
        ("a.js", "try {} catch (e) {" + "a = " * 50000 + "e }"),
        ("a.js", "try {} catch (e) {" + "".join(f"a{i} = e;" for i in range(20000)) + "}"),
        ("a.js", "try {} catch (e) { alert(t('" + "." * 200000 + " x')) }"),
        ("a.php", "<?php try {} catch (E $e) {" + "".join(f"$a{i} = $e;" for i in range(20000)) + "}"),
        ("a.php", "<?php " + "$logger->error(" * 10000 + "1" + ")" * 10000 + ";"),
        ("A.java", "class A { void f() { x" + '.log("a")' * 5000 + "; } }"),
        ("A.java", 'class A { @N(message = "' + "_" * 200000 + ' x") int a; }'),
    ],
)
def test_odd_files_are_read_quickly(path, code):
    started = time.process_time()
    scan_source(path, code.encode())
    assert time.process_time() - started < 10


def test_code_nested_too_deep_to_judge_is_said_to_be_partly_read():
    assert scan_source("a.js", b"f(" * 90 + b"1" + b")" * 90).partly_read is False
    assert scan_source("a.js", b"f(" * 200 + b"1" + b")" * 200).partly_read is True


@pytest.mark.parametrize(
    "told",
    [
        "alert(messages.saveFailed);", "setError(SAVE_FAILED);", "res.status(500).json(body);",
        "res.status(500).end();", "box.innerHTML += failed;", "box.textContent = failed;",
    ],
)
def test_a_text_kept_elsewhere_still_tells_somebody(told):
    assert rules(js(f"try {{ a() }} catch (e) {{ {told} }}")) == []


@pytest.mark.parametrize("cleared", ["setError(null);", "box.innerHTML = '';", "setError('');"])
def test_clearing_a_message_tells_nobody(cleared):
    assert rules(js(f"try {{ a() }} catch (e) {{ {cleared} }}")) == [("silent-catch", "high")]


@pytest.mark.parametrize("told", ["System.err.println(FAILED);", "response.sendError(500);"])
def test_java_text_kept_elsewhere_still_tells_somebody(told):
    assert rules(java("try { a(); } catch (Exception e) { " + told + " }")) == []


@pytest.mark.parametrize(
    "shown", ["box.innerHTML += e.message;", "const {message} = e; alert(message);", "const [first] = e; alert(first);"]
)
def test_the_error_is_followed_onto_the_screen(shown):
    assert "raw-error-on-screen" in [rule for rule, _ in rules(js(f"try {{ a() }} catch (e) {{ {shown} }}"))]


def test_a_stack_trace_written_into_a_text_is_not_printed():
    found = java("try { a(); } catch (Exception e) { e.printStackTrace(new PrintWriter(w)); keep(w); }")
    assert (rules(found), found.places) == ([], [])


def test_only_package_names_below_the_folder_scanned_are_read(tmp_path):
    project = tmp_path / "src/java/app"
    for folder in ("build", "src/main/java/org/node_modules"):
        (project / folder).mkdir(parents=True)
    assert scan(project).skipped_folders == ["build", "src/main/java/org/node_modules"]


def test_a_java_package_named_build_is_read(tmp_path):
    for folder in ("src/main/java/org/build", "build/java"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "A.java").write_text("class A { void f() { throw new IOException(\"Failed\"); } }")
    result = scan(tmp_path)
    assert [f.path for f in result.findings] == ["src/main/java/org/build/A.java"]
    assert result.skipped_folders == ["build"]
