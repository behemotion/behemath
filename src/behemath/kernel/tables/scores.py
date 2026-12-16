"""`rank` and `anomalies`: how far each group or row is from the rest (spec 6 C).

Every flag is decided on exact values; only a displayed z-score may be inexact.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.expr.evaluate import square_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num, canonical
from behemath.kernel.tables.cells import (
    Guard,
    Row,
    SkipLog,
    check_cells,
    check_rows,
    numeric_column,
    require_field,
    require_numbers,
    trace_input,
)
from behemath.kernel.tables.statistics import (
    beyond,
    competition_ranks,
    mean,
    median,
    quantile,
    total,
    variance,
)
from behemath.kernel.tables.summary import group_rows
from behemath.kernel.trace import Trace

Method = Literal["zscore", "iqr", "mad"]
DEFAULT_THRESHOLDS: dict[str, Fraction] = {
    "zscore": Fraction(2),
    "iqr": Fraction(3, 2),
    "mad": Fraction(7, 2),
}
MAD_SCALE = Fraction(6745, 10000)  # 0.6745: makes the MAD comparable to a standard deviation


def _not_negative(value: Fraction, name: str) -> None:
    if value < 0:
        raise InvalidInput(f"`{name}` is negative", hint=f"pass 0 or more for `{name}`")


@dataclass(frozen=True)
class RankRow:
    rank: int
    group: str
    sum: Fraction
    count: int
    deviation_pct: Num | None
    z: Num | None
    outlier: bool


@dataclass(frozen=True)
class RankTable:
    rows: list[RankRow]
    mean: Num
    std: Num
    unranked: list[str]
    skips: SkipLog


def rank(
    rows: Sequence[Row],
    metric_field: str,
    group_field: str,
    outlier_z: Fraction,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> RankTable:
    _not_negative(outlier_z, "outlier_z")
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * 2, limits)
    require_field(rows, metric_field)
    require_field(rows, group_field)
    skips = SkipLog()
    column = numeric_column(rows, metric_field, locale, limits, skips)
    require_numbers(column, metric_field, skips)
    groups = group_rows(rows, group_field, locale)
    if guard is not None:
        guard(len(groups) * 4)
    trace_input(trace, {"rows": len(rows)}, skips)
    keys: list[str] = []
    sums: list[Fraction] = []
    counts: list[int] = []
    unranked: list[str] = []
    for key, indices in groups:
        assert key is not None
        values = [v for v in (column[i] for i in indices) if v is not None]
        if not values:
            unranked.append(key)
            continue
        keys.append(key)
        sums.append(total(values))
        counts.append(len(values))
        if trace is not None:
            trace.add("sum", [f"`{metric_field}` in {key}"], Num(sums[-1]))
    average = mean(sums)
    var = variance(sums, 0)
    assert var is not None
    sd = square_root(Num(var), limits)
    if trace is not None:
        trace.add("mean", [Num(total(sums)), Num(Fraction(len(sums)))], Num(average))
        trace.add("variance", [f"sums of `{metric_field}`"], Num(var), note="population")
        trace.add("sqrt", [Num(var)], sd)
    ranks = competition_ranks(sums)
    order = sorted(range(len(sums)), key=lambda i: (ranks[i], i))
    table: list[RankRow] = []
    for i in order:
        deviation = sums[i] - average
        table.append(
            RankRow(
                ranks[i],
                keys[i],
                sums[i],
                counts[i],
                None if average == 0 else Num(deviation / abs(average) * 100),
                None if var == 0 else Num(deviation / sd.value, sd.exact),
                var != 0 and beyond(deviation, outlier_z, var),
            )
        )
    if trace is not None:
        outliers = sum(1 for row in table if row.outlier)
        trace.add(
            "rank",
            [Num(outlier_z)],
            Num(Fraction(outliers)),
            note=f"{len(table)} groups ranked by sum, largest first; "
            f"{outliers} with |z| above the threshold",
        )
    return RankTable(table, Num(average), sd, unranked, skips)


@dataclass(frozen=True)
class Anomaly:
    row: int
    value: Fraction
    score: Num
    direction: Literal["high", "low"]
    reason: str


@dataclass(frozen=True)
class AnomalyReport:
    method: Method
    threshold: Fraction
    checked: int
    anomalies: list[Anomaly]
    center: Num
    spread: Num
    lower: Num
    upper: Num
    skips: SkipLog


def _zero_spread(method: str, what: str) -> MathError:
    other = "iqr" if method != "iqr" else "zscore"
    return MathError(
        f"the {what} is 0, so `{method}` cannot score the values",
        hint=f"most values are equal; try method `{other}`, or check the column",
    )


def anomalies(
    rows: Sequence[Row],
    metric_field: str,
    method: Method,
    threshold: Fraction | None,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> AnomalyReport:
    t = DEFAULT_THRESHOLDS[method] if threshold is None else threshold
    _not_negative(t, "threshold")
    check_rows({"rows": rows}, limits)
    check_cells(len(rows), limits)
    require_field(rows, metric_field)
    skips = SkipLog()
    column = numeric_column(rows, metric_field, locale, limits, skips)
    require_numbers(column, metric_field, skips)
    trace_input(trace, {"rows": len(rows)}, skips)
    present = [(i, v) for i, v in enumerate(column) if v is not None]
    values = [v for _, v in present]
    shown_t = canonical(t)
    found: list[Anomaly] = []
    if method == "zscore":
        average = mean(values)
        var = variance(values, 0)
        assert var is not None
        if var == 0:
            raise _zero_spread(method, "standard deviation")
        sd = square_root(Num(var), limits)
        center, spread = Num(average), sd
        lower = Num(average - t * sd.value, sd.exact)
        upper = Num(average + t * sd.value, sd.exact)
        if trace is not None:
            trace.add("mean", [Num(total(values)), Num(Fraction(len(values)))], center)
            trace.add("variance", [f"`{metric_field}`"], Num(var), note="population")
            trace.add("sqrt", [Num(var)], sd)
        for i, x in present:
            if beyond(x - average, t, var):
                high = x > average
                found.append(
                    Anomaly(
                        i,
                        x,
                        Num(abs(x - average) / sd.value, sd.exact),
                        "high" if high else "low",
                        f"more than {shown_t} standard deviations "
                        f"{'above' if high else 'below'} the mean",
                    )
                )
    elif method == "iqr":
        ordered = sorted(values)
        q1, q3 = quantile(ordered, Fraction(1, 4)), quantile(ordered, Fraction(3, 4))
        iqr = q3 - q1
        if iqr == 0:
            raise _zero_spread(method, "interquartile range")
        center, spread = Num(median(ordered)), Num(iqr)
        lower, upper = Num(q1 - t * iqr), Num(q3 + t * iqr)
        if trace is not None:
            trace.add("quantile", [f"`{metric_field}`", "0.25"], Num(q1))
            trace.add("quantile", [f"`{metric_field}`", "0.75"], Num(q3))
            trace.add("subtract", [Num(q3), Num(q1)], spread, note="the interquartile range")
        for i, x in present:
            if x > upper.value:
                reason = f"above Q3 + {shown_t} × IQR"
                found.append(Anomaly(i, x, Num((x - q3) / iqr), "high", reason))
            elif x < lower.value:
                reason = f"below Q1 − {shown_t} × IQR"
                found.append(Anomaly(i, x, Num((q1 - x) / iqr), "low", reason))
    else:
        ordered = sorted(values)
        mid = median(ordered)
        mad = median(sorted(abs(v - mid) for v in values))
        if mad == 0:
            raise _zero_spread(method, "median absolute deviation")
        center, spread = Num(mid), Num(mad)
        reach = t * mad / MAD_SCALE
        lower, upper = Num(mid - reach), Num(mid + reach)
        if trace is not None:
            trace.add("median", [f"`{metric_field}`"], center)
            trace.add("median", [f"|`{metric_field}` − median|"], spread, note="the MAD")
        for i, x in present:
            score = MAD_SCALE * abs(x - mid) / mad
            if score > t:
                high = x > mid
                found.append(
                    Anomaly(
                        i,
                        x,
                        Num(score),
                        "high" if high else "low",
                        f"modified z-score above {shown_t}, {'above' if high else 'below'} "
                        "the median",
                    )
                )
    if guard is not None:
        guard(len(found) * 2)
    if trace is not None:
        trace.add(
            "flag",
            [Num(t)],
            Num(Fraction(len(found))),
            note=f"{len(found)} of {len(values)} values beyond the threshold",
        )
    return AnomalyReport(method, t, len(values), found, center, spread, lower, upper, skips)
