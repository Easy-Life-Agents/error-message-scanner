"""Rust: what reports an error, errors that are caught and left, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def read(code, name="src/shop.rs"):
    return scan_source(name, f"{code}\n".encode())


def inside(line):
    return read(f"fn f(id: u32) {{\n    {line}\n}}")


def rules(line):
    return [finding.rule for finding in inside(line).findings]


def texts(code):
    return [message.text for message in read(code).messages]


def project(folder, files, **options):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True, **options)


@pytest.mark.parametrize("line, goes_to", [
    ('return Err("order failed".into());', "caller"),
    ('Err("order failed".to_string())', "caller"),
    ('Err(String::from("order failed"))', "caller"),
    ('Err(format!("order failed"))', "caller"),
    ('Err(r#"order failed"#.into())', "caller"),
    ('Err("order \\\n        failed".into())', "caller"),
    ('bail!("order failed");', "caller"),
    ('anyhow::bail!("order failed");', "caller"),
    ('return Err(anyhow!("order failed"));', "caller"),
    ('ensure!(paid, "order failed");', "caller"),
    ('load().context("order failed")?;', "caller"),
    ('load().with_context(|| "order failed")?;', "caller"),
    ('load().ok_or("order failed")?;', "caller"),
    ('load().ok_or_else(|| "order failed".to_string())?;', "caller"),
    ('load().map_err(|e| "order failed")?;', "caller"),
    ('load().map_err(|e| { log(e); "order failed".to_string() })?;', "caller"),
    ('io::Error::new(ErrorKind::Other, "order failed")', "caller"),
    ('io::Error::other("order failed")', "caller"),
    ('Err(OrderError::Gone("order failed".into()))', "caller"),
    ('Err(OrderError { code: 5, message: "order failed".into() })', "caller"),
    ('panic!("order failed");', "caller"),
    ('error!("order failed");', "log"),
    ('log::warn!("order failed");', "log"),
    ('tracing::error!(%id, error = ?e, "order failed");', "log"),
    ('tracing::error!(\n        // why\n        %id,\n        "order failed"\n    );', "log"),
    ('error!(target: "shop", "order failed");', "log"),
    ('error!(id = 5; "order failed");', "log"),
    ('error!(log, "order failed"; "id" => id, "why" => %e);', "log"),
    ('if let Err(e) = load() { eprintln!("order failed"); }', "console"),
    ('eprintln!("order failed"); std::process::exit(1);', "console"),
    ('return (StatusCode::NOT_FOUND, "order failed").into_response();', "screen"),
    ('(StatusCode::BAD_REQUEST, Json("order failed"))', "screen"),
    ('HttpResponse::BadRequest().body("order failed")', "screen"),
    ('tokio::select! { _ = a => { error!("order failed"); } Some(x) = b.recv(), if c => x, else => break }', "log"),
    ('let a = vec![5, 6]; let b = vec![bail!("order failed")];', "caller"),
])
def test_what_reports_an_error(line, goes_to):
    found = [one for one in inside(line).messages if one.text]
    assert [(" ".join(one.text.split()), one.goes_to) for one in found] == [("order failed", goes_to)]


@pytest.mark.parametrize("line", [
    'println!("order failed");', 'info!("order failed");', 'let text = "order failed";', 'eprintln!("order done");',
    'Ok("order failed")', '(StatusCode::OK, "order done")', 'HttpResponse::Ok().body("order failed")',
    'Err(None)', 'load().ok_or(5)', 'my_macro!("order failed");', 'std::process::exit(1);', 'load().unwrap();',
])
def test_what_is_no_error_message(line):
    assert [one.text for one in inside(line).messages if one.text] == []


@pytest.mark.parametrize("line", [
    "if let Err(_) = save() { }",
    "if let Err(e) = save() { done = true; }",
    "if let Err(_) = send(id) { }",
    "if let Err(_) = parse_settings(path) { }",
    "match save() { Ok(a) => a, Err(_) => 5 }",
    "match save() { Ok(a) => a, Err(e) => {} }",
    "match save() { Ok(a) => a, _ => 5 }",
    "let Ok(a) = save() else { return; };",
    "if let Ok(a) = save() { g(a) } else { return None; }",
    "let a = save().unwrap_or_else(|_| 5);",
    "let a = save().or_else(|_| Ok(5));",
    "for a in list { let Ok(b) = a.load() else { continue; }; }",
    "tokio::spawn(async move { if let Err(_) = save().await { } });",
])
def test_an_error_that_is_caught_and_left(line):
    assert rules(line) == ["silent-catch"]


@pytest.mark.parametrize("line", [
    "save()?;",
    "if let Err(e) = save() { return Err(e); }",
    "match save() { Ok(a) => a, Err(e) => return Err(e.into()) }",
    "if let Err(e) = save() { log_it(e); }",
    "if let Err(_) = save() { report_it(); }",
    "if let Err(_) = save() { std::process::abort(); }",
    "match save() { Ok(a) => a, Err(OrderError::Gone) => 5, Err(e) => return Err(e) }",
    "match save() { Err(StoreError::Missing(_)) => {}, other => other? }",
    "match save() { Err(e) if e.kind() == NotFound => {}, other => other? }",
    "match text.parse::<u32>() { Ok(a) => a, Err(_) => 5 }",
    "let Ok(a) = std::env::var(\"SHOP\") else { return; };",
    "if let Err(_) = sender.send(5) { return; }",
    "let a = load_new().or_else(|_| load_old())?;",
    "let Ok(a) = save().inspect_err(|e| log_it(e)) else { return; };",
    "match list.get(5) { Some(a) => a, _ => 5 }",
    "if let Some(a) = find() { a } else { 5 }",
    "if let Err(_) = save() { // error-scan: ok it is optional\n    }",
])
def test_an_error_that_is_told_or_kept(line):
    assert [one for one in rules(line) if one in ("silent-catch", "lost-cause")] == []


def test_a_question_that_is_answered():
    code = "fn {}(a: &str) -> bool {{ match load(a) {{ Ok(_) => true, Err(_) => false }} }}"
    assert read(code.format("is_valid")).findings == []
    assert [one.rule for one in read(code.format("save_all")).findings] == ["silent-catch"]


@pytest.mark.parametrize("line", [
    "let _ = std::fs::write(path, text);",
    "fs::rename(a, b).ok();",
    "let a = fs::read_to_string(path).unwrap_or_default();",
    "let a = fs::read_to_string(path).map(|a| a.len()).unwrap_or(0);",
    "let a: Shop = serde_json::from_str(&text).unwrap_or_default();",
    "if let Ok(a) = fs::read(path) { g(a); }",
    "let _ = file.sync_all();",
    "let _ = save();",
    "let _ = save().await;",
    "save().ok();",
])
def test_an_error_that_is_thrown_away(line):
    code = f"async fn save() -> io::Result<()> {{ g() }}\nfn f() {{\n    {line}\n}}"
    [found] = read(code).findings
    assert (found.rule, found.line) == ("suppressed-error", 3)


@pytest.mark.parametrize("line", [
    "let _ = save()?;", "let _ = load();", "let _a = fs::write(a, b)?;", "let _ = fs::remove_file(path);",
    "let _ = tx.send(5);", "let a = load()?.unwrap_or_default();", "let a = fs::read(a).ok();",
    "let _ = write!(text, \"{}\", 5);", "fs::write(a, b).inspect_err(|e| log_it(e)).ok();", "let a = b.ok();",
    "if let Ok(a) = text.parse::<u32>() { g(a); }", "let a = other.save().unwrap_or(5);",
])
def test_an_error_that_is_not_thrown_away(line):
    code = f"fn save() -> io::Result<()> {{ g() }}\nfn f() -> Result<()> {{\n    {line}\n}}"
    assert read(code).findings == []


@pytest.mark.parametrize("line", [
    "load().map_err(|_| OrderError::Gone)?;",
    "load().map_err(|_| OrderError::Gone { id })?;",
    "if let Err(_) = load() { return Err(OrderError::Gone); }",
    "match load() { Ok(a) => a, Err(e) => return Err(OrderError::Gone.into()) }",
    "if let Err(e) = load() { bail!(\"The order {id} was not saved, try again\"); }",
    "let Ok(a) = load() else { bail!(\"The order {id} was not saved, try again\") };",
])
def test_the_first_error_is_lost(line):
    assert rules(line) == ["lost-cause"]


@pytest.mark.parametrize("line", [
    "load().map_err(OrderError::Gone)?;",
    "load().map_err(|e| OrderError::Gone(e))?;",
    "load().map_err(|source| OrderError::Gone { source })?;",
    "text.parse::<u32>().map_err(|_| OrderError::Gone)?;",
    "load().inspect_err(|e| log_it(e)).map_err(|_| OrderError::Gone)?;",
    "if let Err(e) = load() { bail!(\"The order {id} was not saved, try again: {e}\"); }",
    "if let Err(e) = load() { let why = e.to_string(); return Err(OrderError::Gone(why)); }",
    "if let Err(e) = load() { if let Some(a) = e.source() { return Err(OrderError::Gone(a)); } return Err(e); }",
    "match load() { Ok(a) => a, Err(StoreError::Missing) => return Err(OrderError::Gone), Err(e) => return Err(e) }",
])
def test_the_first_error_is_kept(line):
    assert "lost-cause" not in rules(line)


def test_an_error_without_a_text():
    assert rules("panic!();") == ["no-message"]
    assert rules("if let Err(_) = run() { std::process::exit(1); }") == ["no-message"]
    assert rules("if let Err(e) = run() { eprintln!(\"{e:#}\"); std::process::exit(1); }") == []
    # It prints the error and the place by itself.
    assert rules("run().unwrap();") == []


@pytest.mark.parametrize("text, rule", [
    ("failed", ["vague-message"]), ("internal error", ["vague-message"]),
    ("the list is never empty", []), ("SHOP_KEY must be set", []),
])
def test_what_is_expected(text, rule):
    assert rules(f'load().expect("{text}");') == rule


@pytest.mark.parametrize("code", [
    "#[test]\nfn f() { panic!(\"it broke\"); }",
    "#[tokio::test]\nasync fn f() { if let Err(_) = g() {} }",
    "#[cfg(test)]\nmod tests {\n  fn f() { bail!(\"it broke\"); }\n}",
])
def test_code_that_only_tests_is_passed_over(code):
    after = read(f"{code}\nfn g() {{ panic!(\"it fell\"); }}")
    assert [one.text for one in after.messages] == ["it fell"] and len(after.findings) == 1
    assert read("fn f() { bail!(\"it broke\"); }", "tests/shop.rs").messages == []
    assert texts("#[cfg(not(test))]\nfn f() { bail!(\"it broke\"); }") == ["it broke"]


def test_the_values_in_a_text():
    for line in ('bail!("Order {} of {} failed", id, shop.name);', 'bail!("Order {id} of {1:?} failed", 5, shop.name);',
                 'bail!("Order {id:>5} of {a} failed", a = shop.name);'):
        [message] = inside(line).messages
        assert message.text == "Order {id} of {shop.name} failed", line
    [message] = inside('bail!("Write {{{}}} there: \\"a\\"", id);').messages
    assert message.text == 'Write {{id}} there: "a"'
    assert inside('let e = "it {broke}";').messages == []


ERRORS = """#[derive(Debug, thiserror::Error)]
pub enum OrderError {
    /// It is gone.
    #[error("it broke")]
    Gone(u32),
    #[error(transparent)]
    Io(#[from] io::Error),
    #[error("could not save order {id}, try again: {source}")]
    Saved { id: u32, source: io::Error },
}
"""


def test_the_text_of_an_error_is_written_above_it():
    found = read(f"{ERRORS}fn f() {{ Err(OrderError::Gone(5)) }}")
    assert [(one.text, one.line) for one in found.messages] == [
        ("it broke", 4), ("could not save order {id}, try again: {source}", 8), (None, 11),
    ]
    made = found.messages[-1]
    assert "written in the class" in made.reason and made.written_line == 4
    assert [(one.rule, one.line) for one in found.findings] == [("vague-message", 4)]


def test_an_error_that_writes_its_own_text():
    code = "struct Gone;\nimpl std::error::Error for Gone {}\nimpl fmt::Display for Gone {\n" \
           "    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {\n        KIND(f, \"it {} broke\", self.id)\n" \
           "    }\n}"
    assert texts(code.replace("KIND", "write!")) == ["it {self.id} broke"]
    # What is no error has a text as well.
    assert texts(code.replace("KIND", "write!").replace("std::error::Error", "Other")) == []


def test_a_better_message():
    [found] = read("fn save_order(order_id: u32) {\n    if let Err(e) = f() {}\n}").findings
    assert found.suggested_message == "Could not save the order {order_id}: {e}."


@pytest.mark.parametrize("code, expected", [
    ('fn f() { let text = "It broke"; bail!(text); }', ["It broke"]),
    ('fn f() { let text = "It broke"; bail!("{}", text); }', ["It broke"]),
    ('fn f() { let text = "It broke"; bail!("{text}"); }', ["It broke"]),
    ('const TEXT: &str = "It broke";\nfn f() { Err(TEXT.into()) }', ["It broke"]),
    ('struct A;\nimpl A {\n  const TEXT: &str = "It broke";\n  fn f() { bail!(Self::TEXT); }\n}', ["It broke"]),
    ('fn text() -> &str { "It broke" }\nfn f() { bail!(text()); }', ["It broke"]),
    ('fn f() { let text = if a { "It broke" } else { "It fell" }; bail!(text); }', ["It broke", "It fell"]),
    ('fn f() { let text = match a { 1 => "It broke", _ => "It fell" }; bail!(text); }', ["It broke", "It fell"]),
    ('fn f() { let mut text = "One thing"; text = "It broke"; bail!(text); }', ["It broke"]),
    ('fn f() { let text = "One thing"; { let text = "It fell"; } bail!(text); }', ["One thing"]),
    # A function knows nothing of a variable outside it.
    ('fn f() { let text = "It broke"; fn g() { bail!(text); } }', []),
    ('fn f() { if let Some(text) = a { bail!(text); } }', []),
])
def test_a_text_that_is_kept_somewhere(code, expected):
    assert sorted(map(str, texts(code))) == sorted(map(str, expected))


def test_a_function_that_hands_its_text_on():
    code = 'fn stop(text: &str) { error!("{}", text); }\nstruct A;\nimpl A {\n' \
           '  fn tell(&self, code: u32, text: &str) { bail!(text); }\n  fn g(&self) { self.tell(5, "It fell"); }\n}\n' \
           'fn f() { stop("It broke"); }'
    found = {one.text: one.call for one in read(code).messages if one.text}
    assert found == {"It broke": "stop", "It fell": "self.tell"}


TEXTS = 'pub const GONE: &str = "It broke";\npub fn stop(text: &str) { error!("{}", text); }\n'


@pytest.mark.parametrize("files, code", [
    ({"src/texts.rs": TEXTS}, "use crate::texts::GONE;\nfn f() { bail!(GONE); }"),
    ({"src/texts.rs": TEXTS}, "use crate::texts::{self, GONE as G};\nfn f() { bail!(G); }"),
    ({"src/texts.rs": TEXTS}, "use crate::texts;\nfn f() { bail!(texts::GONE); }"),
    ({"src/texts.rs": TEXTS}, "fn f() { bail!(crate::texts::GONE); }"),
    ({"src/texts/mod.rs": TEXTS}, "fn f() { bail!(\"{}\", crate::texts::GONE); }"),
    ({"src/lib.rs": "mod texts;\npub use texts::*;\n", "src/texts.rs": TEXTS},
     "use crate::GONE;\nfn f() { bail!(GONE); }"),
    ({"src/shop/texts.rs": TEXTS}, "use super::texts::GONE;\nfn f() { bail!(GONE); }"),
    ({"src/shop/texts.rs": TEXTS}, "fn f() { bail!(super::texts::GONE); }"),
    ({"src/shop/order/texts.rs": TEXTS}, "mod texts;\nuse self::texts::GONE;\nfn f() { bail!(GONE); }"),
])
def test_texts_in_other_files(tmp_path, files, code):
    result = project(tmp_path, {**files, "src/shop/order.rs": code + "\n"})
    [message] = [one for one in result.messages if one.path == "src/shop/order.rs"]
    assert (message.text, message.written_line) == ("It broke", 1)
    assert message.written_path == next(name for name, one in files.items() if one == TEXTS)


def test_a_function_and_an_error_in_other_files(tmp_path):
    result = project(tmp_path, {
        "src/texts.rs": TEXTS, "src/errors.rs": ERRORS,
        "src/a.rs": "use crate::{errors::OrderError, texts};\nfn f() { texts::stop(\"It fell\"); }\n"
                    "fn g() { Err(OrderError::Gone(5)) }\n",
    })
    told, made = [one for one in result.messages if one.path == "src/a.rs"]
    assert (told.text, told.call, told.goes_to) == ("It fell", "texts::stop", "log")
    assert (made.written_path, made.written_line) == ("src/errors.rs", 4)


def test_code_that_is_cut_off_is_read_as_far_as_it_goes():
    for end in ('fn g(', 'fn g() { a("x', 'fn g() { r#"x"', "fn g() { /* x"):
        result = read(f'fn f() {{ bail!("It broke"); }}\n{end}')
        assert result.partly_read and result.messages[0].text == "It broke", end


@pytest.mark.parametrize("code", [
    "fn f() {" + 'error!("it broke {}", a);' * 5_000 + "}",
    "fn f() {" + "error!(" * 10_000,
    'let a = r#"' * 20_000,
    'r##########"' * 20_000,
    "/* " * 20_000,
    '"\\' * 50_000,
    "vec![" * 3_000 + "]" * 3_000,
    "fn f() { select! {" + "a = b => c," * 10_000 + "} }",
    "select! { a => " * 3_000,
    '#[error("it broke")]\n' * 10_000 + "struct A;",
    "#[a]\n" * 10_000 + "fn f() {}",
    "fn f() { a" + ".map_err(|_| X::Y)" * 2_000 + "; }",
    "fn f() { let _ = a" + ".map(b)" * 3_000 + "; }",
    "fn f() { " + "match a() { Err(_) => " * 800 + "1" + "}" * 800 + "}",
    "fn f() { match a() { " + "Err(_) => {}," * 5_000 + "} }",
    'fn f() { bail!("' + "{}" * 20_000 + '", ' + "a," * 20_000 + "); }",
    'fn f() { bail!("' + "{a:{" * 10_000 + '"); }',
    "use " + "a::{" * 2_000 + "b" + "}" * 2_000 + ";",
    "error!(" + " " * 50_000 + "%a" + "\n" * 50_000 + ")",
    "fn f() { " + "let a = a;" * 10_000 + " bail!(a) }",
    "fn f() -> Result<()> { let _ = f(); }" * 5_000,
])
def test_code_that_is_made_to_be_slow(code):
    start = time.process_time()
    assert not read(code).problem
    assert time.process_time() - start < 8


FAILS = 'fn a() { panic!("error"); }'


@pytest.mark.parametrize("before", [
    "#[cfg_attr(test, inline)]", '#[cfg(feature = "test-util")]', '#[cfg(any(test, feature = "x"))]',
    "#[cfg(not(test))]", '#[doc = "a test"]', "struct S { a: u8, #[cfg(test)] b: u8 }",
    "enum E { A, #[cfg(test)] B }", "fn b(x: u8) { match x { #[cfg(test)] 1 => {} _ => {} } }",
    "mod b { #![cfg(test)] fn c() {} }",
])
def test_code_beside_a_test_is_no_test(before):
    assert [f.rule for f in read(f"{before}\n{FAILS}\n").findings] == ["vague-message"]


@pytest.mark.parametrize("code", [
    f"#[test]\n{FAILS}", f"#[test]\n// Why.\n#[should_panic]\n{FAILS}", f"#[tokio::test(flavor = \"x\")]\n{FAILS}",
    f"#[cfg(all(unix, test))]\n{FAILS}", f"mod b {{ #![cfg(test)]\n{FAILS}\n{FAILS} }}",
    'fn b(x: u8) { match x { #[cfg(test)] 1 => panic!("error"), _ => {} } }',
])
def test_what_only_a_test_runs_is_passed_over(code):
    assert not read(code + "\n").findings


@pytest.mark.parametrize("before", ['/* /* */ " */\n// " r####"', 'const A: &CStr = cr#"a " b"#;', "/* /* /* */ */ */"])
def test_what_looks_like_a_text_hides_no_code(before):
    found = read(f"{before}\n{FAILS}\n")
    assert [f.rule for f in found.findings] == ["vague-message"] and not found.partly_read


def test_code_that_is_cut_off_or_holds_too_much_is_said_to_be_read_in_part():
    assert read('fn b() {}\nconst A: &str = r#"a"; fn a() {}\n').partly_read
    assert read("fn a() {" + 'print!("a");' * 20_001 + "}").partly_read


def test_too_many_calls_to_look_at_are_named():
    assert read("fn a() {" + "let _ = h();\n" * 20_001 + "}").partly_read
