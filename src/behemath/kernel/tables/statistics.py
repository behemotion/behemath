"""Exact statistics over `Fraction` values (spec 5.1, 6 C).

Everything here is exact except a standard deviation whose variance is not a perfect square,
which is computed by `square_root` and flagged inexact.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from math import floor

from behemath.kernel.expr.evaluate import square_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num


def total(values: Sequence[Fraction]) -> Fraction:
    return sum(values, Fraction(0))


def mean(values: Sequence[Fraction]) -> Fraction:
    """The arithmetic mean; `values` is not empty."""
    return total(values) / len(values)


def quantile(ordered: Sequence[Fraction], p: Fraction) -> Fraction:
    """Linear interpolation between closest ranks (`statistics.quantiles(method="inclusive")`).

    `ordered` is sorted ascending and not empty; `0 <= p <= 1`.
    """
    position = (len(ordered) - 1) * p
    low = floor(position)
    if low + 1 >= len(ordered):
        return ordered[low]
    return ordered[low] + (position - low) * (ordered[low + 1] - ordered[low])


def median(ordered: Sequence[Fraction]) -> Fraction:
    return quantile(ordered, Fraction(1, 2))


def variance(values: Sequence[Fraction], ddof: int) -> Fraction | None:
    """Σ(x − mean)² / (n − ddof), exactly; `None` when n ≤ ddof."""
    n = len(values)
    if n - ddof <= 0:
        return None
    s = total(values)
    squares = sum((v * v for v in values), Fraction(0))
    return (squares - s * s / n) / (n - ddof)


def standard_deviation(values: Sequence[Fraction], ddof: int, limits: Limits) -> Num | None:
    var = variance(values, ddof)
    return None if var is None else square_root(Num(var), limits)


def beyond(deviation: Fraction, threshold: Fraction, var: Fraction) -> bool:
    """|deviation| > threshold × √var, decided exactly (threshold ≥ 0, var ≥ 0)."""
    return deviation * deviation > threshold * threshold * var


def average_ranks(values: Sequence[Fraction]) -> list[Fraction]:
    """1-based ranks, ascending; tied values share the mean of their positions."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [Fraction(0)] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        rank = Fraction(i + j + 2, 2)
        for k in range(i, j + 1):
            ranks[order[k]] = rank
        i = j + 1
    return ranks


def competition_ranks(values: Sequence[Fraction]) -> list[int]:
    """1-based ranks, largest first; equal values share the best rank and the next skips."""
    order = sorted(range(len(values)), key=lambda i: (-values[i], i))
    ranks = [0] * len(values)
    for position, index in enumerate(order):
        previous = order[position - 1] if position else None
        if previous is not None and values[previous] == values[index]:
            ranks[index] = ranks[previous]
        else:
            ranks[index] = position + 1
    return ranks
