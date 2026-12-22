"""Area D2: npv, irr, loan-schedule, future-value, present-value, cagr, simple-interest
(spec 6 D2). Thin layers: parse the arguments, call the kernel, shape the document."""

from __future__ import annotations

from collections.abc import Mapping
from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, Field

from behemath.kernel.expr.evaluate import shown
from behemath.kernel.finance import (
    Convention,
    PaymentAt,
    cagr,
    future_value,
    loan_schedule,
    npv,
    present_value,
    simple_interest,
)
from behemath.kernel.irr import irr
from behemath.kernel.numbers import Num, canonical, render
from behemath.operations.common import (
    Call,
    CommonArgs,
    Headline,
    Int,
    Number,
    Result,
    ValueResult,
    marked,
)

Cashflows = list[Number]
_RATE = 'percent per period (12 or "12%" means 12 %)'
_RATE_YEAR = 'annual percent (12 or "12%" means 12 % a year)'


def _head(call: Call, num: Num) -> dict[str, Any]:
    """The headline of a figure; an inexact one carries the 50 digits that are right."""
    return call.headline(shown(num))


def _flows(call: Call, texts: list[str]) -> list[Num]:
    return [call.number(text, f"cashflows[{i}]") for i, text in enumerate(texts)]


# --- npv, irr ----------------------------------------------------------------------------------


class NpvArgs(CommonArgs):
    rate: Number = Field(description=_RATE)
    cashflows: Cashflows = Field(
        min_length=1,
        description="amounts per period, first flow first; with first_period 0 it is not "
        "discounted",
    )
    first_period: Int = Field(
        0,
        ge=0,
        le=1,
        strict=True,
        description="the period of the first flow: 0 (default, not discounted) or 1 (every "
        "flow discounted, as a spreadsheet's NPV)",
    )


def npv_op(args: NpvArgs, call: Call) -> dict[str, Any]:
    rate = call.percent(args.rate, "rate")
    flows = _flows(call, args.cashflows)
    value = npv(rate, flows, call.settings.limits, call.trace, args.first_period)
    return _head(call, value)


class IrrArgs(CommonArgs):
    cashflows: Cashflows = Field(
        min_length=2, description="amounts per period, period 0 first; the rate is per period"
    )


def irr_op(args: IrrArgs, call: Call) -> dict[str, Any]:
    flows = _flows(call, args.cashflows)
    return _head(call, irr(flows, call.settings.limits, call.trace))


# --- future value, present value ---------------------------------------------------------------


class FutureValueArgs(CommonArgs):
    present: Number
    rate: Number = Field(description=_RATE)
    periods: Int = Field(ge=0)
    payment: Number | None = Field(None, description="paid each period (see payment_at)")
    convention: Convention = Field(
        "plain",
        description='"plain" (default): amounts keep their sign; "cashflow": a spreadsheet\'s '
        "sign convention: money paid out negative, received positive, the result balances the "
        "flows",
    )
    payment_at: PaymentAt = Field(
        "end",
        description='when each payment falls: "end" of the period (default) or "begin" '
        "(annuity due)",
    )


def future_value_op(args: FutureValueArgs, call: Call) -> dict[str, Any]:
    present = call.number(args.present, "present")
    rate = call.percent(args.rate, "rate")
    payment = None if args.payment is None else call.number(args.payment, "payment")
    limits = call.settings.limits
    return _head(
        call,
        future_value(
            present,
            rate,
            args.periods,
            payment,
            limits,
            call.trace,
            args.convention,
            args.payment_at,
        ),
    )


class PresentValueArgs(CommonArgs):
    future: Number
    rate: Number = Field(description=_RATE)
    periods: Int = Field(ge=0)
    payment: Number | None = Field(None, description="paid each period (see payment_at)")
    convention: Convention = Field(
        "plain",
        description='"plain" (default): amounts keep their sign; "cashflow": a spreadsheet\'s '
        "sign convention: money paid out negative, received positive, the result balances the "
        "flows",
    )
    payment_at: PaymentAt = Field(
        "end",
        description='when each payment falls: "end" of the period (default) or "begin" '
        "(annuity due)",
    )


def present_value_op(args: PresentValueArgs, call: Call) -> dict[str, Any]:
    future = call.number(args.future, "future")
    rate = call.percent(args.rate, "rate")
    payment = None if args.payment is None else call.number(args.payment, "payment")
    limits = call.settings.limits
    return _head(
        call,
        present_value(
            future,
            rate,
            args.periods,
            payment,
            limits,
            call.trace,
            args.convention,
            args.payment_at,
        ),
    )


# --- cagr, simple interest ---------------------------------------------------------------------


class CagrArgs(CommonArgs):
    start: Number
    end: Number
    periods: Number


def cagr_op(args: CagrArgs, call: Call) -> dict[str, Any]:
    start = call.number(args.start, "start")
    end = call.number(args.end, "end")
    periods = call.number(args.periods, "periods")
    return _head(call, cagr(start, end, periods, call.settings.limits, call.trace))


