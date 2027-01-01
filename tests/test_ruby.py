"""Ruby: what reports an error, errors that are caught and left, and where the text of a message is written."""

import time

import pytest

from error_message_scanner.linked import Known
from error_message_scanner.scan import scan, scan_source


def read(code, name="shop.rb"):
    return scan_source(name, f"{code}\n".encode())


def rules(code):
    return [finding.rule for finding in read(code).findings]


def texts(code):
    return [message.text for message in read(code).messages]


def project(folder, files, **options):
    for name, code in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(code)
    return scan(folder, all_messages=True, **options)


@pytest.mark.parametrize("line, goes_to", [
    ("raise 'order failed'", "caller"),
    ("fail 'order failed'", "caller"),
    ("raise Oops, 'order failed'", "caller"),
    ("raise Shop::Oops.new('order failed')", "caller"),
    ("raise Oops.new(code: 5), 'order failed', caller", "caller"),
    ("raise(Oops, 'order failed') unless paid", "caller"),
    ("raise Oops, 'order failed'.freeze", "caller"),
    ("raise Oops, 'order ' \\\n  'failed'", "caller"),
    ("raise Oops, 'order ' + 'failed'", "caller"),
    ("raise Oops, %q(order failed)", "caller"),
    ("raise Oops, ['order', 'failed'].join(' ')", "caller"),
    ("raise Oops, <<~TEXT\n  order failed\nTEXT", "caller"),
    ("raise Oops, _('order failed')", "caller"),
    ("done(ShopError.new('order failed'))", "caller"),
    ("logger.error 'order failed'", "log"),
    ("Rails.logger.warn('order failed')", "log"),
    ("@logger&.fatal('order failed')", "log"),
    ("logger.error { 'order failed' }", "log"),
    ("logger.error('billing') do\n  'order failed'\nend", "log"),
    ("Jekyll.logger.error 'order', 'failed'", "log"),
    ("Sentry.capture_message('order failed')", "log"),
    ("warn 'order failed'", "console"),
    ("$stderr.puts 'order failed'", "console"),
    ("STDERR.print('order failed')", "console"),
    ("$stderr << 'order failed'", "console"),
    ("begin; f; rescue Oops; puts 'order failed'; end", "console"),
    ("abort 'order failed'", "screen"),
    ("halt 404, 'order failed'", "screen"),
    ("error!('order failed', 400)", "screen"),
    ("error!({ message: 'order failed' }, 400)", "screen"),
    ("render json: { error: 'order failed' }, status: :not_found", "screen"),
    ("render json: { error: 'order failed' }.to_json", "screen"),
    ("render json: { errors: [{ a: 1 }, 'order failed'] }", "screen"),
    ("render json: { data: { message: 'order failed' } }, status: 422", "screen"),
    ("render plain: 'order failed', status: 500", "screen"),
    ("redirect_to orders_path, alert: 'order failed'", "screen"),
    ("redirect_back(fallback_location: a, flash: { error: 'order failed' })", "screen"),
    ("flash[:error] = 'order failed'", "screen"),
    ("flash.now['alert'] = 'order failed'", "screen"),
    ("errors.add(:base, 'order failed')", "screen"),
    ("order.errors.add(:total, :bad, message: 'order failed')", "screen"),
    ("errors[:base] << 'order failed'", "screen"),
    ("validates :total, presence: { message: 'order failed' }", "screen"),
    ("validates_presence_of :total, message: 'order failed'", "screen"),
    ("UI.user_error!('order failed')", "screen"),
])
def test_what_reports_an_error(line, goes_to):
    found = [one for one in read(line).messages if one.text]
    assert [(" ".join(one.text.split()), one.goes_to) for one in found] == [("order failed", goes_to)]


@pytest.mark.parametrize("line", [
    "puts 'order failed'", "logger.info 'order failed'", "text = 'order failed'", "list << 'order failed'",
    "errors << 'order failed'", "render json: { message: 'order failed' }", "flash[:notice] = 'order failed'",
    "redirect_to orders_path, notice: 'order failed'", "abort", "halt 404", "errors.add(:total, :blank)",
    "validates :total, presence: true", "fail(:invalid)", "ShopError.new", "blog.error 'order failed'",
    "validates :total, presence: { message: ->(order, data) { 'order failed' } }",
])
def test_what_is_no_error_message(line):
    assert texts(line) == []


