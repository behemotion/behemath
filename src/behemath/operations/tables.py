"""Area C: statistics over rows passed in the call (spec 6 C)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, Field

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.evaluate import shown
from behemath.kernel.numbers import Num, render
from behemath.kernel.tables.cells import Guard, SkipLog, clip
from behemath.kernel.tables.compare import diff, reconcile
from behemath.kernel.tables.scores import Method, anomalies, rank
from behemath.kernel.tables.series import correlate, trend
from behemath.kernel.tables.summary import AggFunc, AggregateRow, StatsRow, aggregate, stats
from behemath.operations.common import Call, CommonArgs, Int, Number, Result

Rows = list[dict[str, Any]]
Cell = str | int | float | None


class SkipFirst(BaseModel):
    row: int
    reason: str
    value: str | None


class SkipOut(BaseModel):
    count: int
    reasons: dict[str, int]
    first: SkipFirst


class TableResult(Result):
    skipped: dict[str, SkipOut] | None = None


def skipped(log: SkipLog) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, skips in log.fields.items():
        assert skips.first is not None
        first = skips.first
        out[label] = {
            "count": skips.count,
            "reasons": dict(skips.reasons),
            "first": {"row": first.row, "reason": first.reason, "value": first.value},
        }
    return out


def cells(
    call: Call, values: Mapping[str, Num | None], texts: dict[str, str] | None = None
) -> tuple[dict[str, Cell], bool]:
    """Table cells (spec 5.3, default places 4) and whether every one is shown exactly.

    An inexact figure is first rounded to the 50 digits that are right, like any inexact
    result. A cell is not localized: only its value is wanted. `texts`, when given, receives
    each cell's text.
    """
    out: dict[str, Cell] = {}
    exact = True
    for name, num in values.items():
        if num is None:
            out[name] = None
            continue
        rendered = render(shown(num), call.locale, call.places, call.rounding, 4, localize=False)
        out[name] = call.out(rendered.value)
        exact = exact and rendered.exact and call.lossless(rendered.value)
        if texts is not None:
            texts[name] = rendered.value
    return out, exact


def count(call: Call, n: int) -> int:
    """A count: always a JSON integer, on every verb and in both `numbers` modes."""
    return n


def number_arg(call: Call, text: str, name: str) -> Num:
    """A number argument; a refusal quotes at most 40 characters of it."""
    if len(text) > 1000:
        raise InvalidInput(
            f"`{name}` is too long to be a number", hint="a number has at most 1000 characters"
        )
    try:
        return call.number(text, name)
    except InvalidInput as exc:
        raise InvalidInput(
            exc.message.replace(repr(text), repr(clip(text))), hint=exc.hint
        ) from None


def _too_large(size: int, limit: int, estimated: bool) -> LimitExceeded:
    return LimitExceeded(
        "the result is too large",
        hint=f"it would be {'about ' if estimated else ''}{size} characters and the limit is "
        f"{limit}; pass fewer rows or groups, or lower places",
    )


def budget(call: Call) -> Guard:
    """A guard that refuses, before anything is computed, a result that cannot fit."""
    limit = call.settings.limits.max_output_chars
    width = (call.places if call.places is not None else 4) + 25

    def guard(figures: int) -> None:
        if figures * width > limit:
            raise _too_large(figures * width, limit, True)

    return guard


def fit(call: Call, body: dict[str, Any]) -> dict[str, Any]:
    """Refuse a result larger than `max_output_chars` instead of returning it."""
    limit = call.settings.limits.max_output_chars
    size = len(json.dumps(body, ensure_ascii=False, default=str))
    if size > limit:
        raise _too_large(size, limit, False)
    return body


# --- aggregate -------------------------------------------------------------------------------


class AggregateArgs(CommonArgs):
    rows: Rows
    agg_fields: dict[str, AggFunc] = Field(
        min_length=1,
        description="field → sum, mean, median, count, min or max; `count` counts the cells "
        "that are present, non-null and not blank (empty or whitespace-only text); non-numeric "
        "text still counts",
    )
    group_field: str | None = None


class AggregateResult(TableResult):
    rows: list[dict[str, Any]] | None = None
    total: dict[str, Any] | None = None
    notes: list[str] | None = None


def _aggregate_row(
    call: Call, row: AggregateRow, texts: dict[str, str] | None = None
) -> dict[str, Any]:
    values, exact = cells(call, row.values, texts)
    item: dict[str, Any] = {} if row.group is None else {"group": row.group}
    return {**item, "values": values, "exact": exact}


def _shares_do_not_add_up(args: AggregateArgs, texts: list[dict[str, str]]) -> bool:
    """Whether some shown shares of a sum do not add up to exactly 100."""
    for field, func in args.agg_fields.items():
        name = f"{field}_share_pct"
        if func != "sum" or not any(name in shown_text for shown_text in texts):
            continue
        if (
            sum(
                (Fraction(shown_text[name]) for shown_text in texts if name in shown_text),
                Fraction(0),
            )
            != 100
        ):
            return True
    return False


def aggregate_op(args: AggregateArgs, call: Call) -> dict[str, Any]:
    table = aggregate(
        args.rows,
        args.agg_fields,
        args.group_field,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    texts: list[dict[str, str]] = [{} for _ in table.rows]
    body: dict[str, Any] = {
        "rows": [
            _aggregate_row(call, row, shown_text)
            for row, shown_text in zip(table.rows, texts, strict=True)
        ]
    }
    if table.total is not None:
        body["total"] = _aggregate_row(call, table.total)
    notes = list(table.notes)
    if _shares_do_not_add_up(args, texts):
        notes.append("shares are rounded independently and may not add up to 100")
    if notes:
        body["notes"] = notes
    body["skipped"] = skipped(table.skips)
    return fit(call, body)


# --- stats -----------------------------------------------------------------------------------


class StatsArgs(CommonArgs):
    rows: Rows
    metric_field: str
    group_field: str | None = None
    ddof: Int = Field(0, ge=0, le=1)


class StatsResult(TableResult):
    rows: list[dict[str, Any]] | None = None


def _stats_row(call: Call, row: StatsRow) -> dict[str, Any]:
    figures, exact = cells(
        call,
        {
            "sum": row.sum,
            "mean": row.mean,
            "median": row.median,
            "std": row.std,
            "min": row.min,
            "max": row.max,
            "q1": row.q1,
            "q3": row.q3,
        },
    )
    item: dict[str, Any] = {} if row.group is None else {"group": row.group}
    return {**item, "count": count(call, row.count), **figures, "exact": exact}


def stats_op(args: StatsArgs, call: Call) -> dict[str, Any]:
    table = stats(
        args.rows,
        args.metric_field,
        args.group_field,
        args.ddof,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    body = {
        "rows": [_stats_row(call, row) for row in table.rows],
        "skipped": skipped(table.skips),
    }
    return fit(call, body)


# --- diff ------------------------------------------------------------------------------------


class DiffArgs(CommonArgs):
    rows_a: Rows
    rows_b: Rows
    key_field: str
    value_fields: list[str] = Field(min_length=1)
    label_field: str | None = None


class DiffResult(TableResult):
    rows: list[dict[str, Any]] | None = None
    only_a: list[str] | None = None
    only_b: list[str] | None = None


def diff_op(args: DiffArgs, call: Call) -> dict[str, Any]:
    table = diff(
        args.rows_a,
        args.rows_b,
        args.key_field,
        args.value_fields,
        args.label_field,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    rows: list[dict[str, Any]] = []
    for row in table.rows:
        item: dict[str, Any] = {"key": row.key}
        if row.label is not None:
            item["label"] = row.label
        values: dict[str, Any] = {}
        exact = True
        for name, pair in row.fields.items():
            shown, pair_exact = cells(
                call, {"a": pair.a, "b": pair.b, "diff": pair.diff, "diff_pct": pair.diff_pct}
            )
            values[name] = shown
            exact = exact and pair_exact
        rows.append({**item, "values": values, "exact": exact})
    body = {
        "rows": rows,
        "only_a": table.only_a,
        "only_b": table.only_b,
        "skipped": skipped(table.skips),
    }
    return fit(call, body)


# --- reconcile -------------------------------------------------------------------------------


class ReconcileArgs(CommonArgs):
    rows: Rows
    fields: list[str] = Field(min_length=1)
    suffix_a: str = Field("a", min_length=1)
    suffix_b: str = Field("b", min_length=1)
    critical_ratio: Number = "0.05"


class ReconcileResult(TableResult):
    rows: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None


def reconcile_op(args: ReconcileArgs, call: Call) -> dict[str, Any]:
    ratio = number_arg(call, args.critical_ratio, "critical_ratio")
    table = reconcile(
        args.rows,
        args.fields,
        args.suffix_a,
        args.suffix_b,
        ratio.value,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    rows: list[dict[str, Any]] = []
    for row in table.rows:
        figures: dict[str, Num | None] = {}
        for name in args.fields:
            figures[f"{name}_{args.suffix_a}"] = row.values_a[name]
            figures[f"{name}_{args.suffix_b}"] = row.values_b[name]
            figures[f"{name}_diff"] = row.diffs[name]
        values, exact = cells(call, figures)
        flagged = [n for n in args.fields if n in row.critical_fields or n in row.missing_fields]
        item: dict[str, Any] = {
            "row": row.row,
            "values": values,
            "critical": bool(flagged),
            "critical_fields": flagged,
        }
        if row.missing_fields:
            item["missing_fields"] = row.missing_fields
        if flagged:
            item["reason"] = "missing" if row.missing_fields else "threshold"
        rows.append({**item, "exact": exact})
    fields: dict[str, Any] = {}
    exact = True
    for name, diff_total in table.diff_totals.items():
        total_cell, total_exact = cells(call, {"diff_total": diff_total})
        fields[name] = {
            **total_cell,
            "critical": count(call, table.critical_counts[name]),
            "missing": count(call, table.missing_counts[name]),
        }
        exact = exact and total_exact
    summary = {
        "rows": count(call, len(table.rows)),
        "critical_rows": count(
            call, sum(1 for row in table.rows if row.critical_fields or row.missing_fields)
        ),
        "missing_rows": count(call, sum(1 for row in table.rows if row.missing_fields)),
        "fields": fields,
        "exact": exact,
    }
    return fit(call, {"rows": rows, "summary": summary, "skipped": skipped(table.skips)})


# --- rank ------------------------------------------------------------------------------------


class RankArgs(CommonArgs):
    rows: Rows
    metric_field: str
    group_field: str
    outlier_z: Number = "2.0"


class RankResult(TableResult):
    rows: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None
    unranked: list[str] | None = None


def rank_op(args: RankArgs, call: Call) -> dict[str, Any]:
    outlier_z = number_arg(call, args.outlier_z, "outlier_z")
    table = rank(
        args.rows,
        args.metric_field,
        args.group_field,
        outlier_z.value,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    rows: list[dict[str, Any]] = []
    for row in table.rows:
        figures, exact = cells(
            call, {"sum": Num(row.sum), "deviation_pct": row.deviation_pct, "z": row.z}
        )
        rows.append(
            {
                "rank": row.rank,
                "group": row.group,
                "sum": figures["sum"],
                "count": count(call, row.count),
                "deviation_pct": figures["deviation_pct"],
                "z": figures["z"],
                "outlier": row.outlier,
                "exact": exact,
            }
        )
    figures, exact = cells(call, {"mean": table.mean, "std": table.std})
    summary = {"groups": count(call, len(table.rows)), **figures, "exact": exact}
    body = {
        "rows": rows,
        "summary": summary,
        "unranked": table.unranked,
        "skipped": skipped(table.skips),
    }
    return fit(call, body)


# --- anomalies -------------------------------------------------------------------------------


class AnomaliesArgs(CommonArgs):
    rows: Rows
    metric_field: str
    method: Method = "zscore"
    threshold: Number | None = None


class AnomaliesResult(TableResult):
    anomalies: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None


def anomalies_op(args: AnomaliesArgs, call: Call) -> dict[str, Any]:
    threshold = (
        None if args.threshold is None else number_arg(call, args.threshold, "threshold").value
    )
    report = anomalies(
        args.rows,
        args.metric_field,
        args.method,
        threshold,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    found: list[dict[str, Any]] = []
    for item in report.anomalies:
        figures, exact = cells(call, {"value": Num(item.value), "score": item.score})
        found.append(
            {
                "row": item.row,
                **figures,
                "direction": item.direction,
                "reason": item.reason,
                "exact": exact,
            }
        )
    figures, exact = cells(
        call,
        {
            "threshold": Num(report.threshold),
            "center": report.center,
            "spread": report.spread,
            "lower": report.lower,
            "upper": report.upper,
        },
    )
    summary = {
        "method": report.method,
        "checked": count(call, report.checked),
        "flagged": count(call, len(report.anomalies)),
        **figures,
        "exact": exact,
    }
    return fit(call, {"anomalies": found, "summary": summary, "skipped": skipped(report.skips)})


# --- trend -----------------------------------------------------------------------------------


class TrendArgs(CommonArgs):
    rows: Rows
    metric_field: str
    date_field: str
    window: Int = Field(7, ge=1)


class TrendResult(TableResult):
    points: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None


def trend_op(args: TrendArgs, call: Call) -> dict[str, Any]:
    report = trend(
        args.rows,
        args.metric_field,
        args.date_field,
        args.window,
        call.locale,
        call.settings.limits,
        call.trace,
        budget(call),
    )
    points: list[dict[str, Any]] = []
    for point in report.points:
        figures, exact = cells(
            call,
            {
                "value": Num(point.value),
                "moving_avg": point.moving_avg,
                "change_pct": point.change_pct,
            },
        )
        points.append({"row": point.row, "date": point.date, **figures, "exact": exact})
    figures, exact = cells(
        call,
        {
            "first": Num(report.first),
            "last": Num(report.last),
            "total_change_pct": report.total_change_pct,
            "volatility": report.volatility,
        },
    )
    summary = {
        "points": count(call, len(report.points)),
        **figures,
        "direction": report.direction,
        "exact": exact,
    }
    return fit(call, {"points": points, "summary": summary, "skipped": skipped(report.skips)})


# --- correlate -------------------------------------------------------------------------------


class CorrelateArgs(CommonArgs):
    rows: Rows
    field_a: str
    field_b: str
    method: Literal["pearson", "spearman"] = "pearson"


class CorrelateResult(TableResult):
    value: str | int | float | None = None
    exact: bool | None = None
    formatted: str | None = None
    method: str | None = None
    n: int | None = None
    direction: str | None = None
    strength: str | None = None
    notes: list[str] | None = None


def correlate_op(args: CorrelateArgs, call: Call) -> dict[str, Any]:
    result = correlate(
        args.rows,
        args.field_a,
        args.field_b,
        args.method,
        call.locale,
        call.settings.limits,
        call.trace,
    )
    body: dict[str, Any] = {
        **call.headline(shown(result.coefficient)),
        "method": args.method,
        "n": count(call, result.n),
        "direction": result.direction,
        "strength": result.strength,
    }
    if result.n == 2:
        body["notes"] = ["two points always correlate perfectly"]
    return {**body, "skipped": skipped(result.skips)}
