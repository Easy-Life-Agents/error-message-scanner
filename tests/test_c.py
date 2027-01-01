"""C: what reports an error, what is left unread, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source

GOOD = "Order 12 was not saved because the disk is full. Free some space."


def read(body, more=""):
    """Scans the lines of one function."""
    return scan_source("a.c", f"{more}\nint save(int id, int argc, char **argv)\n{{\n{body}\n}}\n".encode())


def rules(body, more=""):
    return [finding.rule for finding in read(body, more).findings]


def texts(body, more=""):
    return [message.text for message in read(body, more).messages]


def project(folder, files, **options):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True, **options)


@pytest.mark.parametrize("line, text, goes_to", [
    ('fprintf(stderr, "Order failed\\n");', "Order failed", "console"),
    ('fputs("Order failed\\n", stderr);', "Order failed", "console"),
    ('fwrite("Order failed\\n", 1, 13, stderr);', "Order failed", "console"),
    ('write(STDERR_FILENO, "Order failed\\n", 13);', "Order failed", "console"),
    ('perror("Order failed");', "Order failed", "console"),
    ('err(1, "Order failed");', "Order failed", "console"),
    ('errx(EXIT_FAILURE, "Order failed");', "Order failed", "console"),
    ('warnx("Order failed");', "Order failed", "console"),
    ('error(0, errno, "Order failed");', "Order failed", "console"),
    ('die(_("Order failed"));', "Order failed", "console"),
    ('syslog(LOG_ERR, "Order failed");', "Order failed", "log"),
    ('g_warning("Order failed");', "Order failed", "log"),
    ('pr_err("Order failed\\n");', "Order failed", "log"),
    ('printk(KERN_ERR "Order failed\\n");', "Order failed", "log"),
    ('dev_err(&device, "Order failed\\n");', "Order failed", "log"),
    ('av_log(context, AV_LOG_ERROR, "Order failed\\n");', "Order failed", "log"),
    ('serverLog(LL_WARNING, "Order failed");', "Order failed", "log"),
    ('RedisModule_Log(context, "warning", "Order failed");', "Order failed", "log"),
    ('elog(ERROR, "Order failed");', "Order failed", "log"),
    ('ereport(ERROR, (errmsg("Order failed")));', "Order failed", "log"),
    ('PyErr_SetString(PyExc_ValueError, "Order failed");', "Order failed", "caller"),
    ('luaL_error(L, "Order failed");', "Order failed", "caller"),
    ('g_set_error(error, domain, 1, "Order failed");', "Order failed", "caller"),
    ('php_error_docref(NULL, E_WARNING, "Order failed");', "Order failed", "caller"),
])
def test_what_reports_an_error(line, text, goes_to):
    found = read(line).messages
    assert [(" ".join(one.text.split()), one.goes_to) for one in found] == [(text, goes_to)]


@pytest.mark.parametrize("line", [
    'printf("Order saved\\n");', 'fprintf(stdout, "Order saved\\n");', 'fprintf(file, "Order saved\\n");',
    'syslog(LOG_INFO, "Order saved");', 'printk(KERN_INFO "Order saved\\n");', 'serverLog(LL_NOTICE, "Order saved");',
    'elog(DEBUG1, "Order saved");', 'ereport(NOTICE, (errmsg("Order saved")));', 'pr_info("Order saved\\n");',
    'fprintf(stderr, "%02x ", id);', 'fprintf(stderr, "%s: %d\\n", argv[0], id);', 'fputc(10, stderr);',
])
def test_what_is_no_error_message(line):
    assert read(line).messages == [] and read(line).findings == []


@pytest.mark.parametrize("line, missing", [
    ('fprintf(stderr, "Could not open %s: %s\\n", path, strerror(errno));', []),
    ('fprintf(stderr, "Could not open %s: %m\\n", path);', []),
    ('fprintf(stderr, "Could not open %s: error %d\\n", path, errno);', []),
    ('err(1, "Could not open %s", path);', []),
    ('warn("Could not open %s", path);', []),
    ('error(1, errno, "Could not open %s", path);', []),
])
def test_the_error_of_the_system_is_the_cause(line, missing):
    assert [one.status for one in read(line).messages] == ["good"]


def test_what_is_given_beside_the_text_is_not_the_item():
    (one,) = read('luaL_error(state, "Could not save");').messages
    assert "which item" in one.missing
    (one,) = read('luaL_error(state, "Could not save %s", name);').messages
    assert "which item" not in one.missing


# Results that nobody reads.


@pytest.mark.parametrize("line, found", [
    ("write(file, data, size);", ["suppressed-error"]),
    ("rename(from, to);", ["suppressed-error"]),
    ("if (id) chdir(folder);", ["suppressed-error"]),
    ("fwrite(data, 1, size, file);", ["suppressed-error"]),
    ("pthread_create(&thread, NULL, work, NULL);", ["suppressed-error"]),
    ("(void)write(file, data, size);", []),
    ("if (write(file, data, size) < 0) return -1;", []),
    ("done = write(file, data, size);", []),
    ("return rename(from, to);", []),
    ("close(file); unlink(path); fflush(stdout);", []),
    ("write(2, data, size);", []),
    ("fwrite(data, 1, size, stdout);", []),
    ("fwrite(data, 1, size, file); if (ferror(file)) return -1;", []),
    ("connect(id);", []),
    ("order->write(file, data, size);", []),
    ("chdir(folder); /* error-scan: ok it goes back to where it was */", []),
])
def test_a_result_nobody_reads(line, found):
    assert rules(line) == found


def test_a_function_of_the_program_with_the_name_of_one_of_the_system():
    assert rules("rename(from, to);", "void rename(char *from, char *to) { move(from, to); }") == []


def test_what_to_do_about_a_result():
    (one,) = read("rename(from, to);").findings
    assert "`rename` says only in its result that it failed" in one.problem and "strerror(errno)" in one.suggestion
    assert "/* error-scan: ok <your reason> */" in one.suggestion
    (one,) = read("pthread_create(&thread, NULL, work, NULL);").findings
    assert "strerror()` of that result" in one.suggestion


# A program that stops without a word.


@pytest.mark.parametrize("line, found", [
    ("if (argc < 2) exit(1);", ["no-message"]),
    ("if (!malloc(10)) { exit(EXIT_FAILURE); }", ["no-message"]),
    ("char *data = malloc(10);\nif (!data)\n\t/* no room */\n\t_exit(1);", ["no-message"]),
    ("file = open(path, 0);\nif (file < 0) { exit(2); }", ["no-message"]),
    ("if ((file = open(path, 0)) < 0) exit(2);", ["no-message"]),
    ("if (argc < 2) exit(0);", []),
    ("if (argc < 2) exit(status);", []),
    ("if (argc < 2) { usage(); exit(1); }", []),
    ("if (!read_settings(path)) exit(1);", []),
    ("done = read_settings(path);\nif (!done) exit(1);", []),
    ("if (failed) exit(1);", []),
    ("exit(1);", []),
])
def test_a_program_that_stops_without_a_word(line, found):
    assert rules(line) == found


def test_what_is_said_about_a_program_that_stops():
    (one,) = read("if (argc < 2) exit(1);").findings
    assert one.problem.startswith("The program stops here with code 1") and "`stderr`" in one.suggestion


# Where the text is written.

FAIL = "static void fail(int code, const char *format, ...)\n{\n  va_list all;\n  va_start(all, format);\n" \
       "  vfprintf(stderr, format, all);\n  exit(code);\n}\n"


@pytest.mark.parametrize("body, more", [
    ('fail(1, "Order failed");', FAIL),
    ('const char *text = "Order failed"; fputs(text, stderr);', ""),
    ("fputs(TEXT, stderr);", '#define TEXT "Order failed"'),
    ("fputs(text, stderr);", 'static const char *text = "Order failed";'),
    ("fprintf(stderr, \"%s\\n\", text);", 'static const char text[] = "Order failed";'),
    ('char text[90]; snprintf(text, sizeof(text), "Order failed"); fputs(text, stderr);', ""),
    ('char text[90]; strcpy(text, "Order failed"); fprintf(stderr, "%s: %s\\n", argv[0], text);', ""),
    ('char *text; asprintf(&text, "Order failed"); fputs(text, stderr);', ""),
    ('TELL("Order failed");', '#define TELL(text) fprintf(stderr, text)'),
    ('TELL("Order failed");', '#define TELL(text, ...) fprintf(stderr, "shop: " text "\\n", ##__VA_ARGS__)'),
    ('TELL("Order failed");', "#define TELL(...) \\\n  do { \\\n    die(__VA_ARGS__); \\\n  } while (0)"),
    ('TELL("Order failed");', FAIL + "#define TELL(text) fail(1, text)"),
    ('TELL("Order failed");', "#define TELL(text) fail(1, text)\n" + FAIL),
])
def test_a_text_written_in_another_place(body, more):
    assert "Order failed" in [" ".join((text or "").split()) for text in texts(body, more)]


@pytest.mark.parametrize("body, more", [
    ('TELL("Order failed");', "#define TELL(text) printf(text)"),
    ('TELL("Order failed");', "#define TELL(text) save(text)"),
    ('LOG_DEBUG("Order saved");', "#define LOG_DEBUG(text) fprintf(stderr, text)"),
    ('debug("Order saved");', "static void debug(const char *text) { fputs(text, stderr); }"),
    ('char text[90] = ""; fill(text); fputs(text, stderr);', ""),
])
def test_a_text_that_is_not_known_or_no_error(body, more):
    assert "Order failed" not in texts(body, more) and "Order saved" not in texts(body, more)


def test_texts_in_other_files(tmp_path):
    result = project(tmp_path, {
        "tell.h": '#define NOT_SAVED "Order failed"\n#define TELL(...) tell(1, __VA_ARGS__)\n'
                  "void tell(int code, const char *format, ...);\n",
        "tell.c": '#include "tell.h"\n' + FAIL.replace("static void fail", "void tell"),
        "a.c": '#include "tell.h"\nvoid save(void)\n{\n  fputs(NOT_SAVED, stderr);\n  TELL("Order lost");\n'
               '  tell(2, "Order gone");\n}\n',
    })
    found = {one.line: one for one in result.messages if one.path == "a.c"}
    assert {line: one.text for line, one in found.items()} == {4: "Order failed", 5: "Order lost", 6: "Order gone"}
    assert (found[4].written_path, found[4].written_line) == ("tell.h", 1)


def test_what_is_static_is_known_in_its_own_file_alone(tmp_path):
    result = project(tmp_path, {
        "a.c": "static void tell(const char *text) { fputs(text, stderr); }\n"
               "void a(void) { tell(\"Order failed\"); }\n",
        "b.c": "static void tell(const char *text) { puts(text); }\nvoid b(void) { tell(\"Order saved\"); }\n",
        "c.c": "void c(void) { tell(\"Order sent\"); }\n",
    })
    assert [one.text for one in result.messages if one.text] == ["Order failed"]


def test_c_and_cpp_use_each_other(tmp_path):
    result = project(tmp_path, {
        "tell.c": "void tell(const char *text) { fputs(text, stderr); }\n",
        "a.cpp": 'void save() { tell("Order failed"); }\n',
    })
    assert ("a.cpp", "C++", "Order failed") in [(one.path, one.language, one.text) for one in result.messages]


# Code its parser cannot read by itself.


@pytest.mark.parametrize("code", [
    'static void save(int a __unused, char *b) { die("Order failed"); }',
    '__dead void save(void) { die("Order failed"); }',
    'void save(void) { TAILQ_FOREACH(item, &list, next) { die("Order failed"); } }',
    'void save(void) { for_each_order(item, list) die("Order failed"); }',
    'void save(void) {\n  list_for_each_entry(item, list, next) {\n    die("Order failed");\n  }\n}',
    'void save(void) {\n#ifdef FAST\n  if (a) {\n#else\n  if (b) {\n#endif\n    die("Order failed");\n  }\n}',
    'void save(a, b) int a; char *b; { die("Order failed"); }',
    '#ifdef __cplusplus\nextern "C" {\n#endif\nvoid save(void) { die("Order failed"); }\n#ifdef __cplusplus\n}\n#endif',
])
def test_code_with_macros(code):
    found = scan_source("a.c", code.encode())
    assert [(one.text, one.function) for one in found.messages] == [("Order failed", "save")]


def test_code_that_was_left_out_is_said():
    code = b'void save(void) {\n#ifdef FAST\n  if (a) {\n#else\n  if (b) {\n#endif\n    die("Order failed");\n  }\n}\n'
    assert scan_source("a.c", code).partly_read
    (one,) = scan_source("a.c", code).messages
    assert (one.line, one.source) == (7, 'die("Order failed")')


def test_no_part_of_an_if_is_left_out_that_cuts_nothing():
    code = b'void f(void) {\n  int a b c;\n#ifdef FAST\n  int a b;\n  die("Order failed");\n#else\n' \
           b'  die("Order lost");\n#endif\n}\n'
    assert [one.text for one in scan_source("a.c", code).messages] == ["Order failed", "Order lost"]


def test_a_broken_file_is_read_as_far_as_it_goes():
    result = scan_source("a.c", b'void f(void) { die("Order failed"); }\nvoid g( { ] = ;\n')
    assert result.partly_read and [one.text for one in result.messages] == ["Order failed"]


def test_a_good_message():
    assert [one.status for one in read(f'fprintf(stderr, "{GOOD}\\n");').messages] == ["good"]


@pytest.mark.parametrize("code", [
    "#define A(x) " + "f(x); " * 600 + "\n" + "#define B(x) die(x)\n" * 5_000,
    "".join(f"#define A{n}(x) A{n + 1}(x)\n" for n in range(8_000)),
    "#define A(" + "a," * 40_000 + "b) die(a)\n",
    "#if A\n" * 20_000 + "void f( {\n" + "#endif\n" * 20_000,
    "#if A\nvoid f( {\n#else\nvoid g( {\n#endif\n" * 4_000,
    "void f(void) {" + "if (argc) exit(1);\n" * 15_000 + "}",
    "void f(void) {" + "write(a, b, c);\n" * 15_000 + "}",
    "void f(void) {" + 'snprintf(a, 1, "x %s", a); fputs(a, stderr);\n' * 5_000 + "}",
    "void f(void) { if (" + "(" * 5_000 + "a" + ")" * 5_000 + ") exit(1); }",
    "__a" * 100_000,
    "for_each" * 50_000,
    'void f(void) { fprintf(stderr, "' + "%" * 200_000 + '", a, b); }',
])
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.c", code.encode())
    assert time.process_time() - begun < 15


def test_code_inside_a_macro_is_not_lost_without_a_word():
    for code in (b"void f(void) {\n  RUN_IT( if (!malloc(3)) { exit(1); } )\n}\n", b"RUN_IT(x; exit(1))\nint a;\n"):
        found = scan_source("a.c", code)
        assert found.findings or found.partly_read, code
