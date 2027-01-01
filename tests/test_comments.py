"""What a search tells of the comments in the code."""

import json
import re
import time

import pytest

from error_message_scanner.cli import main
from error_message_scanner.comments import MOST_KEPT, what_it_says
from error_message_scanner.find import _nearest
from error_message_scanner.model import Told


def put(folder, files):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)


def told(capsys, folder, wanted="The order was not paid", *more, code=0):
    assert main([str(folder), "--find", wanted, "--format", "json", *more]) == code
    return json.loads(capsys.readouterr().out)["found"][0]["comments"]


@pytest.mark.parametrize("comment, said", [
    ("/** Pays the order. */", "Pays the order."),
    ("/**\n * Pays the order.\n *\n * Nothing is sent before\n * that.\n * @param int $id\n *   The order.\n */",
     "Pays the order. Nothing is sent before that."),
    ("// Pays the order\n// and sends it", "Pays the order and sends it."),
    ("# Pays the order", "Pays the order."),
    ("/// <summary>\n/// Pays the <see cref=\"T:Shop.Order\"/> &amp; sends it.\n/// </summary>\n"
     "/// <param name=\"id\">x</param>",
     "Pays the Shop.Order & sends it."),
    ("/** Pays the {@link Order} <p>and <b>sends</b> it. @return yes */", "Pays the Order and sends it."),
    ("/** Takes: <ul><li>cash<li>cards</ul> */", "Takes: - cash - cards."),
    ("/** Pays the order.\n * <pre>\n * pay(12);\n * </pre>\n */", "Pays the order."),
    # These say nothing.
    ("/** {@inheritdoc} */", ""),
    ("/// <inheritdoc/>", ""),
    ("/** Pay. */", ""),
    ("/** Constructs a new Bank object. */", ""),
    ("/** @param int $id The order. */", ""),
    ("// ------------------", ""),
    ("// eslint-disable-next-line no-empty", ""),
    ("// phpcs:ignore Drupal.Commenting", ""),
    ("/* Copyright 2020 Somebody */", ""),
    ("// pay(12);\n// send();", ""),
    ("/**/", ""),
])
def test_the_words_of_a_comment(comment, said):
    assert what_it_says(comment, ("pay", "Bank")) == said


def test_a_long_comment_ends_with_a_sentence_or_a_word():
    text = what_it_says("# " + "The order is paid first. " * 100, ("f",))
    assert text.endswith("first. ...") and len(text) <= MOST_KEPT + 4
    assert what_it_says("# " + "order " * 200, ("f",)).endswith("order ...")


CODE = {
    "a.py": 'class Bank:\n    """Talks to the bank."""\n\n    def pay(self):\n        """Sends the money."""\n'
            '        raise OSError("The order was not paid")\n',
    "a.php": "<?php\n/** Talks to the bank. */\nclass Bank {\n  /**\n   * Sends the money.\n   */\n  #[Once]\n"
             "  function pay() { throw new Exception('The order was not paid'); }\n}\n",
    "a.js": "// Talks to the bank\nexport class Bank {\n  /** Sends the money. */\n"
            "  async pay() { throw new Error('The order was not paid'); }\n}\n",
    "a.ts": "/** Talks to the bank. */\n@Injectable()\nexport class Bank {\n  // Sends the money\n  @once()\n"
            "  pay(): void { throw new Error('The order was not paid'); }\n}\n",
    "a.java": "/** Talks to the bank. */\n@Service\nclass Bank {\n  /** Sends the money. */\n  @Override\n"
              "  void pay() { throw new IOException(\"The order was not paid\"); }\n}\n",
    "a.cs": "/// <summary>Talks to the bank.</summary>\nclass Bank {\n  /// <summary>\n  /// Sends the money.\n"
            "  /// </summary>\n  [Once]\n  void Pay() { throw new IOException(\"The order was not paid\"); }\n}\n",
    "a.cpp": "/// Talks to the bank.\nclass Bank {\n"
             "  /**\n   * @brief Sends the money.\n   * \\param id which one\n   */\n"
             "  template <class T>\n  void pay(T id) { throw std::runtime_error(\"The order was not paid\"); }\n};\n",
}


