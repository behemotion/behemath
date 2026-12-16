"""`trend` and `correlate`: values in order, and two columns against each other (spec 6 C)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.expr.evaluate import square_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num
from behemath.kernel.tables.cells import (
    Guard,
    Row,
    SkipLog,
    check_cells,
    check_rows,
    clip,
    key_text,
    lookup,
    numeric_column,
    require_field,
    require_numbers,
    trace_input,
)
from behemath.kernel.tables.compare import change_pct
from behemath.kernel.tables.statistics import average_ranks, total, variance
from behemath.kernel.trace import Trace

Direction = Literal["up", "down", "flat"]


@dataclass(frozen=True)
class TrendPoint:
    row: int
    date: str
    value: Fraction
    moving_avg: Num | None
    change_pct: Num | None


@dataclass(frozen=True)
class TrendReport:
    points: list[TrendPoint]
    first: Fraction
    last: Fraction
    total_change_pct: Num | None
    direction: Direction
    volatility: Num
    skips: SkipLog


def direction_of(first: Fraction, last: Fraction) -> Direction:
    """`flat` when the total change is under 1 % of |first| (any change from 0 counts)."""
    change = last - first
    if change == 0 or (first != 0 and abs(change) * 100 < abs(first)):
        return "flat"
    return "up" if change > 0 else "down"


def trend(
    rows: Sequence[Row],
    metric_field: str,
    date_field: str,
    window: int,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> TrendReport:
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * 2, limits)
    require_field(rows, metric_field)
    require_field(rows, date_field)
    skips = SkipLog()
    column = numeric_column(rows, metric_field, locale, limits, skips)
    require_numbers(column, metric_field, skips)
    if guard is not None:
        guard(sum(v is not None for v in column) * 3)
    trace_input(trace, {"rows": len(rows)}, skips)
    series = [
        (key_text(lookup(rows[i], date_field), date_field, i), i, v)
        for i, v in enumerate(column)
        if v is not None
    ]
    series.sort(key=lambda item: (item[0], item[1]))
    points: list[TrendPoint] = []
    window_sum = Fraction(0)
    for position, (date, index, value) in enumerate(series):
        window_sum += value
        if position >= window:
            window_sum -= series[position - window][2]
        average = Num(window_sum / window) if position >= window - 1 else None
        previous = series[position - 1][2] if position else None
        change = None if previous is None else change_pct(previous, value)
        points.append(TrendPoint(index, date, value, average, change))
    values = [value for _, _, value in series]
    first, last = values[0], values[-1]
    total_change = change_pct(first, last)
    var = variance(values, 0)
    assert var is not None
    volatility = square_root(Num(var), limits)
    if trace is not None:
        trace.add(
            "sort",
            [f"`{date_field}`"],
            Num(Fraction(len(series))),
            note=f"{len(series)} values ordered by `{date_field}` as text",
        )
        averages = sum(1 for p in points if p.moving_avg is not None)
        trace.add(
            "moving_average",
            [Num(Fraction(window))],
            Num(Fraction(averages)),
            note=f"{averages} trailing means of {window} values",
        )
        trace.add("percent_change", [Num(first), Num(last)], total_change or "null")
        trace.add("variance", [f"`{metric_field}`"], Num(var), note="population")
        trace.add("sqrt", [Num(var)], volatility, note="the volatility")
    return TrendReport(
        points, first, last, total_change, direction_of(first, last), volatility, skips
    )


Strength = Literal["weak", "moderate", "strong"]


@dataclass(frozen=True)
class Correlation:
    coefficient: Num
    n: int
    direction: Literal["positive", "negative", "none"]
    strength: Strength
    skips: SkipLog


def strength_of(r_squared: Fraction) -> Strength:
    """|r| < 0.3 weak, < 0.7 moderate, else strong; compared on r² so it is exact."""
    if r_squared < Fraction(9, 100):
        return "weak"
    return "moderate" if r_squared < Fraction(49, 100) else "strong"


def correlate(
    rows: Sequence[Row],
    field_a: str,
    field_b: str,
    method: Literal["pearson", "spearman"],
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
) -> Correlation:
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * 2, limits)
    require_field(rows, field_a)
    require_field(rows, field_b)
    skips = SkipLog()
    column_a = numeric_column(rows, field_a, locale, limits, skips)
    column_b = numeric_column(rows, field_b, locale, limits, skips)
    require_numbers(column_a, field_a, skips)
    require_numbers(column_b, field_b, skips)
    trace_input(trace, {"rows": len(rows)}, skips)
    pairs = [
        (a, b) for a, b in zip(column_a, column_b, strict=True) if a is not None and b is not None
    ]
    if len(pairs) < 2:
        raise InvalidInput(
            f"`{clip(field_a)}` and `{clip(field_b)}` are both numbers in {len(pairs)} row(s)",
            hint="a correlation needs at least 2 rows where both fields are numbers",
        )
    xs = [a for a, _ in pairs]
    ys = [b for _, b in pairs]
    if trace is not None:
        trace.add(
            "pair",
            [f"`{field_a}`", f"`{field_b}`"],
            Num(Fraction(len(pairs))),
            note=f"{len(pairs)} rows with both values",
        )
    if method == "spearman":
        xs, ys = average_ranks(xs), average_ranks(ys)
        if trace is not None:
            trace.add(
                "rank",
                [f"`{field_a}`", f"`{field_b}`"],
                Num(Fraction(len(pairs))),
                note="average ranks for ties",
            )
    n = len(xs)
    sx, sy = total(xs), total(ys)
    sxx = n * sum((x * x for x in xs), Fraction(0)) - sx * sx
    syy = n * sum((y * y for y in ys), Fraction(0)) - sy * sy
    sxy = n * sum((x * y for x, y in zip(xs, ys, strict=True)), Fraction(0)) - sx * sy
    for spread, name in ((sxx, field_a), (syy, field_b)):
        if spread == 0:
            raise MathError(
                f"`{clip(name)}` has the same value in every row",
                hint="a correlation needs both columns to vary",
            )
    r_squared = sxy * sxy / (sxx * syy)
    root = square_root(Num(r_squared), limits)
    r = Num(-root.value if sxy < 0 else root.value, root.exact)
    if trace is not None:
        trace.add(
            "r_squared",
            [Num(sxy), Num(sxx), Num(syy)],
            Num(r_squared),
            note="sxy² / (sxx × syy), each scaled by n",
        )
        trace.add("sqrt", [Num(r_squared)], r, note="the sign of r is the sign of sxy")
    direction: Literal["positive", "negative", "none"] = (
        "positive" if sxy > 0 else "negative" if sxy < 0 else "none"
    )
    return Correlation(r, n, direction, strength_of(r_squared), skips)
