"""Kotlin: what reports an error, errors that are caught and left, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def read(body, more="", name="Shop.kt"):
    """Scans the lines of one method."""
    code = f"package shop\n{more}\nclass Shop {{\n  fun save(id: Int): String? {{\n{body}\n  }}\n}}\n"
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
    ('throw IllegalStateException("order failed")', "caller"),
    ('throw InvalidState("order failed")', "caller"),
    ('throw ConnectException("order failed").apply { initCause(e) }', "caller"),
    ('throw IllegalStateException("""order failed""".trimIndent())', "caller"),
    ('channel.close(IllegalStateException("order failed"))', "caller"),
    ('error("order failed")', "caller"),
    ('require(id > 0) { "order failed" }', "caller"),
    ('check(id > 0) { "order failed" }', "caller"),
    ('val a = requireNotNull(b) { "order failed" }', "caller"),
    ('TODO("order failed")', "caller"),
    ('log.warn("order failed", e)', "log"),
    ('logger.error(e) { "order failed" }', "log"),
    ('logger.error { "order failed" }', "log"),
    ('Log.e(TAG, "order failed")', "log"),
    ('Timber.e(e, "order failed")', "log"),
    ('System.err.println("order failed")', "console"),
    ('try { f() } catch (e: Exception) { println("order failed") }', "console"),
    ('try { f() } catch (e: Exception) { Toast.makeText(this, "order failed", 1).show() }', "screen"),
    ('call.respond(HttpStatusCode.BadRequest, "order failed")', "screen"),
    ('call.respondText("order failed", status = HttpStatusCode.NotFound)', "screen"),
    ('throw ResponseStatusException(HttpStatus.NOT_FOUND, "order failed")', "screen"),
])
def test_what_reports_an_error(line, goes_to):
    assert [(one.text.strip(), one.goes_to) for one in read(line).messages] == [("order failed", goes_to)]


@pytest.mark.parametrize("line", [
    'println("order failed")', 'log.info("order failed")', 'Log.d(TAG, "order failed")',
    'call.respond(HttpStatusCode.OK, "order failed")', 'Toast.makeText(this, "order failed", 1).show()',
    'val text = "order failed"', "require(id > 0)", 'list.add("order failed")',
])
def test_what_is_no_error_message(line):
    assert texts(line) == []


@pytest.mark.parametrize("body", [
    "try { f() } catch (e: Exception) { }",
    "try { f() } catch (e: Exception) { return null }",
    "try { f() } catch (_: Exception) { // it is fine\n }",
    "val a = try { f() } catch (e: Exception) { null }",
    "runCatching { f() }.onFailure { }",
    "val a = runCatching { f() }.getOrElse { null }",
    "val a = runCatching { f() }.map { it }.getOrElse { null }",
    "runCatching { f() }.fold({ it }, { null })",
    "result.fold(onSuccess = { it }, onFailure = { null })",
    "orders.catch { }.collect()",
    "val a = CoroutineExceptionHandler { _, e -> }",
])
def test_an_error_that_is_caught_and_left(body):
    assert rules(body) == ["silent-catch"]


@pytest.mark.parametrize("body", [
    "try { f() } catch (e: Exception) { throw e }",
    "try { f() } catch (e: Exception) { state.value = State.Error }",
    "try { f() } catch (e: Exception) { showError(R.string.failed) }",
    "try { f() } catch (e: Exception) { return Result.failure(e) }",
    'try { f() } catch (e: Exception) { last = "x $e" }',
    "try { f() } catch (e: CancellationException) { }",
    "try { f() } catch (expected: IOException) { }",
    "fun readOrNull(): String? { try { return f() } catch (e: Exception) { return null } }",
    "runCatching { f() }.onFailure { state.fail(it) }",
    "val a = runCatching { f() }.recoverCatching { g() }.getOrThrow()",
    "val a = map.getOrElse(id) { null }",
    "orders.catch { e -> emit(State.Error(e)) }.collect()",
    "val a = runCatching { f() }",
    "return runCatching { f() }",
    "val a = runCatching { f() }.getOrNull() ?: throw gone(id)",
    "with(e) { printStackTrace(PrintWriter(out)) }",
])
def test_an_error_that_is_told_or_kept(body):
    assert rules(body) == []


@pytest.mark.parametrize("body, said", [
    ("runCatching { f() }\nreturn null", "nobody asks for it here"),
    ("runCatching { f() }.onSuccess { g() }\nreturn null", "nobody asks for it here"),
    ("val a = runCatching { f() }.getOrNull()", "leaves out why"),
    ("val a = runCatching { f() }.getOrDefault(3)", "leaves out why"),
])
def test_an_error_nobody_asks_for(body, said):
    found = read(body).findings
    assert [one.rule for one in found] == ["suppressed-error"] and said in found[0].problem


@pytest.mark.parametrize("thrown, lost", [
    ('ShopException("Order $id could not be saved")', True),
    ('ShopException("Order $id could not be saved", e)', False),
    ('ShopException("Order $id could not be saved", cause = e)', False),
    ('ShopException("Order $id could not be saved: $e")', False),
    ('ShopException("Order $id could not be saved$e")', False),
    ('ShopException("Order $id could not be saved: ${e.message}")', False),
    ('ShopException("Order $id could not be saved").apply { initCause(e) }', False),
    ('ShopException("Order $id could not be saved").also { count(it) }', True),
])
def test_a_cause_that_is_lost(thrown, lost):
    assert ("lost-cause" in rules(f"try {{ f() }} catch (e: IOException) {{ throw {thrown} }}")) is lost


def test_what_stands_in_a_text():
    line = 'error("\\$a of $id for ${user.name} in ${\'$\'} and \\"b\\" of $`my name`.")'
    assert texts(line) == ['$a of {id} for {user.name} in $ and "b" of {my name}.']


@pytest.mark.parametrize("body, more", [
    ('val text = "It did not work"\nerror(text)', ""),
    ('val text: String\nif (id > 1) { text = "It did not work" } else { text = "It did not work" }\nerror(text)', ""),
    ('val text = when (id) {\n1 -> "It did not work"\nelse -> throw gone(id)\n}\nerror(text)', ""),
    ('error(null ?: "It did not work")', ""),
    ("error(FAILED)", 'const val FAILED = "It did not work"'),
    ("error(Texts.FAILED)", 'object Texts {\n  const val FAILED = "It did not work"\n}'),
    ("error(Texts.FAILED)", 'class Texts {\n  companion object {\n    val FAILED = "It did not work"\n  }\n}'),
    ("error(failed())", 'fun failed() = "It did not work"'),
    ("error(failed())", 'fun failed(): String {\n  return "It did not work"\n}'),
    ("error(failed(3))", 'fun failed(id: Int, more: Int = 3) = "It did not work"'),
    ("log.error(e) { failed }", 'val failed get() = "It did not work"'),
])
def test_a_text_written_in_another_place(body, more):
    assert [one for one in texts(body, more) if one] == ["It did not work"]


def test_a_name_declared_here_is_not_the_one_outside():
    found = read("val failed = ask(id)\nerror(failed)", 'val failed = "It did not work"').messages
    assert [one.text for one in found] in ([], [None])


def test_a_function_that_hands_its_text_on():
    more = "fun die(text: String, code: Int = 1): Nothing = throw IllegalStateException(text)"
    body = 'die("It did not work")\ndie("It did not work", 3)\ndie(code = 3, text = "It did not work")'
    assert [one for one in texts(body, more) if one] == ["It did not work"] * 3


@pytest.mark.parametrize("more", [
    'class Gone(id: Int) : Exception("It did not work")',
    'class Gone : Exception {\n  constructor(id: Int) : super("It did not work")\n}',
    'class Gone(id: Int) : Exception() {\n  override val message = "It did not work"\n}',
    'class Gone(id: Int) : Exception() {\n  override val message: String get() = "It did not work"\n}',
])
def test_the_text_of_an_error_class(more):
    found = read("throw Gone(3)", more).messages
    assert [(one.status, one.text) for one in found if one.text] == [("problem", "It did not work")]
    assert "written in the class" in next(one.reason for one in found if not one.text)


def test_annotations():
    more = '@Size(max = 3, message = "It did not work")\nval a = ""\n'
    more += '@Deprecated(message = "It does not work")\nval b = 1'
    assert texts("", more) == ["It did not work"]


def test_texts_in_other_files(tmp_path):
    held = (
        'package shop.texts\n\nconst val GONE = "There is none left"\nfun closed() = "It is closed today"\n'
        "fun die(text: String): Nothing = throw IllegalStateException(text)\n"
        'object Texts {\n  const val LATE = "It came too late"\n}\n'
    )
    uses = 'fun a() { error(GONE) }\nfun b() { error(closed()) }\nfun c() { die("It did not work") }\n'
    uses += "fun d() { error(Texts.LATE) }\n"
    names = "".join(f"import shop.texts.{name}\n" for name in ("GONE", "closed", "die", "Texts"))
    result = project(tmp_path, {
        "texts/Held.kt": held,
        "page/Named.kt": f"package shop.page\n\n{names}\n{uses}",
        "page/All.kt": f"package shop.page2\n\nimport shop.texts.*\n\n{uses}",
        "texts/Same.kt": f"package shop.texts\n\nclass A {{\n{uses}}}\n",
        "page/None.kt": f"package shop.page3\n\n{uses}",
    })
    said = ["There is none left", "It is closed today", "It did not work", "It came too late"]
    for name in ("page/Named.kt", "page/All.kt", "texts/Same.kt"):
        assert [one.text for one in result.messages if one.path == name] == said, name
    assert [one.text for one in result.messages if one.path == "page/None.kt" and one.text] == []


def test_the_function_is_named():
    assert read('error("order failed")').messages[0].function == "save"


@pytest.mark.parametrize("more", [
    'suspend fun <T> List<T>.a(): T = error("order failed")',
    'val a: Int by lazy { error("order failed") }',
    'var a: Int = 1\n  set(value) { error("order failed") }',
    'enum class A {\n  B {\n    override fun c() { error("order failed") }\n  }\n}',
    'val a = object : Runnable {\n  override fun run() { error("order failed") }\n}',
    'val a = fun(b: Int) { error("order failed") }',
    'sealed interface A<out T>\nclass B {\n  init { error("order failed") }\n}',
    'fun a(b: Any?) = when (b) {\n  is Int, in c -> 1\n  else -> error("order failed")\n}',
])
def test_every_kind_of_code(more):
    found = scan_source("a.kt", f"package shop\n{more}\n".encode())
    assert [one.text for one in found.messages] == ["order failed"] and not found.partly_read


def test_a_script_is_read():
    found = scan_source("build.gradle.kts", b'throw GradleException("order failed")\n')
    assert [one.text for one in found.messages] == ["order failed"]


def test_a_broken_file_is_read_as_far_as_it_goes():
    found = scan_source("a.kt", b'package a\nfun f() { val x = ( }\nfun g() { error("order failed") }\n')
    assert found.partly_read and [one.text for one in found.messages] == ["order failed"]


@pytest.mark.parametrize("code", [
    "fun f() {" + "if (a) { " * 3000 + "}" * 3001,
    "fun f() {" + "try { a() } catch (e: Exception) { }\n" * 20_000 + "}",
    "fun f() {" + "a { " * 3000 + "}" * 3001,
    "fun f() {" + "runCatching { " * 2000 + "}.onFailure { }" * 2000 + "}",
    "val a = runCatching { }" + ".map { it }" * 5000,
    "val a = " + "runCatching { }.a(" * 2000 + ")" * 2000,
    "fun f() { error(" + '"a" + ' * 20_000 + '"b") }',
    "class A {" + "".join(f"fun m{i}() {{ m{i + 1}() }}\n" for i in range(10_000)) + "}",
    "fun f() {" + "a.b(" * 5000 + ")" * 5000 + "}",
    "fun f() { error(" + "a ?: " * 5000 + '"b") }',
    "fun f() { error(" + "if (a) b else " * 3000 + '"b") }',
    'fun f() { error("' + "$a" * 50_000 + '") }',
    'fun f() { error("' + "$" * 200_000 + '") }',
    "fun f() {" + "return@a (" * 5000 + ")" * 5000 + "}",
    "object : A { " * 2000 + "}" * 2000,
    "fun f(" + "a: Int = 1, " * 20_000 + ") { }",
    "fun f() { val t = when (a) {" + '1 -> "a b"\n' * 20_000 + "}\nerror(t) }",
    "fun f() {" + "val (a, b) = c\n" * 20_000 + "error(a) }",
    "import a.b.*\n" * 5000,
    "fun f() {" + "throw A().apply { " * 2000 + "}" * 2001,
], ids=range(20))
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.kt", f"package a\n{code}\n".encode())
    assert time.process_time() - begun < 15


def test_an_error_that_prints_itself_without_a_name_before_it():
    found = scan_source("a.kt", b"fun a(e: Exception) { with(e) { printStackTrace(System.err) } }\n")
    assert [m.line for m in found.messages] == [1]