@pytest.mark.parametrize("name", CODE)
def test_each_language(tmp_path, capsys, name):
    put(tmp_path, {name: CODE[name]})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"].lower(), one["text"], one["calls_it"]) for one in found] == [
        ("class", "bank", "Talks to the bank.", False), ("function", "pay", "Sends the money.", False),
    ]
    assert {one["path"] for one in found} == {name} and {one["folder"] for one in found} == {str(tmp_path)}


@pytest.mark.parametrize("name, code", [
    ("a.js", "// Sends the money\nexport const pay = async () => { throw new Error('The order was not paid'); }\n"),
    ("a.sh", "# Sends the money\npay() {\n  echo 'The order was not paid' >&2\n  exit 1\n}\n"),
    ("a.twig", "<p>{{ a }}</p>\n<script>\n// Sends the money\nfunction pay() {\n"
               "  throw new Error('The order was not paid'); }\n</script>\n"),
    *((name, "<script>\n// Sends the money\nfunction pay() { throw new Error('The order was not paid'); }\n</script>\n")
      for name in ("a.html", "a.svelte", "a.vue")),
])
def test_a_function_alone(tmp_path, capsys, name, code):
    put(tmp_path, {name: code})
    one, = told(capsys, tmp_path)
    assert (one["name"], one["text"]) == ("pay", "Sends the money.")
    assert one["line"] == code[: code.index("Sends")].count("\n") + 1


CALLED = {
    "pay.py": 'def pay():\n    """Sends the money."""\n    raise OSError("The order was not paid")\n',
    "cart.py": 'class Cart:\n    """Holds what somebody buys."""\n    def done(self):\n        """Ends the sale."""\n'
               "        pay()\n",
}


def test_the_code_that_calls_it_comes_first(tmp_path, capsys):
    put(tmp_path, CALLED)
    assert [(one["text"], one["calls_it"]) for one in told(capsys, tmp_path)] == [
        ("Holds what somebody buys.", True), ("Ends the sale.", True), ("Sends the money.", False),
    ]
    main([str(tmp_path), "--find", "The order was not paid"])
    shown = capsys.readouterr().out
    part = shown.split("What was happening, from the comments in the code:\n")[1].split("\n\n")[0]
    assert part.splitlines() == [
        "      \u2022 Cart: Holds what somebody buys.", "      \u2022 done: Ends the sale.",
        "      \u2022 pay: Sends the money.   \u2190 the error is here",
    ]


def test_a_class_that_both_are_in_is_said_once_and_first(tmp_path, capsys):
    put(tmp_path, {"a.py": 'class Cart:\n    """Holds what somebody buys."""\n    def done(self):\n'
                           '        """Ends the sale."""\n        self.pay()\n    def pay(self):\n'
                           '        """Sends the money."""\n        raise OSError("The order was not paid")\n'})
    assert [one["name"] for one in told(capsys, tmp_path)] == ["Cart", "done", "pay"]


def test_a_test_that_calls_it_tells_nothing(tmp_path, capsys):
    test = 'def test_it():\n    """Looks at it."""\n    pay()\n'
    put(tmp_path, {"pay.py": CALLED["pay.py"], "tests/test_pay.py": test})
    assert [one["name"] for one in told(capsys, tmp_path)] == ["pay"]


def test_without_a_comment_the_part_is_not_shown(tmp_path, capsys):
    put(tmp_path, {"a.js": "// Not about the next one\n\n"
                           "function pay() { throw new Error('The order was not paid'); }\n"
                           "let a = 1; // beside\nfunction other() { throw new Error('The cart is not there'); }\n"})
    assert told(capsys, tmp_path) == [] and told(capsys, tmp_path, "The cart is not there") == []
    main([str(tmp_path), "--find", "The order was not paid"])
    assert "What was happening" not in capsys.readouterr().out