@pytest.mark.parametrize("code", [
    "begin\n  f\nrescue\nend",
    "begin\n  f\nrescue => e\n  nil\nend",
    "begin\n  f\nrescue StandardError\n  false\nend",
    "begin\n  f\nrescue Oops, Exception\n  @done = true\nend",
    "begin\n  f\nrescue Oops\n  # it is fine\nend",
    "list.each do |a|\n  f(a)\nrescue Oops\n  next\nend",
    "def f\n  g\nrescue\n  0\nensure\n  close\nend",
    "def f = g rescue nil",
    "price = load_price rescue 0",
    "begin; f; rescue; transferred(1); end",
    "class A\n  rescue_from StandardError do |e|\n    head :ok\n  end\nend",
])
def test_an_error_that_is_caught_and_left(code):
    assert rules(code) == ["silent-catch"]


@pytest.mark.parametrize("code", [
    "begin; f; rescue => e; raise; end",
    "begin; f; rescue => e; raise e; end",
    "begin; f; rescue => e; report(e); end",
    "begin; f; rescue => @error; log(@error); end",
    "begin; f; rescue; log($!); end",
    "begin; f; rescue => e; text = e.message; log(text); end",
    "begin; f; rescue; render_not_found; end",
    "begin; f; rescue; render :new, status: :unprocessable_entity; end",
    "begin; f; rescue; head :bad_request; end",
    "begin; f; rescue; exit 1; end",
    "begin; f; rescue; failed.increment; end",
    "begin; f; rescue; [:error, 5]; end",
    "begin; f; rescue; { error: 5 }; end",
    "begin; f; rescue; 'could not load it'; end",
    "begin; f; rescue Oops; nil; end",
    "begin; f; rescue Oops; retry; end",
    "begin; f; rescue Interrupt; end",
    "begin; f; rescue Errno::EEXIST, Errno::ESRCH; end",
    "a = Integer(b) rescue nil",
    "a = Date.parse(b) rescue nil",
    "def valid?\n  parse\n  true\nrescue\n  false\nend",
    "logger.error(a) rescue nil",
    "class A\n  rescue_from Oops, with: :gone\nend",
    "class A\n  rescue_from Oops do |e|\n    tell(e)\n  end\nend",
    "begin\n  f\nrescue => e\n  # error-scan: ok it is optional\nend",
    "f rescue nil # error-scan: ok it is optional",
])
def test_an_error_that_is_told_or_kept(code):
    assert [one.rule for one in read(code).findings if one.rule == "silent-catch"] == []


def test_every_rescue_is_looked_at():
    code = "begin\n  f\nrescue A => e\n  log(e)\nrescue B\nrescue => e\n  nil\nelse\n  g\nensure\n  h\nend"
    assert [(one.line, one.severity) for one in read(code).findings] == [(5, "medium"), (6, "high")]


@pytest.mark.parametrize("code, said", [
    ("def f\n  g\nensure\n  return 5\nend", "`return` in `ensure`"),
    ("Thread.report_on_exception = false", "says nothing"),
    ("suppress(StandardError) { f }", "switches off errors"),
])
def test_an_error_that_is_switched_off(code, said):
    [found] = read(code).findings
    assert found.rule == "suppressed-error" and said in found.problem
    assert "# error-scan: ok" in found.suggestion


@pytest.mark.parametrize("code", [
    "def f\n  g\nensure\n  list.each { |a| return a }\nend", "def f\n  return g\nensure\n  close\nend",
    "suppress(Oops) { f }", "Thread.report_on_exception = true",
])
def test_an_error_that_is_not_switched_off(code):
    assert rules(code) == []


def test_ruby_keeps_the_first_error_by_itself():
    code = "begin\n  f\nrescue => e\n  raise Oops, 'The order {} was not saved, try again'{}\nend"
    assert "lost-cause" not in rules(code.format(5, ""))
    [lost] = [one for one in read(code.format(5, ", cause: nil")).findings if one.rule == "lost-cause"]
    assert "Take out `cause: nil`" in lost.suggestion


@pytest.mark.parametrize("name, rule", [
    ("StandardError", ["no-message"]), ("ArgumentError", ["no-message"]), ("RuntimeError", ["no-message"]),
    ("NotImplementedError", []), ("Shop::Gone", []),
])
def test_an_error_without_a_text(name, rule):
    assert rules(f"raise {name}") == rule


def test_the_values_in_a_text():
    [message] = read("raise Oops, \"Order #{id} of #{shop.name} failed\"").messages
    assert message.text == "Order {id} of {shop.name} failed"
    for text in ("'Order %s failed' % id", "format('Order %s failed', id)", "'Order %<a>s failed' % { a: id }"):
        [message] = read(f"raise Oops, {text}").messages
        assert "which item" not in message.missing, text
    assert "which item" in read("raise Oops, 'Order failed'").messages[0].missing


def test_an_error_shown_to_a_person():
    found = read("begin; f; rescue => e; render json: { error: e.message }, status: 500; end").findings
    assert [one.rule for one in found] == ["raw-error-on-screen"]
    assert texts("begin; f; rescue => e; logger.error(\"Order #{id}: #{e}\"); logger.error(e.backtrace.join); end") == [
        "Order {id}: {e}"
    ]


