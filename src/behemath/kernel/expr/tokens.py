"""The tokenizer: iterative, never evaluates text (spec 5.2.1, 9)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction

from behemath.kernel.errors import InvalidInput
from behemath.kernel.numbers import SPACES, Locale, scan_exponent, scan_number, scan_suffix


class Kind(Enum):
    NUM = "NUM"
    NAME = "NAME"
    OP = "OP"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    SEP = "SEP"
    EQ = "EQ"
    BANG = "BANG"
    DEG = "DEG"
    END = "END"


@dataclass(frozen=True)
class Token:
    kind: Kind
    text: str
    pos: int
    end: int
    value: Fraction | None = None


_DIGITS = "0123456789"
_BLANKS = SPACES + "\t\n\r"
_OPERATORS = {
    "+": "+",
    "-": "-",
    "−": "-",
    "*": "*",
    "×": "*",
    "·": "*",
    "/": "/",
    "÷": "/",
    "^": "^",
}
_TIMES_LETTERS = "xXхХ"  # Latin x, X and Cyrillic х, Х
_OPERAND_ENDS = (Kind.NUM, Kind.RPAREN, Kind.NAME)


def _unexpected(text: str, pos: int) -> InvalidInput:
    ch = text[pos]
    if ch == ".":
        hint = "write 0.5, not .5"
    elif ch == "°":
        hint = "`°` goes directly after a number: `30°`"
    else:
        hint = "allowed: numbers, names, + - * / ^ ! ( ) and ; between function arguments"
    return InvalidInput(f"unexpected character {ch!r} at position {pos + 1}", hint=hint)


def _degree_end(text: str, pos: int, declared: Collection[str], symbolic: bool) -> int | None:
    """The end of a degree mark directly after a number (`°`, or the word `deg` outside the
    symbolic verbs), under the scale-word rule: one optional space before it, no letter after
    the word, and a declared name `deg` wins."""
    start = pos + 1 if pos < len(text) and text[pos] in SPACES else pos
    if text[start : start + 1] == "°":
        return start + 1
    if symbolic or "deg" in declared or text[start : start + 3] != "deg":
        return None
    stop = start + 3
    if stop < len(text) and (_is_name_start(text[stop]) or text[stop] in _DIGITS):
        return None
    return stop


def _is_name_start(ch: str) -> bool:
    return ch.isalpha() or ch == "_"


def _identifier_at(text: str, pos: int) -> str:
    end = pos + 1
    while end < len(text) and (_is_name_start(text[end]) or text[end] in _DIGITS):
        end += 1
    return text[pos:end]


def _ambiguous_x(identifier: str) -> InvalidInput:
    return InvalidInput(
        f"ambiguous `{identifier}`",
        hint=f"write `*` to multiply, or pass `{identifier}` in vars",
    )


def tokenize(
    text: str,
    locale: Locale,
    *,
    declared: Collection[str] = (),
    symbolic: bool = False,
) -> list[Token]:
    """Split `text` into tokens; the list always ends with an END token."""
    tokens: list[Token] = []
    calls: list[bool] = []  # one entry per open parenthesis: is it a function call's?
    pos = 0
    size = len(text)
    while pos < size:
        ch = text[pos]
        if ch in _BLANKS:
            pos += 1
            continue
        previous = tokens[-1].kind if tokens else None
        if ch in _DIGITS:
            value, end = scan_number(text, pos, locale, in_call=any(calls))
            found = scan_exponent(text, end, declared)
            if found is not None:
                value *= Fraction(10) ** found[0]
                end = found[1]
            if not symbolic:
                multiplier, end = scan_suffix(text, end, declared)
                value *= multiplier
            tokens.append(Token(Kind.NUM, text[pos:end], pos, end, value))
            degree = _degree_end(text, end, declared, symbolic)
            if degree is not None:
                tokens.append(Token(Kind.DEG, text[end:degree], end, degree))
                end = degree
            pos = end
        elif (
            not symbolic
            and ch in _TIMES_LETTERS
            and previous in _OPERAND_ENDS
            and ch not in declared
            and not (pos + 1 < size and _is_name_start(text[pos + 1]))
            and _identifier_at(text, pos) not in declared
        ):
            if pos + 1 < size and text[pos + 1] in _DIGITS and text[pos - 1] in _BLANKS:
                raise _ambiguous_x(_identifier_at(text, pos))
            tokens.append(Token(Kind.OP, "*", pos, pos + 1))
            pos += 1
        elif _is_name_start(ch):
            end = pos + 1
            while end < size and (_is_name_start(text[end]) or text[end] in _DIGITS):
                end += 1
            tokens.append(Token(Kind.NAME, text[pos:end], pos, end))
            pos = end
        elif ch == "*" and text.startswith("**", pos):
            tokens.append(Token(Kind.OP, "^", pos, pos + 2))
            pos += 2
        elif ch in _OPERATORS:
            tokens.append(Token(Kind.OP, _OPERATORS[ch], pos, pos + 1))
            pos += 1
        elif ch == "(":
            calls.append(previous is Kind.NAME)
            tokens.append(Token(Kind.LPAREN, ch, pos, pos + 1))
            pos += 1
        elif ch == ")":
            if calls:
                calls.pop()
            tokens.append(Token(Kind.RPAREN, ch, pos, pos + 1))
            pos += 1
        elif ch in ";,":
            tokens.append(Token(Kind.SEP, ch, pos, pos + 1))
            pos += 1
        elif ch == "=":
            tokens.append(Token(Kind.EQ, ch, pos, pos + 1))
            pos += 1
        elif ch == "!":
            tokens.append(Token(Kind.BANG, ch, pos, pos + 1))
            pos += 1
        else:
            raise _unexpected(text, pos)
    tokens.append(Token(Kind.END, "", size, size))
    return tokens