def test_a_scan_does_not_show_them(tmp_path, capsys):
    put(tmp_path, CALLED)
    main([str(tmp_path), "--all-messages"])
    assert "Sends the money" not in capsys.readouterr().out


def test_the_answer_is_the_same_from_what_was_kept(tmp_path, capsys):
    put(tmp_path / "code", CALLED)
    keep = ["--cache", str(tmp_path / "kept")]
    first = told(capsys, tmp_path / "code", "The order was not paid", *keep)
    assert first and told(capsys, tmp_path / "code", "The order was not paid", *keep) == first


def test_a_place_in_a_log(tmp_path, capsys):
    put(tmp_path, CALLED)
    main([str(tmp_path), "--find-at", "cart.py:5", "--format", "json"])
    one, = json.loads(capsys.readouterr().out)["found"]
    assert [comment["name"] for comment in one["comments"]] == ["Cart", "done"]
    main([str(tmp_path), "--find-at", "cart.py:5"])
    assert "Ends the sale.   \u2190 this is the place" in capsys.readouterr().out


def test_a_comment_cannot_write_a_line_of_the_report(tmp_path, capsys):
    made = "Hello \x1b[31m there.\n * ::error::x\n * \u2501\u2501 The whole search " + "\u2501 " * 90
    put(tmp_path, {"a.js": f"/**\n * {made}\n */\n"
                           "function pay() { throw new Error('The order was not paid'); }\n"})
    main([str(tmp_path), "--find", "The order was not paid"])
    shown = capsys.readouterr().out
    assert "\x1b" not in shown and shown.count("\n\u2501\u2501 The whole search") == 1
    assert not [line for line in shown.splitlines() if line.lstrip().startswith("::error")]


def test_comments_made_to_keep_it_busy_are_quick():
    for odd in ("<", "<a ", "{@link ", "<pre>", "*", "/", "```", "<summary>", " @", "&", "A", "\n", "- ", "'''"):
        assert len(what_it_says("/** " + odd * 300_000, ("f",))) <= MOST_KEPT + 4


