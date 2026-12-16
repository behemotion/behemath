"""`diff` and `reconcile`: two values side by side, exactly (spec 6 C).

A difference is always the second value minus the first: `b − a`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from behemath.kernel.errors import InvalidInput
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
    key_text,
    lookup,
    numeric_column,
    reject_repeats,
    require_field,
    trace_input,
)
from behemath.kernel.tables.statistics import total
from behemath.kernel.trace import Trace


def change_pct(a: Fraction, b: Fraction) -> Num | None:
    """(b − a) / |a| × 100; `None` when a is 0."""
    return None if a == 0 else Num((b - a) / abs(a) * 100)


@dataclass(frozen=True)
class FieldDiff:
    a: Num | None
    b: Num | None
    diff: Num | None
    diff_pct: Num | None


@dataclass(frozen=True)
class DiffRow:
    key: str
    label: str | None
    fields: dict[str, FieldDiff]


@dataclass(frozen=True)
class DiffTable:
    rows: list[DiffRow]
    only_a: list[str]
    only_b: list[str]
    skips: SkipLog


def _index(
    rows: Sequence[Row], key_field: str, name: str, locale: Locale
) -> dict[tuple[str, str], tuple[int, str]]:
    """Row index and text as written per key (see `key_id`); a repeated key is an error."""
    seen: dict[tuple[str, str], tuple[int, str]] = {}
    for index, row in enumerate(rows):
        key, text = key_id(lookup(row, key_field), key_field, index, locale, name)
        if key in seen:
            raise InvalidInput(
                f"key `{clip(text)}` repeats in `{name}` (rows {seen[key][0]} and {index})",
                hint="make `key_field` unique, or aggregate the rows first",
            )
        seen[key] = (index, text)
    return seen


def _label(row: Row, label_field: str, index: int, name: str) -> str | None:
    raw = lookup(row, label_field)
    return None if raw is MISSING or raw is None else key_text(raw, label_field, index, name)


def diff(
    rows_a: Sequence[Row],
    rows_b: Sequence[Row],
    key_field: str,
    value_fields: Sequence[str],
    label_field: str | None,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> DiffTable:
    reject_repeats(value_fields)
    check_rows({"rows_a": rows_a, "rows_b": rows_b}, limits)
    width = 1 + len(value_fields) + (label_field is not None)
    check_cells(max(len(rows_a), len(rows_b)) * width, limits)  # per side, like the rows
    for name, rows in (("rows_a", rows_a), ("rows_b", rows_b)):
        for field in (key_field, *value_fields):
            require_field(rows, field, name)
    if label_field is not None and all(
        lookup(row, label_field) is MISSING for row in (*rows_a, *rows_b)
    ):
        raise InvalidInput(
            f"field `{clip(label_field)}` is in no row of `rows_a` or `rows_b`",
            hint="leave `label_field` out, or name a field the rows have",
        )
    index_a = _index(rows_a, key_field, "rows_a", locale)
    index_b = _index(rows_b, key_field, "rows_b", locale)
    matched = [key for key in index_a if key in index_b]
    if guard is not None:
        guard(len(matched) * 4 * len(value_fields))
    skips = SkipLog()
    columns_a = {
        f: numeric_column(rows_a, f, locale, limits, skips, f"rows_a.{f}") for f in value_fields
    }
    columns_b = {
        f: numeric_column(rows_b, f, locale, limits, skips, f"rows_b.{f}") for f in value_fields
    }
    trace_input(trace, {"rows_a": len(rows_a), "rows_b": len(rows_b)}, skips)
    only_a = [text for key, (_, text) in index_a.items() if key not in index_b]
    only_b = [text for key, (_, text) in index_b.items() if key not in index_a]
    if trace is not None:
        trace.add(
            "match",
            [Num(Fraction(len(index_a))), Num(Fraction(len(index_b)))],
            Num(Fraction(len(matched))),
            note=f"{len(matched)} keys on both sides, {len(only_a)} only in rows_a, "
            f"{len(only_b)} only in rows_b",
        )
    table: list[DiffRow] = []
    for key in matched:
        (ia, text), (ib, _) = index_a[key], index_b[key]
        label = None
        if label_field is not None:
            label = _label(rows_a[ia], label_field, ia, "rows_a")
            if label is None:
                label = _label(rows_b[ib], label_field, ib, "rows_b")
        fields: dict[str, FieldDiff] = {}
        for f in value_fields:
            a, b = columns_a[f][ia], columns_b[f][ib]
            if a is None or b is None:
                fields[f] = FieldDiff(
                    None if a is None else Num(a), None if b is None else Num(b), None, None
                )
            else:
                fields[f] = FieldDiff(Num(a), Num(b), Num(b - a), change_pct(a, b))
        table.append(DiffRow(text, label, fields))
    if trace is not None:
        for f in value_fields:
            pairs = [row.fields[f] for row in table if row.fields[f].diff is not None]
            sum_a = Num(total([p.a.value for p in pairs if p.a is not None]))
            sum_b = Num(total([p.b.value for p in pairs if p.b is not None]))
            trace.add("sum", [f"`{f}` in rows_a"], sum_a, note=f"{len(pairs)} matched values")
            trace.add("sum", [f"`{f}` in rows_b"], sum_b, note=f"{len(pairs)} matched values")
            trace.add("subtract", [sum_b, sum_a], Num(sum_b.value - sum_a.value))
    return DiffTable(table, only_a, only_b, skips)


@dataclass(frozen=True)
class ReconcileRow:
    row: int
    diffs: dict[str, Num | None]  # field → b − a, None when a cell was skipped
    values_a: dict[str, Num | None]
    values_b: dict[str, Num | None]
    critical_fields: list[str]  # differ by more than the ratio
    missing_fields: list[str]  # one side has no number: nothing to reconcile it with


@dataclass(frozen=True)
class ReconcileTable:
    rows: list[ReconcileRow]
    diff_totals: dict[str, Num]
    critical_counts: dict[str, int]
    missing_counts: dict[str, int]
    skips: SkipLog


def critical(a: Fraction, b: Fraction, ratio: Fraction) -> bool:
    """|a − b| > ratio × max(|a|, |b|), exactly."""
    return abs(a - b) > ratio * max(abs(a), abs(b))


def reconcile(
    rows: Sequence[Row],
    fields: Sequence[str],
    suffix_a: str,
    suffix_b: str,
    critical_ratio: Fraction,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
    guard: Guard | None = None,
) -> ReconcileTable:
    reject_repeats(fields)
    if suffix_a == suffix_b:
        raise InvalidInput(
            "`suffix_a` and `suffix_b` are the same", hint="give the two sides different suffixes"
        )
    if "diff" in (suffix_a, suffix_b):
        raise InvalidInput(
            "a suffix cannot be `diff`", hint="`<field>_diff` is where the difference is shown"
        )
    if critical_ratio < 0:
        raise InvalidInput("`critical_ratio` is negative", hint="pass 0 or more, e.g. 0.05")
    check_rows({"rows": rows}, limits)
    check_cells(len(rows) * 2 * len(fields), limits)
    if guard is not None:
        guard(len(rows) * 3 * len(fields))
    pairs = [(f, f"{f}_{suffix_a}", f"{f}_{suffix_b}") for f in fields]
    for _, col_a, col_b in pairs:
        require_field(rows, col_a)
        require_field(rows, col_b)
    skips = SkipLog()
    columns = {
        f: (
            numeric_column(rows, col_a, locale, limits, skips),
            numeric_column(rows, col_b, locale, limits, skips),
        )
        for f, col_a, col_b in pairs
    }
    trace_input(trace, {"rows": len(rows)}, skips)
    table: list[ReconcileRow] = []
    sums = {f: Fraction(0) for f in fields}
    compared = {f: 0 for f in fields}
    counts = {f: 0 for f in fields}
    missing = {f: 0 for f in fields}
    for index in range(len(rows)):
        diffs: dict[str, Num | None] = {}
        shown_a: dict[str, Num | None] = {}
        shown_b: dict[str, Num | None] = {}
        flagged: list[str] = []
        absent: list[str] = []
        for f in fields:
            a, b = columns[f][0][index], columns[f][1][index]
            shown_a[f] = None if a is None else Num(a)
            shown_b[f] = None if b is None else Num(b)
            if a is None or b is None:
                diffs[f] = None
                if (a is None) != (b is None):
                    absent.append(f)
                    missing[f] += 1
                continue
            diffs[f] = Num(b - a)
            sums[f] += b - a
            compared[f] += 1
            if critical(a, b, critical_ratio):
                flagged.append(f)
                counts[f] += 1
        table.append(ReconcileRow(index, diffs, shown_a, shown_b, flagged, absent))
    if trace is not None:
        for f, col_a, col_b in pairs:
            trace.add(
                "subtract",
                [f"`{col_b}`", f"`{col_a}`"],
                Num(sums[f]),
                note=f"the total of {compared[f]} row differences",
            )
            trace.add(
                "compare",
                [f"`{f}`", Num(critical_ratio)],
                Num(Fraction(counts[f])),
                note=f"{counts[f]} rows differ by more than ratio × max(|a|, |b|)",
            )
    return ReconcileTable(table, {f: Num(s) for f, s in sums.items()}, counts, missing, skips)
