import time

import pytest

from error_message_scanner.scan import scan, scan_source


def twig(code):
    return scan_source("a.html.twig", code.encode())


def rules(code):
    return [(f.rule, f.severity) for f in twig(code).findings]


def messages(code):
    return [(m.line, m.status, m.call, m.text) for m in twig(code).messages]


@pytest.mark.parametrize(
    "code",
    [
        "{{ 'Failed'|t }}",
        '{{ "An error occurred" | trans }}',
        "{% trans %}Something went wrong{% endtrans %}",
        "{%- trans -%} Something went wrong {%- endtrans -%}",
        "{% set text = 'Failed'|t %}",
        "{{ ok ? 'Saved'|t : 'Failed'|t }}",
        "<a title=\"{{ 'Failed'|t }}\">x</a>",
        '<div role="alert">Failed</div>',
        "<div role='alert'>{{ 'Failed'|t }}</div>",
        '<div class="messages messages--error"><p>Failed</p></div>',
        '<div class="alert alert-danger">{% trans %}Failed{% endtrans %}</div>',
        '<span class="error">Failed</span>',
        "<div{{ attributes }} role=alert>Failed</div>",
        '<div role="alert"><div>Fail</div><div>ed</div> error</div>',
        "<script>try { a() } catch (e) { alert('Failed') }</script>",
    ],
)
def test_vague_text_is_found_once(code):
    assert rules(code) == [("vague-message", "medium")]


@pytest.mark.parametrize(
    "code",
    [
        "{{ 'Error log'|t }} {{ 'Save'|t }} {{ 'No errors found'|t }} {{ 'Error'|t }}",
        "{% trans %}This action cannot be undone.{% endtrans %}",
        "{# {{ 'Failed'|t }} #}",
        "{% verbatim %}{{ 'Failed'|t }}{% endverbatim %}",
        "{{ 'Failed' }} {{ status == 'failed' }}",
        '<div class="form-item form-item--error"><label>Name</label></div>',
        '<div role="alert"></div><div role="alert">{# nothing #}</div>',
        '<input class="error" value="x"><p>Name</p>',
        '<script type="application/json">{"a": "Failed"}</script>',
        "<style>.error { color: red }</style>",
        "{% include 'a.twig' %} {{ 'ignore missing'|t }}",
        "{% trans %}" + "A long page of help that says an import failed. " * 20 + "{% endtrans %}",
    ],
)
def test_text_that_is_no_error_is_left_alone(code):
    assert rules(code) == []
    assert twig(code).partly_read is False


def test_good_text_is_listed_as_good():
    text = "Could not save {node.title}: the title is too long. Shorten it and save again."
    code = "\n{% trans %}" + text.replace("{node.title}", "{{ node.title }}") + "{% endtrans %}"
    assert messages(code) == [(2, "good", "trans", text)]


@pytest.mark.parametrize("name", ["errors", "message", "error_message", "form.errors", "messages|first"])
def test_a_box_that_prints_text_written_elsewhere_is_not_judged(name):
    code = '<div class="error-message"><h2>Error message</h2>{{ ' + name + " }}</div>"
    assert (rules(code), [m[1] for m in messages(code)]) == ([], ["not-judged"])


def test_joined_text_and_placeholders_count_as_the_item():
    box = "<p role='alert'>{{ 'Could not save ' ~ title }}</p>"
    found = twig(box + "{{ 'Could not save @name'|t({'@name': n}) }}").messages
    assert [m.text for m in found] == ["Could not save {title}", "Could not save @name"]
    assert all("which item" not in m.missing for m in found)


@pytest.mark.parametrize(
    "code", ["{% include 'a.twig' ignore missing %}", "{{ include('a.twig', ignore_missing = true) }}"]
)
def test_a_missing_template_that_is_hidden_is_reported(code):
    assert rules(code) == [("suppressed-error", "medium")]
    assert rules("{# error-scan: ok it is optional #}\n" + code) == []
    assert rules(code + " {# error-scan: ok it is optional #}") == []
    assert rules("{# error-scan: ok #}\n" + code) != []