def test_a_better_message():
    [found] = read("def save_order(order_id)\n  f\nrescue => e\n  nil\nend").findings
    assert found.suggested_message == "Could not save the order {order_id}: {e.message}."
    # There is no order to name where the test says that there is none.
    for test in ("unless order_id", "if order_id.nil?", "if !order_id", "if order_id.blank?"):
        [found] = read(f"def load_order(order_id)\n  raise Oops, 'Order not found' {test}\nend").findings
        assert "{order_id}" not in found.suggestion, test
    [found] = read("def load_order(order_id)\n  raise Oops, 'Order not found' unless order_id > 5\nend").findings
    assert "{order_id}" in found.suggested_message


@pytest.mark.parametrize("code, expected", [
    ("text = 'It broke'\nraise Oops, text", ["It broke"]),
    ("TEXT = 'It broke'.freeze\ndef f\n  raise Oops, TEXT\nend", ["It broke"]),
    ("def text = 'It broke'\ndef f\n  raise Oops, text\nend", ["It broke"]),
    ("def text(a)\n  return 'It broke' if a\n  'It fell'\nend\ndef f\n  raise Oops, text(1)\nend",
     ["It broke", "It fell"]),
    ("class A\n  TEXT = 'It broke'\n  def f; raise Oops, TEXT; end\nend", ["It broke"]),
    ("module B\n  TEXT = 'It broke'\n  class A\n    def f; raise Oops, TEXT; end\n  end\nend", ["It broke"]),
    ("class A\n  def initialize; @text = 'It broke'; end\n  def f; raise Oops, @text; end\nend", ["It broke"]),
    ("text = 'One thing'\ntext = 'It broke'\nraise Oops, text", ["It broke"]),
    ("text = a ? 'It broke' : 'It fell'\nraise Oops, text", ["It broke", "It fell"]),
    ("text = if a then 'It broke' else 'It fell' end\nraise Oops, text", ["It broke", "It fell"]),
    ("case a\nwhen 1 then text = 'It broke'\nelse text = 'It fell'\nend\nraise Oops, text", ["It broke", "It fell"]),
    ("def f(text = nil)\n  text ||= 'It broke'\n  raise Oops, text\nend", ["It broke", None]),
    ("text = 'It broke'\nlist.each { |a| text = a }\nraise Oops, text", ["It broke", None]),
    # A method knows nothing of a variable outside it.
    ("text = 'It broke'\ndef f\n  raise Oops, text\nend", [None]),
    ("def f(a)\n  a.each { |text| raise Oops, text }\nend", [None]),
    ("f = ->(a) { return 'It broke' }\ndef g\n  raise Oops, f\nend", [None]),
])
def test_a_text_that_is_kept_somewhere(code, expected):
    found = texts(code)
    assert sorted(map(str, found)) == sorted(map(str, expected))


def test_a_method_that_hands_its_text_on():
    code = "class A\n  def stop(text, code: 1)\n    raise Oops, text\n  end\n  def f\n    stop('It broke')\n  end\n"
    code += "  def tell(text:)\n    logger.error(text)\n  end\n  def g\n    self.tell(text: 'It fell')\n  end\nend"
    found = {one.text: one.call for one in read(code).messages if one.text}
    assert found == {"It broke": "stop", "It fell": "self.tell"}


@pytest.mark.parametrize("body", [
    "def initialize(id)\n    super(\"It broke at #{id}\")\n  end",
    "def initialize(text = 'It broke at once')\n    super\n  end",
    "def message\n    'It broke at once'\n  end",
])
def test_an_error_that_writes_its_own_text(body):
    shown = read(f"class Oops < StandardError\n  {body}\nend\ndef f\n  raise Oops.new(5)\nend").messages
    assert shown[0].text.startswith("It broke at")
    assert shown[1].text is None and "written in the class" in shown[1].reason


TEXTS = """module Shop
  module Texts
    FAILED = 'It broke'.freeze
    def self.gone
      'It is gone'
    end
  end
  LIMIT = 'It is full'
  class Oops < StandardError
    def initialize(id)
      super("It fell at #{id}")
    end
  end
end
"""


