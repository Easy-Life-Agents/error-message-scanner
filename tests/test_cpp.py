"""C++: what catches, throws, reports and shows an error, and where its text is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source

GOOD = "Order 12 was not saved because the disk is full. Free some space."


def read(body, more=""):
    """Scans the lines of one function."""
    return scan_source("a.cpp", f"{more}\nvoid save(int id) {{\n{body}\n}}\n".encode())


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


@pytest.mark.parametrize("body, found", [
    ("try { go(); } catch (const std::exception& e) { }", ["silent-catch"]),
    ("try { go(); } catch (...) { }", ["silent-catch"]),
    ("try { go(); } catch (...) { done = false; }", ["silent-catch"]),
    ("try { go(); } catch (const std::exception& e) { (void)e; }", ["silent-catch"]),
    ("try { go(); } catch (const std::exception& e) { Q_UNUSED(e); }", ["silent-catch"]),
    ("try { go(); } catch (const std::out_of_range&) { continue; }", ["silent-catch"]),
    ("try { go(); } catch (const std::out_of_range&) { id = 0; }", []),
    ("try { go(); } catch (...) { throw; }", []),
    ("try { go(); } catch (...) { failure = std::current_exception(); }", []),
    ("try { go(); } catch (...) { std::terminate(); }", []),
    ("try { go(); } catch (...) { handleException(nullptr); }", []),
    ("try { go(); } catch (...) { status = Status::Failure; }", []),
    ("try { go(); } catch (...) { setStatus(SC_STATUS_FAILURE); }", []),
    ("try { go(); } catch (const std::exception& e) { told = e.what(); }", []),
    ("try { go(); } catch (const boost::thread_interrupted&) { }", []),
    ("try { go(); } catch (...) { // error-scan: ok the cache is optional\n }", []),
])
def test_an_error_that_is_hidden(body, found):
    assert rules(body) == found


def test_a_function_that_is_one_try():
    code = b"void save() try { go(); } catch (...) { }\n"
    assert [f.rule for f in scan_source("a.cpp", code).findings] == ["silent-catch"]


@pytest.mark.parametrize("thrown, found", [
    (f'throw SaveError("{GOOD}");', ["lost-cause"]),
    (f'throw SaveError("{GOOD}" + std::string(e.what()));', []),
    (f'std::throw_with_nested(SaveError("{GOOD}"));', []),
    (f'BOOST_THROW_EXCEPTION(SaveError("{GOOD}"));', ["lost-cause"]),
])
def test_the_cause_of_an_error_is_kept(thrown, found):
    assert rules(f"try {{ go(); }} catch (const std::exception& e) {{ {thrown} }}") == found


def test_what_to_do_about_a_lost_cause():
    one, = read(f'try {{ go(); }} catch (...) {{ throw SaveError("{GOOD}"); }}').findings
    assert "catch (const std::exception& e)" in one.suggestion and "std::throw_with_nested" in one.suggestion


def test_an_error_thrown_again_by_its_name_is_a_copy():
    one, = read("try { go(); } catch (const std::exception& e) { clean(); throw e; }").findings
    assert (one.rule, one.severity) == ("lost-cause", "medium")
    assert "copy" in one.problem and "`throw;`" in one.suggestion


@pytest.mark.parametrize("line, text", [
    ('throw std::runtime_error("Failed");', "Failed"),
    ('throw std::runtime_error{"Failed"};', "Failed"),
    ('throw new SaveError("Failed");', "Failed"),
    ('throw std::runtime_error("Order " + std::to_string(id) + " failed");', "Order {std::to_string(id)} failed"),
    ('throw std::runtime_error("The order " "failed");', "The order failed"),
    ('throw std::runtime_error(R"(The "big" order failed)");', 'The "big" order failed'),
    (r'throw std::runtime_error("The \"big\" order failed");', 'The "big" order failed'),
    ('throw std::system_error(errno, std::generic_category(), "open failed");', "open failed"),
    ('throw parse_error::create(101, "unexpected end", nullptr);', "unexpected end"),
    ('throw SaveError(fmt::format("Order {} failed", id));', "Order {} failed"),
    ('throw SaveError(absl::StrCat("Order ", id, " failed"));', "Order {id} failed"),
    ('throw SaveError((boost::format("Order %1% failed") % id).str());', "Order %1% failed"),
    ('throw "It failed";', "It failed"),
    ('std::cerr << "Order " << id << " failed" << std::endl;', "Order {id} failed"),
    ('std::cerr << "Order failed: "; std::cerr << reason << std::endl;', "Order failed:  {reason}"),
    ('std::cerr << "Cannot open " << path.c_str() << std::endl;', "Cannot open {path}"),
    ('LOG(ERROR) << "Order failed";', "Order failed"),
    ('qCritical() << "Order" << id << "failed";', "Order {id} failed"),
    ('BOOST_LOG_TRIVIAL(error) << "Order failed";', "Order failed"),
    ('fprintf(stderr, "Order %d failed\\n", id);', "Order %d failed"),
    ('fputs("Order failed", stderr);', "Order failed"),
    ('std::println(stderr, "Order {} failed", id);', "Order {} failed"),
    ('spdlog::error("Order {} failed", id);', "Order {} failed"),
    ('logger_->error("Order {} failed", id);', "Order {} failed"),
    ('SPDLOG_LOGGER_ERROR(logger, "Order {} failed", id);', "Order {} failed"),
    ('syslog(LOG_ERR, "Order %d failed", id);', "Order %d failed"),
    ('perror("open orders");', "open orders"),
    ('return absl::InternalError("Order failed");', "Order failed"),
    ('return Status::Corruption("Order failed");', "Order failed"),
    ('return util::Error{_("Order failed")};', "Order failed"),
    ('return std::unexpected("Order failed");', "Order failed"),
    ('QMessageBox::critical(this, tr("Orders"), tr("Order %1 failed").arg(id));', "Order %1 failed"),
    ('MessageBoxW(window, L"Order failed", L"Orders", MB_OK | MB_ICONERROR);', "Order failed"),
    ('std::ostringstream told; told << "Order " << id << " failed"; throw SaveError(told.str());', "Order {id} failed"),
])
def test_the_text_of_a_message(line, text):
    shown = [" ".join((one or "").split()) for one in texts(line)]
    assert shown == [" ".join(text.split())]


@pytest.mark.parametrize("line", [
    'std::cout << "Order failed";', 'printf("Order failed");', 'LOG(INFO) << "Order failed";', "int a = 1 << 2;",
    'file << "Order failed";', 'MessageBoxW(window, L"Saved", L"Orders", MB_OK);', 'syslog(LOG_INFO, "Order failed");',
    'BOOST_CHECK_THROW(go(), SaveError);', "fprintf(file, \"Order failed\");",
])
def test_what_is_no_error_message(line):
    assert texts(line) == []


def test_how_bad_it_is_said_to_be():
    lines = ('LOG(ERROR) << "a b";', 'LOG(WARNING) << "a b";', 'qCritical() << "a b";', 'spdlog::warn("a b");')
    assert [read(line).messages[0].level for line in lines] == ["error", "warning", "critical", "warning"]


def test_a_title_is_not_taken_for_the_message():
    assert texts('MessageBoxW(window, told.c_str(), L"Notepad failure", MB_ICONERROR);') == [None]


def test_a_stream_written_to_twice_is_not_shown_by_half():
    body = 'std::ostringstream told; told << "Order "; if (id) told << "failed"; throw SaveError(told.str());'
    assert texts(body) == [None]


def test_an_error_without_a_text():
    assert rules("throw std::runtime_error();") == ["no-message"]
    assert rules("throw OrderNotFound();") == []


def test_the_text_of_an_error_class():
    given = 'struct SaveError : std::runtime_error { SaveError() : std::runtime_error("Save failed") {} };'
    told = 'class SaveError : public std::exception { const char* what() const noexcept override { return "No"; } };'
    for more, text in ((given, "Save failed"), (told, "No")):
        first, second = read("throw SaveError();", more).messages
        assert first.text == text and second.text is None and second.written_line == 1


def test_a_field_with_the_name_of_an_error_is_no_text_of_one():
    assert scan_source("a.cpp", b'struct A { A() : lastError("none yet") {} std::string lastError; };').messages == []


@pytest.mark.parametrize("before, line", [
    ('#define BAD "Order failed"', "throw SaveError(BAD);"),
    ('static const std::string kBad = "Order failed";', "throw SaveError(kBad);"),
    ('namespace texts { constexpr char kBad[] = "Order failed"; }', "throw SaveError(texts::kBad);"),
    ('namespace texts { constexpr std::string_view kBad{"Order failed"}; }', "throw SaveError(texts::kBad);"),
    ('struct Texts { static constexpr const char* kBad = "Order failed"; };', "throw SaveError(Texts::kBad);"),
    ('std::string bad() { return "Order failed"; }', "throw SaveError(bad());"),
    ("void fail(const std::string& text, int code = 0) { throw SaveError(text); }", 'fail("Order failed");'),
    ("void fail(const char* text, ...) { fprintf(stderr, text); }", 'fail("Order failed", id, 2);'),
    ("", 'std::string bad = "Order failed"; throw SaveError(bad);'),
    ("", 'const char* bad = id ? "Order failed" : nullptr; throw SaveError(bad);'),
])
def test_a_text_kept_in_another_place_of_the_file(before, line):
    assert "Order failed" in texts(line, before)


def test_a_variable_that_a_function_can_change():
    found = read('std::string bad = "Order failed"; describe(id, bad); throw SaveError(bad);').messages
    assert [one.text for one in found] == ["Order failed", None]


HEADER = """#pragma once
namespace shop {
inline constexpr const char* kBad = "Order failed";
std::string why(int code);
class Orders : public Base {
 public:
  void save(int id);
 private:
  void fail(const std::string& message);
};
namespace log { void oops(const char* message); }
}
"""
SOURCE = """#include "orders.h"
namespace shop {
std::string why(int code) { return "The disk is full"; }
void Orders::fail(const std::string& message) { throw SaveError(message); }
namespace log { void oops(const char* message) { std::cerr << message << std::endl; } }
}
"""


@pytest.mark.parametrize("line, text", [
    ("throw SaveError(kBad);", "Order failed"),
    ("throw SaveError(shop::kBad);", "Order failed"),
    ("throw SaveError(why(id));", "The disk is full"),
    ('fail("It broke here");', "It broke here"),
    ('this->fail("It broke here");', "It broke here"),
    ('log::oops("It broke here");', "It broke here"),
    ('shop::log::oops("It broke here");', "It broke here"),
])
def test_a_text_that_goes_through_other_files(tmp_path, line, text):
    save = f"#include \"orders.h\"\nnamespace shop {{\nvoid Orders::save(int id) {{ {line} }}\n}}\n"
    found = project(tmp_path, {"orders.h": HEADER, "orders.cpp": SOURCE, "save.cpp": save})
    assert [one.text for one in found.messages if one.path == "save.cpp"] == [text]


@pytest.mark.parametrize("brought", ["using namespace shop;", "using shop::kBad;", "namespace s = shop;"])
def test_a_name_that_is_brought_in(tmp_path, brought):
    name = "s::kBad" if "s =" in brought else "kBad"
    main = f"#include \"orders.h\"\n{brought}\nint main() {{ throw SaveError({name}); }}\n"
    found = project(tmp_path, {"orders.h": HEADER, "main.cpp": main})
    assert [one.text for one in found.messages if one.path == "main.cpp"] == ["Order failed"]


def test_two_classes_of_one_name_are_not_mixed(tmp_path):
    body = "class Orders {{ void fail(const char* m) {{ {} }} void go(); }};\n"
    found = project(tmp_path, {
        "linux.cpp": body.format("std::cerr << m;"), "windows.cpp": body.format("throw SaveError(m);"),
        "go.cpp": 'void Orders::go() { fail("It broke here"); }\n',
    })
    assert not [one for one in found.messages if one.path == "go.cpp" and one.status == "problem"]


def test_a_name_in_another_namespace_is_not_meant(tmp_path):
    found = project(tmp_path, {
        "a.cpp": 'namespace other { const char* kBad = "Order failed"; }\n',
        "b.cpp": "namespace shop { void go() { throw SaveError(kBad); } }\n",
    })
    assert [one.text for one in found.messages] == [None]


@pytest.mark.parametrize("body, found", [
    ("std::error_code ec; fs::remove(path, ec);", ["suppressed-error"]),
    ("std::error_code ec; fs::remove(path, ec); fs::create_directory(path, ec);", ["suppressed-error"] * 2),
    ("std::error_code ec; fs::remove(path, ec); if (ec) warn();", []),
    ("std::error_code ec; fs::remove(path, ec); tell(ec);", []),
    ("std::error_code ec; if (!fs::remove(path, ec)) warn();", []),
    ("std::error_code ec; auto told = [&] { return ec.message(); }; fs::remove(path, ec);", []),
    ("fs::remove(path, ec);", []),
])
def test_an_error_code_that_nobody_reads(body, found):
    assert rules(body) == found


def test_the_text_of_an_error_shown_to_a_person():
    body = 'try { go(); } catch (const std::exception& e) { QMessageBox::critical(this, tr("Orders"), e.what()); }'
    assert rules(body) == ["raw-error-on-screen"]


def test_a_better_message_holds_the_text_of_the_error():
    code = b"void saveOrder(int order_id) { try { go(); } catch (const std::exception& e) { } }"
    one, = scan_source("a.cpp", code).findings
    assert one.suggested_message == "Could not save the order {order_id}: {e.what()}."


# Macros, whose meaning only a compiler knows.


def test_code_with_macros_is_read_and_shown_as_it_is_written():
    code = """class MY_EXPORT Orders : public QObject {
  Q_OBJECT
 public Q_SLOTS:
  MY_INLINE void save(int id) MY_NOEXCEPT(true) {
    throw SaveError("Order failed"); }
 Q_SIGNALS:
  void saved();
};
"""
    result = scan_source("a.cpp", code.encode())
    one, = result.messages
    assert not result.partly_read
    assert (one.function, one.line, one.source) == ("save", 5, 'throw SaveError("Order failed");')


def test_a_catch_with_a_macro_that_was_passed_over_is_not_called_silent():
    code = "void f() { try { go(); } catch (...) { MY_TELL(a b) int x; } }\n"
    assert scan_source("a.cpp", code.encode()).findings == []


def test_a_file_that_is_read_in_part_says_so():
    result = scan_source("a.cpp", b'void f() { throw SaveError("Order failed"); }\nvoid g( { ] = ;\n')
    assert result.partly_read and [one.text for one in result.messages] == ["Order failed"]


# A header is C or C++.


@pytest.mark.parametrize("files, found, unread", [
    ({"a.h": "void f();\n"}, {"C": 1}, {}),
    ({"a.h": "/* Saves\n   using the disk. */\nvoid f();\n"}, {"C": 1}, {}),
    ({"a.h": "void f();\n", "b.c": "int a;\n"}, {"C": 2}, {}),
    ({"a.h": "void f();\n", "b.cpp": "int a;\n"}, {"C++": 2}, {}),
    ({"a.h": "void f();\n", "b.c": "int a;\n", "c.cpp": "int b;\n"}, {"C": 2, "C++": 1}, {}),
    ({"a/a.h": "void f();\n", "a/b.cpp": "int a;\n", "c/c.c": "int b;\n"}, {"C": 1, "C++": 2}, {}),
    ({"include/a.h": "void f();\n", "src/b.cpp": "int a;\n"}, {"C++": 2}, {}),
    ({"a.h": "namespace a {\nvoid f();\n}\n", "b.c": "int a;\n"}, {"C": 1, "C++": 1}, {}),
    ({"a.h": "#include <string>\nvoid f(std::string a);\n"}, {"C++": 1}, {}),
    ({"a.h": "#import <Foundation/Foundation.h>\n", "b.cpp": "int a;\n"}, {"C++": 1, "Objective-C": 1}, {}),
])
def test_a_header(tmp_path, files, found, unread):
    result = project(tmp_path, files)
    assert dict(result.languages) == found and result.unchecked == unread


def test_a_header_named_by_itself(tmp_path):
    (tmp_path / "a.h").write_text('class A { void f() { throw SaveError("Order failed"); } };\n')
    assert [one.text for one in scan(tmp_path / "a.h", all_messages=True).messages] == ["Order failed"]
    (tmp_path / "b.h").write_text("void f(void);\n")
    assert list(scan(tmp_path / "b.h").languages) == ["C"]


def test_headers_are_left_out_with_their_language(tmp_path):
    (tmp_path / "a.h").write_text("void f();\n")
    (tmp_path / "b.cpp").write_text("int a;\n")
    (tmp_path / "c.py").write_text("a = 1\n")
    assert scan(tmp_path, languages=["Python"]).left_out == {"C++": 2}


@pytest.mark.parametrize("code", [
    "void f() { std::cerr" + ' << "a"' * 20_000 + "; }",
    "void f() {" + 'std::cerr << "a b";\n' * 20_000 + "}",
    "void f() {" + "std::error_code ec; fs::remove(p, ec);\n" * 8_000 + "}",
    "namespace a {" * 3_000 + "int x;" + "}" * 3_000,
    "".join(f"void A{n}::f{n}(int a) {{ fail(a); }}\n" for n in range(8_000)),
    "template <" * 5_000 + "class A" + ">" * 5_000 + "void f() {}",
    "void f() {" + "MACRO_A(x) MACRO_B\n" * 20_000 + "}",
    "class A " * 20_000,
    'std::string a = "b' + "\\" * 50_000,
    "#define A " + '"a" ' * 50_000,
    "void f() { a" + "<b" * 100_000,
])
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.cpp", code.encode())
    assert time.process_time() - begun < 15


def test_a_catch_inside_a_macro_is_found():
    found = scan_source("a.cpp", b"void f() {\n  RUN_IT( try { g(); } catch (...) { } )\n}\n")
    assert [(one.rule, one.line) for one in found.findings] == [("silent-catch", 2)]