def test_scripts_keep_their_lines_and_the_twig_in_them():
    code = (
        "<p>\n</p><script>\nvar a = {{ a\n}};\ntry { a() } catch (e) {}\n</script>\n{% if x %}\n"
        "<script>\ntry { b() } catch (e) {\n  alert('Could not load {{ node.id }}');\n}</script>{% endif %}"
    )
    found = twig(code)
    assert [(f.line, f.rule) for f in found.findings] == [(5, "silent-catch"), (10, "weak-message")]
    assert found.messages[0].text == "Could not load {node.id}"
    assert found.findings[1].source == "alert('Could not load {{ node.id }}')"
    assert found.partly_read is False


@pytest.mark.parametrize(
    "opening",
    [
        '{% if bad %}<div class="messages--error">{% else %}<div class="messages">{% endif %}<p>{{ a }}</p></div>',
        '<div role="alert">{% if a %}<div>{% else %}<div class="b">{% endif %}{{ a }}</div></div>',
        '<div role="alert">',
    ],
)
def test_a_box_split_over_branches_does_not_hide_what_follows(opening):
    assert rules(opening + "<div role='alert'>Failed</div>{{ 'Failed'|t }}") == [("vague-message", "medium")] * 2


def test_text_of_the_other_branch_is_no_part_of_the_box():
    code = '{% if bad %}<p class="error">{% else %}Hello<p>{% endif %}Failed</p>'
    assert [m[3] for m in messages(code)] == ["Failed"]


@pytest.mark.parametrize(
    "code",
    [
        '<button title="{% trans %}Something went wrong{% endtrans %}">x</button>',
        "<script>var a = '{% trans %}Something went wrong{% endtrans %}';</script>",
    ],
)
def test_translated_blocks_in_attributes_and_scripts_are_read(code):
    assert rules(code) == [("vague-message", "medium")]


@pytest.mark.parametrize("inside", ["{% include 'a.js.twig' %}", "{{ handler }}", "{% block b %}{% endblock %}"])
def test_a_catch_that_twig_writes_is_not_called_silent(inside):
    assert rules("<script>try { a() } catch (e) { " + inside + " }</script>") == []
    assert rules("<script>try { a() } catch (e) { }</script>") == [("silent-catch", "high")]


def test_the_line_and_source_are_those_of_the_text():
    found = twig("{% set a = {\n  b: 'Save'|t,\n  c: 'Failed'|t,\n} %}").findings
    assert [(f.line, f.source) for f in found] == [(3, "'Failed'|t")]


def test_many_texts_in_one_piece_do_not_copy_it():
    found = twig("{% set a = [" + "'It failed'|t, " * 5000 + "] %}").findings
    assert len(found) == 5000 and max(len(f.source) for f in found) < 20


def test_a_mark_that_never_ends_is_said_to_be_partly_read():
    assert twig("{{ 'Failed'|t }} {{ a").partly_read is True
    assert rules("{{ 'Failed'|t }} {{ a") == [("vague-message", "medium")]


def test_twig_is_read_in_a_folder_and_has_its_own_totals(tmp_path):
    (tmp_path / "a.html.twig").write_text("{{ 'Failed'|t }}")
    result = scan(tmp_path)
    assert [(f.path, f.language) for f in result.findings] == [("a.html.twig", "Twig")]
    assert not result.unchecked


@pytest.mark.parametrize(
    "code",
    [
        "{{ '" * 100000, "{{" * 200000, "<a '" * 100000, "<a " * 200000, "</a " * 200000, '<div role="alert">' * 50000,
        "<!--" * 100000, "{{ a }}" * 100000, "{{ '" + "\\" * 300000, "{{ a" + "|t(b)" * 60000 + " }}",
        "{{ 'a'" + "|t(b)" * 60000 + "x }}", "<script>a({{ b }});</script>" * 10000, "{#" * 200000, "\n" * 500000,
        '<p role="alert">' + "{{ a }}" * 50000 + "</p>", "{{ 'a'|t " + "'a'|t " * 50000 + "}}", "<script>" * 50000,
        "{% trans %}" * 50000, "{% if a %}<p role='alert'>{% else %}" * 30000,
        "{{ '" + "error " * 60000 + "'|t }}", "{% verbatim %}" * 50000,
        "<p " + "class " * 60000 + ">", "{% include " + "ignore " * 60000 + "%}", "{{ " + "a." * 100000 + " }}",
        '<p role="alert">{{ ' + "a_" * 100000 + "! }}</p>", '<p class="' + "a-" * 100000 + '">x</p>',
    ],
)
def test_odd_templates_are_read_quickly(code):
    started = time.process_time()
    twig(code)
    assert time.process_time() - started < 5
