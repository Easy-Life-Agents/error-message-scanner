"""TypeScript, HTML, Svelte and shell."""

import time

import pytest

from error_message_scanner.scan import language_of, scan, scan_source


def found(path, code):
    return [(f.line, f.rule) for f in scan_source(path, code.encode()).findings]


def rules(path, code):
    return [rule for _, rule in found(path, code)]


def texts(path, code):
    return [m.text for m in scan_source(path, code.encode()).messages]


# TypeScript


@pytest.mark.parametrize(
    "code, expected",
    [
        ("try { a() } catch (e: unknown) { }", ["silent-catch"]),
        ("p.catch((e: Error): void => {});", ["silent-catch"]),
        ("p.pipe(catchError(() => of(null)));", ["silent-catch"]),
        ("throw new Error('Failed' as string);", ["vague-message"]),
        ("throw <Error>new Error('Failed');", ["vague-message"]),
        ("throw new Error('Failed')!;", ["vague-message"]),
        ("throw new Error('Failed') satisfies Error;", ["vague-message"]),
        ("class A extends Error implements B { constructor() { super('Failed'); } }", ["vague-message"]),
        ("abstract class A extends Base implements IError { constructor() { super('Failed'); } }", []),
        ("try { a() } catch (e) { console.error(`Could not load ${id}, try again: ${(e as Error).message}`); }", []),
        ("interface A { catch(e: Error): void }\nenum B { Error = 'Failed' }\ntype C = 'Failed';", []),
    ],
)
def test_typescript(code, expected):
    assert rules("a.ts", code) == expected


@pytest.mark.parametrize("extension", ["ts", "mts", "cts"])
def test_a_type_before_a_value_is_read(extension):
    assert not scan_source(f"a.{extension}", b"const a = <string>b;").partly_read


@pytest.mark.parametrize(
    "parent, is_error",
    [("Error", True), ("base().Error", True), ("a.MyException<T>", True),
     ("Foo.Error.Bar", False), ("ErrorList", False)],
)
def test_which_classes_are_errors(parent, is_error):
    found_rules = rules("a.ts", f"class A extends {parent} {{ constructor() {{ super('Failed'); }} }}")
    assert found_rules == (["vague-message"] if is_error else [])


@pytest.mark.parametrize(
    "content", [b"<?xml version='1.0'?><TS/>", b"\xef\xbb\xbf<!DOCTYPE TS><TS/>", (b"G\0\1" + b"x" * 185) * 6]
)
def test_other_files_named_ts_are_left_alone(tmp_path, content):
    (tmp_path / "a.ts").write_bytes(content)
    assert language_of(tmp_path / "a.ts") is None


def test_elements_are_read_in_tsx():
    result = scan_source("a.tsx", b"const A = () => { try { x() } catch {} return <p>{a as string}</p> }")
    assert [f.rule for f in result.findings] == ["silent-catch"]
    assert not result.partly_read


def test_the_suggestion_names_a_typed_parameter():
    code = (
        "class A { private load = async (userId: string, b?: B): Promise<void> => "
        "{ try { f() } catch (e) { throw new Error('Failed', { cause: e }) } } }"
    )
    [finding] = scan_source("a.ts", code.encode()).findings
    assert finding.suggested_message == "Could not load the user ID {userId}: {e.message}."


# HTML


def test_html_boxes_and_scripts():
    code = """<div class="alert alert-danger">Failed</div>
<script>f().catch(() => {});</script>
<style>a{#b{c:d}} {{</style>
<p>Failed</p>
<div role="alert"></div>"""
    assert found("a.html", code) == [(1, "vague-message"), (2, "silent-catch")]
    assert not scan_source("a.html", code.encode()).partly_read


