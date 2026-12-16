"""The internal rate of return, honestly (spec 5.1, 6 D2, 8.1).

The IRR is a rate r > -100% at which the net present value of the cash flows is 0. With
y = 1 + r and flows CF_0 ... CF_n, NPV(r) * y^n = g(y) = sum CF_t * y^(n - t): a polynomial
with integer coefficients once the flows are scaled to integers. Its roots y > 0 are the IRRs.

* Descartes' rule of signs: g has at most V roots y > 0, V = the number of sign changes in the
  flows. V = 0: no IRR (math_error). V = 1: exactly one.
* V >= 2: the roots are isolated exactly (Vincent-Collins-Akritas bisection over the integers).
  Exactly one root is the answer; none or several is a math_error that says what was found.
* A root is refined with a certified decimal evaluation (a sign counts only when |g| exceeds a
  rigorous bound on the rounding error), Newton with a bisection fallback, until the bracket is
  narrower than 1e-56 of |r|. Then a small rational candidate is tested exactly, so a rational
  IRR (10%, 100/7 %) comes back exact.

No float is used, the global decimal context is never touched, and every loop has a fixed bound.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Context, Decimal
from fractions import Fraction
from itertools import pairwise
from math import gcd, lcm

from behemath.kernel.errors import LimitExceeded, MathError
from behemath.kernel.expr.evaluate import from_decimal
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, canonical, is_terminating, render, round_significant
from behemath.kernel.trace import Trace

WORK_DIGITS = 120  # working precision of the refinement
REL_WIDTH = Decimal("1e-56")  # final bracket width, relative to |r|
MAX_REFINE = 400  # evaluations per root
MULTI_MAX_FLOWS = 61  # several sign changes: exact isolation up to this many flows
MAX_NODES = 5000  # isolation: intervals examined
MAX_DEPTH = 200  # isolation: halvings of the root bound
CANDIDATE_DENOMINATOR = 10**12  # rational candidates tried after refinement
LIST_WIDTH = Decimal("1e-15")  # refinement of rates that are only named in an error
LIST_MAX = 10  # rates named in an error
LIST_DIGITS = 13  # significant digits a rate named in an error is known to
_HUNDRED = Fraction(100)


def _context() -> Context:
    return Context(prec=WORK_DIGITS, Emax=999_999_999, Emin=-999_999_999)


def _sign(x: int | Fraction | Decimal) -> int:
    return (x > 0) - (x < 0)


def sign_changes(flows: Sequence[Fraction]) -> int:
    """How often the nonzero flows change sign."""
    signs = [_sign(f) for f in flows if f != 0]
    return sum(1 for a, b in pairwise(signs) if a != b)


def _coefficients(flows: Sequence[Fraction]) -> list[int]:
    """Integer coefficients c_0..c_n of g (index = power of y), with no zero at either end."""
    scale = lcm(*(f.denominator for f in flows))
    ints = [int(f * scale) for f in flows]
    while ints and ints[-1] == 0:  # CF_n = 0 is a root y = 0, never an IRR
        ints.pop()
    while ints and ints[0] == 0:  # CF_0 = 0 only lowers the degree
        ints.pop(0)
    return ints[::-1]  # c_i = CF_(n - i)


def _exact_value(c: Sequence[int], y: Fraction) -> int:
    """q^n * g(p/q) as an integer: zero exactly when y is a root."""
    p, q = y.numerator, y.denominator
    n = len(c) - 1
    acc = c[n]
    qpow = 1
    for i in range(n - 1, -1, -1):
        qpow *= q
        acc = acc * p + c[i] * qpow
    return acc


def _rate(y: Fraction) -> Fraction:
    return (y - 1) * _HUNDRED


def _dyadic(value: Fraction) -> Decimal:
    """A rational whose denominator is a power of two, as an exact Decimal."""
    twos = value.denominator.bit_length() - 1
    assert value.denominator == 1 << twos
    return Decimal(f"{value.numerator * 5**twos}E-{twos}")


class _Poly:
    """g with its coefficients rounded to the working precision, for certified evaluation."""

    def __init__(self, c: Sequence[int]) -> None:
        self.ctx = _context()
        self.exact = list(c)
        self.small = len(c) <= MULTI_MAX_FLOWS
        self.digits = [self.ctx.create_decimal(x) for x in c]
        n = len(c) - 1
        # |computed - true| <= gamma_(2n+2) * sum |c_i| y^i; doubled for the rounding of the bound
        self.factor = self.ctx.multiply(Decimal(4 * n + 8), Decimal(f"1E{1 - WORK_DIGITS}"))

    def evaluate(self, y: Decimal) -> tuple[Decimal, Decimal, int | None]:
        """(g(y), g'(y), the sign of g(y)): the sign is certified from the decimal value when it
        exceeds the rounding bound, else computed exactly for a short polynomial, else None."""
        mul, add = self.ctx.multiply, self.ctx.add
        top = self.digits[-1]
        g, d, s = top, Decimal(0), self.ctx.abs(top)
        for coefficient in reversed(self.digits[:-1]):
            d = add(mul(d, y), g)
            g = add(mul(g, y), coefficient)
            s = add(mul(s, y), self.ctx.abs(coefficient))
        bound = mul(s, self.factor)
        if g > bound:
            return g, d, 1
        if g < self.ctx.minus(bound):
            return g, d, -1
        if self.small:  # a short polynomial is cheap to evaluate exactly
            return g, d, _sign(_exact_value(self.exact, Fraction(y)))
        return g, d, None

    def sign(self, y: Fraction) -> int | None:
        """The certified sign of g at a dyadic point."""
        return self.evaluate(_dyadic(y))[2]


def _no_convergence(near: Fraction) -> MathError:
    shown = render(Num(_rate(near), False), "en", None, "half_up", 6).value
    return MathError(
        "no convergence: the internal rate of return cannot be pinned down to 50 digits",
        hint=f"the cash flows are ill-conditioned near {shown}% (rates very close together "
        "or repeated); evaluate npv at nearby rates instead",
    )


def _refine(
    poly: _Poly,
    lo: Decimal,
    hi: Decimal,
    sign_lo: int,
    trace: Trace | None,
    width: Decimal = REL_WIDTH,
) -> tuple[Decimal, Decimal]:
    """Shrink [lo, hi] (g has the sign `sign_lo` at lo, the opposite at hi, one root inside)
    until hi - lo <= width * |r| for every r = y - 1 in it (1e-56 by default). Newton's step
    is taken when it stays inside and at least halves the step before it, else the bracket is
    bisected."""
    ctx = poly.ctx
    two = Decimal(2)
    x = ctx.divide(ctx.add(lo, hi), two)
    step_before = step = ctx.subtract(hi, lo)
    for _ in range(MAX_REFINE):
        g, d, s = poly.evaluate(x)
        if s == 0:  # x is the root itself
            return x, x
        if s is None:  # x is within the rounding noise of the root
            bracket = _certify(poly, x, lo, hi, sign_lo, width)
            if bracket is None:
                raise _no_convergence(Fraction(x))
            return bracket
        if s == sign_lo:
            lo = x
        else:
            hi = x
        newton = ctx.subtract(x, ctx.divide(g, d)) if d else lo
        halves = ctx.multiply(ctx.abs(ctx.subtract(newton, x)), two) <= ctx.abs(step_before)
        if lo < newton < hi and halves:
            step_before, step = step, ctx.subtract(newton, x)
            candidate, how = newton, "newton"
        else:
            candidate = ctx.divide(ctx.add(lo, hi), two)
            step_before, step = step, ctx.subtract(hi, lo)
            how = "bisect"
        if not lo < candidate < hi:  # the bracket is down to the working precision
            bracket = _certify(poly, candidate, lo, hi, sign_lo, width)
            if bracket is None:
                raise _no_convergence(Fraction(candidate))
            return bracket
        if trace is not None:
            trace.add(
                how,
                [Num(_rate(Fraction(lo)), False), Num(_rate(Fraction(hi)), False)],
                Num(_rate(Fraction(candidate)), False),
            )
        x = candidate
        tolerance = ctx.multiply(ctx.abs(ctx.subtract(x, Decimal(1))), width)
        if ctx.abs(step) <= tolerance:  # converged: certify a bracket around x
            bracket = _certify(poly, x, lo, hi, sign_lo, width)
            if bracket is not None:
                return bracket
    raise _no_convergence(Fraction(x))


def _certify(
    poly: _Poly, x: Decimal, lo: Decimal, hi: Decimal, sign_lo: int, width: Decimal
) -> tuple[Decimal, Decimal] | None:
    """A bracket of x -/+ width/25 * |r| whose ends have certified opposite signs, or None."""
    ctx = poly.ctx
    delta = ctx.multiply(ctx.abs(ctx.subtract(x, Decimal(1))), ctx.divide(width, Decimal(25)))
    left, right = max(lo, ctx.subtract(x, delta)), min(hi, ctx.add(x, delta))
    if not left < right:
        return None
    if _sign(ctx.subtract(left, 1)) * _sign(ctx.subtract(right, 1)) <= 0:
        return None
    for end, wanted in ((left, sign_lo), (right, -sign_lo)):
        if end in (lo, hi):
            continue
        got = poly.evaluate(end)[2]
        if got == 0:  # the end is the root itself
            return end, end
        if got != wanted:
            return None
    return left, right


def _answer(c: Sequence[int], poly: _Poly, lo: Decimal, hi: Decimal) -> Num:
    """The rate in % for a converged bracket: exact when a small rational root is in it."""
    ctx = poly.ctx
    low, high = Fraction(lo), Fraction(hi)
    if low == high:
        return Num(_rate(low), True)
    candidate = ((low + high) / 2).limit_denominator(CANDIDATE_DENOMINATOR)
    if low <= candidate <= high and _exact_value(c, candidate) == 0:
        return Num(_rate(candidate), True)
    middle = ctx.divide(ctx.add(lo, hi), Decimal(2))
    return Num(from_decimal(ctx.multiply(ctx.subtract(middle, 1), Decimal(100))), False)


def _single(c: list[int], trace: Trace | None) -> Num:
    """V = 1: the one root, bracketed between powers of two, then refined."""
    total = sum(c)
    if total == 0:
        return Num(Fraction(0), True)
    poly = _Poly(c)
    s1 = _sign(total)  # sign of g at y = 1
    direction = 1 if s1 == _sign(c[0]) else -1  # g keeps the sign of c_0 below the root
    bits = max(abs(x).bit_length() for x in c) + 2
    k_in, k, k_out = 0, 1, 0
    while not k_out:
        if k > 2 * bits:  # beyond the Cauchy bound: cannot happen for a polynomial
            raise _no_convergence(Fraction(2) ** (direction * k_in))
        s = poly.sign(Fraction(2) ** (direction * k))
        if s == -s1:
            k_out = k
        else:
            if s == s1:
                k_in = k
            k *= 2
    while k_out - k_in > 1:
        middle = (k_in + k_out) // 2
        s = poly.sign(Fraction(2) ** (direction * middle))
        if s is None:
            break
        if s == s1:
            k_in = middle
        else:
            k_out = middle
    inside, outside = Fraction(2) ** (direction * k_in), Fraction(2) ** (direction * k_out)
    lo, hi = min(inside, outside), max(inside, outside)
    sign_lo = s1 if lo == inside else -s1
    if trace is not None:
        trace.add("bracket", [Num(_rate(lo)), Num(_rate(hi))], str(1), note="one rate lies here")
    low, high = _refine(poly, _dyadic(lo), _dyadic(hi), sign_lo, trace)
    return _answer(c, poly, low, high)


def _taylor_shift(p: list[int]) -> list[int]:
    """Coefficients of p(x + 1)."""
    a = list(p)
    n = len(a) - 1
    for i in range(n):
        for k in range(n - 1, i - 1, -1):
            a[k] += a[k + 1]
    return a


def _variations(p: Sequence[int]) -> int:
    return sign_changes([Fraction(x) for x in p])


def _primitive(p: list[int]) -> list[int]:
    content = 0
    for x in p:
        content = gcd(content, x)
    return [x // content for x in p] if content > 1 else p


def _deflate(c: list[int], root: Fraction) -> list[int]:
    """c / (q*y - p) for an exact root y = p/q (Gauss: the quotient has integer coefficients)."""
    p, q = root.numerator, root.denominator
    n = len(c) - 1
    h = [0] * n
    carry = 0
    for i in range(n, 0, -1):
        value, remainder = divmod(c[i] + p * carry, q)
        assert remainder == 0
        h[i - 1] = carry = value
    assert c[0] == -p * h[0]
    return _primitive(h)


def _vca(c: list[int]) -> Fraction | list[tuple[Fraction, Fraction]]:
    """Isolating intervals of the roots y > 0 of g, or an exact dyadic root met on the way."""
    n = len(c) - 1
    if n == 0:
        return []
    bound = (max(abs(x) for x in c[:-1]) // abs(c[-1]) + 1).bit_length()
    scale = Fraction(2) ** bound  # every root y > 0 is below 2^bound
    stack = [(_primitive([x << (bound * i) for i, x in enumerate(c)]), 0, 0)]
    intervals: list[tuple[Fraction, Fraction]] = []
    nodes = 0
    while stack:
        p, k, j = stack.pop()
        nodes += 1
        if nodes > MAX_NODES:
            raise LimitExceeded(
                "the rates of return are too many or too close to separate",
                hint=f"the search stopped after {MAX_NODES} intervals; use npv at given rates",
            )
        v = _variations(_taylor_shift(p[::-1]))
        if v == 0:
            continue
        if v == 1:
            intervals.append((Fraction(j, 1 << k) * scale, Fraction(j + 1, 1 << k) * scale))
            continue
        if k >= MAX_DEPTH:
            raise _no_convergence(Fraction(2 * j + 1, 1 << (k + 1)) * scale)
        m = len(p) - 1
        left = _primitive([x << (m - i) for i, x in enumerate(p)])
        right = _taylor_shift(left)
        if right[0] == 0:
            return Fraction(2 * j + 1, 1 << (k + 1)) * scale
        stack.append((_primitive(right), k + 1, 2 * j + 1))
        stack.append((left, k + 1, 2 * j))
    intervals.sort()
    return intervals


def _derivative(c: Sequence[int]) -> list[int]:
    return [i * x for i, x in enumerate(c)][1:]


def _trim(p: list[int]) -> list[int]:
    while p and p[-1] == 0:
        p.pop()
    return p


def _pseudo_remainder(a: list[int], b: list[int]) -> list[int]:
    """The remainder of a / b over the integers, up to a positive factor (b nonzero)."""
    a = list(a)
    while len(a) >= len(b):
        shift = len(a) - len(b)
        lead_a, lead_b = a[-1], b[-1]
        a = [x * lead_b for x in a]
        for i, y in enumerate(b):
            a[i + shift] -= lead_a * y
        _trim(a)
    return a


def _exact_quotient(a: list[int], b: list[int]) -> list[int]:
    """a / b for polynomials where b divides a (b primitive: Gauss gives integer coefficients)."""
    a = list(a)
    quotient = [0] * (len(a) - len(b) + 1)
    for k in range(len(quotient) - 1, -1, -1):
        value, remainder = divmod(a[k + len(b) - 1], b[-1])
        assert remainder == 0
        quotient[k] = value
        for i, y in enumerate(b):
            a[i + k] -= value * y
    return quotient


def _squarefree(c: list[int]) -> list[int]:
    """c / gcd(c, c'): the same roots, each once, all simple."""
    a, b = _primitive(list(c)), _primitive(_trim(_derivative(c)))
    while b:
        a, b = b, _primitive(_trim(_pseudo_remainder(a, b)))
    return c if len(a) == 1 else _primitive(_exact_quotient(c, a if a[-1] > 0 else [-x for x in a]))


def _several(c: list[int], trace: Trace | None) -> list[Num]:
    """V >= 2: every distinct root y > 0, each once whatever its multiplicity. Exactly one is
    refined to 50 digits; several to 1e-15 of |r|, enough to name them in the error (or to 50
    digits when two of them agree to that many)."""
    c = _squarefree(c)
    exact: list[Fraction] = []
    while True:
        found = Fraction(1) if sum(c) == 0 else _vca(c)
        if not isinstance(found, Fraction):
            break
        if found not in exact:  # a repeated root is one rate
            exact.append(found)
        c = _deflate(c, found)
        if len(c) == 1:
            found = []
            break
    count = len(exact) + len(found)
    if trace is not None:
        trace.add("isolate", [], str(count), note="exact root isolation over the integers")
    poly = _Poly(c) if found else None

    def refined(width: Decimal) -> list[Num]:
        roots = [Num(_rate(y), True) for y in exact]
        for lo, hi in found:
            assert poly is not None
            sign_lo = poly.sign(lo)
            assert sign_lo in (1, -1)  # a short polynomial is signed exactly; lo is not a root
            low, high = _refine(poly, _dyadic(lo), _dyadic(hi), sign_lo, trace, width)
            roots.append(_answer(c, poly, low, high))
        roots.sort(key=lambda num: num.value)
        return roots

    if count == 1:
        return refined(REL_WIDTH)
    roots = refined(LIST_WIDTH)
    if _shown(roots, LIST_DIGITS) is None:  # two rates agree to the digits that can be shown
        roots = refined(REL_WIDTH)
    return roots


def _shown(roots: Sequence[Num], digits_to: int) -> list[str] | None:
    """The rates as texts with 10 significant digits, more (up to `digits_to`) until no two
    are the same text; None when they still agree at `digits_to`."""
    shown = roots[:LIST_MAX]
    for digits in range(10, digits_to + 1):
        rounded = [canonical(round_significant(r.value, digits, "half_up")) for r in shown]
        if len(set(rounded)) == len(rounded):
            return [
                canonical(r.value) if r.exact and is_terminating(r.value) else "about " + text
                for r, text in zip(shown, rounded, strict=True)
            ]
    return None


def _listed(roots: Sequence[Num]) -> str:
    """The rates for a message: 10 significant digits, more until they differ."""
    texts = _shown(roots, 50) or _shown(roots, 13) or []
    more = len(roots) - len(texts)
    return ", ".join(t + "%" for t in texts) + (f" and {more} more" if more > 0 else "")


def irr(flows: Sequence[Num], limits: Limits, trace: Trace | None) -> Num:
    """The internal rate of return of `flows` (period 0 first) in percent per period."""
    cap = min(limits.max_rows, limits.max_exponent + 1)
    if len(flows) > cap:
        raise LimitExceeded("too many cash flows", hint=f"the limit is {cap}")
    values = [f.value for f in flows]
    if all(v == 0 for v in values):
        raise MathError(
            "every cash flow is 0, so every rate gives a net present value of 0",
            hint="an IRR needs at least one outflow and one inflow",
        )
    changes = sign_changes(values)
    if trace is not None:
        trace.add("sign_changes", [], str(changes), note="Descartes: at most this many IRRs")
    if changes == 0:
        raise MathError(
            "the cash flows never change sign, so there is no internal rate of return",
            hint="an IRR needs at least one outflow (negative) and one inflow (positive)",
        )
    c = _coefficients(values)
    if changes == 1:
        root = _single(c, trace)
    else:
        if len(c) > MULTI_MAX_FLOWS:  # zero flows at either end are not counted
            raise LimitExceeded(
                f"the cash flows change sign {changes} times; separating several rates is "
                f"limited to {MULTI_MAX_FLOWS} cash flows",
                hint="with one sign change any length up to the cash-flow limit works",
            )
        roots = _several(c, trace)
        if not roots:
            raise MathError(
                "there is no internal rate of return: the net present value is never 0 "
                "at a rate above -100%",
                hint=f"the cash flows change sign {changes} times but no rate balances them",
            )
        if len(roots) > 1:
            raise MathError(
                f"the internal rate of return is not unique: there are {len(roots)}",
                hint=f"the rates are {_listed(roots)}; use npv at your discount rate instead",
            )
        root = roots[0]
    exact = root.exact and all(f.exact for f in flows)
    result = Num(root.value, exact)
    if trace is not None:
        trace.add("irr", [], result)
    return result
