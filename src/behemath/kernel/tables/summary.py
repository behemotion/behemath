"""`aggregate` and `stats`: one row of figures per group (spec 6 C)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.evaluate import square_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num
from behemath.kernel.tables.cells import (
    MISSING,
    Guard,
    Row,
    SkipLog,
    check_cells,
    check_rows,
    clip,
    key_id,
    lookup,
    numeric_column,
    require_field,
    require_numbers,
    trace_input,
)
from behemath.kernel.tables.statistics import mean, median, quantile, total, variance
from behemath.kernel.trace import Trace

AggFunc = Literal["sum", "mean", "median", "count", "min", "max"]


def group_rows(
    rows: Sequence[Row], group_field: str | None, locale: Locale
) -> list[tuple[str | None, list[int]]]:
    """Row indices per group, in order of first appearance, each with the text to show.

    Groups are told apart by `key_id`: `1.5` and `"1.50"` are one group, `true` and `"true"`
    are two.
    """
    if group_field is None:
        return [(None, list(range(len(rows))))]
    groups: dict[tuple[str, str], tuple[str, list[int]]] = {}
    for index, row in enumerate(rows):
        key, text = key_id(lookup(row, group_field), group_field, index, locale)
        groups.setdefault(key, (text, []))[1].append(index)
    return list(groups.values())


def _label(field: str, group: str | None) -> str:
    return f"`{field}`" if group is None else f"`{field}` in {group}"


def _values_note(count: int) -> str:
    return f"{count} value" if count == 1 else f"{count} values"


def _apply(func: AggFunc, values: list[Fraction]) -> Num | None:
    if func == "count":
        return Num(Fraction(len(values)))
    if not values:
        return None
    if func == "sum":
        return Num(total(values))
    if func == "mean":
        return Num(mean(values))
    if func == "median":
        return Num(median(sorted(values)))
    return Num(min(values) if func == "min" else max(values))


@dataclass(frozen=True)
class AggregateRow:
    group: str | None
    values: dict[str, Num | None]  # field → its aggregate, then `<field>_share_pct`


@dataclass(frozen=True)
class AggregateTable:
    rows: list[AggregateRow]
    total: AggregateRow | None  # only with a group field
    notes: list[str]
    skips: SkipLog


def aggregate(
    rows: Sequence[Row],
    agg_fields: Mapping[str, AggFunc],
    group_field: str | None,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> AggregateTable:
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * (len(agg_fields) + (group_field is not None)), limits)
    for field in [*agg_fields, *([group_field] if group_field else [])]:
        require_field(rows, field)
    for field, func in agg_fields.items():
        if func == "sum" and f"{field}_share_pct" in agg_fields:
            raise InvalidInput(
                f"`{clip(field)}_share_pct` is both a field and the share of `{clip(field)}`",
                hint="rename the field in the rows",
            )
    skips = SkipLog()
    columns: dict[str, list[Fraction | None]] = {}
    for field, func in agg_fields.items():
        if func == "count":
            column: list[Fraction | None] = []
            for index, row in enumerate(rows):
                raw = lookup(row, field)
                if raw is MISSING or raw is None or (isinstance(raw, str) and not raw.strip()):
                    reason = "missing" if raw is MISSING else "null" if raw is None else "empty"
                    skips.add(field, index, reason, raw)
                    column.append(None)
                else:
                    column.append(Fraction(0))  # present; only presence is counted
            columns[field] = column
        else:
            columns[field] = numeric_column(rows, field, locale, limits, skips)
            require_numbers(columns[field], field, skips)
    groups = group_rows(rows, group_field, locale)
    if guard is not None:
        shares = sum(1 for func in agg_fields.values() if func == "sum")
        guard((len(groups) + (group_field is not None)) * (len(agg_fields) + shares))
    trace_input(trace, {"rows": len(rows)}, skips)

    def figures(group: str | None, indices: Sequence[int], op: str | None) -> AggregateRow:
        values: dict[str, Num | None] = {}
        for field, func in agg_fields.items():
            present = [v for v in (columns[field][i] for i in indices) if v is not None]
            result = _apply(func, present)
            values[field] = result
            if trace is not None:
                trace.add(
                    op or func,
                    [_label(field, group)],
                    "null" if result is None else result,
                    note=_values_note(len(present)),
                )
        return AggregateRow(group, values)

    table = [figures(group, indices, None) for group, indices in groups]
    overall = figures(None, range(len(rows)), "total") if group_field is not None else None
    notes: list[str] = []
    for field, func in agg_fields.items():
        if func != "sum":
            continue
        sums = [line.values[field] for line in table]
        grand = total([s.value for s in sums if s is not None])
        if any(s is not None and s.value < 0 for s in sums):
            notes.append(f"`{field}` has no shares: a group's sum is negative")
            continue
        if grand == 0:
            notes.append(f"`{field}` has no shares: the total is 0")
            continue
        for line, s in zip(table, sums, strict=True):
            share = None if s is None else Num(s.value / grand * 100)
            line.values[f"{field}_share_pct"] = share
            if trace is not None and s is not None and share is not None:
                trace.add("share", [s, Num(grand)], share)
        if overall is not None:
            overall.values[f"{field}_share_pct"] = Num(Fraction(100))
    return AggregateTable(table, overall, notes, skips)


@dataclass(frozen=True)
class StatsRow:
    group: str | None
    count: int
    sum: Num | None
    mean: Num | None
    median: Num | None
    std: Num | None
    min: Num | None
    max: Num | None
    q1: Num | None
    q3: Num | None


@dataclass(frozen=True)
class StatsTable:
    rows: list[StatsRow]
    skips: SkipLog


def stats(
    rows: Sequence[Row],
    metric_field: str,
    group_field: str | None,
    ddof: int,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> StatsTable:
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * (1 + (group_field is not None)), limits)
    require_field(rows, metric_field)
    if group_field is not None:
        require_field(rows, group_field)
    skips = SkipLog()
    column = numeric_column(rows, metric_field, locale, limits, skips)
    require_numbers(column, metric_field, skips)
    groups = group_rows(rows, group_field, locale)
    if guard is not None:
        guard(len(groups) * 9)
    trace_input(trace, {"rows": len(rows)}, skips)
    kind = "population" if ddof == 0 else "sample (n − 1)"
    table: list[StatsRow] = []
    for group, indices in groups:
        values = [v for v in (column[i] for i in indices) if v is not None]
        label = _label(metric_field, group)
        if not values:
            table.append(StatsRow(group, 0, None, None, None, None, None, None, None, None))
            if trace is not None:
                trace.add("count", [label], Num(Fraction(0)), note="no numbers in this group")
            continue
        ordered = sorted(values)
        s, m = total(values), mean(values)
        var = variance(values, ddof)
        sd = None if var is None else square_root(Num(var), limits)
        q1, mid, q3 = (quantile(ordered, Fraction(k, 4)) for k in (1, 2, 3))
        if trace is not None:
            trace.add("sum", [label], Num(s), note=_values_note(len(values)))
            trace.add("mean", [Num(s), Num(Fraction(len(values)))], Num(m))
            if var is None:
                trace.add("variance", [label], "null", note=f"{kind}: needs more than {ddof} value")
            else:
                trace.add("variance", [label], Num(var), note=kind)
                assert sd is not None
                trace.add("sqrt", [Num(var)], sd)
            trace.add("median", [label], Num(mid))
            trace.add("quantile", [label, "0.25"], Num(q1))
            trace.add("quantile", [label, "0.75"], Num(q3))
        table.append(
            StatsRow(
                group,
                len(values),
                Num(s),
                Num(m),
                Num(mid),
                sd,
                Num(ordered[0]),
                Num(ordered[-1]),
                Num(q1),
                Num(q3),
            )
        )
    return StatsTable(table, skips)