@pytest.mark.parametrize(
    "code, expected",
    [
        ('<div class="alert alert-success" role="alert">Your changes are saved</div>', []),
        ('<div class="alert alert-info" role="alert">Something went wrong</div>', ["vague-message"]),
        ('<div class="alert alert-danger" role="alert">Your changes are lost</div>', ["vague-message"]),
        ('<span class="error">*</span><label class="error">Name</label>', []),
        ('<span class="error">Failed</span>', ["vague-message"]),
        ("<div role=alert>{{ 'errors.failed' | translate }}</div>", []),
        ("<div role=alert>{{#if a}}Failed{{else}}Failed{{/if}}{{! remark }}</div>", ["vague-message"]),
    ],
)
@pytest.mark.parametrize("path", ["a.html"])
def test_html_boxes(path, code, expected):
    assert rules(path, code) == expected


@pytest.mark.parametrize("path", ["a.html", "a.twig", "a.svelte"])
def test_the_source_of_a_box_after_other_marks(path):
    mark = "{ a_long_name_here }" if path == "a.svelte" else "{{ a_long_name_here }}"
    code = f'<p>{mark} {mark}</p>\n<p class="error">\nFailed {mark} x\n</p>'
    message = scan_source(path, code.encode()).messages[0]
    assert message.source == code.split("\n", 1)[1]
    assert message.line == 2


@pytest.mark.parametrize("word", ["trans", "translate"])
def test_text_translated_by_django_is_read(word):
    assert texts("a.html", f'<p role="alert">{{% {word} "An error occurred" as x %}}</p>') == ["An error occurred"]


@pytest.mark.parametrize("path", ["a.html", "a.htm", "a.twig", "a.svelte"])
def test_a_reason_in_an_html_comment(path):
    box = '<div role="alert">Failed</div>'
    assert rules(path, box) == ["vague-message"]
    assert rules(path, f"<!-- error-scan: ok fixed text -->\n{box}") == []
    assert rules(path, f"{box} <!-- error-scan: ok fixed text -->") == []
    assert rules(path, f"<!-- error-scan: ok -->\n{box}") == ["vague-message"]


# Svelte


def test_svelte_scripts_and_functions_in_the_markup():
    code = """<script>
  try { a() } catch (e) {}
</script>
<b on:click={async () => { try { a({b: "}"}) } catch (e) {} }}>x</b>
<b class="{x > 1 ? 'a' : 'b'}" onclick={function () { console.error('Failed') }}>x</b>
"""
    assert found("a.svelte", code) == [(2, "silent-catch"), (4, "silent-catch"), (5, "vague-message")]


@pytest.mark.parametrize(
    "code, expected",
    [
        ("{#await p}..{:then v}{v}{:catch e}{/await}", ["silent-catch"]),
        ("{#await p}{:catch}\n <!-- nothing -->\n{/await}", ["silent-catch"]),
        ("{#await p}{:catch e}<p>Something went wrong</p>{/await}", ["vague-message"]),
        ("{#await p}{:catch e}{e.message}{/await}", ["raw-error-on-screen"]),
        ("{#await p}{:catch e}{#if e.a}<p>Failed</p>{:else}{/if}{/await}", ["vague-message"]),
        ("{#await p}{:catch e}<Shown {e} />{/await}", []),
        ("{#await p}{:then v}{v}{/await}", []),
        ("{#await p}\n{:catch e}\n  <!-- error-scan: ok shown by the parent -->\n{/await}", []),
        ("{#await p}\n{:catch e}\n  <!-- error-scan: ok -->\n{/await}", ["silent-catch"]),
        ("{#await p catch e}<p>Failed</p>{/await}", ["vague-message"]),
        ("{#await p catch e}{/await}", ["silent-catch"]),
        ("{#await p then v}{v}{/await}", []),
        ("<b {...props({ onclick: () => save() })}>x</b>", []),
        ("<b on:a={() => /[\"']/.test(a)} on:b={() => { return /'/.test(a) }}>x</b>", []),
        ("{@const f = () => { try { a() } catch (e) {} }}", ["silent-catch"]),
        ("<b {@attach (n) => { try { a() } catch (e) {} }}>x</b>", ["silent-catch"]),
        ("{@render f(() => { try { a() } catch (e) {} })}", ["silent-catch"]),
        ("{#each a.filter((b) => { try { c() } catch (e) {} }) as d}{d}{/each}", ["silent-catch"]),
        ("{#if a.some((b) => b.c)}{:else if a.some((b) => b.d)}{/if}", []),
        ("{#if a}{:else if b}{/if}{#each a as b}{:else}{/each}{#key a}{/key}{@const a = 1}{@html b}", []),
        ("{$t('Could not save')}", ["weak-message"]),
        ("<div role='alert'>{$i18n.t('Failed')}</div>", ["vague-message"]),
        ("<div role='alert'>{message}</div>", []),
    ],
)
def test_svelte_markup(code, expected):
    result = scan_source("a.svelte", code.encode())
    assert [f.rule for f in result.findings] == expected
    assert not result.partly_read


