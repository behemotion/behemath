"""Area A: calculate, percentages, shares, rounding and formatting (spec 6 A)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, Field, model_validator

from behemath.kernel.arith import balance, percent_apply, percent_change, percent_of, shares
from behemath.kernel.errors import BehemathError, InvalidInput, LimitExceeded, out_of_time
from behemath.kernel.expr.evaluate import calls_in, evaluate, evaluate_sheet, names_in
from behemath.kernel.expr.functions import CONSTANTS, LEGACY, NAMES
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.sheet import order
from behemath.kernel.expr.tree import Node
from behemath.kernel.numbers import Num, canonical, round_places, round_significant
from behemath.operations.common import (
    INEXACT,
    Call,
    CommonArgs,
    Headline,
    Int,
    Number,
    Result,
    ValueResult,
    marked,
    with_notes,
)

_NAME = re.compile(r"[^\W\d]\w*")


# --- calculate -------------------------------------------------------------------------------


MAX_DEFINITIONS = 200


class CalculateArgs(CommonArgs):
    expression: str | None = Field(default=None, description="required unless `define` is given")
    vars: dict[str, Number] = Field(default_factory=dict)
    define: dict[str, str] = Field(
        default_factory=dict,
        description="name → expression; a definition may use `vars`, constants and other "
        "definitions",
    )

    @model_validator(mode="after")
    def _something_to_compute(self) -> CalculateArgs:
        if self.expression is None and not self.define:
            raise ValueError("give `expression`, `define`, or both")
        return self


class CalculateResult(ValueResult):
    values: dict[str, Headline] | None = None


def read_vars(raw: Mapping[str, str], call: Call) -> dict[str, Num]:
    """The `vars` argument as numbers; a name must not shadow a function or a constant."""
    variables: dict[str, Num] = {}
    for name, text in raw.items():
        if _NAME.fullmatch(name) is None or name in LEGACY or name in CONSTANTS:
            raise InvalidInput(
                f"bad variable name {name!r}",
                hint="a name is letters, digits and `_`, not starting with a digit, "
                "and not a function or constant name",
            )
        variables[name] = call.number(text, f"vars.{name}")
    return variables


def _definition_names(define: Mapping[str, str], variables: Mapping[str, Num]) -> None:
    if len(define) > MAX_DEFINITIONS:
        raise LimitExceeded("too many definitions", hint=f"the limit is {MAX_DEFINITIONS}")
    for name in define:
        if _NAME.fullmatch(name) is None:
            raise InvalidInput(
                f"bad name {name!r} in define",
                hint="a name is letters, digits and `_`, not starting with a digit",
            )
        if name in variables:
            raise InvalidInput(f"`{name}` is defined and also in vars", hint="give each name once")
        if name in NAMES or name in CONSTANTS:
            kind = "function" if name in NAMES else "constant"
            raise InvalidInput(
                f"`{name}` is a {kind} name and cannot be defined", hint="pick another name"
            )


def _named(name: str, exc: BehemathError) -> BehemathError:
    return type(exc)(f"`{name}`: {exc.message}", hint=exc.hint)


def calculate(args: CalculateArgs, call: Call) -> dict[str, Any]:
    variables = read_vars(args.vars, call)
    limits = call.settings.limits
    notes: list[str] = []
    if not args.define:
        assert args.expression is not None
        tree = parse_expression(args.expression, call.locale, limits, declared=set(variables))
        value = evaluate(
            tree,
            args.expression,
            variables,
            limits,
            call.rounding,
            call.trace,
            notes,
            call.expired,
        )
        return with_notes(call.headline(value), notes)
    _definition_names(args.define, variables)
    declared = set(variables) | set(args.define)
    trees: dict[str, Node] = {}
    for name, text in args.define.items():
        try:
            trees[name] = parse_expression(text, call.locale, limits, declared=declared)
        except BehemathError as exc:
            raise _named(name, exc) from None
    names = order(
        {n: [u for u in names_in(t) + calls_in(t) if u in trees] for n, t in trees.items()}
    )
    final = None
    if args.expression is not None:
        final = (
            parse_expression(args.expression, call.locale, limits, declared=declared),
            args.expression,
        )
    values, headline = evaluate_sheet(
        [(n, trees[n], args.define[n]) for n in names],
        final,
        variables,
        limits,
        call.rounding,
        call.trace,
        notes,
        call.expired,
    )
    doc: dict[str, Any] = {} if headline is None else call.headline(headline)
    shown: dict[str, Any] = {}
    for name, num in values.items():  # printing a 100,000-digit value takes a while
        if call.expired():
            raise _named(name, out_of_time(limits.time_limit_s))
        shown[name] = call.headline(num)
    doc["values"] = shown
    return with_notes(doc, notes)


def calculate_lines(doc: Mapping[str, Any]) -> list[str]:
    """`name = value` (or `name ≈ value`) per definition, then the headline when there is one,
    then the note: what a plain `calculate` prints."""
    lines = [
        f"{name} {'=' if cell['exact'] else INEXACT} {cell['formatted']}"
        for name, cell in (doc.get("values") or {}).items()
    ]
    if "formatted" in doc:
        lines.append(marked(doc))
    if doc.get("note"):
        lines.append(f"note: {doc['note']}")
    return lines


# --- percentages -----------------------------------------------------------------------------


class PercentOfArgs(CommonArgs):
    part: Number
    whole: Number


def percent_of_op(args: PercentOfArgs, call: Call) -> dict[str, Any]:
    part = call.number(args.part, "part")
    whole = call.number(args.whole, "whole")
    return call.headline(percent_of(part, whole, call.trace))


class PercentChangeArgs(CommonArgs):
    old: Number
    new: Number


class PercentChangeResult(ValueResult):
    difference: Headline | None = None


def percent_change_op(args: PercentChangeArgs, call: Call) -> dict[str, Any]:
    old = call.number(args.old, "old")
    new = call.number(args.new, "new")
    difference, percent = percent_change(old, new, call.trace)
    return {**call.headline(percent), "difference": call.headline(difference)}


class PercentApplyArgs(CommonArgs):
    base: Number
    percent: Number = Field(description='12 or "12%" means 12 %')


class PercentApplyResult(ValueResult):
    delta: Headline | None = None


def percent_apply_op(args: PercentApplyArgs, call: Call) -> dict[str, Any]:
    base = call.number(args.base, "base")
    percent = call.percent(args.percent, "percent")
    delta, value = percent_apply(base, percent, call.trace)
    return {**call.headline(value), "delta": call.headline(delta)}


# --- shares ----------------------------------------------------------------------------------


class SharesArgs(CommonArgs):
    values: list[Number] = Field(min_length=1)
    labels: list[str] | None = None
    balance: bool = False


class ShareRow(BaseModel):
    label: str | None = None
    value: str | int | float
    share_pct: str | int | float
    exact: bool


class SharesResult(Result):
    total: Headline | None = None
    shares: list[ShareRow] | None = None
    balanced: bool | None = None


_ROW_OVERHEAD = 60  # keys, quotes, the exact flag and separators of one row


def _shares_size(args: SharesArgs, cell_places: int) -> int:
    """A lower bound of the document's size, from the arguments alone: every row echoes its
    value and label and carries a share of `cell_places` decimals."""
    labels = sum(len(json.dumps(label)) for label in args.labels or [])
    values = sum(len(text) for text in args.values)
    return labels + values + len(args.values) * (cell_places + 5 + _ROW_OVERHEAD)


def shares_op(args: SharesArgs, call: Call) -> dict[str, Any]:
    limits = call.settings.limits
    if len(args.values) > limits.max_rows:
        raise LimitExceeded("too many values", hint=f"the limit is {limits.max_rows}")
    cell_places = call.places if call.places is not None else 4
    size = _shares_size(args, cell_places)
    if size > limits.max_output_chars:
        raise LimitExceeded(
            "the table would be too large",
            hint=f"it would be about {size} characters and the limit is "
            f"{limits.max_output_chars}; pass fewer or shorter values and labels, or lower places",
        )
    nums = [call.number(text, f"values[{i}]") for i, text in enumerate(args.values)]
    labels = args.labels
    if labels is not None and len(labels) != len(nums):
        raise InvalidInput(
            "labels and values differ in length",
            hint=f"{len(labels)} labels for {len(nums)} values",
        )
    for i, num in enumerate(nums):
        if num.value < 0:
            where = f"#{i + 1}" + (f" ({labels[i]})" if labels is not None else "")
            raise InvalidInput("shares need non-negative values", hint=f"value {where} is negative")
    total, percentages = shares(nums, call.trace)
    table_places = cell_places
    rows: list[dict[str, Any]] = []
    if args.balance:
        true_values = [p.value for p in percentages]
        written = balance(true_values, table_places)
        if call.trace is not None:
            call.trace.add(
                "balance",
                percentages,
                Num(Fraction(100)),
                note=f"rounded to {table_places} places by largest remainder so the shares "
                "sum to exactly 100",
            )
        flags = [p.exact and w == p.value for p, w in zip(percentages, written, strict=True)]
        pct_cells = [call.out(canonical(w)) for w in written]
        flags = [f and call.lossless(canonical(w)) for f, w in zip(flags, written, strict=True)]
    else:
        flags = []
        pct_cells = []
        for p in percentages:
            shown = call.headline(p, 4)
            pct_cells.append(shown["value"])
            flags.append(shown["exact"])
    for i, num in enumerate(nums):
        item: dict[str, Any] = {}
        if labels is not None:
            item["label"] = labels[i]
        item |= {
            "value": call.out(canonical(num.value)),
            "share_pct": pct_cells[i],
            "exact": flags[i],
        }
        rows.append(item)
    return {"total": call.headline(total), "shares": rows, "balanced": args.balance}


def shares_lines(doc: Mapping[str, Any]) -> list[str]:
    """`a: 1 -> ≈ 33.3333 %` per row, then the total."""
    lines = []
    for row in doc["shares"]:
        name = f"{row['label']}: " if row.get("label") is not None else ""
        lines.append(f"{name}{row['value']} -> {marked(row, f'{row["share_pct"]} %')}")
    lines.append(f"total {marked(doc['total'])}" + (", balanced" if doc["balanced"] else ""))
    return lines


# --- round, format ---------------------------------------------------------------------------


class RoundArgs(CommonArgs):
    value: Number
    significant: Int | None = Field(None, ge=1, le=1000)


def round_op(args: RoundArgs, call: Call) -> dict[str, Any]:
    if call.places is not None and args.significant is not None:
        raise InvalidInput(
            "`places` and `significant` together", hint="give one of places or significant"
        )
    num = call.number(args.value, "value")
    if args.significant is not None:
        rounded = round_significant(num.value, args.significant, call.rounding)
    else:
        rounded = round_places(num.value, call.places or 0, call.rounding)
    if call.trace is not None:
        call.trace.add("round", [num], Num(rounded))
    text = canonical(rounded)
    return {
        "value": call.out(text),
        "exact": num.exact and rounded == num.value and call.lossless(text),
        "formatted": call.written(rounded),
    }


class FormatArgs(CommonArgs):
    value: Number


def format_op(args: FormatArgs, call: Call) -> dict[str, Any]:
    num = call.number(args.value, "value")
    if call.trace is not None:
        call.trace.add("value", [num], num)
    return call.headline(num)
