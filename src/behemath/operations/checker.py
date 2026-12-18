"""Area B: `check` and `verify` (spec 6 B)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, WithJsonSchema

from behemath.kernel.check import Checked, Unchecked, check_text, verify_statement
from behemath.kernel.claims import (
    Verdict,
    Written,
    correction,
    has_hundred,
    judge,
    link_correction,
    parse_claim,
    points_would_fit,
    split_approx,
)
from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.numbers import Num, canonical, is_terminating, render
from behemath.operations.arith import read_vars
from behemath.operations.common import Call, CommonArgs, Number, Result, with_notes

Reading = Literal["plain", "percent", "units", "scaled", "equation"]


def _claimed_text(raw: object) -> object:
    if isinstance(raw, bool) or not isinstance(raw, str | int):
        raise ValueError(
            "the result as written is expected: a string (or an integer); "
            "a JSON fraction loses the trailing zeros that set the tolerance"
        )
    return str(raw)


Claimed = Annotated[
    str,
    BeforeValidator(_claimed_text),
    WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "integer"}]}),
]


def _number(value: Fraction, call: Call) -> str | int | float:
    """A stated value as it is: whole when terminating, else rounded like a headline."""
    if is_terminating(value):
        return call.out(canonical(value))
    return call.out(render(Num(value), call.locale, None, call.rounding).value)


def _verdict(verdict: Verdict, call: Call) -> dict[str, Any]:
    shown = call.headline(verdict.correct)
    doc: dict[str, Any] = {
        "correct": shown["value"],
        "exact": shown["exact"],
        "formatted": shown["formatted"],
        "reading": verdict.reading,
        "tolerance": _number(verdict.tolerance, call),
    }
    if verdict.suggested is not None:
        doc["suggested"] = verdict.suggested
    if verdict.reason is not None:
        doc["reason"] = verdict.reason
    return doc


def _percent_formatted(doc: dict[str, Any], written: Written) -> None:
    """`verify`: a percent reading shows its `%` (or percent word) in `formatted`."""
    if doc["reading"] == "percent":
        doc["formatted"] += written.suffix()


def _line(doc: Mapping[str, Any], where: str = "") -> str:
    mark = "right" if doc["right"] else "wrong"
    eq = "=" if doc["exact"] else "≈"
    formatted = str(doc["formatted"])
    percent = "%" if doc["reading"] == "percent" and formatted[-1:].isdigit() else ""
    line = f"{mark}{where}: {doc['expression']} {eq} {formatted}{percent}, written {doc['written']}"
    if "suggested" in doc:
        line += f"; write {doc['suggested']}"
    if doc.get("assumed"):
        line += f" ({doc['assumed']})"
    return line


# --- verify ----------------------------------------------------------------------------------


class VerifyArgs(CommonArgs):
    expression: str
    claimed: Claimed
    vars: dict[str, Number] = Field(default_factory=dict)


class VerifyResult(Result):
    right: bool | None = None
    expression: str | None = None
    written: str | None = None
    claimed: str | int | float | None = None
    correct: str | int | float | None = None
    exact: bool | None = None
    formatted: str | None = None
    reading: Reading | None = None
    tolerance: str | int | float | None = None
    suggested: str | None = None
    reason: str | None = None
    assumed: str | None = None
    note: str | None = None


def verify(args: VerifyArgs, call: Call) -> dict[str, Any]:
    if not args.vars and not any(mark in args.expression for mark in "=≈~"):
        stated = verify_statement(
            args.expression,
            args.claimed,
            call.locale,
            call.settings.limits,
            call.rounding,
            call.trace,
        )
        if stated is not None:  # read exactly as `check` reads it (fix-2 ruling 10)
            doc = {
                "right": stated.verdict.right,
                "expression": args.expression,
                "written": args.claimed,
                "claimed": _number(stated.verdict.claimed, call),
                **_verdict(stated.verdict, call),
            }
            _percent_formatted(doc, stated.form)
            if stated.assumed is not None:
                doc["assumed"] = stated.assumed
            if stated.note is not None:
                doc["note"] = stated.note
            return doc
    return _verify_with_vars(args, call)


def _verify_with_vars(args: VerifyArgs, call: Call) -> dict[str, Any]:
    """`verify` in the calculate grammar: with `vars`, or for a form `check` does not find."""
    variables = read_vars(args.vars, call)
    approx, claimed = split_approx(args.claimed)
    try:
        written = replace(parse_claim(claimed, call.locale), approx=approx)
    except InvalidInput as exc:
        raise InvalidInput(f"`claimed`: {exc.message}", hint=exc.hint) from None
    limits = call.settings.limits
    tree = parse_expression(args.expression, call.locale, limits, declared=set(variables))
    notes: list[str] = []
    value = evaluate(
        tree, args.expression, variables, limits, call.rounding, call.trace, notes, call.expired
    )
    percent_shown = "%" in args.expression or has_hundred(tree)
    ratio_written = "/" in args.expression or "÷" in args.expression
    guess = (
        written.percent
        and not percent_shown
        and not ratio_written
        and points_would_fit(value, written)
        and abs(value.value * 100 - written.claimed) > written.tolerance
    )
    if guess:
        raise InvalidInput(
            "cannot tell whether the operands are percentages",
            hint="mark them with `%`, or write the ratio (`30 / 120` for 25 %)",
        )
    verdict = judge(
        value,
        written,
        call.locale,
        call.rounding,
        evidence="hundred" if percent_shown else "none",
        trace=call.trace,
    )
    doc = {
        "right": verdict.right,
        "expression": args.expression,
        "written": args.claimed,
        "claimed": _number(verdict.claimed, call),
        **_verdict(verdict, call),
    }
    _percent_formatted(doc, written)
    if verdict.assumed is not None:
        doc["assumed"] = verdict.assumed
    return with_notes(doc, notes)


def verify_found_wrong(doc: Mapping[str, Any]) -> bool:
    return doc.get("right") is False


def verify_lines(doc: Mapping[str, Any]) -> list[str]:
    return [_line(doc), *([f"note: {doc['note']}"] if doc.get("note") else [])]


# --- check -----------------------------------------------------------------------------------


class CheckArgs(CommonArgs):
    text: str
    corrections: bool = False


class Calculation(BaseModel):
    shape: Literal["equals", "parenthesized"]
    expression: str
    written: str
    value: str | int | float
    right: bool
    correct: str | int | float
    exact: bool
    formatted: str
    reading: Reading
    tolerance: str | int | float
    start: int
    end: int
    result_start: int
    result_end: int
    suggested: str | None = None
    reason: str | None = None
    correction: str | None = None
    assumed: str | None = None
    note: str | None = None


class UncheckedOut(BaseModel):
    shape: Literal["equals", "parenthesized"]
    start: int
    end: int
    text: str
    message: str
    hint: str | None = None


class CheckResult(Result):
    count: int | None = None
    wrong: int | None = None
    calculations: list[Calculation] | None = None
    unchecked: list[UncheckedOut] | None = None


def _calculation(item: Checked, call: Call, corrections: bool) -> dict[str, Any]:
    verdict = item.verdict
    doc: dict[str, Any] = {
        "shape": item.shape,
        "expression": item.expression,
        "written": item.written,
        "value": _number(verdict.claimed, call),
        "right": verdict.right,
        **_verdict(verdict, call),
        "start": item.start,
        "end": item.end,
        "result_start": item.result_start,
        "result_end": item.result_end,
    }
    if item.assumed is not None:
        doc["assumed"] = item.assumed
    if item.note is not None:
        doc["note"] = item.note
    if corrections and not verdict.right:
        if item.link:
            doc["correction"] = link_correction(
                item.link, item.expression, item.written, item.form, verdict, call.locale
            )
        else:
            doc["correction"] = correction(
                item.expression, item.written, item.form, verdict, call.locale, call.rounding
            )
    return doc


def _unchecked(item: Unchecked) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "shape": item.shape,
        "start": item.start,
        "end": item.end,
        "text": item.text,
        "message": item.message,
    }
    if item.hint is not None:
        doc["hint"] = item.hint
    return doc


_ENVELOPE = 100  # bytes of the document around its two lists


class _Size:
    """The document's size, counted item by item as it is built (`limits.max_output_chars`):
    in bytes as the CLI emits it with `--json` (ASCII JSON with `\\uXXXX` escapes), which is never
    less than the UTF-8 form the MCP surface sends (fix-2 I5)."""

    def __init__(self, limit: int) -> None:
        self.limit, self.used = limit, _ENVELOPE

    def add(self, doc: dict[str, Any]) -> dict[str, Any]:
        self.used += len(json.dumps(doc)) + 2
        if self.used > self.limit:
            raise LimitExceeded(
                "the result would be too large",
                hint=f"the document passes {self.limit} bytes; "
                "split the text and check the parts separately",
            )
        return doc


def check(args: CheckArgs, call: Call) -> dict[str, Any]:
    report = check_text(args.text, call.locale, call.settings.limits, call.rounding, call.trace)
    size = _Size(call.settings.limits.max_output_chars)
    calculations = [size.add(_calculation(item, call, args.corrections)) for item in report.checked]
    return {
        "count": len(calculations),
        "wrong": sum(1 for item in report.checked if not item.verdict.right),
        "calculations": calculations,
        "unchecked": [size.add(_unchecked(item)) for item in report.unchecked],
    }


def check_found_wrong(doc: Mapping[str, Any]) -> bool:
    return bool(doc.get("wrong"))


def check_lines(doc: Mapping[str, Any]) -> list[str]:
    lines = [f"{doc['count']} checked, {doc['wrong']} wrong, {len(doc['unchecked'])} unchecked"]
    for item in doc["calculations"]:
        if not item["right"]:
            lines.append(item.get("correction") or _line(item, f" at {item['start']}"))
    for item in doc["unchecked"]:
        lines.append(f"unchecked at {item['start']}: {item['text']}: {item['message']}")
    return lines
