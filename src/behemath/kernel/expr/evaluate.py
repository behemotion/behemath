"""Exact evaluation of a syntax tree (spec 5.1, 7, 9).

Arithmetic is on `Fraction`. Irrational results (non-perfect roots, logarithms, `exp`, constants,
fractional powers) are computed with `decimal` at `PRECISION` significant digits and flagged
inexact; the flag spreads to everything computed from them. No floating point is used.
"""

from __future__ import annotations

import decimal
import math
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import Context, Decimal
from fractions import Fraction

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.tree import Binary, Call, Name, Node, Number, Unary
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, Rounding, canonical, is_terminating, round_places
from behemath.kernel.trace import Trace

PRECISION = 50
FUNCTIONS: frozenset[str] = frozenset(
    {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
)
CONSTANTS: frozenset[str] = frozenset({"pi", "e"})

_WORK_PRECISION = 80  # guard digits: results are shown at PRECISION
_EMAX = 999_999_999
_PI = (
    "3.14159265358979323846264338327950288419716939937510582097494459230781640628620899"
    "86280348253421170679"
)
NOTE_ODD_ROOTS = "odd roots of negative numbers are taken as real"
_ROOT_PRECISION = 100
_BIT_RATIO = 333  # bits per 100 decimal digits, rounded up (3.33 bits per digit)
_EXP_RATIO = 231  # largest exp argument per 100 digits (ln 10 = 2.3026, rounded up)
_OP_NAMES = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide", "^": "power"}
_ARITY = {
    "sqrt": (1, 1),
    "abs": (1, 1),
    "floor": (1, 1),
    "ceil": (1, 1),
    "ln": (1, 1),
    "log10": (1, 1),
    "exp": (1, 1),
    "round": (1, 2),
}


def _context(precision: int) -> Context:
    ctx = Context(prec=precision, Emax=_EMAX, Emin=-_EMAX)
    ctx.traps[decimal.Overflow] = True
    ctx.traps[decimal.Underflow] = True
    ctx.traps[decimal.InvalidOperation] = True
    ctx.traps[decimal.DivisionByZero] = True
    return ctx


def _too_many_digits(limits: Limits) -> LimitExceeded:
    return LimitExceeded(
        "a value has too many digits", hint=f"the limit is {limits.max_digits} digits"
    )


def check_size(value: Fraction, limits: Limits) -> None:
    """Refuse a value whose numerator or denominator has more than `max_digits` digits."""
    limit = limits.max_digits * _BIT_RATIO
    if value.numerator.bit_length() * 100 > limit or value.denominator.bit_length() * 100 > limit:
        raise _too_many_digits(limits)


@contextmanager
def _decimal_errors(limits: Limits) -> Iterator[None]:
    try:
        yield
    except (decimal.Overflow, decimal.Underflow):
        raise _too_many_digits(limits) from None
    except (decimal.DecimalException, OverflowError, ValueError):
        raise MathError(
            "the result is not a finite number", hint="check the arguments of the operation"
        ) from None


def _big(n: int, ctx: Context) -> Decimal:
    """An integer as a `Decimal` of the context's precision.

    Converting a huge `int` to `Decimal` is slow, so only its top 600 bits are converted and
    the rest is a power of two; the relative error (2^-600) is far below any working precision.
    """
    bits = n.bit_length()
    if bits <= 1200:
        return ctx.plus(Decimal(n))
    shift = bits - 600
    wide = _context(ctx.prec + 20)  # the power of two is exact enough to round once, below
    return ctx.plus(wide.multiply(Decimal(n >> shift), wide.power(Decimal(2), Decimal(shift))))


def _decimal(value: Fraction, ctx: Context) -> Decimal:
    if value.denominator == 1:
        return _big(value.numerator, ctx)
    return ctx.divide(_big(value.numerator, ctx), _big(value.denominator, ctx))


def to_decimal(value: Fraction) -> Decimal:
    """A `Fraction` as a `Decimal` of `PRECISION` significant digits."""
    return _decimal(value, _context(PRECISION))


def from_decimal(value: Decimal) -> Fraction:
    """A finite `Decimal` rounded to `PRECISION` significant digits, as a `Fraction`."""
    if not value.is_finite():
        raise MathError("the result is not a finite number", hint="check the arguments")
    return Fraction(_context(PRECISION).plus(value))


def _iroot(n: int, k: int) -> int | None:
    """The exact integer `k`-th root of `n >= 0`, or None when `n` is not a perfect power."""
    if n < 2:
        return n
    bits = n.bit_length()
    if k > bits:
        return None
    if k == 2:
        root = math.isqrt(n)
        return root if root * root == n else None
    ctx = _context(_ROOT_PRECISION)
    try:
        estimate = ctx.exp(ctx.divide(ctx.ln(_big(n, ctx)), Decimal(k)))
    except decimal.DecimalException:
        return None  # not provably a perfect power: the caller falls back to an inexact result
    # The estimate is within a relative 1e-90 of the root; start Newton just above the root
    # (a relative margin of 1e-80, plus one), so it converges monotonically to floor(root).
    _, digits, exponent = estimate.as_tuple()
    assert isinstance(exponent, int)
    mantissa = int("".join(map(str, digits)))
    mantissa += mantissa // 10 ** (_ROOT_PRECISION - 20) + 2
    root = mantissa * 10**exponent if exponent >= 0 else mantissa // 10**-exponent + 1
    while True:
        nxt = ((k - 1) * root + n // root ** (k - 1)) // k
        if nxt >= root:
            break
        root = nxt
    return root if root**k == n else None


def rational_root(value: Fraction, k: int) -> Fraction | None:
    """The exact `k`-th root (k >= 1) of `value >= 0` when it is rational, else None."""
    top = _iroot(value.numerator, k)
    if top is None:
        return None
    bottom = _iroot(value.denominator, k)
    return None if bottom is None else Fraction(top, bottom)


def _is_power_of_ten(n: int) -> int | None:
    estimate = n.bit_length() * 30103 // 100000
    for k in range(max(0, estimate - 1), estimate + 2):
        if 10**k == n:
            return k
    return None


def _log10_exact(value: Fraction) -> int | None:
    if value.denominator == 1:
        return _is_power_of_ten(value.numerator)
    if value.numerator == 1:
        k = _is_power_of_ten(value.denominator)
        return None if k is None else -k
    return None


def _fraction_text(value: Fraction) -> str:
    text = canonical(value) if is_terminating(value) else f"{value.numerator}/{value.denominator}"
    return text if len(text) <= 40 else text[:37] + "..."


def _names_in(node: Node) -> list[str]:
    found: list[str] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, Name):
            if current.name not in found:
                found.append(current.name)
        elif isinstance(current, Unary):
            stack.append(current.operand)
        elif isinstance(current, Binary):
            stack.append(current.right)
            stack.append(current.left)
        elif isinstance(current, Call):
            stack.extend(reversed(current.args))
    return found


def _constant(value: Fraction) -> Num:
    return Num(value, False)


_WORK = _context(_WORK_PRECISION)
PI = _constant(Fraction(_WORK.plus(Decimal(_PI))))
E = _constant(Fraction(_WORK.exp(Decimal(1))))


def _ln(value: Fraction, limits: Limits) -> Decimal:
    """The natural logarithm of `value > 0`, accurate to well over `PRECISION` digits."""
    if value == 1:
        return Decimal(0)
    diff = value - 1
    extra = 0
    if abs(diff) < 1:
        # near 1 the digits cancel: ln(1 + d) ~ d, so more working digits are needed
        extra = (diff.denominator.bit_length() - diff.numerator.bit_length()) * 30103 // 100000 + 2
        if extra > _WORK_PRECISION:
            return _decimal(diff, _context(_WORK_PRECISION))  # d - d^2/2 is d to 60 digits
    ctx = _context(_WORK_PRECISION + max(extra, 0) + 5)
    with _decimal_errors(limits):
        return ctx.ln(_decimal(value, ctx))


def square_root(x: Num, limits: Limits) -> Num:
    """The square root of `x >= 0`: exact for a perfect square, else `_WORK_PRECISION` digits."""
    if x.value < 0:
        raise MathError(
            "the square root of a negative number is not real",
            hint="sqrt needs 0 or more",
        )
    num, den = math.isqrt(x.value.numerator), math.isqrt(x.value.denominator)
    if num * num == x.value.numerator and den * den == x.value.denominator:
        return Num(Fraction(num, den), x.exact)
    ctx = _context(_WORK_PRECISION)
    with _decimal_errors(limits):
        root = ctx.sqrt(_decimal(x.value, ctx))
        if root and abs(root.adjusted()) > limits.max_digits:
            raise _too_many_digits(limits)
        value = Fraction(ctx.plus(root))
    check_size(value, limits)
    return Num(value, False)


def shown(num: Num) -> Num:
    """An inexact value rounded to the `PRECISION` digits that are right."""
    if num.exact or not num.value:
        return num
    return Num(from_decimal(to_decimal(num.value)), False)


class _Evaluator:
    def __init__(
        self,
        source: str,
        variables: Mapping[str, Num],
        limits: Limits,
        rounding: Rounding,
        trace: Trace | None,
        notes: list[str] | None = None,
    ) -> None:
        self.source = source
        self.notes = notes
        self.variables = variables
        self.limits = limits
        self.rounding = rounding
        self.trace = trace
        self.ctx = _context(_WORK_PRECISION)
        self.steps = 0

    def record(self, op: str, inputs: Sequence[Num], result: Num, note: str | None = None) -> None:
        self.steps += 1
        if self.trace is not None:
            self.trace.add(op, [shown(i) for i in inputs], shown(result), note)

    def note(self, text: str) -> None:
        if self.notes is not None and text not in self.notes:
            self.notes.append(text)

    def finish(self, value: Fraction, exact: bool) -> Num:
        check_size(value, self.limits)
        if not exact and value:
            # an inexact value carries no more digits than the working precision
            value = Fraction(_decimal(value, self.ctx))
        return Num(value, exact)

    def inexact(self, value: Decimal) -> Fraction:
        """A decimal result as a `Fraction` of at most `_WORK_PRECISION` significant digits."""
        with _decimal_errors(self.limits):
            if not value.is_finite():
                raise MathError("the result is not a finite number", hint="check the arguments")
            if value and abs(value.adjusted()) > self.limits.max_digits:
                raise _too_many_digits(self.limits)
            return Fraction(self.ctx.plus(value))

    # -- walking ------------------------------------------------------------------------------

    def run(self, node: Node) -> Num:
        try:
            result = self.eval(node)
        except RecursionError:
            raise LimitExceeded(
                "expression is nested too deeply",
                hint=(
                    f"simplify the nesting (the budget is {self.limits.max_depth} units; "
                    "a parenthesis or a function call costs two)"
                ),
            ) from None
        if self.steps == 0:
            self.record("value", [result], result)
        return shown(result)

    def eval(self, node: Node) -> Num:
        if isinstance(node, Number):
            return Num(node.value, True)
        if isinstance(node, Name):
            return self.name(node)
        if isinstance(node, Unary):
            return self.unary(node)
        if isinstance(node, Call):
            return self.call(node)
        spine: list[Binary] = []
        current: Node = node
        while isinstance(current, Binary):  # a long flat chain is walked in a loop
            spine.append(current)
            current = current.left
        acc = self.eval(current)
        for binary in reversed(spine):
            acc = self.binary(binary, acc, self.eval(binary.right))
        return acc

    def name(self, node: Name) -> Num:
        name = node.name
        if name in self.variables:
            return self.variables[name]
        if name == "pi":
            return PI
        if name == "e":
            return E
        if name in FUNCTIONS:
            raise InvalidInput(
                f"`{name}` is a function and needs arguments",
                hint=f"write `{name}(...)`, or use a variable with another name",
            )
        raise InvalidInput(
            f"unknown name `{name}`",
            hint="pass its value in vars, or use one of: "
            + ", ".join(sorted(FUNCTIONS | CONSTANTS)),
        )

    def unary(self, node: Unary) -> Num:
        if node.op == "-" and isinstance(node.operand, Number):
            return Num(-node.operand.value, True)  # a negative literal, not an operation
        operand = self.eval(node.operand)
        if node.op != "-":
            return operand
        result = self.finish(-operand.value, operand.exact)
        self.record("negate", [operand], result)
        return result

    # -- arithmetic ---------------------------------------------------------------------------

    def binary(self, node: Binary, left: Num, right: Num) -> Num:
        exact = left.exact and right.exact
        a, b = left.value, right.value
        if node.op == "+":
            result = self.finish(a + b, exact)
        elif node.op == "-":
            result = self.finish(a - b, exact)
        elif node.op == "*":
            result = self.finish(a * b, exact)
        elif node.op == "/":
            if b == 0:
                raise self.division_by_zero(node.right)
            result = self.finish(a / b, exact)
        else:
            result, odd_root = self.power(a, b, left.exact, right.exact)
            if odd_root:
                self.note(NOTE_ODD_ROOTS)
                self.record("power", [left, right], result, NOTE_ODD_ROOTS)
                return result
        self.record(_OP_NAMES[node.op], [left, right], result)
        return result

    def division_by_zero(self, divisor: Node) -> MathError:
        text = self.source[divisor.pos : divisor.end]
        hint = f"the divisor `{text}` is 0"
        values = [
            f"{name} = {_fraction_text(self.variables[name].value)}"
            for name in _names_in(divisor)
            if name in self.variables
        ]
        if values:
            hint += " for " + ", ".join(values)
        return MathError("division by zero", hint=hint)

    def int_power(self, base: Fraction, n: int, exact: bool = True) -> Fraction:
        if base in (0, 1, -1):  # trivial bases are answered whatever the exponent
            if base == 0 and n < 0:
                raise MathError("division by zero", hint="0 cannot be raised to a negative power")
            if base == 0:
                return Fraction(1 if n == 0 else 0)
            return base if base == 1 or n % 2 else Fraction(1)
        if abs(n) > self.limits.max_exponent:
            raise LimitExceeded(
                "exponent is too large", hint=f"the limit is {self.limits.max_exponent}"
            )
        if not exact:
            with _decimal_errors(self.limits):
                value = self.ctx.power(_decimal(base, self.ctx), Decimal(n))
            return self.inexact(value)
        limit = self.limits.max_digits * _BIT_RATIO
        if (
            base.numerator.bit_length() * abs(n) * 100 > limit
            or base.denominator.bit_length() * abs(n) * 100 > limit
        ):
            raise _too_many_digits(self.limits)
        return base**n

    def power(
        self, base: Fraction, exponent: Fraction, base_exact: bool, exponent_exact: bool
    ) -> tuple[Num, bool]:
        """`base ^ exponent`, and whether the real odd-root reading was used: a negative base
        with an exact rational exponent p/q in lowest terms has the real value
        sign * |base|^(p/q) when q is odd (sign -1 for an odd p); an even q, or an exponent
        that is not exact, has no real value."""
        exact = base_exact and exponent_exact
        if exponent.denominator == 1:
            return self.finish(self.int_power(base, exponent.numerator, exact), exact), False
        if base < 0:
            if not exponent_exact:
                raise MathError(
                    "the result is not a real number",
                    hint="a negative number raised to a computed, inexact exponent: no real "
                    "root can be chosen; write the exponent as an exact fraction",
                )
            if exponent.denominator % 2 == 0:
                raise MathError(
                    "the result is not a real number",
                    hint="an even root of a negative number; behemath works in the real "
                    "numbers only",
                )
            magnitude = self.positive_power(-base, exponent, exact)
            sign = -1 if exponent.numerator % 2 else 1
            return Num(sign * magnitude.value, magnitude.exact), True
        return self.positive_power(base, exponent, exact), False

    def positive_power(self, base: Fraction, exponent: Fraction, exact: bool) -> Num:
        """`base ^ exponent` for `base >= 0` and a non-integer exponent."""
        if base == 0:
            if exponent < 0:
                raise MathError("division by zero", hint="0 cannot be raised to a negative power")
            return Num(Fraction(0), exact)
        if exact:
            top = _iroot(base.numerator, exponent.denominator)
            bottom = None if top is None else _iroot(base.denominator, exponent.denominator)
            if top is not None and bottom is not None:
                root = Fraction(top, bottom)
                return self.finish(self.int_power(root, exponent.numerator), True)
        product = self.ctx.multiply(_ln(base, self.limits), _decimal(exponent, self.ctx))
        self.check_exp_argument(product)
        with _decimal_errors(self.limits):
            value = self.ctx.exp(product)
        return self.finish(self.inexact(value), False)

    def check_exp_argument(self, argument: Decimal) -> None:
        if (
            self.ctx.multiply(self.ctx.abs(argument), Decimal(100))
            > self.limits.max_digits * _EXP_RATIO
        ):
            raise _too_many_digits(self.limits)

    # -- functions ----------------------------------------------------------------------------

    def call(self, node: Call) -> Num:
        name = node.name
        if name in self.variables:
            raise InvalidInput(
                f"`{name}` is a variable, not a function",
                hint=f"write `{name} * (...)` to multiply, or rename the variable",
            )
        if name in CONSTANTS:
            raise InvalidInput(
                f"`{name}` is a constant, not a function",
                hint=f"write `{name} * (...)` to multiply",
            )
        if name not in FUNCTIONS:
            raise InvalidInput(
                f"unknown name `{name}`",
                hint="pass its value in vars, or use one of: "
                + ", ".join(sorted(FUNCTIONS | CONSTANTS)),
            )
        low, high = _ARITY.get(name, (1, 0))
        count = len(node.args)
        if count < low or (high and count > high):
            wanted = f"{low}" if low == high else f"{low} or {high}" if high else "at least 1"
            raise InvalidInput(
                f"{name} takes {wanted} argument(s), got {count}",
                hint=f"write `{name}(...)` with {wanted} argument(s), separated by `;`",
            )
        args = [self.eval(arg) for arg in node.args]
        result = self.apply(name, args)
        self.record(name, args, result)
        return result

    def apply(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        v = x.value
        if name == "abs":
            return self.finish(abs(v), x.exact)
        if name == "floor":
            return self.finish(Fraction(math.floor(v)), x.exact)
        if name == "ceil":
            return self.finish(Fraction(math.ceil(v)), x.exact)
        if name in ("min", "max"):
            pick = min if name == "min" else max
            return Num(pick(a.value for a in args), all(a.exact for a in args))
        if name == "round":
            return self.round(args)
        if name == "sqrt":
            return self.sqrt(x)
        if name == "exp":
            return self.exp(x)
        return self.logarithm(name, x)

    def round(self, args: list[Num]) -> Num:
        places = 0
        if len(args) == 2:
            if args[1].value.denominator != 1:
                raise InvalidInput(
                    "round takes a whole number of places",
                    hint="write `round(x; 2)` for two decimal places, `round(x; -2)` for hundreds",
                )
            places = args[1].value.numerator
        if abs(places) > self.limits.max_exponent:
            raise LimitExceeded(
                "the number of places is too large", hint=f"the limit is {self.limits.max_exponent}"
            )
        return self.finish(round_places(args[0].value, places, self.rounding), args[0].exact)

    def sqrt(self, x: Num) -> Num:
        return square_root(x, self.limits)

    def exp(self, x: Num) -> Num:
        if abs(x.value) * 100 > self.limits.max_digits * _EXP_RATIO:
            raise _too_many_digits(self.limits)
        if x.value == 0:
            return Num(Fraction(1), x.exact)
        with _decimal_errors(self.limits):
            value = self.ctx.exp(_decimal(x.value, self.ctx))
        return self.finish(self.inexact(value), False)

    def logarithm(self, name: str, x: Num) -> Num:
        if x.value <= 0:
            raise MathError(
                f"{name} of a number that is not positive",
                hint=f"{name} needs a value above 0",
            )
        if name == "ln":
            if x.value == 1:
                return Num(Fraction(0), x.exact)
            return self.finish(self.inexact(_ln(x.value, self.limits)), False)
        k = _log10_exact(x.value)
        if k is not None:
            return Num(Fraction(k), x.exact)
        ctx = _context(_WORK_PRECISION + 10)
        with _decimal_errors(self.limits):
            value = ctx.divide(_ln(x.value, self.limits), ctx.ln(Decimal(10)))
        return self.finish(self.inexact(value), False)


def evaluate(
    node: Node,
    source: str,
    variables: Mapping[str, Num],
    limits: Limits,
    rounding: Rounding = "half_up",
    trace: Trace | None = None,
    notes: list[str] | None = None,
) -> Num:
    """Evaluate `node` exactly; `source` is the text the node's spans refer to. When `notes` is
    given, the readings the value depends on (`NOTE_ODD_ROOTS`) are appended to it."""
    return _Evaluator(source, variables, limits, rounding, trace, notes).run(node)
