"""health: library versions and a self-test (spec 6, 8)."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from fractions import Fraction
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from pydantic import BaseModel

from behemath import __version__
from behemath.kernel.check import check_text
from behemath.kernel.errors import Busy, LimitExceeded
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.irr import irr
from behemath.kernel.numbers import Num, canonical
from behemath.kernel.tables.summary import aggregate
from behemath.kernel.units import convert, parse_unit
from behemath.operations.common import Call, CommonArgs, Result

_LIBRARIES = ("beheaxi", "pydantic", "sympy", "fastmcp")


def _arithmetic(call: Call) -> bool:
    text = "620 × 24 × 30"
    limits = call.settings.limits
    tree = parse_expression(text, "en", limits)
    return canonical(evaluate(tree, text, {}, limits).value) == "446400"


def _functions(call: Call) -> bool:
    text = "5! + log(8; 2) + sin(0)"
    limits = call.settings.limits
    result = evaluate(parse_expression(text, "en", limits), text, {}, limits)
    return canonical(result.value) == "123" and result.exact


def _tables(call: Call) -> bool:
    rows = [{"v": "1.5"}, {"v": "2.25"}]
    table = aggregate(rows, {"v": "sum"}, None, "en", call.settings.limits, None)
    value = table.rows[0].values["v"]
    return value is not None and canonical(value.value) == "3.75"


_PROBE_WAIT_S = 0.5  # health never queues behind computations for longer than this


class WorkerStatus(BaseModel):
    count: int
    alive: int
    busy: int
    restarts: int


def _pool(call: Call) -> dict[str, int] | None:
    """The worker pool as the supervisor knows it (no worker is asked)."""
    status = getattr(call.runner, "status", None)
    if status is None:
        return None
    found = status()
    return {
        "count": found.count,
        "alive": found.alive,
        "busy": found.busy,
        "restarts": found.restarts,
    }


def _symbolic(call: Call) -> bool:
    """The D1 self-test on a free worker; when every worker is busy, running workers pass."""
    if call.runner is None:
        return False
    pool = _pool(call)
    if pool is not None and pool["busy"] >= pool["count"]:
        return pool["alive"] > 0
    try:
        reply = call.runner.call(
            "solve",
            {"equations": ["x^2 - 5x + 6 = 0"]},
            "en",
            False,
            deadline=time.monotonic() + _PROBE_WAIT_S,
        )
    except Busy:
        pool = _pool(call)
        return pool is not None and pool["alive"] > 0
    except LimitExceeded:
        return False
    rows = reply["result"]["solutions"]
    return [row["x"]["expression"] for row in rows] == ["2", "3"]


def _checker(call: Call) -> bool:
    report = check_text("430 thousand (620 × 24 × 30)", "en", call.settings.limits, "half_up", None)
    found = [(item.verdict.right, item.verdict.correct.value) for item in report.checked]
    return found == [(False, Fraction(446400))] and not report.unchecked


def _finance(call: Call) -> bool:
    flows = [Num(Fraction(-100)), Num(Fraction(110))]
    return irr(flows, call.settings.limits, None) == Num(Fraction(10))


def _units(call: Call) -> bool:
    one = Num(Fraction(1))
    result = convert(one, parse_unit("bbl"), parse_unit("l"), [], call.settings.limits, None)
    return result.value == Num(Fraction("158.987294928"))


# (area, case, check); later milestones add their areas here.
SELFTEST: tuple[tuple[str, str, Callable[[Call], bool]], ...] = (
    ("A", "620 × 24 × 30", _arithmetic),
    ("B", "430 thousand (620 × 24 × 30)", _checker),
    ("C", "sum of 1.5 and 2.25 over rows", _tables),
    ("D1", "x^2 - 5x + 6 = 0", _symbolic),
    ("D2", "irr of -100, 110", _finance),
    ("D3", "1 bbl in l", _units),
    ("A", "5! + log(8; 2) + sin(0)", _functions),
)


class SelfTestCase(BaseModel):
    area: str
    case: str
    ok: bool


class HealthResult(Result):
    healthy: bool | None = None
    version: str | None = None
    libraries: dict[str, str] | None = None
    selftest: list[SelfTestCase] | None = None
    workers: WorkerStatus | None = None


def _libraries() -> dict[str, str]:
    found = {"python": ".".join(map(str, sys.version_info[:3]))}
    for name in _LIBRARIES:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            continue
    return found


def _passes(check: Callable[[Call], bool], call: Call) -> bool:
    try:
        return check(call)
    except Exception:
        return False


def health(args: CommonArgs, call: Call) -> dict[str, Any]:
    cases = [
        {"area": area, "case": case, "ok": _passes(check, call)} for area, case, check in SELFTEST
    ]
    doc: dict[str, Any] = {
        "healthy": all(c["ok"] for c in cases),
        "version": __version__,
        "libraries": _libraries(),
        "selftest": cases,
    }
    pool = _pool(call)
    if pool is not None:
        doc["workers"] = pool
    return doc
