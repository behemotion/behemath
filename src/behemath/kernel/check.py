"""`check`: find the calculations a text states and recompute them (spec 6 B).

The pipeline is token → segment chain → link → verdict.

- Tokens come from `scan_text`.
- A *segment* is an expression: operands (numbers, groups, function calls, implicit products
  `3 (2 + 1)`) joined by operators; up to four name or unit words may stand between an
  operand and an operator. A *chain* is segments joined by `=`, `≈` or `~`
  (`a = b × c = d`); one line break is allowed next to `=` and after an operator.
- Every `=` of a chain is a *link*: the left segment against the right one. A right segment
  that is one number is a written result; one that goes on to another `=` is a running total
  (`620 × 24 = 14 880 × 30 = …`); a last one that goes on as an expression is an equation.
  «result (expression)» is the other shape, when no `=` follows the parenthesis.
- A link is judged only when the whole passage reads unambiguously. Anything that looks like a
  calculation and cannot be read with certainty is returned as unchecked with a reason; where
  two readings are possible (a dash that may be a minus, a digit group that may belong to a
  name, a calculator-style percent) the statement is right if a stated reading makes it right,
  and unchecked otherwise, never wrong.

Groups are matched once and their validity is memoised, so the reading is linear in the text.
Evaluation is metered: a call that needs more than `WORK_BUDGET` is refused, and a value too
long to show is not shown.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Literal

from behemath.kernel.claims import (
    APPROX_MARKS,
    Evidence,
    Verdict,
    Written,
    is_approx_word,
    judge,
    points_would_fit,
    ratio_fits,
    split_approx,
)
from behemath.kernel.errors import BehemathError, InvalidInput, LimitExceeded
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num, Rounding, canonical, is_terminating
from behemath.kernel.textscan import CURRENCY, IGNORABLE, Kind, TextToken, factorial, scan_text
from behemath.kernel.trace import Step, Trace

# The function names `check` reads in prose. Fixed on purpose: the expression grammar grows
# (expansion spec 5.1) and prose such as "sum (120 + 30)" must keep its reading.
_FUNCTIONS: frozenset[str] = frozenset(
    {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
)

Shape = Literal["equals", "parenthesized"]

MAX_WORDS = 4  # name or unit words between an operand and an operator, or before `=`
MAX_NAME_WORDS = 2  # words of an operand name opening a parenthesized calculation
MAX_SIGNS = 2  # signs allowed before an operand
MAX_PAREN_DEPTH = 50  # a deeper group is never read as an expression
MAX_CALCULATIONS = 5000  # per call; more is refused, never cut silently
MAX_SHOWN = 200  # characters of an unchecked passage that are echoed back
MAX_SHOWN_DIGITS = 1000  # a computed value longer than this is not shown
WORK_BUDGET = 3_000_000  # per call, in metered digits of evaluated values (see `_Budget`)
_FAR_WORDS = 12  # how far past MAX_WORDS a stray `=` is still noticed
_SPLIT = "split the text and check the parts separately"
_NUMBER_LIKE = (Kind.NUM, Kind.BAD, Kind.RPAREN, Kind.LABEL)
_CONJUNCTIONS = frozenset({"и", "а", "или", "но", "and", "or", "but", "және", "мен", "немесе"})
# Words that start a new clause: an operand never reaches an operator across one of them.
_CLAUSE = _CONJUNCTIONS | frozenset(
    {
        "при", "если", "то", "тогда", "потом", "затем", "где", "когда", "что", "чтобы",
        "if", "then", "when", "where", "while", "so", "that",
        "егер", "онда", "кейін", "сонда", "сосын",
    }
)  # fmt: skip
# Words that introduce a total: `Итого 5 (2 + 2)` states 5 as the result (fix-2 I2).
TOTAL_WORDS = frozenset(
    {"итого", "итог", "всего", "сумма", "total", "sum", "барлығы", "жиыны", "жиынтығы"}
)

START = (
    "the start of the calculation cannot be read",
    "write the whole calculation, without a range or an unreadable number before it",
)
DASH = (
    "dash may be a range",
    "write a minus as `−` or `-` with spaces around it, and a range as `10–15`",
)
GROUPING = (
    "grouping is ambiguous after a name",
    "separate the name from the number, e.g. `Цех 1: 199,1`",
)
CALCULATOR = (
    "`a + b %` may add b percent of a or the number b/100",
    "write `120 × 1,1` or `120 + 12`",
)
CALCULATOR_FIRST = (
    "`b % + a` may add b percent of a or the number b/100",
    "write `100 × 1,1` or `100 + 10`",
)
POWER = (
    "a superscript after the result may be a footnote or a power",
    "write the footnote as `[1]`",
)
FACTOR = (
    "the number before `(` may be a result, not a factor",
    "write `×` between the number and the parenthesis",
)
LABEL_RESULT = (
    "the number before the parenthesis may be a label, not a result",
    "write the result as `= …` after the calculation",
)
PERCENT_GUESS = (
    "cannot tell whether the operands are percentages",
    "mark them with `%` (`25 % + 25 % = 50 %`), or write the ratio (`30 / 120 = 25 %`)",
)
SUFFIX = (
    "letters glued to a number may be a unit or a name",
    "write the unit apart from the number, or the same unit on every number",
)
TOO_LONG = ("the result is too long to show", "check a shorter calculation")
VARIABLE = (
    "contains a variable",
    "a formula with letters is not checked; write the numbers in its place",
)
RESTATED = (
    "a restatement between units is not checked",
    "write the conversion as a calculation, e.g. `3 × 12 = 36 мес.`",
)
DEEP = (
    "the calculation is nested too deeply",
    f"write it with at most {MAX_PAREN_DEPTH} levels of parentheses",
)
TWO_NUMBERS = (
    "two numbers stand side by side",
    "separate them with a comma, or write the number without a gap inside",
)
FACTORIAL = (
    "`!` after the result may be punctuation or a factorial",
    "write the factorial in the calculation, or end the sentence apart from the number",
)
BAD_FACTORIAL = (
    "a factorial is read only for a whole number up to 1000",
    "write the value of the factorial",
)

MINUTES = (
    "`min` may mean thousand or minutes",
    "read as minutes the calculation is right; write `dəq` for minutes, or the number in digits",
)

OTHER_TEXT = (
    "the parentheses hold other text besides the calculation",
    "write only the calculation in the parentheses, or `= …` after it",
)

SPLIT_NOTE = "the first digit group belongs to the name"
CALC_NOTE = "the `%` is read as a percent of the left side"
DASH_NOTE = "the dash is read as a minus"
POWER_NOTE = "the superscript after the result is read as a power"
FACTORIAL_NOTE = "the `!` after the result is read as a factorial"


@dataclass(frozen=True)
class Checked:
    shape: Shape
    start: int  # offsets into the text, end exclusive (Python string indices)
    end: int
    result_start: int
    result_end: int
    expression: str  # the expression as read: numbers and operators as written, names left out
    written: str  # the result as the text writes it
    form: Written  # the result's written form (sign applied)
    verdict: Verdict
    assumed: str | None = None  # the reading taken when the text allows more than one
    # how the link reads when its left side is one number: "numbers" (`4 = 5`) or
    # "reversed" (`200 = 2 × 101`); "" otherwise
    link: str = ""
    note: str | None = None  # a reading the value depends on (odd roots taken as real)


@dataclass(frozen=True)
class Unchecked:
    shape: Shape
    start: int
    end: int
    text: str  # the passage, cut to MAX_SHOWN characters
    message: str
    hint: str | None
    error: BehemathError | None = field(default=None, compare=False)  # what refused it


@dataclass(frozen=True)
class Report:
    checked: list[Checked]
    unchecked: list[Unchecked]


@dataclass(frozen=True)
class _Seg:
    first: int  # token index
    stop: int  # token index just after the segment
    has_op: bool


@dataclass(frozen=True)
class _Found:
    shape: Shape
    left: _Seg  # the expression
    right: _Seg  # the result side, or (parenthesized) the result with its sign
    start: int  # token index where the passage starts
    middle: bool = False  # the right side goes on to another `=` (a running total)
    problem: tuple[str, str] | None = None  # found while reading: never judged
    unit: bool = False  # parenthesized: a unit word stands between the result and `(`
    restate: bool = False  # the left side is one number with a unit (fix-2 ruling 4)
    approx: bool = False  # the result follows `≈`, `~` or a word such as `около` (decision B)


class _OverBudget(LimitExceeded):
    pass


@dataclass
class _Budget:
    """Work metered over a call: each evaluated value costs its digits, and a value past
    1 000 digits costs more (large products and divisions are superlinear)."""

    left: int = WORK_BUDGET

    def spend(self, value: Fraction) -> None:
        bits = value.numerator.bit_length() + value.denominator.bit_length()
        digits = bits * 30103 // 100000 + 1
        self.left -= digits + digits * digits // 20_000
        if self.left < 0:
            raise _OverBudget(
                "the text needs too much computation",
                hint=f"its calculations hold very large values; {_SPLIT}",
            )


@dataclass
class _Meter(Trace):
    """A trace that meters the work of one evaluation and keeps its steps when asked."""

    budget: _Budget = field(default_factory=_Budget)
    keep: bool = False
    notes: list[str] = field(default_factory=list)  # readings the value depends on

    def add(
        self,
        op: str,
        inputs: object,
        result: Num | str,
        note: str | None = None,
    ) -> None:
        if isinstance(result, Num):
            self.budget.spend(result.value)
        if self.keep:
            super().add(op, inputs, result, note)  # type: ignore[arg-type]


class _Reader:
    """Reads expressions over the token list; each parenthesised group is validated once."""

    def __init__(self, text: str, tokens: list[TextToken]) -> None:
        self.text = text
        self.tokens = tokens
        self.match: dict[int, int] = {}
        self.deep: dict[int, int] = {}  # groups past MAX_PAREN_DEPTH: never read
        # every `(` and its `)` in one paragraph, also across punctuation: never read as one
        # expression, only searched for a calculation (`(620 × 24, без НДС)`)
        self.spans: dict[int, int] = {}
        self.groups: dict[int, tuple[bool, bool]] = {}  # LPAREN -> (one expression, has an op)
        stack: list[int] = []
        opens: list[int] = []
        holds_deep: set[int] = set()  # outermost groups with a group past MAX_PAREN_DEPTH
        for index, token in enumerate(tokens):
            if token.kind is Kind.LPAREN:
                opens.append(index)
            elif token.kind is Kind.RPAREN and opens:
                outer = opens.pop()
                if len(opens) < MAX_PAREN_DEPTH:
                    self.spans[outer] = index
            elif token.kind is Kind.NL and token.lines > 1:
                opens.clear()
            if token.kind is Kind.LPAREN:
                stack.append(index)
            elif token.kind is Kind.RPAREN and stack:
                opened = stack.pop()
                if len(stack) < MAX_PAREN_DEPTH:
                    self.match[opened] = index
                else:
                    holds_deep.add(stack[0])
                if opened in holds_deep:
                    self.deep[opened] = index
            elif token.kind is Kind.BREAK or (token.kind is Kind.NL and token.lines > 1):
                stack.clear()
        self.named = self.numbered_names()

    def kind(self, index: int) -> Kind | None:
        return self.tokens[index].kind if 0 <= index < len(self.tokens) else None

    def piece(self, index: int) -> str:
        token = self.tokens[index]
        return _plain(self.text[token.start : token.end])

    def numbered_names(self) -> set[int]:
        """Ruling 5 of fix 2: a name word repeated on one line, each time followed by a 1–2
        digit number and then the amount (`Цех 1 199,1 + Цех 2 203,3`, `Week 1 1,200 + Week 2
        1,350`). Separate small numbers become part of the name; grouped ones are returned as
        the numbers that may be split."""
        tokens = self.tokens
        named: set[int] = set()
        seen: dict[str, list[tuple[int, bool]]] = {}

        def flush() -> None:
            for places in seen.values():
                if len(places) < 2:
                    continue
                for index, grouped in places:
                    if grouped:
                        named.add(index)
                    else:
                        token = tokens[index]
                        tokens[index] = TextToken(Kind.WORD, token.start, token.end)
            seen.clear()

        for index in range(len(tokens) - 1):
            word, number = tokens[index], tokens[index + 1]
            if word.kind is Kind.NL or word.kind is Kind.BREAK:
                flush()
                continue
            if word.kind is not Kind.WORD or number.kind is not Kind.NUM:
                continue
            name = self.piece(index)
            form = number.written
            if not name[:1].isalpha() or form is None or self.glued_call(index):
                continue
            small = form.places == 0 and form.scale == 1 and not form.percent
            small = small and not number.unit and not number.suffix and not number.currency
            grouped = number.rest is not None and number.first_group is not None
            if grouped and number.first_group is not None and number.first_group < 100:
                seen.setdefault(name.casefold(), []).append((index + 1, True))
            elif (
                not grouped
                and small
                and number.first_group is None
                and form.number < 100
                and self.kind(index + 2) is Kind.NUM
            ):
                seen.setdefault(name.casefold(), []).append((index + 1, False))
        flush()
        return named

    def glued_call(self, index: int) -> bool:
        """A word glued to `(`: a function call (`sqrt(16)`) or an unknown one (`f(2)`)."""
        return (
            self.kind(index) is Kind.WORD
            and self.kind(index + 1) is Kind.LPAREN
            and self.tokens[index].end == self.tokens[index + 1].start
        )

    def words(self, index: int, limit: int = MAX_WORDS) -> int:
        stop = index + limit
        while index < stop and self.kind(index) is Kind.WORD and not self.glued_call(index):
            index += 1
        return index

    def leading_name(self, index: int) -> int:
        """Past an operand name at the start of a group (`(АНПЗ 199,1 + …`, `(Атырауский НПЗ
        …`): one or two words of two letters or more, no digits, not a clause word."""
        start = index
        while index < start + MAX_NAME_WORDS and self.kind(index) is Kind.WORD:
            piece = self.piece(index)
            if self.glued_call(index) or len(piece) < 2 or not piece.isalpha():
                return start
            if piece.lower() in _CLAUSE:
                return start
            index += 1
        return index

    def variable(self, index: int) -> bool:
        """A one-letter word that stands for a quantity (`r`, `n`): not a unit right after a
        number, not a conjunction."""
        if self.kind(index) is not Kind.WORD or self.glued_call(index):
            return False
        piece = self.piece(index)
        if len(piece) != 1 or not piece.isalpha() or piece.lower() in _CLAUSE:
            return False
        return not (self.tokens[index].unit and self.kind(index - 1) is Kind.NUM)

    def tail_words(self, index: int) -> int:
        """Past the unit or name words between an operand and its operator; a clause word or
        a variable stops the operand (ruling 9 of fix 2)."""
        start, stop = index, index + MAX_WORDS
        while index < stop and self.kind(index) is Kind.WORD and not self.glued_call(index):
            if self.piece(index).lower() in _CLAUSE or self.variable(index):
                return start
            index += 1
        return index

    def nl(self, index: int) -> int:
        """Past one line break (not a blank line)."""
        if self.kind(index) is Kind.NL and self.tokens[index].lines == 1:
            return index + 1
        return index

    def is_sign(self, index: int) -> bool:
        token = self.tokens[index] if 0 <= index < len(self.tokens) else None
        return (
            token is not None
            and token.kind is Kind.OP
            and token.op in "+-"
            and not token.infix
            and not token.message
        )

    def is_operator(self, index: int) -> bool:
        return self.kind(index) in (Kind.OP, Kind.ODD)

    def is_list_number(self, index: int) -> bool:
        return self.kind(index) is Kind.LABEL and self.piece(index)[-1:] in (".", ")")

    def atom(self, index: int) -> tuple[int, bool] | None:
        """The end of the operand that starts at `index` (no signs) and whether it computes
        something (a group with an operator, a function call, a power, a root)."""
        kind = self.kind(index)
        if kind is Kind.NUM:
            token = self.tokens[index]
            if not token.ranged:
                return index + 1, token.exponent is not None or token.bang
            end = index + 1  # a range `10–15` (or `2026-12-14`) as one unreadable operand
            while (
                self.kind(end) is Kind.RANGE
                and self.kind(end + 1) is Kind.NUM
                and self.tokens[end + 1].ranged
            ):
                end += 2
            return end, False
        if kind is Kind.BAD or (kind is Kind.LABEL and not self.is_list_number(index)):
            return index + 1, False
        if kind is Kind.LPAREN:
            valid, has_op = self.group(index)
            if not valid:
                return None
            close = self.match[index]
            return close + 1, has_op or self.tokens[close].exponent is not None
        if kind is Kind.ROOT and self.kind(index + 1) in (Kind.NUM, Kind.LPAREN):
            inner = self.atom(index + 1)  # `√16`, `√(9 + 7)`; `√√16` is not read
            return (inner[0], True) if inner is not None else None
        if self.glued_call(index) and self.group(index + 1)[0]:
            return self.match[index + 1] + 1, True
        return None

    def operand(self, index: int, signed: bool = True) -> tuple[int, bool] | None:
        signs = 0
        while self.is_sign(index):
            if not signed or signs == MAX_SIGNS:
                return None
            index, signs = index + 1, signs + 1
        return self.atom(index)

    def multiplies(self, index: int) -> bool:
        """Whether the token at `index` can stand before an implicit product `(…)`."""
        token = self.tokens[index]
        return (token.kind is Kind.NUM and not token.ranged) or token.kind is Kind.RPAREN

    def group(self, index: int) -> tuple[bool, bool]:
        """Whether the group opened at `index` holds exactly one expression (or, for a call,
        arguments separated by `;` or `, `), and whether that expression has an operator."""
        if index not in self.groups:
            self.groups[index] = (False, False)
            close = self.match.get(index)
            if close is not None:
                read = self.expression(index + 1)
                has_op = read is not None and read[1]
                if self.glued_call(index - 1):
                    while read is not None and self.kind(read[0]) is Kind.SEP:
                        read = self.expression(read[0] + 1)
                if read is not None and read[0] == close:
                    self.groups[index] = (True, has_op or read[1])
        return self.groups[index]

    def expression(self, index: int, implicit: bool = True) -> tuple[int, bool] | None:
        """The end of the longest expression that starts at `index` and whether it holds an
        operator (an implicit product counts); None when no operand starts there."""
        read = self.operand(index)
        if read is None:
            return None
        end, has_op = read
        while True:
            while (
                implicit
                and self.kind(end) is Kind.LPAREN
                and self.multiplies(end - 1)
                and self.group(end)[0]
            ):
                end, has_op = self.match[end] + 1, True
            at = self.tail_words(end)
            if not self.is_operator(at):
                break
            after = self.nl(at + 1)
            start = self.words(after)
            following = self.operand(start, signed=start == after)
            if following is None:
                break
            end, has_op = following[0], True
        return end, has_op

    def equals_after(self, pos: int) -> tuple[int | None, tuple[str, str] | None, int]:
        """The `=` that follows a segment ending at `pos` (names and one line break may stand
        before it); else a reason when an `=` is near but cannot be reached, and how far."""
        words = self.words(pos)
        at = self.nl(words)
        if self.kind(at) is Kind.EQ:
            return at, None, at
        if self.kind(at) is Kind.WORD and at == words:  # never across a line break
            far = self.nl(self.words(at, _FAR_WORDS))
            if self.kind(far) is Kind.EQ:
                return (
                    None,
                    (
                        "too many words between the calculation and `=`",
                        "write the calculation and its result next to each other",
                    ),
                    far,
                )
        if self.kind(at) in (Kind.BREAK, Kind.ODD, Kind.RPAREN) and self.kind(at + 1) is Kind.EQ:
            return (
                None,
                (
                    f"`{self.piece(at)}` stands between the calculation and `=`",
                    "write the result directly after the calculation",
                ),
                at + 1,
            )
        return None, None, at


def _plain(piece: str) -> str:
    """A piece of the text without the characters the scanner ignores."""
    if any(ch in IGNORABLE for ch in piece):
        return "".join(ch for ch in piece if ch not in IGNORABLE)
    return piece


_FRAGMENT = (Kind.NUM, Kind.OP, Kind.LPAREN, Kind.RPAREN, Kind.ROOT, Kind.EQ)


def _formulas(reader: _Reader) -> list[_Found]:
    """Ruling 9 of fix 2: a one-letter operand next to an operator makes the passage a formula;
    one that holds `=` and a number is reported unchecked, and nothing in it is judged."""
    tokens = reader.tokens
    found: list[_Found] = []
    covered = -1
    for index, token in enumerate(tokens):
        if index <= covered or token.kind is not Kind.OP or token.message:
            continue
        left = reader.variable(index - 1)
        right = reader.variable(index + 1) and reader.kind(reader.words(index + 1)) not in (
            Kind.NUM,
            Kind.LPAREN,
        )
        if not (left or right):
            continue
        low = index
        while low > 0 and (reader.kind(low - 1) in _FRAGMENT or reader.variable(low - 1)):
            low -= 1
        high = index + 1
        while high < len(tokens) and (reader.kind(high) in _FRAGMENT or reader.variable(high)):
            high += 1
        kinds = {tokens[i].kind for i in range(low, high)}
        covered = high - 1
        if Kind.EQ in kinds and Kind.NUM in kinds:
            found.append(
                _Found("equals", _Seg(low, low, False), _Seg(low, high, False), low,
                       problem=VARIABLE)
            )  # fmt: skip
    return found


def _before_bracket(reader: _Reader, result: int) -> tuple[int, bool, tuple[str, str] | None]:
    """From the number at `result` to the parenthesis that may hold its calculation: the token
    index to look for `(` at, whether a unit word was passed, and why the number cannot be read
    when other words (up to MAX_WORDS) stand between the two: `430 zillion (620 × 24)`."""
    first = result + 1
    if reader.kind(first) is not Kind.WORD:
        return first, False, None
    if reader.tokens[first].unit and reader.kind(first + 1) is Kind.LPAREN:
        return first + 1, True, None
    opened = reader.words(first)
    if reader.glued_call(opened) and reader.piece(opened).lower() not in _FUNCTIONS:
        opened += 1  # `430 zillion(620 × 24)`
    words = [reader.piece(index) for index in range(first, opened)]
    if not words or any(word.lower() in _CLAUSE for word in words):
        return first, False, None
    return (
        opened,
        False,
        (
            f"`{' '.join(words)}` between the number and the calculation cannot be read",
            "write the calculation directly after the number, and a scale word behemath does "
            "not know as digits",
        ),
    )


def _calculation_inside(reader: _Reader, opened: int) -> bool:
    """Whether the parentheses at `opened`, which are not one expression, hold a calculation
    (`(620 × 24, без НДС)`). One with `=` is found on its own; a nested group is not entered."""
    index, close, found = opened + 1, reader.spans[opened], False
    while index < close:
        if reader.kind(index) is Kind.EQ:
            return False
        read = reader.expression(index)
        if read is not None:
            found, index = found or read[1], read[0]
        else:
            index = reader.spans.get(index, index) + 1
    return found


def _find(reader: _Reader) -> list[_Found]:
    tokens = reader.tokens
    found = _formulas(reader)
    blocked = [0] * (len(tokens) + 1)  # prefix counts of tokens inside a formula
    inside = [False] * len(tokens)
    for item in found:
        for index in range(item.right.first, item.right.stop):
            inside[index] = True
    for index, flag in enumerate(inside):
        blocked[index + 1] = blocked[index] + flag
    index = 0
    size = len(tokens)
    while index < size:
        if inside[index]:
            index += 1
            continue
        deep = reader.deep.get(index)
        if deep is not None:
            eq, _, _ = reader.equals_after(deep + 1)
            if eq is not None:
                after_eq = reader.expression(reader.nl(eq + 1), implicit=False)
                reach = after_eq[0] if after_eq is not None else eq + 1
                found.append(
                    _Found("equals", _Seg(index, deep + 1, True), _Seg(eq + 1, reach, False),
                           index, problem=DEEP)
                )  # fmt: skip
                index = reach
                continue
        read = reader.expression(index)
        if read is None:
            index += 1
            continue
        segs = [_Seg(index, read[0], read[1])]
        approx = [False]
        problem: tuple[str, str] | None = None
        reach = read[0]
        while True:
            eq, why, far = reader.equals_after(segs[-1].stop)
            if eq is None:
                if why is not None:
                    problem, reach = why, far + 1
                    tail = reader.expression(reader.nl(far + 1), implicit=False)
                    if tail is not None:
                        reach = tail[0]  # the unchecked passage keeps its result
                break
            start = reader.nl(eq + 1)
            marked = reader.piece(eq) in APPROX_MARKS
            if reader.kind(start) is Kind.WORD and is_approx_word(reader.piece(start)):
                marked, start = True, start + 1  # `= около 33`
            seg = reader.expression(start)
            if seg is not None and reader.equals_after(seg[0])[0] is None:
                seg = reader.expression(start, implicit=False)  # a final result: `= 5 (…)`
            if seg is None:
                after = reader.words(start)
                rest = reader.expression(after) if after > start else None
                if rest is not None:
                    problem = (
                        "words stand between `=` and the result",
                        "write the result directly after `=`",
                    )
                    reach = rest[0]
                elif reader.kind(start) is not Kind.WORD:  # `= x` is algebra, not a result
                    problem = (
                        "no readable result after `=`",
                        "write the result as a number after `=`",
                    )
                    reach = eq + 1
                break
            segs.append(_Seg(start, seg[0], seg[1]))
            approx.append(marked)
            reach = seg[0]
        if blocked[min(reach, size)] - blocked[index]:
            index = max(reach, index + 1)
            continue  # part of a formula
        if any(seg.has_op for seg in segs):
            last = len(segs) - 1
            start = index
            for number in range(last):
                left, right = segs[number], segs[number + 1]
                restate = not left.has_op and _with_unit(reader, left)
                if restate and not right.has_op and _same_unit(reader, left, right):
                    start = right.first
                    continue  # `3 т = 3 т`: a restatement in the same unit says nothing
                found.append(_Found("equals", left, right, start, number + 1 < last,
                                    restate=restate, approx=approx[number + 1]))  # fmt: skip
                if restate:
                    start = right.first  # the next link starts after the restatement
            if problem is not None:
                found.append(
                    _Found("equals", segs[-1], _Seg(segs[-1].stop, reach, False), index, False,
                           problem)
                )  # fmt: skip
        index = max(reach, index + 1)
    for result, token in enumerate(tokens):
        if token.kind not in (Kind.NUM, Kind.BAD) or inside[result]:
            continue
        opened, unit, unread = _before_bracket(reader, result)
        if reader.kind(opened) is not Kind.LPAREN:
            continue
        valid, has_op = reader.group(opened)
        body = opened + 1
        if not valid and opened in reader.spans:
            # `R (АНПЗ 199,1 + ПКОП 203,3)`, `R (620 × 24 × 30 days)`
            body = reader.leading_name(opened + 1)
            read = reader.expression(body)
            valid = read is not None and reader.tail_words(read[0]) == reader.spans[opened]
            has_op = valid and read is not None and read[1]
            if not valid and _calculation_inside(reader, opened):
                body, valid, has_op = opened + 1, True, True
                unread = unread or OTHER_TEXT
        if not (valid and has_op):
            continue
        close = reader.match[opened] if opened in reader.match else reader.spans[opened]
        if (
            reader.is_operator(close + 1)
            or reader.kind(reader.nl(reader.words(close + 1))) is Kind.EQ
        ):
            continue  # `3 (2 + 1) = 9`, `3 (2 + 1) + 1`: an implicit product, not a result
        sign = None
        if reader.kind(result - 1) is Kind.OP:
            if not reader.is_sign(result - 1) or reader.kind(result - 2) in _NUMBER_LIKE:
                continue  # `3 − 5 (1 + 1)`: the number is an operand, not a stated result
            sign = result - 1
        first = sign if sign is not None else result
        marked = reader.kind(first - 1) is Kind.WORD and is_approx_word(reader.piece(first - 1))
        found.append(
            _Found("parenthesized", _Seg(body, close, True), _Seg(first, result + 1, False),
                   first, problem=unread, unit=unit, approx=marked)
        )  # fmt: skip
    return found


def _unit_of(reader: _Reader, seg: _Seg) -> tuple[str, ...] | None:
    """What the first number of a segment carries: its currency, `%`, glued unit and the words
    after it (before an operator or `=`); None when the segment does not start with a number."""
    index = seg.first + 1 if reader.is_sign(seg.first) else seg.first
    if reader.kind(index) is not Kind.NUM:
        return None
    token = reader.tokens[index]
    marks: list[str] = [token.currency]
    if token.written is not None and token.written.percent:
        marks.append("%")
    if token.unit:
        piece = reader.piece(index)
        marks.append(piece.lstrip("0123456789,.  ").lower())
    words = index + 1
    while reader.kind(words) is Kind.WORD and not reader.glued_call(words):
        marks.append(reader.piece(words).lower().rstrip("."))
        words += 1
    return tuple(mark for mark in marks if mark)


def _with_unit(reader: _Reader, seg: _Seg) -> bool:
    """A lone number with a unit, a percent or a currency before `=` (ruling 4 of fix 2)."""
    marks = _unit_of(reader, seg)
    return bool(marks)


def _same_unit(reader: _Reader, left: _Seg, right: _Seg) -> bool:
    return _unit_of(reader, left) == _unit_of(reader, right)


@dataclass(frozen=True)
class _Read:
    shown: str  # numbers and operators as written, names left out
    source: str  # the same in the calculate grammar with canonical numbers


@dataclass(frozen=True)
class _Attempt:
    checked: Checked
    steps: list[Step]  # the evaluation and comparison steps, kept when a trace is asked for
    truncated: bool


def _unit(written: Written) -> Fraction:
    """One unit of the last written place, in value units."""
    unit = Fraction(written.scale, 10**written.places)
    return unit / 100 if written.percent else unit


def _too_long(value: Fraction) -> bool:
    whole = abs(value.numerator).bit_length() - value.denominator.bit_length()
    if whole * 30103 // 100000 > MAX_SHOWN_DIGITS:
        return True
    return value.denominator.bit_length() > 3400 and is_terminating(value)


def check_text(
    text: str,
    locale: Locale,
    limits: Limits,
    rounding: Rounding,
    trace: Trace | None,
    *,
    other_locale: bool = True,
) -> Report:
    """Every calculation `text` states, judged; in text order. With `other_locale`, a wrong
    line that is right when its numbers are read with the other locale's marks is unchecked."""
    if len(text) > limits.max_text_chars:
        raise LimitExceeded(
            "the text is too long",
            hint=f"{len(text)} characters, the limit is {limits.max_text_chars}; {_SPLIT}",
        )
    tokens = scan_text(text, locale)
    reader = _Reader(text, tokens)
    found = _find(reader)
    if len(found) > MAX_CALCULATIONS:
        raise LimitExceeded(
            "the text states too many calculations",
            hint=f"{len(found)} found, the limit is {MAX_CALCULATIONS}; {_SPLIT}",
        )
    judge_ = _Judge(text, reader, locale, limits, rounding, trace, other_locale)
    found.sort(key=judge_.span)
    report = Report([], [])
    for item in found:
        outcome = judge_.run(item)
        if isinstance(outcome, Checked):
            report.checked.append(outcome)
        elif isinstance(outcome, Unchecked):
            report.unchecked.append(outcome)
    return report


