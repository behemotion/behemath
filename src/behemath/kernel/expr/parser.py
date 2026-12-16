"""Recursive-descent parser with an explicit depth counter (spec 5.2, 9).

The `expression` loop covers both `+ -` and `* /`, and `unary` covers prefix signs and `^`, so a
nesting level costs three Python frames and `max_depth` stays far below the recursion limit.
Every recursive cycle passes through `_unary`, which counts depth.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from fractions import Fraction

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.tokens import Kind, Token, tokenize
from behemath.kernel.expr.tree import Binary, Call, Equation, Name, Node, Number, Unary
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, canonical

_OPERAND_STARTS = (Kind.NUM, Kind.NAME, Kind.LPAREN)
_E_NAME = re.compile(r"[eE][0-9]*")


def _error(message: str, hint: str, token: Token) -> InvalidInput:
    return InvalidInput(f"{message} at position {token.pos + 1}", hint=hint)


class _Parser:
    def __init__(self, text: str, tokens: list[Token], limits: Limits, symbolic: bool) -> None:
        self.text = text
        self.tokens = tokens
        self.limits = limits
        self.symbolic = symbolic
        self.i = 0

    @property
    def current(self) -> Token:
        return self.tokens[self.i]

    def advance(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def too_deep(self) -> LimitExceeded:
        return LimitExceeded(
            "expression is nested too deeply",
            hint=(
                f"simplify the nesting (the budget is {self.limits.max_depth} units; "
                "a parenthesis or a function call costs two)"
            ),
        )

    def charge(self, depth: int) -> int:
        """One more level of nesting; each re-entry that adds Python frames pays."""
        if depth + 1 > self.limits.max_depth:
            raise self.too_deep()
        return depth + 1

    def unexpected(self) -> InvalidInput:
        """The error for a token that cannot follow the operand just parsed."""
        token = self.current
        before = self.tokens[self.i - 1]
        if token.kind in _OPERAND_STARTS:
            notation = self.e_notation(before, token)
            if notation is not None:
                return _error(f"`{notation[0]}` is e-notation", notation[1], before)
            return _error(
                f"an operator is missing between `{before.text}` and `{token.text}`",
                f"write `{before.text} * {token.text}` to multiply",
                token,
            )
        if token.kind is Kind.RPAREN:
            return _error("unbalanced parentheses: extra `)`", "remove it or add a `(`", token)
        if token.kind is Kind.SEP:
            return _error(
                f"unexpected separator `{token.text}`",
                "`;` belongs between function arguments, as in max(1; 2)",
                token,
            )
        if token.kind is Kind.EQ:
            return _error("unexpected `=`", "pass one expression, not an equation", token)
        return _error("unexpected end of expression", "check the expression", token)

    def e_notation(self, number: Token, name: Token) -> tuple[str, str] | None:
        """`1e3`, `2.5E-3`: the written text and a hint with the plain forms, or None."""
        if (
            number.kind is not Kind.NUM
            or number.value is None
            or name.kind is not Kind.NAME
            or name.pos != number.end
            or _E_NAME.fullmatch(name.text) is None
        ):
            return None
        digits, end = name.text[1:], name.end
        if not digits:
            if self.i + 2 >= len(self.tokens):
                return None
            sign, after = self.tokens[self.i + 1], self.tokens[self.i + 2]
            if not (
                sign.kind is Kind.OP
                and sign.text in "+-"
                and after.kind is Kind.NUM
                and sign.pos == name.end
                and after.pos == sign.end
                and after.text.isdigit()
            ):
                return None
            digits, end = ("-" if sign.text == "-" else "") + after.text, after.end
        exponent = int(digits)
        power = f"10^{exponent}" if exponent >= 0 else f"10^({exponent})"
        written = self.text[number.pos : end]
        if abs(exponent) <= 50:
            plain = canonical(number.value * Fraction(10) ** exponent)
            return written, f"write {plain} or {number.text}*{power}"
        return written, f"write {number.text}*{power}"

    def expression(self, depth: int) -> Node:
        """sum of products; one loop handles both precedence levels."""
        total: Node | None = None
        pending = ""
        term = self.unary(depth)
        while True:
            token = self.current
            if token.kind is Kind.OP and token.text in "*/":
                self.advance()
                right = self.unary(depth)
                term = Binary(token.text, term, right, term.pos, right.end)
            elif self.is_implicit_multiplication():
                right = self.unary(depth)
                term = Binary("*", term, right, term.pos, right.end)
            elif token.kind is Kind.OP and token.text in "+-":
                self.advance()
                total = term if total is None else Binary(pending, total, term, total.pos, term.end)
                pending = token.text
                term = self.unary(depth)
            else:
                break
        if total is None:
            return term
        return Binary(pending, total, term, total.pos, term.end)

    def is_implicit_multiplication(self) -> bool:
        return (
            self.symbolic
            and self.tokens[self.i - 1].kind is Kind.NUM
            and self.current.kind in (Kind.NAME, Kind.LPAREN)
        )

    def unary(self, depth: int) -> Node:
        prefixes: list[Token] = []
        depth += 1
        while self.current.kind is Kind.OP and self.current.text in "+-":
            prefixes.append(self.advance())
            depth += 1
        if depth > self.limits.max_depth:
            raise self.too_deep()
        node = self.atom(depth)
        if self.current.kind is Kind.OP and self.current.text == "^":
            self.advance()
            exponent = self.unary(depth)
            node = Binary("^", node, exponent, node.pos, exponent.end)
        for prefix in reversed(prefixes):
            node = Unary(prefix.text, node, prefix.pos, node.end)
        return node

    def operand_missing(self) -> InvalidInput:
        token = self.current
        if token.kind is Kind.END:
            before = self.tokens[self.i - 1]
            hint = "finish the expression"
            if (
                not self.symbolic
                and before.kind is Kind.OP
                and before.end - before.pos == 1
                and self.text[before.pos] in "xX\u0445\u0425"
            ):
                hint = (
                    "`x` between operands means multiplication; "
                    "pass x in vars to use it as a variable"
                )
            return _error("an operand is missing at the end", hint, token)
        return _error(
            f"an operand is missing before `{token.text}`", "write a number, a name or `(`", token
        )

    def atom(self, depth: int) -> Node:
        token = self.current
        if token.kind is Kind.NUM:
            self.advance()
            assert token.value is not None
            return Number(token.value, token.pos, token.end)
        if token.kind is Kind.NAME:
            self.advance()
            if self.current.kind is Kind.LPAREN:
                return self.call(token, depth)
            return Name(token.text, token.pos, token.end)
        if token.kind is Kind.LPAREN:
            self.advance()
            inner = self.expression(self.charge(depth))
            self.close_paren(token)
            return inner  # the node keeps the span of its contents, without the parentheses
        raise self.operand_missing()

    def close_paren(self, opener: Token) -> Token:
        if self.current.kind is Kind.RPAREN:
            return self.advance()
        if self.current.kind is Kind.END:
            raise _error(
                "unbalanced parentheses: `(` is never closed",
                "add the missing `)`",
                opener,
            )
        raise self.unexpected()

    def call(self, name: Token, depth: int) -> Node:
        opener = self.advance()
        depth = self.charge(depth)
        args = [self.expression(depth)]
        while self.current.kind is Kind.SEP:
            self.advance()
            args.append(self.expression(depth))
        close = self.close_paren(opener)
        return Call(name.text, tuple(args), name.pos, close.end)

    def expect_end(self) -> None:
        if self.current.kind is not Kind.END:
            raise self.unexpected()


def _prepare(
    text: str,
    locale: Locale,
    limits: Limits,
    declared: Collection[str],
    symbolic: bool,
) -> _Parser:
    if len(text) > limits.max_expression_chars:
        raise LimitExceeded(
            "expression is too long",
            hint=f"{len(text)} characters, the limit is {limits.max_expression_chars}",
        )
    tokens = tokenize(text, locale, declared=declared, symbolic=symbolic)
    if tokens[0].kind is Kind.END:
        raise InvalidInput("empty expression", hint="write an expression such as `2 + 3`")
    return _Parser(text, tokens, limits, symbolic)


def parse_expression(
    text: str,
    locale: Locale,
    limits: Limits,
    *,
    declared: Collection[str] = (),
    symbolic: bool = False,
) -> Node:
    parser = _prepare(text, locale, limits, declared, symbolic)
    try:
        node = parser.expression(0)
    except RecursionError:
        raise parser.too_deep() from None
    parser.expect_end()
    return node


def parse_equation(
    text: str,
    locale: Locale,
    limits: Limits,
    *,
    declared: Collection[str] = (),
) -> Equation:
    parser = _prepare(text, locale, limits, declared, True)
    try:
        left = parser.expression(0)
    except RecursionError:
        raise parser.too_deep() from None
    if parser.current.kind is not Kind.EQ:
        if parser.current.kind is Kind.END:
            raise _error("an equation needs `=`", "write `left = right`", parser.current)
        raise parser.unexpected()
    parser.advance()
    try:
        right = parser.expression(0)
    except RecursionError:
        raise parser.too_deep() from None
    if parser.current.kind is Kind.EQ:
        raise _error("an equation has more than one `=`", "use exactly one `=`", parser.current)
    parser.expect_end()
    return Equation(left, right, left.pos, right.end)
