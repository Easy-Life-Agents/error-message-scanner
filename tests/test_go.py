"""Go: what reports an error, errors that are looked at and left, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.cli import main
from error_message_scanner.scan import scan, scan_source


def read(body, more="", name="shop.go", top=""):
    """Scans the lines of one method."""
    code = f"{top}package shop\n{more}\nfunc (s *Shop) save(id int) (data []byte, err error) {{\n{body}\n}}\n"
    return scan_source(name, code.encode())


def rules(body, more="", **others):
    return [finding.rule for finding in read(body, more, **others).findings]


def texts(body, more=""):
    return [message.text for message in read(body, more).messages]


def project(folder, files, **options):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True, **options)


@pytest.mark.parametrize("line, goes_to", [
    ('return nil, errors.New("order failed")', "caller"),
    ('return nil, fmt.Errorf("order failed")', "caller"),
    ("return nil, fmt.Errorf(`order failed`)", "caller"),
    ('return nil, errors.Wrap(err, "order failed")', "caller"),
    ('return nil, status.Errorf(codes.Internal, "order failed")', "caller"),
    ('return nil, &OrderError{ID: 1, Msg: "order failed"}', "caller"),
    ('panic("order failed")', "caller"),
    ('log.Printf("order failed")', "log"),
    ('slog.Error("order failed", "err", err)', "log"),
    ('logrus.WithError(err).Error("order failed")', "log"),
    ('s.logger.Error("order failed", zap.Error(err))', "log"),
    ('log.Error().Err(err).Msg("order failed")', "log"),
    ('klog.ErrorS(err, "order failed")', "log"),
    ('level.Error(logger).Log("msg", "order failed")', "log"),
    ('fmt.Fprintln(os.Stderr, "order failed")', "console"),
    ('fmt.Fprintf(cmd.ErrOrStderr(), "order failed\\n")', "console"),
    ('if err != nil { fmt.Println("order failed") }', "console"),
    ('http.Error(w, "order failed", http.StatusBadRequest)', "screen"),
    ('c.JSON(http.StatusBadRequest, gin.H{"error": "order failed"})', "screen"),
])
def test_what_reports_an_error(line, goes_to):
    assert [(one.text.strip(), one.goes_to) for one in read(line).messages] == [("order failed", goes_to)]


@pytest.mark.parametrize("line", [
    'log.Println("order saved")', 'fmt.Println("order failed")', 'fmt.Fprintf(w, "order failed")',
    'fmt.Fprintln(os.Stderr, "order 12 is done")', 'c.JSON(200, gin.H{"error": "order failed"})',
    'logger.Info("order failed")', 't.Fatalf("order failed")', 'println("saving the order")',
])
def test_what_is_no_error_message(line):
    assert read(line).messages == [] and read(line).findings == []


def test_what_is_said_before_a_program_stops():
    assert texts('fmt.Fprintln(os.Stderr, "give the name of an order"); os.Exit(1)') == ["give the name of an order"]


@pytest.mark.parametrize("line", [
    'if err != nil { return nil, fmt.Errorf("could not save order %d: %w", id, err) }',
    'if err != nil { log.Printf("could not save order %d: %v", id, err) }',
])
def test_the_error_is_the_cause_and_not_the_item(line):
    assert [one.status for one in read(line).messages] == ["good"] and rules(line) == []


def test_an_error_alone_does_not_name_the_item():
    message = read('if err != nil { return nil, fmt.Errorf("could not save: %w", err) }').messages[0]
    assert "which item" in message.missing and "the cause" not in message.missing


@pytest.mark.parametrize("body", [
    "if err != nil { }",
    "if err != nil { return nil, nil }",
    "if _, err := s.find(id); err != nil { return nil, nil }",
    "if err != nil || id < 1 { return nil, nil }",
    "if err == nil { s.done() } else { s.count++ }",
    "switch { case err != nil: s.count++ }",
    "if r := recover(); r != nil { }",
    "for { if err != nil { continue } }",
    "if err != nil { s.count++ }; err = g(); return nil, err",
    "go func() { if err := f(); err != nil { return } }()",
])
def test_an_error_that_is_seen_and_left(body):
    assert rules(body) == ["silent-catch"]


@pytest.mark.parametrize("body", [
    "if err != nil { return nil, err }",
    "if err != nil { return nil, ErrGone }",
    "if err != nil { return nil, gone(id) }",
    'if err != nil { return []byte("there is no order here"), nil }',
    "if err != nil { s.count++; return }",
    "if err != nil { s.count++ }; return nil, err",
    "if err != nil { s.errs <- err; return nil, nil }",
    "if s.err != nil { return nil, nil }",
    'if err != nil { found = append(found, Problem{Text: "no order here"}) }',
    "if c.Stderr != nil { return nil, nil }",
    "if _, err := os.Stat(path); err != nil { return nil, nil }",
    "defer func() { if err != nil { s.rollback(); return }; err = s.commit() }()",
    "defer func() { if err != nil { s.rollback() } }()",
    "wait(func() bool { _, err := s.find(id); if err != nil { return false }; return true })",
    "if err := root.Execute(); err != nil { os.Exit(1) }",
    "if err != nil { // error-scan: ok an order may be gone\nreturn nil, nil }",
])
def test_an_error_that_is_told_or_kept(body):
    assert rules(body) == []


def test_a_program_that_stops_without_a_word():
    assert rules("if err := s.load(); err != nil { os.Exit(2) }") == ["no-message"]


def test_a_question_that_is_answered_with_yes_or_no():
    code = "func isOrder(t string) bool { _, err := read(t); if err != nil { return false }; return true }"
    assert rules("return nil, nil", code) == []


@pytest.mark.parametrize("body", [
    'if err != nil { return nil, fmt.Errorf("order %d cannot be read", id) }',
    'if err != nil { panic("order cannot be read from the file") }',
    'if err != nil { return nil, answer{400, errors.New("order cannot be read from the file")} }',
])
def test_a_cause_that_is_lost(body):
    assert rules(body).count("lost-cause") == 1


@pytest.mark.parametrize("body", [
    'if errors.Is(err, sql.ErrNoRows) { return nil, fmt.Errorf("order %d is not there", id) }',
    'if err != nil { if errors.Is(err, sql.ErrNoRows) { return nil, fmt.Errorf("order %d is not there", id) }; '
    "return nil, err }",
    'if _, err := strconv.Atoi(text); err != nil { return nil, fmt.Errorf("%q must be a number", text) }',
])
def test_a_cause_that_the_code_has_settled(body):
    assert "lost-cause" not in rules(body)


MORE = """
func (s *Shop) load() error { return nil }
func (s *Shop) both() (int, error) { return 1, nil }
func plain() (int, bool) { return 1, true }
"""


@pytest.mark.parametrize("body, said", [
    ("recover()", "panic"),
    ('data, _ := os.ReadFile("a")', "`_`"),
    ("json.Unmarshal(data, &x)", "nothing looks at it"),
    ("s.load()", "nothing looks at it"),
    ("n, _ := s.both()", "`_`"),
])
def test_an_error_nobody_reads(body, said):
    found = read(body, MORE).findings
    assert [one.rule for one in found] == ["suppressed-error"] and said in found[0].problem


@pytest.mark.parametrize("body", [
    "_ = json.Unmarshal(data, &x)", "n, _ := plain()", "other.load()", "io.Copy(io.Discard, r)", "_ = s.load()",
])
def test_an_error_that_is_left_on_purpose(body):
    assert rules(body, MORE) == []


def test_an_empty_value_in_a_test():
    assert rules('data, _ := os.ReadFile("a")', name="shop_test.go") == []


@pytest.mark.parametrize("body", [
    'if err == nil { t.Errorf("no error came") } else { check(t, output) }',
    "if want.saveErr != nil { check(t, output) }",
])
def test_a_test_that_wants_an_error(body):
    assert rules(body, name="shop_test.go") == []


def test_an_error_kept_under_a_name():
    found = read('return nil, fmt.Errorf("%w: %d", ErrGone, id)', 'var ErrGone = errors.New("the order is gone")')
    assert [(one.status, one.text) for one in found.messages] == [
        ("not-judged", "the order is gone"), ("good", "the order is gone"),
    ]
    assert found.findings == []


@pytest.mark.parametrize("body, more", [
    ('msg := "order failed"; return nil, errors.New(msg)', ""),
    ("return nil, errors.New(text)", 'const text = "order failed"'),
    ("return nil, errors.New(text)", 'const (\n\tother = "x"\n\ttext = "order failed"\n)'),
    ('die("order failed")', "func die(m string) { fmt.Fprintln(os.Stderr, m); os.Exit(1) }"),
    ('s.die("order failed")', "func (s *Shop) die(m string) { log.Fatal(m) }"),
    ('return nil, fmt.Errorf("%s", "order failed")', ""),
])
def test_a_text_written_in_another_place(body, more):
    assert texts(body, more) == ["order failed"]


def test_what_is_put_in_a_text_by_a_function_that_hands_it_on():
    more = "func fail(format string, args ...any) { log.Errorf(format, args...) }"
    found = read('fail("cannot save order %d", id)', more).messages
    assert [(one.text, one.status) for one in found] == [("cannot save order %d", "good")]


def test_the_text_of_an_error_type():
    more = 'func (e *Gone) Error() string { if e == nil { return "" }; return fmt.Sprintf("order %d is gone", e.ID) }'
    assert texts("return nil, nil", more) == ["order %d is gone"] and rules("return nil, nil", more) == []


def test_texts_in_other_files(tmp_path):
    result = project(tmp_path, {
        "go.mod": "module example.com/shop\n",
        "orders/save.go": 'package orders\nimport "example.com/shop/texts"\n'
                          "func save() error { return errors.New(Lost) }\n"
                          "func load() error { return errors.New(texts.Gone) }\n"
                          'func (s *Shop) stop() { s.die("order stopped") }\n'
                          'func wrong() { texts.Die("order wrong") }\n',
        "orders/texts.go": 'package orders\nconst Lost = "order lost"\ntype Shop struct{}\n',
        "orders/die.go": "package orders\nfunc (s *Shop) die(m string) { log.Fatal(m) }\n",
        "texts/texts.go": 'package texts\nconst Gone = "order gone"\nfunc Die(m string) { log.Fatal(m) }\n',
        "other/texts.go": 'package other\nconst Lost = "not this one"\n',
    })
    found = {(one.path, one.text) for one in result.messages}
    assert found == {("orders/save.go", one) for one in ("order lost", "order gone", "order stopped", "order wrong")}


def test_a_library_is_not_taken_for_a_folder_of_the_same_name(tmp_path):
    result = project(tmp_path, {
        "a.go": 'package a\nimport "texts"\nfunc f() { texts.Die("order wrong") }\n',
        "texts/texts.go": "package texts\nfunc Die(m string) { log.Fatal(m) }\n",
    })
    assert result.messages == []


def test_the_function_is_named():
    found = read('return nil, errors.New("order failed")').findings[0]
    assert found.function == "save"


def test_code_that_a_program_wrote():
    top = "// Code generated by mock. DO NOT EDIT.\n\n"
    found = read('if err != nil { return nil, nil }; panic("order failed")', top=top)
    assert found.findings == []
    assert [(one.text, one.status) for one in found.messages] == [("order failed", "not-judged")]


@pytest.mark.parametrize("more", [
    'func Map[T any, K comparable](in []T) error { return errors.New("order failed") }',
    'func (l *List[T]) add() error { return errors.New("order failed") }',
    'func f() { select { case <-done: default: panic("order failed") } }',
    '//go:build linux\n\nfunc f() { switch x := y.(type) { case error: panic("order failed") } }',
    'var f = func() error { return errors.New("order failed") }',
])
def test_every_kind_of_code(more):
    found = scan_source("a.go", f"package shop\n{more}\n".encode())
    assert [one.text for one in found.messages] == ["order failed"] and not found.partly_read


def test_a_broken_file_is_read_as_far_as_it_goes():
    found = scan_source("a.go", b'package a\nfunc f() { x := ( }\nfunc g() { panic("order failed") }\n')
    assert found.partly_read and [one.text for one in found.messages] == ["order failed"]


@pytest.mark.parametrize("code", [
    "func f() {" + "if err != nil { " * 3000 + "}" * 3001,
    "func f() {" + "if err != nil { return }\n" * 20_000 + "}",
    "func f() {" + "defer func() { if err != nil { return }; " * 1500 + "}()" * 1500 + "}",
    "func f() error { return errors.New(" + '"a" + ' * 20_000 + '"b") }',
    "".join(f"func (s *S) m{i}() error {{ s.m{i + 1}(); return nil }}\n" for i in range(10_000)),
    "func f() {" + "a.b(" * 5000 + ")" * 5000 + "}",
    "func f() {" + 'fmt.Fprintln(os.Stderr, "the order")\n' * 20_000 + "}",
    "var (" + "".join(f'Err{i} = errors.New("order {i}")\n' for i in range(20_000)) + ")",
    "if err != nil && " * 20_000,
    "// Code generated " * 50_000,
], ids=range(10))
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.go", f"package a\n{code}\n".encode())
    assert time.process_time() - begun < 15


LINE = "// Code generated by hand. DO NOT EDIT."


@pytest.mark.parametrize("code, by_program", [
    (f"{LINE}\npackage a\n", True),
    (f"//go:build linux\n\n/* A\n licence */\n\n{LINE}\r\n\npackage a\n", True),
    (f"package a\nvar x = `\n{LINE}\n`\n", False),
    (f"/*\n{LINE}\n*/\npackage a\n", False),
    (f"package a\n{LINE}\n", False),
])
def test_only_a_comment_above_the_code_says_that_a_program_wrote_it(tmp_path, capsys, code, by_program):
    (tmp_path / "a.go").write_text(code + "func f() { defer func() { recover() }() }\n")
    found = scan(tmp_path)
    assert found.by_program == (["a.go"] if by_program else []) and bool(found.findings) is not by_program
    main([str(tmp_path)])
    assert ("Not judged: 1 file that a program wrote" in capsys.readouterr().out) is by_program


@pytest.mark.parametrize("line", ["h()", "v, _ := h2()"])
def test_too_many_calls_to_look_at_are_named(line):
    many = f"{line}\n" * 20_001
    assert scan_source("a.go", f"package a\nfunc f() {{\n{many}}}\n".encode()).partly_read