def verify_statement(
    expression: str,
    claimed: str,
    locale: Locale,
    limits: Limits,
    rounding: Rounding,
    trace: Trace | None,
) -> Checked | None:
    """`verify` read exactly as `check` reads `expression = claimed` (ruling 10 of fix 2): the
    calculation whose result is the whole of `claimed`. A passage `check` would leave unchecked
    raises its reason; None when `check` finds no calculation there."""
    approx, claimed = split_approx(claimed)
    text = f"{expression} {'≈' if approx else '='} {claimed}"
    stated = len(expression) + 3
    report = check_text(text, locale, limits, rounding, trace)
    for item in report.checked:
        lead = text[stated : item.result_start]
        if item.result_end == len(text) and not lead.strip(CURRENCY + "+-−"):
            return item
    for skip in report.unchecked:
        if skip.end > stated:
            if skip.error is not None:
                raise skip.error
            raise InvalidInput(skip.message, hint=skip.hint)
    if report.checked:
        raise InvalidInput(
            f"not a written result: {claimed!r}",
            hint="write the result as the text states it, e.g. `446 400`, `430 thousand`, `12,5%`",
        )
    return None


_OTHER: dict[str, Locale] = {"ru": "en", "kk": "en", "az": "en", "en": "ru"}


class _Judge:
    def __init__(
        self,
        text: str,
        reader: _Reader,
        locale: Locale,
        limits: Limits,
        rounding: Rounding,
        trace: Trace | None,
        other_locale: bool = True,
    ) -> None:
        self.text, self.reader, self.tokens = text, reader, reader.tokens
        self.locale, self.limits, self.rounding, self.trace = locale, limits, rounding, trace
        self.other_locale = other_locale
        self.budget = _Budget()

    # -- positions ----------------------------------------------------------------------------

    def span(self, item: _Found) -> tuple[int, int]:
        tokens = self.tokens
        if item.shape == "parenthesized":
            return tokens[item.right.first].start, tokens[item.left.stop].end
        stop = max(item.right.stop, item.right.first + 1)
        return tokens[item.start].start, tokens[min(stop, len(tokens)) - 1].end

    def unchecked(
        self,
        item: _Found,
        reason: tuple[str, str | None],
        error: BehemathError | None = None,
        first: int | None = None,
    ) -> Unchecked:
        start, end = self.span(item)
        if first is not None:
            start = min(start, self.tokens[first].start)
        shown = _plain(self.text[start:end])
        if len(shown) > MAX_SHOWN:
            shown = shown[: MAX_SHOWN - 1] + "…"
        if self.trace is not None:
            self.trace.add("skip", [shown], "unchecked", note=reason[0])
        return Unchecked(item.shape, start, end, shown, reason[0], reason[1], error)

    # -- reading ------------------------------------------------------------------------------

    def start_problem(self, first: int) -> tuple[str, str] | None:
        reader, tokens = self.reader, self.tokens
        if reader.kind(first - 1) in (Kind.ODD, Kind.ROOT):
            return (
                f"`{reader.piece(first - 1)}` before the calculation cannot be read",
                "write the calculation with + − × / ^ only",
            )
        if reader.kind(first - 1) is Kind.NUM:
            return TWO_NUMBERS  # `1\t000 + 1`: one number or two?
        before = first - 1
        words = 0
        while words < MAX_WORDS and reader.kind(before) is Kind.WORD:
            before, words = before - 1, words + 1
        kind = reader.kind(before)
        if kind is Kind.OP and not tokens[before].dash:
            return START
        if reader.is_sign(first):
            if kind in _NUMBER_LIKE:
                return START
            previous = first - 1
            if reader.kind(previous) is Kind.WORD and any(
                ch.isdigit() for ch in reader.piece(previous)
            ):
                return START  # `CO2 + 2 × 3`: the sign joins a name that holds digits
        return None

    def problem(self, first: int, stop: int, chain_start: int) -> tuple[str, str | None] | None:
        """Why the tokens `first..stop` cannot be judged, if they cannot."""
        reader, tokens = self.reader, self.tokens
        for index in range(first, stop):
            token = tokens[index]
            kind = token.kind
            if kind is Kind.BAD:
                return token.message, token.hint
            unreadable = kind is Kind.LABEL or (kind is Kind.NUM and token.ranged)
            if unreadable and not reader.is_list_number(index):
                return (
                    START
                    if index == chain_start
                    else (
                        "a range, a date or a time cannot be an operand",
                        "write a single number",
                    )
                )
            if kind is Kind.NUM and token.doubt:
                if token.doubt == "compound scale":
                    return token.doubt, "write the number in one form, e.g. `2,1 млн`"
                return token.doubt, "write the number in digits"
            form = token.written
            if kind is Kind.NUM and form is not None and form.percent and form.scale != 1:
                return (
                    "a number cannot carry both a scale word and `%`",
                    "write `5 млн` or `5%`",
                )
            if kind is Kind.OP and token.message:
                return token.message, token.hint
            if kind is Kind.ODD:
                return (
                    f"`{reader.piece(index)}` cannot be read",
                    "write the calculation with + − × / ^ only",
                )
            if reader.glued_call(index) and reader.piece(index).lower() not in _FUNCTIONS:
                return (
                    f"`{reader.piece(index)}(` is not a function behemath knows",
                    "use one of: " + ", ".join(sorted(_FUNCTIONS)),
                )
        return None

    def split_candidates(self, first: int, stop: int) -> set[int]:
        """Numbers grouped by a space after a numbered name (`Цех 1 199,1 + Цех 2 …`)."""
        out = {index for index in self.reader.named if first <= index < stop}
        return out if len(out) >= 2 else set()

    def calculator(self, first: int, stop: int) -> str:
        """ "after" when `+ p %` / `− p %` follows a number that is not a percent; "before" when
        a percent comes first (`10 % + 100`); "" otherwise."""
        reader, tokens = self.reader, self.tokens

        def percent(index: int) -> bool:
            token = tokens[index] if 0 <= index < len(tokens) else None
            return bool(
                token and token.kind is Kind.NUM and token.written and token.written.percent
            )

        for index in range(first + 1, stop):
            if not (reader.kind(index) is Kind.OP and tokens[index].op in "+-"):
                continue
            before = index - 1
            while before >= first and reader.kind(before) is Kind.WORD:
                before -= 1
            after = reader.words(index + 1)
            if before < first or reader.kind(before) not in (Kind.NUM, Kind.RPAREN):
                continue
            if percent(after) and not percent(before):
                return "after"
            if (
                percent(before)
                and reader.kind(after) in (Kind.NUM, Kind.LPAREN)
                and not percent(after)
            ):
                return "before"
        return ""

    def read(
        self, first: int, stop: int, split: set[int] | None = None, calc: bool = False
    ) -> _Read:
        reader, tokens, text = self.reader, self.tokens, self.text
        shown: list[str] = []
        source: list[str] = []
        closers: dict[int, int] = {}  # token index -> `)` to add after it (a `√` operand)
        previous: TextToken | None = None
        glue = True  # no space before the next piece
        depth = 0
        skip_next = False
        for index in range(first, stop):
            token = tokens[index]
            kind = token.kind
            if skip_next:
                skip_next = False
                previous = token
                continue
            call = reader.glued_call(index)
            if kind in (Kind.WORD, Kind.NL) and not call:
                continue
            piece = token.display or _plain(text[token.start : token.end])
            if split and index in split:
                piece = piece.split(maxsplit=1)[1]
            genitive = kind is Kind.OP and piece[:1] == "-" and piece[1:].isalpha()
            if not glue and kind not in (Kind.RPAREN, Kind.SEP) and not genitive:
                shown.append(" ")  # (a kk genitive ending `-ның` stays glued)
            shown.append(piece)
            sign = kind is Kind.OP and (
                previous is None or previous.kind in (Kind.OP, Kind.LPAREN, Kind.EQ, Kind.SEP)
            )
            glue = sign or kind in (Kind.LPAREN, Kind.ROOT) or call
            if kind is Kind.LPAREN:
                if previous is not None and previous.kind in (Kind.NUM, Kind.RPAREN):
                    source.append("*")  # an implicit product
                depth += 1
                source.append("(")
            elif kind is Kind.RPAREN:
                depth -= 1
                source.append(")")
                if token.exponent is not None:
                    source.append(f"^ {token.exponent}")
            elif kind is Kind.ROOT:
                inner = reader.atom(index + 1)
                if inner is None:
                    raise InvalidInput("`√` without an operand", hint="write `√16` or `√(9 + 7)`")
                closers[inner[0] - 1] = closers.get(inner[0] - 1, 0) + 1
                source.append("sqrt(")
            elif kind is Kind.SEP:
                source.append(";")
            elif call:
                source.append(piece.lower())
            elif kind is Kind.NUM:
                source.append(self.operand_source(token, index, split))
            elif kind is Kind.OP:
                nxt = tokens[index + 1] if index + 1 < stop else None
                percent = (
                    nxt is not None
                    and nxt.kind is Kind.NUM
                    and nxt.written is not None
                    and nxt.written.percent
                    and nxt.exponent is None
                )
                then = reader.words(index + 2)
                product_follows = reader.kind(then) is Kind.OP and tokens[then].op in "*/^"
                if calc and depth == 0 and not sign and token.op in "+-" and percent:
                    assert nxt is not None and nxt.value is not None
                    source[:] = ["(", *source, ")", "*", "(", "1", token.op, canonical(nxt.value),
                                 ")"]  # fmt: skip
                    if not product_follows:
                        shown.append(" " + _plain(text[nxt.start : nxt.end]))
                        glue = False
                        skip_next = True
                        previous = token
                        continue
                source.append(token.op)
            else:
                source.append(piece)
            source.append(")" * closers.pop(index, 0))
            previous = token
        return _Read("".join(shown), " ".join(part for part in source if part))

    def operand_source(self, token: TextToken, index: int, split: set[int] | None) -> str:
        assert token.value is not None
        value = token.value
        if split and index in split and token.rest is not None:
            value = token.rest
        if token.bang:
            form = token.written
            whole = (
                factorial(form.number)
                if form is not None and form.scale == 1 and not form.percent
                else None
            )
            if whole is None:
                raise InvalidInput(*BAD_FACTORIAL)
            if whole.numerator.bit_length() > MAX_SHOWN_DIGITS * 3:
                raise LimitExceeded(*TOO_LONG)
            value = whole
        number = canonical(value)
        if token.exponent is not None:
            number = f"({number} ^ {token.exponent})"
        return number

    def evaluate(
        self, first: int, stop: int, split: set[int] | None = None, calc: bool = False
    ) -> tuple[_Read, Num, Evidence, _Meter]:
        read = self.read(first, stop, split, calc)
        meter = _Meter(budget=self.budget, keep=self.trace is not None)
        tree = parse_expression(read.source, "en", self.limits)
        value = evaluate(tree, read.source, {}, self.limits, self.rounding, meter, meter.notes)
        if _too_long(value.value):
            raise LimitExceeded(*TOO_LONG)
        return read, value, self.evidence(first, stop), meter

    def evidence(self, first: int, stop: int) -> Evidence:
        """What the expression shows about a `%` result: `%` operands, a literal 100."""
        marked = hundred = False
        for token in self.tokens[first:stop]:
            form = token.written
            if token.kind is Kind.NUM and form is not None:
                if form.percent:
                    marked = True
                elif form.number == 100 and form.scale == 1 and token.exponent is None:
                    hundred = True
        if marked and hundred:
            return "both"
        return "marked" if marked else "hundred" if hundred else "none"

    # -- judging ------------------------------------------------------------------------------

    def run(self, item: _Found) -> Checked | Unchecked | None:
        try:
            outcome = self.decide(item)
        except _OverBudget:
            raise
        except BehemathError as exc:
            return self.unchecked(item, (exc.message, exc.hint), exc)
        if isinstance(outcome, Checked) and not outcome.verdict.right:
            return self.as_minutes(item, outcome) or self.in_other_locale(item, outcome) or outcome
        return outcome

    def right_in(self, passage: str, locale: Locale) -> bool:
        """Whether `passage`, read alone in `locale`, is one calculation and right."""
        try:
            report = check_text(passage, locale, self.limits, self.rounding, None,
                                other_locale=False)  # fmt: skip
        except BehemathError:
            return False
        if report.unchecked or len(report.checked) != 1:
            return False
        found = report.checked[0]
        return found.verdict.right and (found.start, found.end) == (0, len(passage))

    def as_minutes(self, item: _Found, checked: Checked) -> Unchecked | None:
        """A line wrong with az `min` as thousand and right with it as minutes (`3 × 20 min =
        60`). `ru` writes numbers as az does and reads `min` as minutes."""
        passage = self.text[checked.start : checked.end]
        if self.locale != "az" or "min" not in passage.lower():
            return None
        return self.unchecked(item, MINUTES) if self.right_in(passage, "ru") else None

    def in_other_locale(self, item: _Found, checked: Checked) -> Unchecked | None:
        """Fix-2 I6: a wrong line that is right with the other locale's number marks."""
        passage = self.text[checked.start : checked.end]
        if not self.other_locale or "," not in passage:
            return None
        other = _OTHER[self.locale]
        if not self.right_in(passage, other):
            return None
        return self.unchecked(
            item,
            (
                "the numbers may be written in another locale's notation",
                f"read with locale {other} the calculation is right; pass locale {other} "
                "if the text writes numbers that way",
            ),
        )

    def result_at(self, seg: _Seg) -> tuple[int | None, int] | None:
        """The result number (with its sign) at the start of a right segment."""
        index, sign = seg.first, None
        if self.reader.is_sign(index):
            sign, index = index, index + 1
        if self.reader.kind(index) is not Kind.NUM:
            return None
        if self.tokens[index].ranged:
            return None
        return sign, index

    def restated(self, item: _Found) -> Unchecked | None:
        """Ruling 4 of fix 2: `3 года = 36 мес. × …` restates a quantity in other units; the
        link is not judged. It is reported only when the units differ and the numbers do not
        simply repeat."""
        left, right = item.left, item.right
        lead = left.first + 1 if self.reader.is_sign(left.first) else left.first
        token = self.tokens[lead]
        assert token.value is not None and token.written is not None
        value = (
            -token.value
            if lead != left.first and self.tokens[left.first].op == "-"
            else token.value
        )
        if right.has_op:
            try:
                _, other, _, _ = self.evaluate(right.first, right.stop)
            except _OverBudget:
                raise
            except BehemathError:
                other = None
            if other is not None and other.value == value:
                return None
            start = right.first + 1 if self.reader.is_sign(right.first) else right.first
            first = self.tokens[start]
            if (
                first.kind is Kind.NUM
                and first.written is not None
                and (first.value == token.value or first.written.number == token.written.number)
            ):
                return None  # `8 ч = 8 × 60`, `20 % = 0,2 × 500`
        return self.unchecked(item, RESTATED)

    def decide(self, item: _Found) -> Checked | Unchecked | None:
        reader, tokens = self.reader, self.tokens
        if item.problem is not None:
            return self.unchecked(item, item.problem)
        if item.restate:
            return self.restated(item)
        left, right = item.left, item.right
        start_problem = self.start_problem(item.start) if item.shape == "equals" else None
        problem = start_problem or self.problem(left.first, left.stop, item.start)
        if problem is not None:
            return self.unchecked(item, problem)
        result = self.result_at(right)
        plain = result is not None and result[1] + 1 == right.stop
        if item.middle and result is not None and not plain:
            mode = "running"
            right_problem = self.problem(right.first, result[1] + 1, -1)
        elif plain:
            mode = "plain"
            right_problem = self.problem(right.first, right.stop, -1)
            if reader.kind(right.stop) is Kind.NUM:
                right_problem = TWO_NUMBERS  # `= 1\t001`
        else:
            mode = "equation"
            right_problem = self.problem(right.first, right.stop, -1)
        lead = right.first + 1 if reader.is_sign(right.first) else right.first
        if reader.kind(lead) is Kind.NUM and tokens[lead].ranged:
            right_problem = ("the result is one end of a range", "write a single number")
        if right_problem is not None:
            return self.unchecked(item, right_problem)
        stop = result[1] + 1 if mode == "running" and result is not None else right.stop
        numbers = [
            t
            for t in tokens[left.first : left.stop] + tokens[right.first : stop]
            if t.kind is Kind.NUM
        ]
        suffixes = {t.suffix for t in numbers}
        if suffixes != {""} and (len(suffixes) > 1 or "" in suffixes):
            return self.unchecked(item, SUFFIX)
        split = self.split_candidates(left.first, left.stop)
        calc = self.calculator(left.first, left.stop)
        dash = any(
            tokens[i].kind is Kind.OP and tokens[i].dash for i in range(left.first, right.stop)
        )

        def attempt(split_on: bool, calc_on: bool) -> _Attempt:
            chosen = split if split_on else None
            if mode == "equation":
                return self.equation(item, chosen, calc_on)
            assert result is not None
            return self.against_result(item, result, chosen, calc_on)

        base = attempt(False, False)
        outcome = self.choose(item, base, attempt, mode, split, calc, dash, result)
        if isinstance(outcome, _Attempt):
            if not left.has_op and item.shape == "equals":
                link = "numbers" if mode == "plain" else "reversed"
                outcome = replace(outcome, checked=replace(outcome.checked, link=link))
            if item.shape == "parenthesized" and not outcome.checked.verdict.right:
                return self.label_or_wrong(item, outcome)
            self.replay(outcome)
            return outcome.checked
        if outcome is not None and item.shape == "parenthesized" and self.tiny_label(item):
            return None
        return outcome

    def choose(
        self,
        item: _Found,
        base: _Attempt,
        attempt: object,
        mode: str,
        split: set[int],
        calc: str,
        dash: bool,
        result: tuple[int | None, int] | None,
    ) -> _Attempt | Unchecked | None:
        assert callable(attempt)
        if base.checked.verdict.right:
            return self.note(base, DASH_NOTE) if dash else base
        if mode == "running":
            whole = self.problem(item.right.first, item.right.stop, -1)
            if whole is None:
                try:
                    other = self.equation(item, None, False)
                except BehemathError:
                    other = None
                if other is not None and other.checked.verdict.right:
                    return other
        if dash:
            return self.unchecked(item, DASH)
        form = base.checked.form
        if (
            mode != "equation"
            and form.percent
            and not form.points
            and self.evidence(item.left.first, item.left.stop) == "none"
            and points_would_fit(Num(base.checked.verdict.correct.value / 100), form)
            and not ratio_fits(Num(base.checked.verdict.correct.value / 100), form)
        ):
            return self.unchecked(item, PERCENT_GUESS)
        if calc == "before":
            return self.unchecked(item, CALCULATOR_FIRST)
        for on, (split_on, calc_on), note, reason in (
            (bool(split), (True, False), SPLIT_NOTE, GROUPING),
            (calc == "after", (False, True), CALC_NOTE, CALCULATOR),
        ):
            if not on:
                continue
            try:
                other = attempt(split_on, calc_on)
            except _OverBudget:
                raise
            except BehemathError:
                other = None
            if other is not None and other.checked.verdict.right:
                return self.note(other, note)
            name = min(split) - 1 if split_on and split else None
            return self.unchecked(item, reason, first=name)
        if result is not None and mode != "equation":
            token = self.tokens[result[1]]
            if token.exponent is not None:
                return self.power_result(item, base, result)
            if token.bang:
                return self.factorial_result(base, result)
            if self.two_numbers(base.checked, token):
                written = base.checked.written
                return self.unchecked(
                    item,
                    (
                        f"`{written}` could be one number or two",
                        "write the number without a space inside, or separate the two numbers "
                        "with a comma",
                    ),
                )
        if item.shape == "equals" and self.factor_or_result(item):
            return self.unchecked(item, FACTOR)
        return base

    def note(self, outcome: _Attempt, note: str) -> _Attempt:
        checked = outcome.checked
        assumed = note if checked.assumed is None else f"{checked.assumed}; {note}"
        return replace(outcome, checked=replace(checked, assumed=assumed))

    def replay(self, outcome: _Attempt) -> None:
        if self.trace is None:
            return
        for step in outcome.steps:
            self.trace.add(step.op, step.inputs, step.result, step.note)
        if outcome.truncated:
            self.trace.truncated = True

    def against_result(
        self,
        item: _Found,
        result: tuple[int | None, int],
        split: set[int] | None,
        calc: bool,
    ) -> _Attempt:
        """The left segment against a written result number."""
        sign, index = result
        token = self.tokens[index]
        assert token.written is not None
        form = token.written
        minus = self.minus_char(item, sign)
        if sign is not None and self.tokens[sign].op == "-":
            form = replace(form, number=-form.number)
        form = replace(form, minus=minus, currency=token.currency, approx=item.approx)
        if form.places > MAX_SHOWN_DIGITS:
            raise LimitExceeded(*TOO_LONG)
        read, value, evidence, meter = self.evaluate(item.left.first, item.left.stop, split, calc)
        local = Trace() if self.trace is not None else None
        verdict = judge(value, form, self.locale, self.rounding, evidence=evidence, trace=local)
        first = sign if sign is not None else index
        result_start, result_end = self.tokens[first].start, token.end
        if token.bang and self.text[result_end - 1 : result_end] == "!":
            result_end -= 1  # `= 4!`: the `!` is read as punctuation first
        if item.shape == "equals":
            start, end = self.tokens[item.start].start, result_end
        else:
            start, end = result_start, self.tokens[item.left.stop].end
        checked = Checked(
            item.shape,
            start,
            end,
            result_start,
            result_end,
            read.shown,
            self.text[result_start:result_end],
            form,
            verdict,
            verdict.assumed,
            note="; ".join(meter.notes) or None,
        )
        steps = meter.steps + (local.steps if local is not None else [])
        return _Attempt(checked, steps, meter.truncated)

    def equation(self, item: _Found, split: set[int] | None, calc: bool) -> _Attempt:
        """Both sides evaluated: two exact sides must be equal exactly (ruling 1 of fix 2); an
        inexact side (a root) is compared within the precision of the less precise side."""
        left, right = item.left, item.right
        lread, lvalue, _, lmeter = self.evaluate(left.first, left.stop, split, calc)
        rread, rvalue, _, rmeter = self.evaluate(right.first, right.stop, split, calc)
        del rread
        units = [self.side_unit(left), self.side_unit(right)]
        exact = [num.exact for num in (lvalue, rvalue)]
        if all(exact):
            tolerance = Fraction(0)
        elif exact[0]:
            tolerance = units[0] / 2
        elif exact[1]:
            tolerance = units[1] / 2
        else:
            tolerance = max(units) / 2
        right_ = abs(lvalue.value - rvalue.value) <= tolerance
        steps = lmeter.steps + rmeter.steps
        if self.trace is not None:
            steps.append(
                Step(
                    "compare",
                    (lvalue, rvalue),
                    "right" if right_ else "wrong",
                    "both sides of the equation",
                )
            )
        verdict = Verdict(right_, "equation", rvalue.value, lvalue, tolerance, None)
        end = self.tokens[right.stop - 1].end
        result_start = self.tokens[right.first].start
        written = self.text[result_start:end]
        checked = Checked(
            "equals",
            self.tokens[item.start].start,
            end,
            result_start,
            end,
            lread.shown,
            written,
            Written(rvalue.value, 0, group="," if self.locale == "en" else " "),
            verdict,
            note="; ".join(dict.fromkeys(lmeter.notes + rmeter.notes)) or None,
        )
        return _Attempt(checked, steps, lmeter.truncated or rmeter.truncated)

    def side_unit(self, seg: _Seg) -> Fraction:
        units = [
            _unit(token.written)
            for token in self.tokens[seg.first : seg.stop]
            if token.kind is Kind.NUM and token.written is not None
        ]
        return min(units) if units else Fraction(0)

    def minus_char(self, item: _Found, sign: int | None) -> str:
        if sign is not None and self.tokens[sign].op == "-":
            return self.reader.piece(sign)
        for index in range(item.left.first, item.left.stop):
            token = self.tokens[index]
            if token.kind is Kind.OP and token.op == "-":
                return self.reader.piece(index)
        return ""

    def power_result(
        self, item: _Found, base: _Attempt, result: tuple[int | None, int]
    ) -> _Attempt | Unchecked:
        """`= 5²`: the superscript is a footnote (the base reading, wrong) or a power."""
        token = self.tokens[result[1]]
        assert token.value is not None and token.exponent is not None
        if token.exponent <= 64:
            power = token.value**token.exponent
            if result[0] is not None and self.tokens[result[0]].op == "-":
                power = -power
            form = base.checked.form
            plain = not form.percent and form.scale == 1
            if plain and base.checked.verdict.correct.value == power:
                verdict = replace(base.checked.verdict, right=True, claimed=power, suggested=None)
                checked = replace(base.checked, verdict=verdict, assumed=POWER_NOTE)
                return replace(base, checked=checked)
        return self.unchecked(item, POWER)

    def factorial_result(self, base: _Attempt, result: tuple[int | None, int]) -> _Attempt:
        """`= 24!`: punctuation (the base reading, wrong) or a factorial; wrong both ways stays
        wrong."""
        token = self.tokens[result[1]]
        form = base.checked.form
        whole = factorial(abs(form.number)) if form.scale == 1 and not form.percent else None
        if whole is not None and form.number >= 0 and base.checked.verdict.correct.value == whole:
            verdict = replace(base.checked.verdict, right=True, claimed=whole, suggested=None)
            end = token.end
            checked = replace(
                base.checked,
                verdict=verdict,
                assumed=FACTORIAL_NOTE,
                result_end=end,
                end=max(base.checked.end, end),
                written=self.text[base.checked.result_start : end],
            )
            return replace(base, checked=checked)
        return base

    def two_numbers(self, checked: Checked, token: TextToken) -> bool:
        """A wrong result grouped by a space that is right when read as its first group only
        (`5 + 3 = 8 100 times`): ambiguous, so it is not judged."""
        group = token.first_group
        form = checked.form
        if group is None or form.scale != 1 or form.percent:
            return False
        if form.number < 0:
            group = -group
        return abs(checked.verdict.correct.value - group) <= Written(group, 0).tolerance

    def factor_or_result(self, item: _Found) -> bool:
        """`Таблица 3 (2 + 1) = 10`: a label-like number (ruling 16) before an implicit product
        may be a label, so the product reading itself is doubtful (fix-1 C)."""
        reader, tokens = self.reader, self.tokens
        for index in range(item.left.first, item.left.stop - 1):
            token = tokens[index]
            if token.kind is not Kind.NUM or reader.kind(index + 1) is not Kind.LPAREN:
                continue
            form = token.written
            word = reader.kind(index - 1) is Kind.WORD and reader.piece(index - 1)
            return bool(
                form is not None
                and word
                and word[:1].isalpha()
                and word.lower() not in _CONJUNCTIONS
                and word.lower().rstrip(":") not in TOTAL_WORDS
                and form.places == 0
                and form.scale == 1
                and not form.percent
                and token.first_group is None
                and form.number < 10_000
            )
        return False

    # -- «result (expression)» --------------------------------------------------------------

    def word_before(self, item: _Found) -> bool:
        """A label word before the result (`Таблица 3 (…)`); a total word (`Итого 5 (…)`) is
        not one."""
        before = item.right.first - 1
        if self.reader.kind(before) is not Kind.WORD:
            return False
        word = self.reader.piece(before).lower()
        return word[:1].isalpha() and word not in _CONJUNCTIONS and word not in TOTAL_WORDS

    def label_like(self, item: _Found) -> bool:
        """A bare integer below 10 000 right after a letter word (`Таблица 3`, `в 2026`)."""
        token = self.tokens[item.right.stop - 1]
        form = token.written
        return (
            token.kind is Kind.NUM
            and form is not None
            and item.right.first == item.right.stop - 1
            and form.places == 0
            and form.scale == 1
            and not form.percent
            and token.first_group is None
            and not token.unit
            and not item.unit
            and form.number < 10_000
            and self.word_before(item)
        )

    def tiny_label(self, item: _Found) -> bool:
        """A label-like number before a parenthesis with one operator and small operands."""
        if not self.label_like(item):
            return False
        inner = self.tokens[item.left.first : item.left.stop]
        ops = [t for t in inner if t.kind is Kind.OP]
        nums = [t for t in inner if t.kind is Kind.NUM]
        others = [t for t in inner if t.kind not in (Kind.OP, Kind.NUM)]
        return (
            len(ops) == 1
            and not others
            and all(
                t.value is not None and t.value.denominator == 1 and abs(t.value) < 100
                for t in nums
            )
        )

    def label_or_wrong(self, item: _Found, outcome: _Attempt) -> Checked | Unchecked | None:
        token = self.tokens[item.right.stop - 1]
        form = token.written
        assert form is not None
        quantity = (
            token.first_group is not None
            or form.places > 0
            or form.scale != 1
            or form.percent
            or token.unit
            or item.unit
            or not self.word_before(item)
        )
        if quantity:
            self.replay(outcome)
            return outcome.checked
        if self.tiny_label(item):
            return None
        return self.unchecked(item, LABEL_RESULT)
