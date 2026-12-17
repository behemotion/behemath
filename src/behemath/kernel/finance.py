"""Area D2: the time value of money, exactly (spec 5.1, 6 D2, 7, 9).

Rates arrive in percent per period. Every result here is an exact rational except the compound
growth rate of `cagr` when the root is irrational; that one is computed in `decimal` with enough
working digits for 50 right ones and flagged inexact. Payments fall at the END of each period
(an ordinary annuity) unless `payment_at` says "begin" (an annuity due). No float is used.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, Overflow, Underflow
from fractions import Fraction
from math import lcm
from typing import Literal

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import check_size, rational_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, Rounding, canonical, round_places
from behemath.kernel.trace import Trace

_ONE = Num(Fraction(1))
_HUNDRED = Num(Fraction(100))
_BITS_PER_100_DIGITS = 333  # 3.33 bits per decimal digit, rounded up (as the evaluator)
_EXP_RATIO = 231  # largest |exp| argument per 100 digits of the digit limit (ln 10 = 2.303)
_WORK_DIGITS = 80  # working digits of the inexact growth rate; 50 are shown

LoanKind = Literal["annuity", "differentiated"]
Convention = Literal["plain", "cashflow"]
PaymentAt = Literal["end", "begin"]


def _step(
    trace: Trace | None,
    op: str,
    inputs: Sequence[Num | str],
    result: Num | str,
    note: str | None = None,
) -> None:
    if trace is not None:
        trace.add(op, inputs, result, note)


def _too_many_digits(limits: Limits) -> LimitExceeded:
    return LimitExceeded(
        "a value has too many digits", hint=f"the limit is {limits.max_digits} digits"
    )


def guard_power(base: Fraction, n: int, limits: Limits) -> None:
    """Refuse base^n (n >= 0) before computing it when n or the digits would pass the limits."""
    if n > limits.max_exponent:
        raise LimitExceeded("too many periods", hint=f"the limit is {limits.max_exponent}")
    bits = max(base.numerator.bit_length(), base.denominator.bit_length())
    if bits * n * 100 > limits.max_digits * _BITS_PER_100_DIGITS:
        raise _too_many_digits(limits)


def per_period(rate: Num, trace: Trace | None) -> Num:
    """A rate in percent as a fraction: 12 -> 0.12."""
    result = Num(rate.value / 100, rate.exact)
    _step(trace, "divide", [rate, _HUNDRED], result)
    return result


def growth_factor(rate: Num, trace: Trace | None) -> tuple[Num, Num]:
    """(r, 1 + r) for a rate in percent; a rate of -100% or less has no discount factor."""
    r = per_period(rate, trace)
    g = Num(1 + r.value, r.exact)
    if g.value <= 0:
        raise MathError(
            "a rate of -100% or less has no growth or discount factor",
            hint="the rate must be above -100",
        )
    _step(trace, "add", [_ONE, r], g)
    return r, g


def _power(g: Num, n: int, limits: Limits, trace: Trace | None) -> Num:
    guard_power(g.value, n, limits)
    result = Num(g.value**n, g.exact)
    _step(trace, "power", [g, Num(Fraction(n))], result)
    return result


# --- npv ---------------------------------------------------------------------------------------


def npv(
    rate: Num,
    flows: Sequence[Num],
    limits: Limits,
    trace: Trace | None,
    first_period: int = 0,
) -> Num:
    """sum CF_t / (1 + r)^(t + first_period), t = 0 .. n. With `first_period` 0 (the financial
    definition) the first flow is not discounted; with 1 every flow is discounted from period 1,
    as a spreadsheet's NPV(rate; flows) computes."""
    cap = min(limits.max_rows, limits.max_exponent + 1)
    if len(flows) > cap:
        raise LimitExceeded("too many cash flows", hint=f"the limit is {cap}")
    _, g = growth_factor(rate, trace)
    n = len(flows) - 1
    guard_power(g.value, n + first_period, limits)
    p, q = g.value.numerator, g.value.denominator
    scale = lcm(*(f.value.denominator for f in flows))
    # sum a_t q^t p^(n-t) over the integers (Horner), divided once by scale * p^n at the end
    acc, q_t, p_t = 0, 1, 1
    present: list[Num] = []
    for flow in flows:
        a = flow.value.numerator * (scale // flow.value.denominator)
        acc = acc * p + a * q_t
        if trace is not None and len(trace.steps) < trace.MAX_STEPS:
            pv = Num(Fraction(a * q_t, scale * p_t), flow.exact and g.exact)
            trace.add("discount", [flow, Num(Fraction(p_t, q_t), g.exact)], pv)
            present.append(pv)
        q_t *= q
        if trace is not None:
            p_t *= p
    value = Fraction(acc, scale * p**n)
    check_size(value, limits)
    result = Num(value, g.exact and all(f.exact for f in flows))
    _step(trace, "sum", present, result)
    if first_period == 1:
        shifted = Num(value / g.value, result.exact)
        check_size(shifted.value, limits)
        if trace is not None:
            trace.add(
                "divide",
                [result, g],
                shifted,
                note="every flow is discounted from period 1 (first_period 1)",
            )
        return shifted
    return result


# --- future value, present value ----------------------------------------------------------------


def _annuity_count(payment: Num, n: int, trace: Trace | None) -> Num:
    result = Num(payment.value * n, payment.exact)
    _step(trace, "multiply", [payment, Num(Fraction(n))], result)
    return result


def _negate(num: Num, trace: Trace | None) -> Num:
    result = Num(-num.value, num.exact)
    _step(trace, "negate", [num], result, note="cashflow convention: the result balances the flows")
    return result


def _due(paid: Num, g: Num, begin: bool, trace: Trace | None) -> Num:
    """The payment term times (1 + r) when payments fall at the beginning of the period."""
    if not begin:
        return paid
    result = Num(paid.value * g.value, paid.exact and g.exact)
    _step(trace, "multiply", [paid, g], result, note="payments at the beginning of the period")
    return result


def _accumulated(payment: Num, r: Num, big_g: Num, periods: int, trace: Trace | None) -> Num:
    """PMT ((1 + r)^n - 1) / r at the end of the last period; with r = 0: PMT n."""
    if r.value == 0:
        return _annuity_count(payment, periods, trace)
    less = Num(big_g.value - 1, big_g.exact)
    _step(trace, "subtract", [big_g, _ONE], less)
    factor = Num(less.value / r.value, less.exact and r.exact)
    _step(trace, "divide", [less, r], factor)
    paid = Num(payment.value * factor.value, payment.exact and factor.exact)
    _step(trace, "multiply", [payment, factor], paid)
    return paid


def future_value(
    present: Num,
    rate: Num,
    periods: int,
    payment: Num | None,
    limits: Limits,
    trace: Trace | None,
    convention: Convention = "plain",
    payment_at: PaymentAt = "end",
) -> Num:
    """PV (1 + r)^n + PMT t' ((1 + r)^n - 1) / r with t' = 1 + r at the beginning, else 1; with
    r = 0: PV + PMT n. Under "cashflow" the whole is negated (a spreadsheet's FV)."""
    r, g = growth_factor(rate, trace)
    big_g = _power(g, periods, limits, trace)
    grown = Num(present.value * big_g.value, present.exact and big_g.exact)
    _step(trace, "multiply", [present, big_g], grown)
    total = grown
    if payment is not None:
        paid = _due(
            _accumulated(payment, r, big_g, periods, trace), g, payment_at == "begin", trace
        )
        total = Num(grown.value + paid.value, grown.exact and paid.exact)
        _step(trace, "add", [grown, paid], total)
    return _negate(total, trace) if convention == "cashflow" else total


def present_value(
    future: Num,
    rate: Num,
    periods: int,
    payment: Num | None,
    limits: Limits,
    trace: Trace | None,
    convention: Convention = "plain",
    payment_at: PaymentAt = "end",
) -> Num:
    """FV / (1 + r)^n + PMT t' (1 - (1 + r)^-n) / r with t' = 1 + r at the beginning, else 1;
    with r = 0: FV + PMT n. Under "cashflow" it is -(FV + PMT t' ((1 + r)^n - 1) / r) / (1 + r)^n
    (a spreadsheet's PV)."""
    r, g = growth_factor(rate, trace)
    big_g = _power(g, periods, limits, trace)
    begin = payment_at == "begin"
    if convention == "cashflow":
        total = future
        if payment is not None:
            paid = _due(_accumulated(payment, r, big_g, periods, trace), g, begin, trace)
            total = Num(future.value + paid.value, future.exact and paid.exact)
            _step(trace, "add", [future, paid], total)
        discounted = Num(total.value / big_g.value, total.exact and big_g.exact)
        _step(trace, "divide", [total, big_g], discounted)
        return _negate(discounted, trace)
    discounted = Num(future.value / big_g.value, future.exact and big_g.exact)
    _step(trace, "divide", [future, big_g], discounted)
    if payment is None:
        return discounted
    if r.value == 0:
        paid = _annuity_count(payment, periods, trace)
    else:
        v = Num(1 / big_g.value, big_g.exact)
        _step(trace, "divide", [_ONE, big_g], v)
        less = Num(1 - v.value, v.exact)
        _step(trace, "subtract", [_ONE, v], less)
        factor = Num(less.value / r.value, less.exact and r.exact)
        _step(trace, "divide", [less, r], factor)
        paid = Num(payment.value * factor.value, payment.exact and factor.exact)
        _step(trace, "multiply", [payment, factor], paid)
    paid = _due(paid, g, begin, trace)
    total = Num(discounted.value + paid.value, discounted.exact and paid.exact)
    _step(trace, "add", [discounted, paid], total)
    return total


# --- cagr --------------------------------------------------------------------------------------


def _digits_below_one(value: Fraction) -> int:
    """About how many zeros follow the decimal point of |value| < 1 (0 when |value| >= 1)."""
    if value == 0:
        return 0
    gap = value.denominator.bit_length() - abs(value.numerator).bit_length()
    return max(0, gap * 30103 // 100000 + 1)


def _context(digits: int) -> Context:
    ctx = Context(prec=digits, Emax=999_999_999, Emin=-999_999_999)
    for trap in (Overflow, Underflow):
        ctx.traps[trap] = True
    return ctx


def _inexact_growth(ratio: Fraction, exponent: Fraction, limits: Limits) -> Fraction:
    """ratio^exponent - 1 for ratio > 0, right to _WORK_DIGITS significant digits.

    Near ratio = 1 both ln and exp - 1 cancel digits, so the working precision grows by the
    number of zeros after the point in ratio - 1 and in the exponent."""
    lost = _digits_below_one(ratio - 1) + _digits_below_one(exponent) + 2
    ctx = _context(_WORK_DIGITS + 10 + lost)
    try:
        x = ctx.divide(Decimal(ratio.numerator), Decimal(ratio.denominator))
        z = ctx.multiply(
            ctx.ln(x), ctx.divide(Decimal(exponent.numerator), Decimal(exponent.denominator))
        )
        if ctx.multiply(ctx.abs(z), Decimal(100)) > limits.max_digits * _EXP_RATIO:
            raise _too_many_digits(limits)
        return Fraction(ctx.subtract(ctx.exp(z), Decimal(1)))
    except (Overflow, Underflow):
        raise _too_many_digits(limits) from None
    except DecimalException:
        raise MathError("the growth rate is not a finite number", hint="check the values") from None


def cagr(start: Num, end: Num, periods: Num, limits: Limits, trace: Trace | None) -> Num:
    """((end / start)^(1 / periods) - 1) x 100, in percent per period."""
    if periods.value <= 0:
        raise InvalidInput("`periods` must be above 0", hint="the number of periods of growth")
    if start.value <= 0:
        raise MathError(
            "a compound growth rate needs a start value above 0",
            hint="growth from 0 or from a negative value has no compound rate",
        )
    if end.value < 0:
        raise MathError(
            "a compound growth rate needs an end value of 0 or more",
            hint="a change of sign has no compound rate",
        )
    exact = start.exact and end.exact and periods.exact
    ratio = Num(end.value / start.value, exact)
    _step(trace, "divide", [end, start], ratio)
    exponent = 1 / periods.value  # ratio^(q/p) = (ratio^q)^(1/p) with periods = p/q
    root_index, power = exponent.denominator, exponent.numerator
    root: Num | None = None
    if ratio.value == 0:
        root = Num(Fraction(0), exact)
    elif power <= limits.max_exponent:
        guard_power(ratio.value, power, limits)
        found = rational_root(ratio.value**power, root_index)
        if found is not None:
            root = Num(found, exact)
    if root is None:
        root = Num(1 + _inexact_growth(ratio.value, exponent, limits), False)
    _step(trace, "root", [ratio, periods], root, note="ratio ^ (1 / periods)")
    growth = Num(root.value - 1, root.exact)
    _step(trace, "subtract", [root, _ONE], growth)
    result = Num(growth.value * 100, growth.exact)
    _step(trace, "multiply", [growth, _HUNDRED], result)
    return result


# --- simple interest ---------------------------------------------------------------------------


def simple_interest(
    principal: Num, rate: Num, periods: Num, trace: Trace | None
) -> tuple[Num, Num]:
    """(interest, total): interest = principal x rate / 100 x periods, no compounding."""
    if periods.value < 0:
        raise InvalidInput("`periods` must be 0 or more", hint="the number of periods")
    r = per_period(rate, trace)
    once = Num(principal.value * r.value, principal.exact and r.exact)
    _step(trace, "multiply", [principal, r], once)
    interest = Num(once.value * periods.value, once.exact and periods.exact)
    _step(trace, "multiply", [once, periods], interest)
    total = Num(principal.value + interest.value, principal.exact and interest.exact)
    _step(trace, "add", [principal, interest], total)
    return interest, total


# --- loan schedule -----------------------------------------------------------------------------


@dataclass(frozen=True)
class LoanRow:
    period: int
    payment: Fraction
    interest: Fraction
    principal: Fraction
    balance: Fraction


@dataclass(frozen=True)
class LoanSchedule:
    rate: Num  # per period, as a fraction (0.01 for 12% a year paid monthly)
    payment: Num  # the regular payment (annuity) or the first payment (differentiated)
    rows: list[LoanRow]
    total_payment: Fraction
    total_interest: Fraction


def loan_schedule(
    principal: Num,
    rate: Num,
    periods: int,
    per_year: int,
    kind: LoanKind,
    places: int,
    rounding: Rounding,
    limits: Limits,
    trace: Trace | None,
) -> LoanSchedule:
    """A schedule with money rounded to `places`; the last payment takes the rounding residue.

    The rate per period is rate / 100 / per_year. Interest of a period is the balance times
    that rate, rounded. Annuity: a fixed rounded payment; differentiated: a fixed rounded
    principal part plus that period's interest. If the rounded figures would repay the loan
    before the last period, that period repays the rest and the schedule ends there."""
    unit = Fraction(1, 10**places)
    if principal.value <= 0:
        raise InvalidInput("`principal` must be above 0", hint="the amount borrowed")
    if rate.value < 0:
        raise InvalidInput("`rate` must be 0 or more", hint="the annual interest rate in %")
    if principal.value % unit:
        raise InvalidInput(
            f"`principal` has more decimals than the money places ({places})",
            hint=f"round the principal to {places} places or pass a larger places",
        )
    cap = min(limits.max_rows, limits.max_exponent)
    if periods > cap:
        raise LimitExceeded("too many periods", hint=f"the limit is {cap}")
    annual = per_period(rate, trace)
    r = Num(annual.value / per_year, annual.exact)
    _step(trace, "divide", [annual, Num(Fraction(per_year))], r)
    largest = principal.value * (1 + r.value)  # no cell can exceed P (1 + r)
    cell = len(canonical(round_places(largest, places, rounding))) + 2
    if periods * (4 * cell + 70) > limits.max_output_chars:
        raise LimitExceeded(
            "the schedule would be too large", hint="pass fewer periods or fewer places"
        )
    p = principal.value
    if kind == "annuity":
        if r.value == 0:
            exact_payment = Num(p / periods)
            _step(trace, "divide", [principal, Num(Fraction(periods))], exact_payment)
        else:
            big_g = _power(Num(1 + r.value), periods, limits, trace)
            interest_once = Num(p * r.value)
            _step(trace, "multiply", [principal, r], interest_once)
            top = Num(interest_once.value * big_g.value)
            _step(trace, "multiply", [interest_once, big_g], top)
            less = Num(big_g.value - 1)
            _step(trace, "subtract", [big_g, _ONE], less)
            exact_payment = Num(top.value / less.value)
            _step(trace, "divide", [top, less], exact_payment)
        regular = round_places(exact_payment.value, places, rounding)
        _step(trace, "round", [exact_payment], Num(regular), note=f"to {places} places")
    else:
        exact_part = Num(p / periods)
        _step(trace, "divide", [principal, Num(Fraction(periods))], exact_part)
        regular = round_places(exact_part.value, places, rounding)
        _step(trace, "round", [exact_part], Num(regular), note=f"to {places} places")
    first_interest = round_places(p * r.value, places, rounding)
    if regular <= (first_interest if kind == "annuity" else 0):
        raise MathError(
            "the rounded payment does not repay the loan",
            hint="use more money places or a larger principal",
        )
    rows: list[LoanRow] = []
    balance = p
    for period in range(1, periods + 1):
        interest = round_places(balance * r.value, places, rounding)
        _step(trace, "interest", [Num(balance), r], Num(interest), note=f"period {period}")
        part = regular - interest if kind == "annuity" else regular
        last = period == periods or part >= balance
        if last:
            part = balance
        payment = part + interest
        _step(trace, "principal", [Num(payment), Num(interest)], Num(part))
        balance -= part
        _step(trace, "balance", [Num(balance + part), Num(part)], Num(balance))
        rows.append(LoanRow(period, payment, interest, part, balance))
        if last:
            break
    if kind == "annuity":
        headline = Num(regular, regular == exact_payment.value)
    else:
        exact_first = regular == exact_part.value and rows[0].interest == p * r.value
        headline = Num(rows[0].payment, exact_first)
    total_payment = sum((row.payment for row in rows), Fraction(0))
    total_interest = sum((row.interest for row in rows), Fraction(0))
    return LoanSchedule(r, headline, rows, total_payment, total_interest)
