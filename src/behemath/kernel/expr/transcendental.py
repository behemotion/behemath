"""Trigonometric and hyperbolic functions on `decimal` (expansion spec 5.1).

`decimal` has exp, ln and sqrt only, and `calculate` must import neither SymPy nor mpmath, so
the series and the argument reduction are here. Every operation goes through an explicit
`Context`: Decimal operators would use the thread's context and cut results to 28 digits.
Each function takes its argument as an exact `Decimal` and returns `prec` significant digits.
"""

from __future__ import annotations

import decimal
from decimal import ROUND_HALF_EVEN, Context, Decimal
from functools import lru_cache

_GUARD = 15
_ONE = Decimal(1)
_TWO = Decimal(2)
_SMALL = Decimal("0.05")  # atan's series runs below this
MAX_CANCELLED = 2500  # the most leading digits the reduction mod π/2 resolves


def _ctx(prec: int) -> Context:
    return Context(prec=prec, Emax=999_999_999, Emin=-999_999_999, traps=[
        decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow])  # fmt: skip


@lru_cache(maxsize=16)
def pi(prec: int) -> Decimal:
    """π to `prec` significant digits, by Machin's formula in integer arithmetic."""
    shift = prec + 10
    scale: int = 10**shift

    def atan_inverse(n: int) -> int:  # atan(1/n) * scale, each term truncated (error < terms)
        term = scale // n
        total, square, k, sign = term, n * n, 1, -1
        while term:
            term //= square
            k += 2
            total += sign * (term // k)
            sign = -sign
        return total

    value = 16 * atan_inverse(5) - 4 * atan_inverse(239)
    wide = _ctx(shift + 5)
    return _ctx(prec).plus(wide.scaleb(Decimal(value), -shift))


def _series(first: Decimal, square: Decimal, start: int, ctx: Context) -> Decimal:
    """first * (1 + s/((n+1)(n+2)) + s^2/((n+1)..(n+4)) + ...), n = start, s = square (signed)."""
    total, term, n = first, first, start
    while term and term.adjusted() >= total.adjusted() - ctx.prec - 2:
        term = ctx.divide(ctx.multiply(term, square), Decimal((n + 1) * (n + 2)))
        total = ctx.add(total, term)
        n += 2
    return total


class TooClose(ArithmeticError):
    """x is closer to a multiple of π/2 than `MAX_CANCELLED` digits: sin and cos of it are not
    resolved (the kernel refuses rather than return digits it has not computed)."""


def _reduce(x: Decimal, prec: int) -> tuple[Decimal, int]:
    """r and q with x = q·π/2 + r, |r| <= π/4 (about), r to `prec` significant digits.

    The product q·π/2 is rounded at a width that leaves `prec` digits after the cancellation:
    the width grows with the integer digits of x and, when x is close to a multiple of π/2,
    with the leading digits that cancel. Raises `TooClose` past `MAX_CANCELLED` digits.
    """
    extra = max(x.adjusted(), 0) + 1
    lost = 0
    while True:
        wide = _ctx(prec + extra + lost + 5)
        half_pi = wide.divide(pi(wide.prec), _TWO)
        turns = wide.divide(x, half_pi).to_integral_value(ROUND_HALF_EVEN, wide)
        r = wide.subtract(x, wide.multiply(turns, half_pi))
        # The absolute error of r is about 10^-(prec + lost + 5), so r is right to `prec`
        # digits when |r| >= 10^-lost. A smaller r is (or may be) only that error: widen.
        if not turns or (r and -r.adjusted() <= lost):
            return _ctx(prec).plus(r), int(turns)
        if lost >= MAX_CANCELLED:
            raise TooClose(f"more than {MAX_CANCELLED} digits cancel in the reduction mod π/2")
        # doubling bounds the passes (about log2(MAX_CANCELLED / 20)) when r is only noise
        lost = min(max(2 * lost, 20, -r.adjusted() + 5 if r else 0), MAX_CANCELLED)


def cancellation(x: Decimal) -> int:
    """How many leading digits of `x` (taken exactly) cancel when it is reduced mod π/2:
    adjusted(x) - adjusted(r), at least 0. Raises `TooClose` as `sin_cos` does."""
    if not x:
        return 0
    r, _ = _reduce(x, 10)
    return max(x.adjusted() - r.adjusted(), 0)


def sin_cos(x: Decimal, prec: int) -> tuple[Decimal, Decimal]:
    """sin and cos of `x` radians, `x` taken exactly. A caller that rounds a value to pass it
    gives `prec + max(x.adjusted(), 0) + 20` significant digits."""
    if not x:
        return Decimal(0), _ONE
    ctx = _ctx(prec + _GUARD)
    r, turns = _reduce(x, ctx.prec)
    minus_square = ctx.multiply(r, r).copy_negate()
    s = _series(r, minus_square, 1, ctx) if r else Decimal(0)
    c = _series(_ONE, minus_square, 0, ctx)
    s, c = ((s, c), (c, s.copy_negate()), (s.copy_negate(), c.copy_negate()),
            (c.copy_negate(), s))[turns % 4]  # fmt: skip
    out = _ctx(prec)
    return out.plus(s), out.plus(c)


def atan(x: Decimal, prec: int) -> Decimal:
    """The arc tangent of `x`, in (-π/2; π/2)."""
    if not x:
        return Decimal(0)
    ctx = _ctx(prec + _GUARD)
    negative, x = x.is_signed(), ctx.plus(x.copy_abs())
    invert = x > _ONE
    if invert:  # atan(x) = π/2 - atan(1/x)
        x = ctx.divide(_ONE, x)
    halvings = 0
    while x > _SMALL:  # atan(x) = 2 atan(x / (1 + sqrt(1 + x^2)))
        x = ctx.divide(x, ctx.add(_ONE, ctx.sqrt(ctx.add(_ONE, ctx.multiply(x, x)))))
        halvings += 1
    minus_square = ctx.multiply(x, x).copy_negate()
    total, power, n = x, x, 1
    while power and power.adjusted() >= total.adjusted() - ctx.prec - 2:
        power = ctx.multiply(power, minus_square)
        n += 2
        total = ctx.add(total, ctx.divide(power, Decimal(n)))
    result = ctx.multiply(total, Decimal(2**halvings))
    if invert:
        result = ctx.subtract(ctx.divide(pi(ctx.prec), _TWO), result)
    result = _ctx(prec).plus(result)
    return result.copy_negate() if negative else result


def sinh_cosh(x: Decimal, prec: int) -> tuple[Decimal, Decimal]:
    """sinh and cosh; the caller bounds |x| so that exp cannot overflow."""
    if not x:
        return Decimal(0), _ONE
    ctx = _ctx(prec + _GUARD)
    grow = ctx.exp(x)
    shrink = ctx.divide(_ONE, grow)
    c = ctx.divide(ctx.add(grow, shrink), _TWO)
    if x.adjusted() < -1:  # |x| < 0.1: e^x - e^-x cancels, use the series
        s = _series(ctx.plus(x), ctx.multiply(x, x), 1, ctx)
    else:
        s = ctx.divide(ctx.subtract(grow, shrink), _TWO)
    out = _ctx(prec)
    return out.plus(s), out.plus(c)
