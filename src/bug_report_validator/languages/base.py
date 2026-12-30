"""What every language pack shares: the walk over the tree and the bookkeeping."""

from __future__ import annotations

import re
from dataclasses import dataclass

from tree_sitter import Language, Node, Parser

from ..model import CALLER, FileFacts, Function, Handler, Message, Report, Suppression
from ..rules import CallRule, Rules

ACCEPT = re.compile(r"bug-report:\s*ok\b[\s:-]*(.*)", re.IGNORECASE)

# A message nested deeper than this is read as an unknown value.
MAX_DEPTH = 100


def text_of(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None else ""


def line_of(node: Node) -> int:
    return node.start_point[0] + 1


def mentions(source: str, names: set[str]) -> bool:
    return any(re.search(rf"(?<![\w$]){re.escape(name)}(?!\w)", source) for name in names)


@dataclass
class Arguments:
    """The arguments of a call, split into positional and named."""

    positional: list[Node]
    named: dict[str, Node]
    source: str

    def pick(self, rule: CallRule) -> Node | None:
        if rule.keyword and rule.keyword in self.named:
            return self.named[rule.keyword]
        if rule.message is not None and rule.message < len(self.positional):
            return self.positional[rule.message]
        return None


class LanguagePack:
    name = ""
    extensions: tuple[str, ...] = ()
    rule_pack = ""
    function_types: frozenset[str] = frozenset()
    handler_type = ""
    comment_type = "comment"

    def __init__(self) -> None:
        self._language: Language | None = None

    def grammar(self) -> object:
        raise NotImplementedError

    def visit(self, node: Node, state: State) -> None:
        """Records what `node` reports, raises or hides."""
        raise NotImplementedError

    def read_function(self, node: Node) -> Function:
        raise NotImplementedError

    def read_handler(self, node: Node) -> Handler:
        raise NotImplementedError

    def fill_message(self, node: Node, message: Message, rules: Rules, depth: int = 0) -> None:
        """Adds the text and values of an expression to `message`."""
        raise NotImplementedError

    def read(self, source: bytes, rules: Rules) -> FileFacts:
        if self._language is None:
            self._language = Language(self.grammar())
        tree = Parser(self._language).parse(source)
        facts = FileFacts(has_syntax_errors=tree.root_node.has_error)
        # An explicit stack: generated code can nest deeper than Python's own limit.
        stack: list[tuple[Node, Function | None, Handler | None]] = [(tree.root_node, None, None)]
        while stack:
            node, function, handler = stack.pop()
            if node.type == self.comment_type:
                found = ACCEPT.search(text_of(node))
                if found:
                    reason = re.sub(r"\s*\*/\s*$", "", found.group(1)).strip()
                    facts.accepted[line_of(node)] = reason
                continue
            if node.type in self.function_types:
                function = self.read_function(node)
            elif node.type == self.handler_type:
                parent, handler = handler, self.read_handler(node)
                handler.parent, handler.function = parent, function
                facts.handlers.append(handler)
            self.visit(node, State(self, facts, rules, function, handler))
            stack.extend((child, function, handler) for child in reversed(node.children))
        return facts


@dataclass
class State:
    """Where the walk is, with the helpers that record a fact found there."""

    pack: LanguagePack
    facts: FileFacts
    rules: Rules
    function: Function | None
    handler: Handler | None

    def error_names(self) -> set[str]:
        if self.handler is None:
            return set()
        return set().union(*(h.error_names for h in self.handler.chain()))

    def note_assignment(self, name: str, value: str) -> None:
        """A name set from the caught error stands for that error afterwards."""
        if self.handler is not None and mentions(value, self.error_names()):
            self.handler.error_names.add(name)

    def note_error_use(self) -> None:
        for handler in self.handler.chain() if self.handler else ():
            handler.uses_error = True

    def note_raise(self) -> None:
        for handler in self.handler.chain() if self.handler else ():
            handler.raises = True

    def suppress(self, node: Node) -> None:
        self.facts.suppressions.append(Suppression(line_of(node), text_of(node), self.function))

    def report(self, node: Node, call: str, rule: CallRule, arguments: Arguments, has_cause: bool) -> None:
        picked = arguments.pick(rule)
        message = None
        if picked is not None:
            message = Message()
            self.pack.fill_message(picked, message, self.rules)
            # Values handed over beside the message: logging arguments and
            # placeholder arrays.
            for extra in arguments.positional:
                if extra.start_byte > picked.end_byte:
                    message.values += self.pack.values_in(extra)
        cause = has_cause or rule.has_cause or mentions(arguments.source, self.error_names())
        if rule.text_only and not (cause or (message and message.literal.strip())):
            return
        report = Report(
            line_of(node), text_of(node), call, rule.goes_to, message, cause,
            self.function, self.handler, rule.scored,
        )
        self.facts.reports.append(report)
        for handler in self.handler.chain() if self.handler else ():
            handler.reports.append(report)


RAISED = CallRule(names=frozenset(), goes_to=CALLER)
