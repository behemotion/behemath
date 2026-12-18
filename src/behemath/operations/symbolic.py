"""Area D1: solve, simplify, expand, factor, differentiate, integrate, substitute (spec 6 D1).

The handlers parse every expression with the arithmetic parser first, so a syntax error or the
length limit is answered without a worker; then they send the call to the call's runner (the
worker process) and turn its plain-data reply into the document. SymPy is never imported here.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import Field

from behemath.kernel.errors import BehemathError, InvalidInput
from behemath.kernel.expr.parser import parse_equation, parse_expression
from behemath.kernel.numbers import Num, render
from behemath.operations.common import Call, CommonArgs, Number, Result, ValueResult

_NAMES = re.compile(r"[;,\s]+")

Equations = str | Annotated[list[str], Field(min_length=1, max_length=20)]
Names = str | Annotated[list[str], Field(max_length=20)]


class ExpressionArgs(CommonArgs):
    expression: str


class DifferentiateArgs(ExpressionArgs):
    by: str | None = None
    order: int = Field(1, ge=1, le=20)


class IntegrateArgs(ExpressionArgs):
    by: str | None = None
    from_: Number | None = Field(None, alias="from")
    to: Number | None = None


class SubstituteArgs(ExpressionArgs):
    values: dict[str, Number] | str = Field(
        description="name -> value, or name=expression pairs separated by `;` (`x=3; y=a+1`)",
        examples=["x=3; y=a+1"],
        json_schema_extra={"x-separator": "; "},
    )


class SolveArgs(CommonArgs):
    equations: Equations = Field(
        description="one equation, several separated by `;`, or a list",
        examples=["x + y = 3; x - y = 1"],
        json_schema_extra={"x-separator": "; "},
    )
    for_: Names | None = Field(
        None,
        alias="for",
        description="the unknowns: names separated by `,` or spaces, or a list",
        examples=["x, y"],
        json_schema_extra={"x-separator": ", "},
    )
    domain: Literal["real", "complex"] = "real"


class ExpressionResult(ValueResult):
    expression: str | None = None
    latex: str | None = None
    note: str | None = None
    outside_grammar: list[str] | None = None
    conditions: list[str] | None = Field(
        None, description="where the result is valid (a definite integral with parameters)"
    )
    cases: list[dict[str, Any]] | None = Field(
        None, description="a result in several cases: expression, latex and conditions of each"
    )


class SolveResult(Result):
    kind: str | None = None
    symbols: list[str] | None = None
    count: int | None = None
    solutions: list[dict[str, Any]] | None = None
    conditions: list[str] | None = None
    note: str | None = None
    complete: bool | None = None
    families: list[str] | None = None
    parameter: str | None = None
    free: list[str] | None = None
    description: str | None = Field(
        None, description="a set of values as inequality text: `x > 0`, `0 <= x <= 1`, `x != 0`"
    )
    latex: str | None = None
    intervals: list[dict[str, Any]] | None = Field(
        None,
        description="a set of values: lower, upper (null when infinite), lower_closed, "
        "upper_closed; the set is their union without the `excluded` points",
    )
    excluded: list[str] | None = None
    special_cases: list[dict[str, Any]] | None = Field(
        None,
        description="parameter values where the answer differs from the rows: `when` "
        "(`a = 1`) and `result`, a document of the same shape",
    )


# --- shared ----------------------------------------------------------------------------------


def _carrier(raw: dict[str, str]) -> Num:
    if "approx" in raw:
        return Num(Fraction(Decimal(raw["approx"])), exact=False)
    return Num(Fraction(int(raw["num"]), int(raw["den"])))


def _ask(call: Call, op: str, args: dict[str, Any]) -> dict[str, Any]:
    if call.runner is None:
        raise BehemathError("no worker is available for this operation")
    try:
        return call.runner.call(
            op, args, call.locale, call.trace is not None, deadline=call.deadline
        )
    except RuntimeError:
        raise BehemathError(
            "the symbolic worker failed",
            hint="an internal error, not a problem with the input; retry, and report it if "
            "it happens again",
        ) from None


def _record(call: Call, steps: list[dict[str, Any]], final: Num | None) -> None:
    """The worker's steps into the call's trace; the `evaluate` step carries the number."""
    if call.trace is None:
        return
    for step in steps:
        result: Num | str = step["result"]
        if step["op"] == "evaluate" and final is not None:
            result = final
        call.trace.add(step["op"], step["inputs"], result, step.get("note"))


def _check_expression(text: str, call: Call, declared: Collection[str] = ()) -> None:
    parse_expression(text, call.locale, call.settings.limits, declared=declared, symbolic=True)


def _declared(sent: dict[str, Any]) -> set[str]:
    """The names a call declares in `by` and `values`; they win over e-notation, as in the
    worker (`kernel.symbolic.ops._declared`)."""
    names = {str(key).strip() for key in sent.get("values") or {}}
    if sent.get("by") is not None:
        names.add(str(sent["by"]).strip())
    return names


def _expression_doc(reply: dict[str, Any], call: Call) -> dict[str, Any]:
    result = reply["result"]
    # every kernel key is kept; the number carrier becomes value / exact / formatted
    doc: dict[str, Any] = {k: v for k, v in result.items() if k != "number"}
    final = _carrier(result["number"]) if "number" in result else None
    if final is not None:
        doc |= call.headline(final)
    _record(call, reply["steps"], final)
    return doc


def _run_expression(op: str, args: dict[str, Any], call: Call) -> dict[str, Any]:
    _check_expression(args["expression"], call, _declared(args))
    return _expression_doc(_ask(call, op, args), call)


# --- rewrites and calculus -------------------------------------------------------------------


def simplify(args: ExpressionArgs, call: Call) -> dict[str, Any]:
    return _run_expression("simplify", {"expression": args.expression}, call)


def expand(args: ExpressionArgs, call: Call) -> dict[str, Any]:
    return _run_expression("expand", {"expression": args.expression}, call)


def factor(args: ExpressionArgs, call: Call) -> dict[str, Any]:
    return _run_expression("factor", {"expression": args.expression}, call)


def differentiate(args: DifferentiateArgs, call: Call) -> dict[str, Any]:
    sent: dict[str, Any] = {"expression": args.expression, "order": args.order}
    if args.by is not None:
        sent["by"] = args.by
    return _run_expression("differentiate", sent, call)


def integrate(args: IntegrateArgs, call: Call) -> dict[str, Any]:
    if (args.from_ is None) != (args.to is None):
        raise InvalidInput(
            "give both `from` and `to`, or neither", hint="omit both for an antiderivative"
        )
    sent: dict[str, Any] = {"expression": args.expression}
    if args.by is not None:
        sent["by"] = args.by
    if args.from_ is not None and args.to is not None:
        _check_expression(args.from_, call, _declared(sent))
        _check_expression(args.to, call, _declared(sent))
        sent["from"], sent["to"] = args.from_, args.to
    return _run_expression("integrate", sent, call)


_PAIRS_HINT = "write `x=3; y=a+1`: name=expression pairs separated by `;`"
_OPENING, _CLOSING = "([{", ")]}"


def split_top(text: str, separator: str) -> list[str]:
    """`text` split at each `separator` outside parentheses: in `max(x; 1) = 2` the `;` is a
    function-argument separator, not a split point."""
    parts: list[str] = []
    depth, start = 0, 0
    for index, char in enumerate(text):
        if char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            depth = max(0, depth - 1)
        elif char == separator and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return parts


def _comma_joined(text: str) -> bool:
    """Whether a top-level comma joins several `=` statements (`x+y=3, x-y=1`)."""
    pieces = split_top(text, ",")
    return len(pieces) > 1 and sum("=" in piece for piece in pieces) > 1


def _value_pairs(raw: dict[str, str] | str) -> dict[str, str]:
    if not isinstance(raw, str):
        return dict(raw)
    values: dict[str, str] = {}
    for part in split_top(raw, ";"):
        if not part.strip():
            continue
        if _comma_joined(part):
            raise InvalidInput(
                f"`{part.strip()}` holds several pairs",
                hint="separate name=expression pairs with `;`: `x=1; y=2`",
            )
        name, equals, text = part.partition("=")
        if not equals or not name.strip() or not text.strip():
            raise InvalidInput(f"`{part.strip()}` is not a name=expression pair", hint=_PAIRS_HINT)
        if name.strip() in values:
            raise InvalidInput(f"`{name.strip()}` is given twice in `values`", hint=_PAIRS_HINT)
        values[name.strip()] = text.strip()
    return values


def substitute(args: SubstituteArgs, call: Call) -> dict[str, Any]:
    values = _value_pairs(args.values)
    if not values:
        raise InvalidInput("`values` is empty", hint=_PAIRS_HINT)
    for text in values.values():
        _check_expression(text, call, set(values))
    return _run_expression("substitute", {"expression": args.expression, "values": values}, call)


# --- solve -----------------------------------------------------------------------------------


def _equations(raw: str | list[str]) -> list[str]:
    parts = split_top(raw, ";") if isinstance(raw, str) else raw
    found = [part.strip() for part in parts if part.strip()]
    if not found:
        raise InvalidInput("give at least one equation", hint="write `x^2 - 4 = 0`")
    for text in found:
        if _comma_joined(text):
            raise InvalidInput(
                f"`{text}` holds several equations",
                hint="separate equations with `;`: `x + y = 3; x - y = 1`",
            )
    return found


def _names(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    parts = _NAMES.split(raw) if isinstance(raw, str) else raw
    return [part.strip() for part in parts if part.strip()]


def _plain(num: Num, call: Call) -> str:
    return render(num, call.locale, call.places, call.rounding, 6).value


def _solution_cell(item: dict[str, Any], call: Call) -> dict[str, Any]:
    # every kernel key is kept; the carriers become value / exact / formatted and plain parts
    cell: dict[str, Any] = {k: v for k, v in item.items() if k not in ("number", "complex")}
    if "number" in item:
        cell |= call.headline(_carrier(item["number"]))
    if "complex" in item:
        part = item["complex"]
        cell["complex"] = {
            "re": _plain(_carrier(part["re"]), call),
            "im": _plain(_carrier(part["im"]), call),
        }
    return cell


def solve(args: SolveArgs, call: Call) -> dict[str, Any]:
    equations = _equations(args.equations)
    names = _names(args.for_)
    declared = {name.strip() for name in names}
    for text in equations:
        parse_equation(text, call.locale, call.settings.limits, declared=declared)
    sent: dict[str, Any] = {"equations": equations, "domain": args.domain}
    if names:
        sent["for"] = names
    reply = _ask(call, "solve", sent)
    doc = _solve_doc(reply["result"], call)
    _record(call, reply["steps"], None)
    return doc


def _solve_doc(result: dict[str, Any], call: Call) -> dict[str, Any]:
    """A kernel solve result as the document; special cases are documents of the same shape."""
    doc: dict[str, Any] = {
        "kind": result["kind"],
        "symbols": result["symbols"],
        "count": len(result["solutions"]),
        "solutions": [
            {name: _solution_cell(item, call) for name, item in row.items()}
            for row in result["solutions"]
        ],
    }
    doc |= {k: v for k, v in result.items() if k not in doc}
    if "special_cases" in result:
        doc["special_cases"] = [
            {"when": case["when"], "result": _solve_doc(case["result"], call)}
            for case in result["special_cases"]
        ]
    return doc
