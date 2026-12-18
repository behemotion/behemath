"""Exact evaluation of a syntax tree (spec 5.1, 7, 9).

Arithmetic is on `Fraction`. Irrational results (non-perfect roots, logarithms, `exp`, constants,
fractional powers) are computed with `decimal` at `PRECISION` significant digits and flagged
inexact; the flag spreads to everything computed from them. No floating point is used.
"""

from __future__ import annotations

import dataclasses
import decimal
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import Context, Decimal
from fractions import Fraction
from typing import ClassVar

from behemath.kernel.errors import (
    BehemathError,
    InvalidInput,
    LimitExceeded,
    MathError,
    out_of_time,
)
from behemath.kernel.expr import transcendental
from behemath.kernel.expr.functions import CONSTANTS, NAMES, TABLE, fits, wanted
from behemath.kernel.expr.tree import Binary, Call, Name, Node, Number, Unary
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, Rounding, canonical, is_terminating, round_places
from behemath.kernel.trace import Trace

PRECISION = 50
FUNCTIONS = NAMES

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
_TRIG_MAX_DIGITS = 1000  # trigonometric arguments are at most 10^1000 in magnitude
_KNOWN_PLACES = 78  # an inexact value (80 digits) is right to 10^(adjusted - 78) and better
_TANH_ONE = 200  # beyond this, 1 - |tanh| < 10^-173: tanh is ±1 to every working digit
_OP_NAMES = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide", "^": "power"}


def _context(precision: int) -> Context:
    ctx = Context(prec=precision, Emax=_EMAX, Emin=-_EMAX)
    ctx.traps[decimal.Overflow] = True
    ctx.traps[decimal.Underflow] = True
    ctx.traps[decimal.InvalidOperation] = True
    ctx.traps[decimal.DivisionByZero] = True
    return ctx


# The size guards below work on logarithms in units of 1/1024 bit, in whole numbers only.
_LOG_SCALE = 1024
_LOG2_E_LOW, _LOG2_E_HIGH = 1477, 1478  # 1024 * log2(e) = 1477.32


def _log2_low(n: int) -> int:
    """A lower bound of 1024 * log2(n), n >= 1: the top 64 bits of n, raised to the 1024th
    power, have floor(1024 * log2(top)) + 1 bits, and n >= top * 2^shift."""
    shift = max(n.bit_length() - 64, 0)
    power: int = (n >> shift) ** _LOG_SCALE
    return power.bit_length() - 1 + _LOG_SCALE * shift


def _log2_high(n: int) -> int:
    """An upper bound of 1024 * log2(n), n >= 1 (n < (top + 1) * 2^shift when bits are cut)."""
    shift = max(n.bit_length() - 64, 0)
    top = (n >> shift) + (1 if shift else 0)
    power: int = top**_LOG_SCALE
    return power.bit_length() + _LOG_SCALE * shift


def _factorial_low(n: int) -> int:
    """A lower bound of 1024 * log2(n!): n! >= (n/e)^n."""
    return n * (_log2_low(n) - _LOG2_E_HIGH) if n > 1 else 0


def _factorial_high(n: int) -> int:
    """An upper bound of 1024 * log2(n!): n! <= e * sqrt(n) * (n/e)^n for n >= 1."""
    if n < 2:
        return 0
    log = _log2_high(n)
    return n * (log - _LOG2_E_LOW) + 2 * _LOG_SCALE + (log + 1) // 2