@pytest.mark.parametrize("tag", ['<script lang="ts">', "<script lang='typescript' module>", "<script lang=ts>"])
def test_types_in_a_svelte_script(tag):
    assert not scan_source("a.svelte", f"{tag}let a: string = b as string;</script>{{a}}".encode()).partly_read


@pytest.mark.parametrize("body", ["/[{\"]/.test(a)", "`${a}{`", "'}'", "a /* } */", "a // }\n", "{a: {b: 1}}", "a / 2"])
def test_where_a_svelte_expression_ends(body):
    code = f"<b title={{{body}}}/>{{ {body} }}\n<p role=alert>Failed</p>"
    result = scan_source("a.svelte", code.encode())
    assert [f.rule for f in result.findings] == ["vague-message"]
    assert not result.partly_read


def test_a_svelte_expression_that_never_ends_is_reported():
    assert scan_source("a.svelte", b"<p>{a</p>").partly_read


# Shell


@pytest.mark.parametrize(
    "code, expected",
    [
        ('echo "Error: failed" >&2', ["vague-message"]),
        ("printf 'failed\\n' 1>&2", ["vague-message"]),
        ('>&2 echo "Error: failed"', ["vague-message"]),
        ('echo "Failed"\nexit 1', ["vague-message"]),
        ('echo "Saved"\nexit 0', []),
        ('echo "Failed"', []),
        ('echo "Reading the list" >&2', []),
        ('echo "Usage: $0 file" >&2\nexit 1', []),
        ('echo "3 passed, 1 failed"\nexit 1', []),
        ('echo "error" > log.txt\nexit 1', []),
        ("cat >&2 <<E\nerror\nE\nexit 1", ["vague-message"]),
        ('die "failed"', ["vague-message"]),
        ('cp a b || die "failed"', ["vague-message"]),
        ('my_err "it failed"', ["vague-message"]),
        ("clear_error file", []),
        ('echo "Could not copy $a to $b, check that the folder can be written to" >&2', []),
        ('echo "The setting x is missing from $file." >&2\necho "Add it and run this again." >&2\nexit 1', []),
    ],
)
def test_what_a_script_says(code, expected):
    assert rules("a.sh", code) == expected


@pytest.mark.parametrize(
    "code, stops",
    [
        ("[ -f a ] || exit 1", True),
        ("[[ -f a ]] || { exit 1; }", True),
        ("if [ -z \"$a\" ]; then exit 2; fi", True),
        ("if a; then b; elif [ c ]; then exit 1; fi", True),
        ("if [ -f a ]; then b; else exit 1; fi", True),
        ('[ "$#" -eq 2 ] || exit 1', True),
        ('[ "$EUID" -ne 0 ] && exit 1', True),
        ("[ -f a ] || exit 0", False),
        ("make build\nif [ $? -ne 0 ]; then exit 1; fi", False),
        ('make build\nrc=$?\n[ "$rc" -eq 0 ] || exit "$rc"', False),
        ('if [ "$failed" -gt 0 ]; then exit 1; fi', False),
        ('[ -f a ] || exit "$code"', False),
        ("[ -f a ] || exit", False),
        ("cp a b || exit 1", False),
        ("if ! cp a b; then exit 1; fi", False),
        ('[ -f a ] || { echo "Could not find $a: run make first" >&2; exit 1; }', False),
        ("if [ a ]; then show_help; exit 1; fi", False),
        ("exit 1", False),
        ("f() { [ -f a ] || return 1; }", False),
    ],
)
def test_a_script_that_stops_and_says_nothing(code, stops):
    assert rules("a.sh", code) == (["no-message"] if stops else [])


