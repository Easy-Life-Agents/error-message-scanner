"""Vue: the scripts, the code in the template, and the text a person is shown."""

import time

import pytest

from error_message_scanner.scan import scan, scan_source


def read(code):
    return scan_source("Shop.vue", code.encode())


def page(inside):
    return read(f"<template>\n{inside}\n</template>")


def script(body, tag="<script>"):
    return read(f"{tag}\nexport default {{ methods: {{ save(id) {{\n{body}\n}} }} }}\n</script>")


def rules(result):
    return [finding.rule for finding in result.findings]


def texts(result):
    return [message.text for message in result.messages]


def test_every_part_is_read_on_its_own_line():
    found = read(
        '<script setup lang="ts">\nconst a: string = b as string\ntry { f() } catch (e) { }\n</script>\n\n'
        '<template>\n  <p role="alert">Failed</p>\n'
        '  <b @click="() => { try { a() } catch (e) { } }">x</b>\n</template>\n'
        "<script>\nthrow new Error('Failed')\n</script>\n<style>a { b: c }</style>\n"
    )
    assert [(one.line, one.rule) for one in found.findings] == [
        (3, "silent-catch"), (7, "vague-message"), (8, "silent-catch"), (11, "vague-message"),
    ]
    assert not found.partly_read


@pytest.mark.parametrize("inside", [
    '<p role="alert">Order failed</p>',
    '<p class="error">{{ $t(\'Order failed\') }}</p>',
    '<p class="error">{{ t("shop", "Order failed") }}</p>',
    '<p class="error" v-text="\'Order failed\'" />'.replace(" />", "></p>"),
    '<p class="error" v-html="$t(\'Order failed\')"></p>',
    '<div class="error"><template v-if="a"><i/></template>Order failed</div>',
    '<el-alert title="Order failed" type="error"/>',
    '<el-alert title="Order failed" type="error"></el-alert>',
    '<NcNoteCard type="error" :heading="t(\'shop\', \'Order failed\')"/>',
    '<v-alert type="error">Order failed</v-alert>',
    "<p>{{ $t('Order failed') }}</p>",
    "<p :title=\"$t('Order failed')\">x</p>",
    "<p :title='$t(\"Order failed\")'>x</p>",
    '<p :title="$t(&quot;Order failed&quot;)">x</p>',
    "<b @click=\"save(); toast.error('Order failed')\">x</b>",
    "<b v-on:click.stop=\"toast.error('Order failed')\">x</b>",
    "<b @click=\"async (a) => { toast.error('Order failed') }\">x</b>",
    "<b @click=\"function () { toast.error('Order failed') }\">x</b>",
])
def test_text_in_a_template(inside):
    found = page(inside)
    assert texts(found) == ["Order failed"] and found.messages[0].goes_to == "screen"
    assert found.messages[0].line == 2 and not found.partly_read


@pytest.mark.parametrize("inside", [
    '<el-alert title="Order failed" type="info"/>', "<p>Order failed</p>", "<p>{{ $t('Order saved') }}</p>",
    '<p :class="{ error: a }">Order failed</p>', "<p :title=\"$t('errors.order_failed')\">x</p>",
    "<p v-for=\"(a, b) in c\">{{ a.map((d) => d.e) }}</p>", '<template #item="{ row }">{{ row }}</template>',
    "<!-- <p role=\"alert\">Order failed</p> -->",
])
def test_what_is_no_error_message(inside):
    found = page(inside)
    assert not found.messages and not found.findings and not found.partly_read


@pytest.mark.parametrize("name", ["hostRequired", "errors.host_required", "360errorGeneric"])
def test_the_name_of_a_text_is_not_judged(name):
    for found in (page(f"<p class=\"error\">{{{{ $t('{name}') }}}}</p>"), script(f"toast.error(this.$t('{name}'))")):
        assert [one.status for one in found.messages] == ["not-judged"] and not found.findings


def test_the_name_of_a_text_is_not_the_caught_error():
    assert rules(script("try { a() } catch (error) { toast.error(t('error.failed')) }")) == []


@pytest.mark.parametrize("body", [
    "toast.error(this.$t('Order failed'))",
    "toast.error(t('shop', 'Order failed'))",
    "this.$message.error('Order failed')",
    "this.$message({ message: 'Order failed', type: 'error' })",
    "ElMessage({ type: 'error', message: 'Order failed' })",
    "this.$toast.add({ severity: 'error', detail: 'Order failed' })",
    "this.$root.toastError('Order failed')",
    "try { a() } catch (e) { this.errorMessage = 'Order failed' }",
    "try { a() } catch (e) { error.value = 'Order failed' }",
    "try { a() } catch (e) { state.error.value = this.$t('Order failed') }",
    "a().catch(() => { this.error = `Order failed` })",
])
def test_what_shows_an_error(body):
    assert [(one.text, one.goes_to) for one in script(body).messages] == [("Order failed", "screen")]


@pytest.mark.parametrize("body", [
    "this.$message({ message: 'Order saved', type: 'success' })", "this.error = 'Order failed'",
    "this.$message.success('Order saved')",
])
def test_what_shows_no_error(body):
    assert texts(script(body)) == []