class SimpleInterestArgs(CommonArgs):
    principal: Number
    rate: Number = Field(description=_RATE)
    periods: Number


class SimpleInterestResult(ValueResult):
    interest: Headline | None = None


def simple_interest_op(args: SimpleInterestArgs, call: Call) -> dict[str, Any]:
    principal = call.number(args.principal, "principal")
    rate = call.percent(args.rate, "rate")
    periods = call.number(args.periods, "periods")
    interest, total = simple_interest(principal, rate, periods, call.trace)
    return {**_head(call, total), "interest": _head(call, interest)}


# --- loan schedule -----------------------------------------------------------------------------


class LoanScheduleArgs(CommonArgs):
    principal: Number
    rate: Number = Field(description=_RATE_YEAR)
    periods: Int = Field(ge=1)
    per_year: Int = Field(12, ge=1, le=366)
    kind: Literal["annuity", "differentiated"] = "annuity"


class LoanRowOut(BaseModel):
    period: int
    payment: str | int | float
    interest: str | int | float
    principal: str | int | float
    balance: str | int | float


class LoanTotals(BaseModel):
    payment: str | int | float
    interest: str | int | float
    principal: str | int | float


class LoanScheduleResult(Result):
    payment: Headline | None = None
    rate_per_period: Headline | None = Field(None, description="percent per period")
    periods_paid: int | None = None
    note: str | None = None
    rows: list[LoanRowOut] | None = None
    totals: LoanTotals | None = None


def _rate_headline(call: Call, num: Num) -> dict[str, Any]:
    """A rate exactly when it terminates, else to 10 places whatever the money places are."""
    text = render(num, call.locale, None, call.rounding, 10)
    return {
        "value": call.out(text.value),
        "exact": text.exact and call.lossless(text.value),
        "formatted": text.formatted,
    }


def loan_schedule_op(args: LoanScheduleArgs, call: Call) -> dict[str, Any]:
    principal = call.number(args.principal, "principal")
    rate = call.percent(args.rate, "rate")
    places = call.places if call.places is not None else 2
    schedule = loan_schedule(
        principal,
        rate,
        args.periods,
        args.per_year,
        args.kind,
        places,
        call.rounding,
        call.settings.limits,
        call.trace,
    )

    def money(value: Fraction) -> str | int | float:
        return call.out(canonical(value))

    rows = [
        {
            "period": row.period,
            "payment": money(row.payment),
            "interest": money(row.interest),
            "principal": money(row.principal),
            "balance": money(row.balance),
        }
        for row in schedule.rows
    ]
    doc: dict[str, Any] = {
        "payment": call.headline(schedule.payment, places),
        "rate_per_period": _rate_headline(
            call, Num(schedule.rate.value * 100, schedule.rate.exact)
        ),
        "periods_paid": len(rows),
    }
    if len(rows) < args.periods:
        doc["note"] = (
            f"the rounded payments repay the loan in {len(rows)} periods, not {args.periods}; "
            "pass more places for a schedule of every period"
        )
    doc["rows"] = rows
    doc["totals"] = {
        "payment": money(schedule.total_payment),
        "interest": money(schedule.total_interest),
        "principal": money(principal.value),
    }
    return doc


def percent_lines(doc: Mapping[str, Any]) -> list[str]:
    """`10 %`, `≈ 12.321246 %` when the figure is not exact."""
    return [marked(doc, f"{doc['formatted']} %")]


def simple_interest_lines(doc: Mapping[str, Any]) -> list[str]:
    return [f"interest {marked(doc['interest'])}; total {marked(doc)}"]


_COLUMNS = ("period", "payment", "interest", "principal", "balance")


def loan_schedule_lines(doc: Mapping[str, Any]) -> list[str]:
    """A compact table: the first 3 rows, `...` and the last row when longer than 8 rows."""
    rows = doc["rows"]
    shown: list[Any] = rows if len(rows) <= 8 else [*rows[:3], None, rows[-1]]
    cells = [[str(row[c]) for c in _COLUMNS] if row else None for row in shown]
    widths = [max(len(name), *(len(r[i]) for r in cells if r)) for i, name in enumerate(_COLUMNS)]

    def line(parts: list[str]) -> str:
        return "  ".join(p.rjust(w) for p, w in zip(parts, widths, strict=True)).rstrip()

    payment, rate = doc["payment"], doc["rate_per_period"]
    lines = [
        f"payment {marked(payment)}; rate per period {marked(rate, rate['formatted'] + ' %')}",
        line(list(_COLUMNS)),
    ]
    lines += [line(r) if r else "..." for r in cells]
    totals = doc["totals"]
    lines.append(
        f"total: payment {totals['payment']}, interest {totals['interest']}, "
        f"principal {totals['principal']}"
    )
    if doc.get("note"):
        lines.append(f"note: {doc['note']}")
    return lines
