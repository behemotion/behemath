"""Percentages and shares, exactly (spec 6 A)."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from math import floor

from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace

_HUNDRED = Num(Fraction(100))


def percent_of(part: Num, whole: Num, trace: Trace | None) -> Num:
    """`part / whole × 100`."""
    if whole.value == 0:
        raise MathError("division by zero", hint="the whole is 0, so there is no percentage")
    exact = part.exact and whole.exact
    ratio = Num(part.value / whole.value, exact)
    result = Num(ratio.value * 100, exact)
    if trace is not None:
        trace.add("divide", [part, whole], ratio)
        trace.add("multiply", [ratio, _HUNDRED], result)
    return result


def percent_change(old: Num, new: Num, trace: Trace | None) -> tuple[Num, Num]:
    """The difference `new − old` and the change as a percentage of `abs(old)`."""
    if old.value == 0:
        raise MathError("division by zero", hint="a change from 0 has no percentage")
    exact = old.exact and new.exact
    difference = Num(new.value - old.value, exact)
    base = old
    if trace is not None:
        trace.add("subtract", [new, old], difference)
    if old.value < 0:
        base = Num(-old.value, old.exact)
        if trace is not None:
            trace.add("abs", [old], base)
    ratio = Num(difference.value / base.value, exact)
    percent = Num(ratio.value * 100, exact)
    if trace is not None:
        trace.add("divide", [difference, base], ratio)
        trace.add("multiply", [ratio, _HUNDRED], percent)
    return difference, percent


def percent_apply(base: Num, percent: Num, trace: Trace | None) -> tuple[Num, Num]:
    """The delta `base × percent / 100` and the value `base + delta`."""
    exact = base.exact and percent.exact
    factor = Num(percent.value / 100, percent.exact)
    delta = Num(base.value * factor.value, exact)
    value = Num(base.value + delta.value, exact)
    if trace is not None:
        trace.add("divide", [percent, _HUNDRED], factor)
        trace.add("multiply", [base, factor], delta)
        trace.add("add", [base, delta], value)
    return delta, value


def shares(values: Sequence[Num], trace: Trace | None) -> tuple[Num, list[Num]]:
    """The total and each value's percentage of it."""
    for index, num in enumerate(values):
        if num.value < 0:
            raise InvalidInput(
                "shares need non-negative values", hint=f"value #{index + 1} is negative"
            )
    total = Num(sum((v.value for v in values), Fraction(0)), all(v.exact for v in values))
    if total.value == 0:
        raise MathError("the total is 0", hint="the values sum to 0, so no share can be computed")
    if trace is not None:
        trace.add("sum", list(values), total)
    percentages: list[Num] = []
    for num in values:
        percent = Num(num.value / total.value * 100, num.exact and total.exact)
        percentages.append(percent)
        if trace is not None:
            trace.add("share", [num, total], percent)
    return total, percentages


def balance(percentages: Sequence[Fraction], places: int) -> list[Fraction]:
    """Round to `places` so the results sum to exactly 100 (largest remainder, ties: earlier)."""
    scale = 10**places
    scaled = [p * scale for p in percentages]
    floors = [floor(s) for s in scaled]
    missing = 100 * scale - sum(floors)
    order = sorted(range(len(scaled)), key=lambda i: (-(scaled[i] - floors[i]), i))
    for i in order[: max(missing, 0)]:
        floors[i] += 1
    return [Fraction(f, scale) for f in floors]