@pytest.mark.parametrize("body, expected", [
    ("this.loading = false", ["silent-catch"]),
    ("this.error = null", ["silent-catch"]),
    ("this.error = ''", ["silent-catch"]),
    ("this.error = e", []),
    ("this.failed = true", []),
    ("this.state = { type: 'error' }", []),
    ("status.value = 'error'", []),
])
def test_a_catch_that_changes_what_the_page_shows(body, expected):
    assert rules(script(f"try {{ a() }} catch (e) {{ {body} }}")) == expected


@pytest.mark.parametrize("code, expected", [
    ("onErrorCaptured(() => false)", ["silent-catch"]),
    ("onErrorCaptured((e) => { report(e); return false })", []),
    ("export default { errorCaptured(e) { return false } }", ["silent-catch"]),
    ("export default { errorCaptured: () => false }", ["silent-catch"]),
    ("export default { errorCaptured(e) { this.error = e } }", []),
])
def test_errors_of_the_components_inside(code, expected):
    assert rules(read(f"<script>{code}</script>")) == expected


@pytest.mark.parametrize("before", [
    "<docs>\n```vue\n<template><p role=\"alert\">Failed</p></template>\n"
    "<script>try { a() } catch (e) {}</script>\n```\n</docs>",
    '<i18n lang="json">{"a": "{{ b", "c": "<script>"}</i18n>',
    "<!-- <script>try { a() } catch (e) {}</script> -->",
    "<style lang=\"scss\">a { content: '{{'; }</style>",
    "<script src=\"./a.js\"></script>",
    "<script src=\"./a.js\" />",
])
def test_what_holds_no_code_is_passed_over(before):
    found = read(f"{before}\n<script>const a = {{b: {{c: {{}}}}}}; const d = '{{{{'\n"
                 f"try {{ a() }} catch (e) {{}}</script>")
    line = before.count("\n") + 3
    assert [(one.line, one.rule) for one in found.findings] == [(line, "silent-catch")] and not found.partly_read


@pytest.mark.parametrize("tag, body", [
    ('<script lang="ts">', "let a: string = b as string"),
    ("<script setup lang='typescript'>", "let a: string = b as string"),
    ('<script lang="tsx">', "const a = (b: string) => <div>{b}</div>"),
    ("<script>", "const a = (b) => <div>{b}</div>"),
])
def test_the_language_of_a_script(tag, body):
    assert not read(f"{tag}{body}</script>").partly_read


@pytest.mark.parametrize("code", [
    '<template lang="pug">\np.error Failed\n</template>', '<script lang="coffee">\na = -> b\n</script>',
    "<template>{{ a </template>", "<template><p>",
])
def test_what_cannot_be_read_is_said(code):
    found = read(f"{code}\n")
    assert (found.partly_read or code.endswith("<p>")) and not found.findings


def test_texts_in_other_files(tmp_path):
    (tmp_path / "texts.js").write_text("export const FAILED = 'It did not work'\n")
    (tmp_path / "Texts.vue").write_text("<script>\nexport const GONE = 'There is none left'\n</script>\n")
    (tmp_path / "Shop.vue").write_text(
        "<script setup>\nimport { FAILED } from './texts'\nimport { GONE } from './Texts.vue'\n"
        "function a() { throw new Error(FAILED) }\nfunction b() { throw new Error(GONE) }\n</script>\n"
    )
    result = scan(tmp_path, all_messages=True)
    assert [one.text for one in result.messages] == ["It did not work", "There is none left"]


@pytest.mark.parametrize("code", [
    "<template " * 20_000,
    "<template>" * 20_000,
    "<template>" + "{{ a " * 40_000,
    "<template>" + "{{ a }}" * 30_000 + "</template>",
    "<template><b " + '@a="f()" ' * 20_000 + "/></template>",
    "<template>" + "<!-- " * 40_000,
    "<template><p>{{ " + "t('a'," * 20_000 + "}}</p></template>",
    "<template>" + '<el-alert type="error">' * 20_000 + "</template>",
    "<template><el-alert type=error " + " title = " * 30_000 + "/></template>",
    '<template><b :a="' + "(a," * 20_000 + '=>"/></template>',
    "<script>" + "try{a()}catch(e){this.$message.error(t('a.b', e))}\n" * 15_000 + "</script>",
    "<script>" + "t(" * 4_000 + ")" * 4_000 + "</script>",
    "<docs>" * 20_000,
], ids=range(13))
def test_a_file_made_to_keep_it_busy(code):
    begun = time.process_time()
    scan_source("a.vue", code.encode())
    assert time.process_time() - begun < 15


@pytest.mark.parametrize("event", [
    '@click="save()"', '@click="save() // now"', '@click="save()" @blur="hide() // now"',
])
def test_what_an_event_does_moves_no_line_of_the_script(event):
    link = f"<a {event}>x</a>"
    found = read(f"<template>\n{link}\n{link}\n\n</template>\n<script>\ntry {{ a() }} catch (e) {{ }}\n</script>\n")
    assert [(f.rule, f.line) for f in found.findings] == [("silent-catch", 7)]