def test_texts_in_other_files(tmp_path):
    result = project(tmp_path, {
        "lib/texts.rb": TEXTS,
        "lib/help.rb": "module Shop\n  module Help\n    def stop(text)\n      logger.error text\n    end\n"
                       "    def own\n      'It is odd'\n    end\n  end\nend\n",
        "lib/base.rb": "class Shop::Base\n  def deny(text)\n    render json: { error: text }, status: 403\n  end\n"
                       "end\n",
        "lib/top.rb": "def die_now(text)\n  abort text\nend\n",
        "app/order.rb": "module Shop\n  class Order < Base\n    include Help\n"
                        "    def a; raise Gone, Texts::FAILED; end\n    def b; raise Gone, Shop::Texts.gone; end\n"
                        "    def c; raise Gone, LIMIT; end\n    def d; raise Oops.new(4); end\n"
                        "    def e; stop('It stops'); end\n    def f; deny('It is closed'); end\n"
                        "    def g; raise Gone, own; end\n    def h; die_now('It dies'); end\n  end\nend\n",
    })
    found = {one.line: one for one in result.messages if one.path == "app/order.rb"}
    assert {line: one.text for line, one in found.items()} == {
        4: "It broke", 5: "It is gone", 6: "It is full", 7: None, 8: "It stops", 9: "It is closed", 10: "It is odd",
        11: "It dies",
    }
    assert (found[4].written_path, found[4].written_line) == ("lib/texts.rb", 3)
    assert (found[7].written_path, found[7].written_line) == ("lib/texts.rb", 11)
    assert found[9].goes_to == "screen" and found[11].goes_to == "screen"


def test_a_class_that_is_opened_in_two_files(tmp_path):
    result = project(tmp_path, {
        "a.rb": "class Shop\n  TEXT = 'It broke'\n  def stop(text); raise Oops, text; end\nend\n",
        "b.rb": "class Shop\n  def f; raise Oops, TEXT; end\n  def g; stop('It fell'); end\nend\n",
    })
    assert [one.text for one in result.messages if one.path == "b.rb"] == ["It broke", "It fell"]


def test_two_classes_of_one_name_are_told_apart(tmp_path):
    result = project(tmp_path, {
        "a.rb": "module A\n  class Texts\n    FAILED = 'It broke'\n  end\nend\n",
        "b.rb": "module B\n  class Texts\n    FAILED = 'It fell'\n  end\nend\n",
        "c.rb": "module B\n  class Shop\n    def f; raise Oops, Texts::FAILED; end\n"
                "    def g; raise Oops, A::Texts::FAILED; end\n"
                "  end\nend\n",
        "d.rb": "class Other\n  def h; raise Oops, Texts::FAILED; end\nend\n",
    })
    found = {one.line: one.text for one in result.messages if one.path in ("c.rb", "d.rb")}
    assert found == {3: "It fell", 4: "It broke", 2: None}


def test_files_that_are_ruby_by_name(tmp_path):
    code = "raise 'It broke'\n"
    names = ("Rakefile", "Gemfile", "a.rake", "b.gemspec", "config.ru")
    result = project(tmp_path, {**dict.fromkeys(names, code), "tool": f"#!/usr/bin/env ruby\n{code}", "Readme": code,
                                "a.html.erb": "<%= 5 %>"})
    assert result.languages == {"Ruby": 6} and result.unchecked == {"ERB": 1}
    assert len(result.messages) == 6


def test_code_that_is_cut_off_is_read_as_far_as_it_goes():
    result = read("raise 'It broke'\ndef f(\n  raise 'x")
    assert result.partly_read and result.messages[0].text == "It broke"


@pytest.mark.parametrize("code", [
    "raise Oops, " + " + ".join(["'a b'"] * 5_000),
    "f(" * 3_000 + ")" * 3_000,
    "a rescue " * 3_000 + "b",
    "begin\n" * 2_000 + "f\n" + "rescue => e\nend\n" * 2_000,
    "class A\n" * 2_000 + "end\n" * 2_000,
    "raise Oops, <<~A\n  It broke\nA\n" * 3_000,
    "f(" + "<<A, " * 2_000 + "1)\n" + "x\nA\n" * 2_000,
    "module M\n  include N\nend\n" * 4_000,
    "def f\n" + "  if a then text = 'x y' else text = 'z w' end\n" * 3_000 + "  raise Oops, text\nend",
    "a" + ".b" * 20_000,
    "x = " + "a ? 'b c' : " * 2_000 + "'d e'\nraise Oops, x",
])
def test_code_that_is_made_to_be_slow(code):
    start = time.process_time()
    assert not read(code).problem
    assert time.process_time() - start < 8


def test_a_class_that_includes_thousands_of_modules_keeps_nobody_busy(tmp_path, monkeypatch):
    for number in range(10):
        many = "".join(f"  include M{number}x{one}\n" for one in range(1_500))
        (tmp_path / f"big{number}.rb").write_text(f"class Big\n{many}end\n")
    (tmp_path / "a.rb").write_text("def a\n  raise Big\nend\n")
    asked, real = [], Known._home
    monkeypatch.setattr(Known, "_home", lambda self, *of: (asked.append(of), real(self, *of))[1])
    scan(tmp_path)
    assert 0 < len(asked) < 5_000