def factorial_bits(n: int) -> int:
    """A lower bound of the bit length of `n!` (a value has more bits than its log2)."""
    return max(_factorial_low(n) // _LOG_SCALE, 0)


def comb_bits(n: int, k: int) -> int:
    """A lower bound of the bit length of C(n, k), 0 <= k <= n, the larger of two:

    - C(n, k) >= 2^(n*H(k/n)) / (n + 1): the n + 1 terms C(n, j) p^j (1-p)^(n-j) sum to 1 and
      at p = k/n the k-th is the largest; n*H = n*log2(n) - k*log2(k) - (n-k)*log2(n-k).
      Tight when k is a fair share of n (the logarithms are off by up to 2n/1024 bits);
    - C(n, k) >= (n-k+1)^k / k!: tight when k is far below n.
    """
    k = min(k, n - k)  # C(n, k) = C(n, n - k)
    if k == 0:
        return 0
    entropy = n * _log2_low(n) - k * _log2_high(k) - (n - k) * _log2_high(n - k)
    spread = k * _log2_low(n - k + 1) - _factorial_high(k)
    return max(entropy // _LOG_SCALE - (n + 1).bit_length(), spread // _LOG_SCALE, 0)


def perm_bits(n: int, k: int) -> int:
    """A lower bound of the bit length of P(n, k) = n! / (n-k)!, 0 <= k <= n, the larger of
    two: the bound of n! less the upper bound of (n-k)! (tight when k is a fair share of n),
    and P >= (n-k+1)^k (tight when k is far below n)."""
    if k == 0:
        return 0
    ratio = _factorial_low(n) - _factorial_high(n - k)
    return max(ratio // _LOG_SCALE, k * _log2_low(n - k + 1) // _LOG_SCALE, 0)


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


def _keep_bits(ctx: Context) -> int:
    """The leading bits of an integer `_big` converts: far more than the context's digits."""
    return max(600, ctx.prec * _BIT_RATIO // 100 + 70)


def _big(n: int, ctx: Context) -> Decimal:
    """An integer as a `Decimal` of the context's precision.

    Converting a huge `int` to `Decimal` is slow, so only its top bits are converted (600, or
    more for a context wider than 160 digits) and the rest is a power of two; the relative
    error (2^-keep) is far below the context's precision.
    """
    bits = n.bit_length()
    keep = _keep_bits(ctx)
    if bits <= 2 * keep:
        return ctx.plus(Decimal(n))
    shift = bits - keep
    wide = _context(ctx.prec + 20)  # the power of two is exact enough to round once, below
    return ctx.plus(wide.multiply(Decimal(n >> shift), wide.power(Decimal(2), Decimal(shift))))


def _decimal(value: Fraction, ctx: Context) -> Decimal:
    """`value` rounded once to the context's precision.

    Rounding the numerator before dividing would round twice (a 50-digit result could be off
    by one in its last digit), so operands of a usual size are converted exactly; huge ones
    are converted 20 digits wider than the result.
    """
    num, den = value.numerator, value.denominator
    if den == 1:
        return _big(num, ctx)
    if max(num.bit_length(), den.bit_length()) <= 2 * _keep_bits(ctx):
        return ctx.divide(Decimal(num), Decimal(den))  # exact operands: one rounding
    wide = _context(ctx.prec + 20)  # rounds twice: off only within 10^-20 ulp of a tie
    return ctx.plus(wide.divide(_big(num, wide), _big(den, wide)))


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


def names_in(node: Node) -> list[str]:
    """The names used as bare names (not as function calls), in order of first use."""
    return _walk(node, calls=False)


def calls_in(node: Node) -> list[str]:
    """The names used as function calls, in order of first use."""
    return _walk(node, calls=True)


def _walk(node: Node, calls: bool) -> list[str]:
    found: list[str] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, Name):
            if not calls and current.name not in found:
                found.append(current.name)
        elif isinstance(current, Unary):
            stack.append(current.operand)
        elif isinstance(current, Binary):
            stack.append(current.right)
            stack.append(current.left)
        elif isinstance(current, Call):
            if calls and current.name not in found:
                found.append(current.name)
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


def _tan_pole() -> MathError:
    return MathError(
        "tan is not defined here", hint="the argument is at or too close to a pole of tan"
    )


def _round_places(value: Decimal, places: int) -> Decimal:
    """`value` rounded half-even to `places` decimal places (in an explicit context)."""
    ctx = _context(max(value.adjusted(), 0) + places + 5)
    ctx.rounding = decimal.ROUND_HALF_EVEN
    return ctx.quantize(value, Decimal((0, (1,), -places)))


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
        expired: Callable[[], bool] | None = None,
    ) -> None:
        self.expired = expired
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

    def tick(self) -> None:
        """Stop when the call's time is up. The kernel has no clock: the caller passes
        `expired`. It is asked before every function call and every binary operation, and the
        size guards keep any single one of those short."""
        if self.expired is not None and self.expired():
            raise out_of_time(self.limits.time_limit_s)

    def guarded(self, node: Node) -> Num:
        self.tick()
        try:
            return self.eval(node)
        except RecursionError:
            raise LimitExceeded(
                "expression is nested too deeply",
                hint=(
                    f"simplify the nesting (the budget is {self.limits.max_depth} units; "
                    "a parenthesis or a function call costs two)"
                ),
            ) from None

    def run(self, node: Node) -> Num:
        result = self.guarded(node)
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
        self.tick()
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
            for name in names_in(divisor)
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
        fn = TABLE[name]
        count = len(node.args)
        if not fits(fn, count):
            raise InvalidInput(
                f"{name} takes {wanted(fn)} argument(s), got {count}",
                hint=f"write `{name}(...)` with {wanted(fn)} argument(s), separated by `;`",
            )
        args = [self.eval(arg) for arg in node.args]
        self.tick()
        result = self.apply(name, args)
        self.record(name, args, result)
        return result

    def apply(self, name: str, args: list[Num]) -> Num:
        handler = self._EXACT.get(name) or self._REAL.get(name)
        if handler is not None:
            return handler(self, name, args)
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
        assert name in ("ln", "log10"), name  # every other name of the table is handled above
        return self.logarithm(name, x)

    def whole(self, name: str, arg: Num, nonnegative: bool) -> int:
        """An argument that must be a whole number, provably: exact and with denominator 1."""
        if not arg.exact or arg.value.denominator != 1 or (nonnegative and arg.value < 0):
            kind = "whole numbers that are not negative" if nonnegative else "whole numbers"
            raise MathError(
                f"{name} needs {kind}",
                hint=f"got {_fraction_text(arg.value)}" + ("" if arg.exact else " (not exact)"),
            )
        return arg.value.numerator

    def too_big(self, bits: int) -> None:
        """Refuse before computing when a lower bound of the result's bits is over the limit."""
        if bits * 100 > self.limits.max_digits * _BIT_RATIO:
            raise _too_many_digits(self.limits)

    def factorial(self, name: str, args: list[Num]) -> Num:
        n = self.whole(name, args[0], True)
        self.too_big(factorial_bits(n))
        return self.finish(Fraction(math.factorial(n)), True)

    def comb(self, name: str, args: list[Num]) -> Num:
        n, k = (self.whole(name, a, True) for a in args)
        if k > n:
            return Num(Fraction(0), True)
        if name == "comb":
            self.too_big(comb_bits(n, k))
            return self.finish(Fraction(math.comb(n, min(k, n - k))), True)
        self.too_big(perm_bits(n, k))
        return self.finish(Fraction(math.perm(n, k)), True)

    def gcd(self, name: str, args: list[Num]) -> Num:
        values = [self.whole(name, a, False) for a in args]
        if name == "gcd":
            return Num(Fraction(math.gcd(*values)), True)
        acc = 1
        for v in values:  # the running lcm only grows, so a refusal here is a refusal at the end
            self.tick()
            acc = math.lcm(acc, v)
            check_size(Fraction(acc), self.limits)
        return Num(Fraction(acc), True)

    def mod(self, name: str, args: list[Num]) -> Num:
        a, b = args
        if b.value == 0:
            raise MathError("division by zero", hint="mod needs a divisor that is not 0")
        value = a.value - b.value * math.floor(a.value / b.value)  # has the sign of b
        return self.finish(value, a.exact and b.exact)

    def trunc(self, name: str, args: list[Num]) -> Num:
        return Num(Fraction(math.trunc(args[0].value)), args[0].exact)

    def sign(self, name: str, args: list[Num]) -> Num:
        v = args[0].value
        return Num(Fraction((v > 0) - (v < 0)), args[0].exact)

    def total(self, name: str, args: list[Num]) -> Num:
        value = Fraction(0)
        for a in args:  # a partial sum obeys the size limit, as in `a + b + c`: no long step
            self.tick()
            value += a.value
            check_size(value, self.limits)
        if name == "mean":
            value /= len(args)
        return self.finish(value, all(a.exact for a in args))

    def root(self, name: str, args: list[Num]) -> Num:
        x, n = args
        if not n.exact or n.value.denominator != 1 or n.value == 0:
            raise MathError(
                "root needs a whole degree that is not 0",
                hint="write `root(x; 3)` for the cube root",
            )
        result, odd_root = self.power(x.value, 1 / n.value, x.exact, True)
        if odd_root:
            self.note(NOTE_ODD_ROOTS)
        return result

    _EXACT: ClassVar[dict[str, Callable[[_Evaluator, str, list[Num]], Num]]] = {}
    _REAL: ClassVar[dict[str, Callable[[_Evaluator, str, list[Num]], Num]]] = {}

    # -- 50-digit functions (expansion spec 5.1) -----------------------------------------------

    def radians(self, name: str, x: Num) -> Decimal:
        """The argument as a Decimal wide enough for the reduction mod π/2.

        An inexact argument is converted 25 digits wider than its own digits. An exact one is
        converted again, wider, while the digits that cancel in the reduction leave fewer than
        `_WORK_PRECISION + 25` right digits of the reduced argument.
        """
        v = x.value
        digits = max(
            (v.numerator.bit_length() - v.denominator.bit_length()) * 30103 // 100000 + 1, 0
        )
        if digits > _TRIG_MAX_DIGITS:
            raise LimitExceeded(
                f"the argument of {name} is too large",
                hint=f"at most 10^{_TRIG_MAX_DIGITS} in magnitude",
            )
        width = _WORK_PRECISION + digits + 25
        while True:
            value = _decimal(v, _context(width))
            if not x.exact or Fraction(value) == v:
                return value
            # the conversion's relative error 10^-width grows by the digits that cancel
            cancelled = transcendental.cancellation(value)
            if width >= cancelled + _WORK_PRECISION + 25:
                return value
            width = max(cancelled + _WORK_PRECISION + 30, 2 * width)

    def trig(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if x.value == 0:
            return Num(Fraction(1 if name == "cos" else 0), x.exact)
        try:
            with _decimal_errors(self.limits):
                argument = self.radians(name, x)
                s, c = transcendental.sin_cos(argument, _WORK_PRECISION)
        except transcendental.TooClose:
            raise LimitExceeded(
                "the argument is too close to a multiple of π/2 to give 50 digits",
                hint=f"more than {transcendental.MAX_CANCELLED} leading digits cancel",
            ) from None
        if name == "tan" and not c:
            raise _tan_pole()
        if x.exact:  # sin_cos resolved the argument: every digit is right
            value = s if name == "sin" else c if name == "cos" else self.ctx.divide(s, c)
            return self.finish(self.inexact(value), False)
        # An inexact argument is right to 10^(adjusted - 79): sin and cos carry that absolute
        # error, tan carries it times 1/cos^2. Only the decimal places it supports are kept.
        places = _KNOWN_PLACES - max(argument.adjusted(), 0)
        if places < PRECISION:
            raise LimitExceeded(
                f"the argument of {name} is known to too few digits",
                hint="it is a rounded value of about 80 digits and is too large; "
                "give the argument exactly",
            )
        if name == "tan":
            places -= 2 * max(-c.adjusted(), 0)
            if places < PRECISION:
                raise _tan_pole()
            value = self.ctx.divide(s, c)
        else:
            value = s if name == "sin" else c
        with _decimal_errors(self.limits):
            value = _round_places(value, places)
        return self.finish(self.inexact(value), False)

    def arc(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        v = x.value
        if name == "atan":
            if v == 0:
                return Num(Fraction(0), x.exact)
            with _decimal_errors(self.limits):
                value = transcendental.atan(_decimal(v, self.ctx), _WORK_PRECISION)
            return self.finish(self.inexact(value), False)
        if abs(v) > 1:
            raise MathError(
                f"{name} of a number outside [-1; 1]", hint=f"{name} needs a value from -1 to 1"
            )
        if (name == "asin" and v == 0) or (name == "acos" and v == 1):
            return Num(Fraction(0), x.exact)
        ctx = _context(_WORK_PRECISION + 10)
        with _decimal_errors(self.limits):
            if name == "acos" and v == -1:
                value = transcendental.pi(ctx.prec)
            elif name == "asin" and abs(v) == 1:
                half_pi = ctx.divide(transcendental.pi(ctx.prec + 1), Decimal(2))
                value = half_pi if v > 0 else half_pi.copy_negate()
            elif name == "asin":  # 1 - v^2 is computed in rationals: no cancellation near 1
                ratio = ctx.divide(_decimal(v, ctx), ctx.sqrt(_decimal(1 - v * v, ctx)))
                value = transcendental.atan(ratio, ctx.prec)
            else:  # acos(v) = 2 atan(sqrt((1 - v) / (1 + v)))
                ratio = ctx.sqrt(_decimal((1 - v) / (1 + v), ctx))
                value = ctx.multiply(transcendental.atan(ratio, ctx.prec), Decimal(2))
        return self.finish(self.inexact(value), False)

    def hyperbolic(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if x.value == 0:
            return Num(Fraction(1 if name == "cosh" else 0), x.exact)
        if name == "tanh" and abs(x.value) > _TANH_ONE:
            return Num(Fraction(1 if x.value > 0 else -1), False)
        if abs(x.value) * 100 > self.limits.max_digits * _EXP_RATIO:
            raise _too_many_digits(self.limits)
        with _decimal_errors(self.limits):
            s, c = transcendental.sinh_cosh(_decimal(x.value, self.ctx), _WORK_PRECISION)
            value = s if name == "sinh" else c if name == "cosh" else self.ctx.divide(s, c)
        return self.finish(self.inexact(value), False)

    def log(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if name == "log" and len(args) == 1:  # log(x) is the natural logarithm
            return self.logarithm("ln" if x.value > 0 else "log", x)
        base = Num(Fraction(2), True) if name == "log2" else args[1]
        if x.value <= 0:
            raise MathError(
                f"{name} of a number that is not positive", hint=f"{name} needs a value above 0"
            )
        if base.value <= 0 or base.value == 1:
            raise MathError(
                "the base of a logarithm must be positive and not 1",
                hint="write `log(x; 2)` for a base-2 logarithm",
            )
        ctx = _context(_WORK_PRECISION + 10)
        with _decimal_errors(self.limits):
            value = ctx.divide(_ln(x.value, self.limits), _ln(base.value, self.limits))
        exact = self.rational_log(x.value, base.value, value) if x.exact and base.exact else None
        if exact is not None:
            return Num(exact, True)
        return self.finish(self.inexact(value), False)

    def rational_log(self, x: Fraction, base: Fraction, estimate: Decimal) -> Fraction | None:
        """p/m with x^m == base^p exactly (m <= 64), found from the estimate and then proved."""
        if x == 1:
            return Fraction(0)
        guess = Fraction(estimate).limit_denominator(64)
        if abs(Fraction(estimate) - guess) > Fraction(1, 10**40):
            return None
        p, m = guess.numerator, guess.denominator
        if abs(p) > self.limits.max_exponent:
            return None
        bits = max(x.numerator.bit_length(), x.denominator.bit_length()) * m
        bits = max(bits, max(base.numerator.bit_length(), base.denominator.bit_length()) * abs(p))
        if bits * 100 > self.limits.max_digits * _BIT_RATIO:
            return None  # too large to prove: the value stays inexact
        return guess if x**m == base**p else None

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


_Evaluator._EXACT.update(
    {
        "factorial": _Evaluator.factorial,
        "comb": _Evaluator.comb,
        "perm": _Evaluator.comb,
        "gcd": _Evaluator.gcd,
        "lcm": _Evaluator.gcd,
        "mod": _Evaluator.mod,
        "trunc": _Evaluator.trunc,
        "sign": _Evaluator.sign,
        "sum": _Evaluator.total,
        "mean": _Evaluator.total,
        "root": _Evaluator.root,
    }
)
_Evaluator._REAL.update(
    {
        **dict.fromkeys(("sin", "cos", "tan"), _Evaluator.trig),
        **dict.fromkeys(("asin", "acos", "atan"), _Evaluator.arc),
        **dict.fromkeys(("sinh", "cosh", "tanh"), _Evaluator.hyperbolic),
        **dict.fromkeys(("log", "log2"), _Evaluator.log),
    }
)


def evaluate(
    node: Node,
    source: str,
    variables: Mapping[str, Num],
    limits: Limits,
    rounding: Rounding = "half_up",
    trace: Trace | None = None,
    notes: list[str] | None = None,
    expired: Callable[[], bool] | None = None,
) -> Num:
    """Evaluate `node` exactly; `source` is the text the node's spans refer to. When `notes` is
    given, the readings the value depends on (`NOTE_ODD_ROOTS`) are appended to it. `expired`
    says whether the call's time is up; when it is, the evaluation ends in `LimitExceeded`, so
    a time limit changes a result into that error and never into another value."""
    return _Evaluator(source, variables, limits, rounding, trace, notes, expired).run(node)


def evaluate_sheet(
    definitions: Sequence[tuple[str, Node, str]],
    final: tuple[Node, str] | None,
    variables: Mapping[str, Num],
    limits: Limits,
    rounding: Rounding = "half_up",
    trace: Trace | None = None,
    notes: list[str] | None = None,
    expired: Callable[[], bool] | None = None,
) -> tuple[dict[str, Num], Num | None]:
    """Definitions in the order given (dependencies first), then the final expression.

    One evaluator runs them all: a definition sees the others at working precision, so the
    result is the one a single expression would give, and there is one trace. The step that
    completes a definition carries the note `= <name>`. `expired` is asked as in `evaluate`,
    and before each definition; the error names the definition it stopped in.
    """
    known = dict(variables)
    runner = _Evaluator("", known, limits, rounding, trace, notes, expired)
    values: dict[str, Num] = {}
    for name, node, source in definitions:
        runner.source = source
        before = runner.steps
        try:
            raw = runner.guarded(node)
        except BehemathError as exc:
            raise type(exc)(f"`{name}`: {exc.message}", hint=exc.hint) from None
        if runner.steps == before:
            runner.record("value", [raw], raw, f"= {name}")
        elif trace is not None and trace.steps and not trace.truncated:
            last = trace.steps[-1]
            mark = f"= {name}" if last.note is None else f"{last.note}; = {name}"
            trace.steps[-1] = dataclasses.replace(last, note=mark)
        known[name] = raw
        values[name] = shown(raw)
    if final is None:
        return values, None
    runner.source = final[1]
    runner.steps = 0
    return values, runner.run(final[0])