@pytest.mark.parametrize(
    "code, hides",
    [
        ("cp a b 2>/dev/null\nc", True),
        ("cp a b >/dev/null 2>&1\nc", True),
        ("cp a b &>/dev/null\nc", True),
        ("cp a b 2>/dev/null || true", True),
        ("sudo cp a b 2> /dev/null || :", True),
        ("2>/dev/null cp a b\nc", True),
        ("if a; then cp a b 2>/dev/null; else c; fi\nd", True),
        ("for a in b; do cp a b 2>/dev/null; done", True),
        ("f() { if a; then cp a b 2>/dev/null; else c; fi; }", False),
        ("f() { case $a in b) cp a b 2>/dev/null;; *) c;; esac; }", False),
        ("f() { cp a b 2>/dev/null; return; }", False),
        ("if { cp a b 2>/dev/null; }; then c; fi", False),
        ("cp a b >/dev/null\nc", False),
        ("cp a b 2>/dev/null || c", False),
        ("cp a b 2>/dev/null && c", False),
        ("if cp a b 2>/dev/null; then c; fi", False),
        ("if a; then b; elif cp a b 2>/dev/null; then c; fi", False),
        ("while cp a b 2>/dev/null; do c; done", False),
        ("a=$(cp a b 2>/dev/null)", False),
        ("! cp a b 2>/dev/null", False),
        ("cp a b 2>/dev/null\n[ $? = 0 ]", False),
        ("cp a b >/dev/null 2>&1 &\nc", False),
        ("f() { cp a b 2>/dev/null; }", False),
        ("command -v cp >/dev/null 2>&1\nc", False),
        ("sudo kill 1 2>/dev/null\nc", False),
        ("cp a b 2>/dev/null # error-scan: ok it may not be there\nc", False),
    ],
)
def test_a_command_whose_error_is_hidden(code, hides):
    assert rules("a.sh", code) == (["suppressed-error"] if hides else [])


def test_a_script_is_known_by_its_first_line(tmp_path):
    (tmp_path / "deploy").write_text("#!/usr/bin/env bash\ndie 'failed'\n")
    assert language_of(tmp_path / "deploy") == "Shell"
    assert [f.language for f in scan(tmp_path).findings] == ["Shell"]


# All of them

HOSTILE = {
    "ts casts": ("a.ts", "throw x" + " as any" * 20_000),
    "ts types": ("a.ts", "a<" * 20_000),
    "ts brackets": ("a.ts", "throw " + "(" * 3_000 + "x" + " as any)" * 3_000),
    "html marks": ("a.html", "{% a " * 20_000),
    "html reasons": ("a.html", "<!-- error-scan: ok" * 20_000),
    "svelte braces": ("a.svelte", "{a " * 20_000),
    "svelte quotes": ("a.svelte", "{'" * 20_000),
    "svelte patterns": ("a.svelte", "{a=/[b" * 20_000),
    "svelte scripts": ("a.svelte", "<script " * 20_000),
    "svelte catches": ("a.svelte", "{:catch e}x" * 20_000),
    "shell list": ("a.sh", " && ".join(["[ a ]"] * 20_000) + " || exit 1"),
    "shell exits": ("a.sh", "if [ a ]; then\n" + "exit 1\n" * 20_000 + "fi"),
    "shell nested": ("a.sh", 'echo "Error: ' + '$(echo "' * 3_000 + '")' * 3_000 + '" >&2'),
    "shell quotes": ("a.sh", 'echo "error ' * 20_000),
}


@pytest.mark.parametrize("name", HOSTILE)
def test_odd_files_are_read_quickly(name):
    path, code = HOSTILE[name]
    begun = time.process_time()
    scan_source(path, code.encode())
    assert time.process_time() - begun < 5