def test_a_function_in_c(tmp_path, capsys):
    code = "/**\n * @brief Sends the money.\n */\nint\npay(int id)\n{\n  die(\"The order was not paid\");\n}\n"
    put(tmp_path, {"a.c": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [("function", "pay", "Sends the money.")]


def test_a_method_in_objective_c(tmp_path, capsys):
    code = "@implementation Shop\n/// Sends the money.\n- (void)pay:(int)id to:(NSString *)name\n{\n" \
           '  DDLogError(@"The order was not paid");\n}\n@end\n'
    put(tmp_path, {"Shop.m": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [
        ("function", "pay:to:", "Sends the money."),
    ]


def test_a_function_in_go(tmp_path, capsys):
    code = "package shop\n\n// Pay sends the money.\nfunc (s *Shop) Pay(id int) {\n" \
           '\tlog.Fatal("The order was not paid")\n}\n'
    put(tmp_path, {"shop.go": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [("function", "Pay", "Pay sends the money.")]


def test_a_function_in_kotlin(tmp_path, capsys):
    code = "/** Sells things. */\nclass Shop {\n  /**\n   * Sends the money.\n   * @param id the order\n   */\n" \
           '  @Synchronized\n  fun pay(id: Int) {\n    error("The order was not paid")\n  }\n}\n'
    put(tmp_path, {"Shop.kt": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [
        ("class", "Shop", "Sells things."), ("function", "pay", "Sends the money."),
    ]


def test_a_method_in_ruby(tmp_path, capsys):
    code = "# Sells things.\nclass Shop\n  # Sends the money.\n  #\n  # @param id [Integer] the order\n" \
           "  def pay(id)\n    raise Oops, 'The order was not paid'\n  end\nend\n"
    put(tmp_path, {"shop.rb": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [
        ("class", "Shop", "Sells things."), ("function", "pay", "Sends the money."),
    ]


def test_a_function_in_rust(tmp_path, capsys):
    code = "/// Sells things.\nimpl Shop {\n    /// Sends the money.\n    #[inline]\n    pub fn pay(&self) {\n" \
           "        bail!(\"The order was not paid\");\n    }\n}\n"
    put(tmp_path, {"shop.rs": code})
    found = told(capsys, tmp_path)
    assert [(one["kind"], one["name"], one["text"]) for one in found] == [
        ("class", "Shop", "Sells things."), ("function", "pay", "Sends the money."),
    ]


@pytest.mark.parametrize("name, code", [
    ("b.rb", "def run(order)\n  save_order order\nend\n"),
    ("b.kt", "fun run() {\n  save_order { it }\n}\n"),
    ("b.cs", "class A { void Run() {\n  save_order<Order>(x);\n} }\n"),
    ("b.cpp", "void run() {\n  save_order<Order>(x);\n}\n"),
    ("b.rs", "fn run() {\n  save_order::<Order>(x);\n}\n"),
    ("b.go", "package a\nfunc run() {\n  save_order[Order](x)\n}\n"),
])
def test_every_way_to_call_a_function_is_found(tmp_path, capsys, name, code):
    shows = {
        "rb": 'def save_order(o)\n  raise "Could not save"\nend\n',
        "kt": 'fun save_order(o: () -> Unit) {\n  throw IllegalStateException("Could not save")\n}\n',
        "cs": 'class B { void save_order<T>(T o) {\n  throw new Exception("Could not save");\n} }\n',
        "cpp": 'template <class T> void save_order(T o) {\n  throw std::runtime_error("Could not save");\n}\n',
        "rs": 'fn save_order<T>(o: T) {\n  panic!("Could not save");\n}\n',
        "go": 'package a\nfunc save_order[T any](o T) {\n  panic("Could not save")\n}\n',
    }[name.partition(".")[2]]
    (tmp_path / f"a{name[1:]}").write_text(shows)
    (tmp_path / name).write_text(code)
    main([str(tmp_path), "--find", "Could not save"])
    assert f"{name}, line " in capsys.readouterr().out


def test_no_line_of_a_comment_begins_with_a_command_for_a_build(tmp_path, capsys):
    for width in range(40, 90):
        words = "x" * width
        (tmp_path / "a.py").write_text(
            f'def save():\n    """Saves {words} ::error file=a.py::no ::add-mask::a."""\n'
            '    raise ValueError("Not saved")\n'
        )
        main([str(tmp_path), "--find", "Not saved"])
        assert not [line for line in capsys.readouterr().out.splitlines() if re.match(r"\s*::\w", line)], width


def test_each_place_gets_the_comments_around_it(tmp_path, capsys):
    one = (
        'class C{0}:\n  """Sells the goods of shop {0}."""\n  def f(self):\n'
        '    """Puts order {0} away."""\n    raise ValueError("Not saved")\n'
    )
    (tmp_path / "a.py").write_text("".join(one.format(number) for number in range(300)))
    main([str(tmp_path), "--find", "Not saved", "--limit", "0", "--format", "json"])
    found = json.loads(capsys.readouterr().out)["found"]
    assert [[told["text"] for told in place["comments"]] for place in found] == [
        [f"Sells the goods of shop {number}.", f"Puts order {number} away."] for number in range(300)
    ]


def test_the_comments_around_many_places_are_found_quickly():
    def told(first, last, name):
        return Told(first, last, "function", name, "", first)

    inside = [told(1, 100_000, "outer"), *(told(n, n + 2, str(n)) for n in range(10, 90_000, 3))]
    begun = time.process_time()
    found = _nearest(inside, frozenset(range(1, 90_001)))
    assert time.process_time() - begun < 4
    assert [found[line]["function"].name for line in (5, 10, 12, 13, 90_000)] == ["outer", "10", "10", "13", "outer"]
    # Of two that are as large, the one that comes last.
    assert _nearest([told(1, 1, "a"), told(1, 1, "b")], frozenset({1}))[1]["function"].name == "b"
