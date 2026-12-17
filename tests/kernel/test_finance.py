import decimal
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import rational_root
from behemath.kernel.finance import (
    cagr,
    future_value,
    guard_power,
    npv,
    present_value,
    simple_interest,
)
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, round_places
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def n(x: int | str) -> Num:
    return Num(F(x))


def test_rational_root() -> None:
    assert rational_root(F(121, 100), 2) == F(11, 10)
    assert rational_root(F(27, 64), 3) == F(3, 4)
    assert rational_root(F(2), 3) is None
    assert rational_root(F(0), 5) == 0


def test_npv_is_exact() -> None:
    # -1000 + 500/1.1 + 400/1.1^2 + 300/1.1^3 = 14000/1331 = 10.5184072126...
    assert npv(n(10), [n(-1000), n(500), n(400), n(300)], L, None) == Num(F(14000, 1331))
    assert npv(n(10), [n(-100), n(110)], L, None) == n(0)
    assert npv(n(0), [n(-100), n(30), n(80)], L, None) == n(10)
    assert npv(n(10), [n(250)], L, None) == n(250)  # period 0 is not discounted


def test_npv_trace_discounts_each_flow_then_sums() -> None:
    trace = Trace()
    npv(n(10), [n(-1000), n(500), n(400), n(300)], L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "discount",
        "discount",
        "discount",
        "discount",
        "sum",
    ]
    assert trace.steps[3].result == Num(F(5000, 11))
    assert trace.steps[-1].result == Num(F(14000, 1331))


@pytest.mark.parametrize("rate", ["-100", "-250"])
def test_npv_rate_at_or_below_minus_100(rate: str) -> None:
    with pytest.raises(MathError, match="-100%"):
        npv(n(rate), [n(-1), n(2)], L, None)


def test_npv_limits_and_speed() -> None:
    flows = [n(-1_000_000)] + [n("12345.6")] * 10_000
    started = time.monotonic()
    value = npv(n(12), flows, L, None)
    assert time.monotonic() - started < budget(2.0)
    # the annuity formula agrees exactly: -1e6 + 12345.6 * (1 - 1.12^-10000) / 0.12
    assert value.value == -1_000_000 + F("12345.6") * (1 - F(100, 112) ** 10_000) / F("0.12")
    with pytest.raises(LimitExceeded, match="too many cash flows"):
        npv(n(1), [n(1)] * 10_002, L, None)
    with pytest.raises(LimitExceeded, match="digits"):
        npv(n("12.3456789"), [n(1)] * 10_001, Limits(max_digits=1000), None)


def test_future_value() -> None:
    assert future_value(n(1000), n(5), 3, None, L, None) == Num(F("1157.625"))
    # + 100 * (1.05^3 - 1) / 0.05 = 315.25
    assert future_value(n(1000), n(5), 3, n(100), L, None) == Num(F("1472.875"))
    assert future_value(n(1000), n(0), 3, n(100), L, None) == n(1300)
    assert future_value(n(1000), n(5), 0, n(100), L, None) == n(1000)


def test_present_value() -> None:
    assert present_value(n("1157.625"), n(5), 3, None, L, None) == n(1000)
    # 100 * (1 - 1.05^-3) / 0.05 = 2522000/9261 = 272.3248029...
    assert present_value(n(0), n(5), 3, n(100), L, None) == Num(F(2_522_000, 9261))
    # 1000/1.21 + 50 * (1 - 1/1.21)/0.1 = 110500/121 = 913.2231404...
    assert present_value(n(1000), n(10), 2, n(50), L, None) == Num(F(110_500, 121))
    assert present_value(n(500), n(0), 4, n(25), L, None) == n(600)


def test_fv_and_pv_traces() -> None:
    trace = Trace()
    future_value(n(1000), n(5), 3, n(100), L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "power",
        "multiply",
        "subtract",
        "divide",
        "multiply",
        "add",
    ]
    trace = Trace()
    present_value(n(1000), n(10), 2, n(50), L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "power",
        "divide",
        "divide",
        "subtract",
        "divide",
        "multiply",
        "add",
    ]


def test_power_guards() -> None:
    with pytest.raises(LimitExceeded, match="too many periods"):
        future_value(n(1), n(5), 10_001, None, L, None)
    with pytest.raises(LimitExceeded, match="digits"):
        guard_power(F("1.12345678901234567"), 10_000, L)
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        present_value(n(1), n("7.77777777777777777"), 10_000, n(1), L, None)
    assert time.monotonic() - started < budget(0.5)


def test_cagr_exact_roots() -> None:
    assert cagr(n(100), n(121), n(2), L, None) == n(10)
    assert cagr(n(64), n(27), n(3), L, None) == n(-25)
    assert cagr(n(100), n(0), n(3), L, None) == n(-100)
    assert cagr(n(100), n(100), n(7), L, None) == n(0)
    assert cagr(n(100), n(1000), n("0.5"), L, None) == n(9900)  # 10^2 - 1


def test_cagr_inexact_to_50_digits() -> None:
    got = cagr(n(100), n(200), n(3), L, None)  # 2^(1/3) - 1
    assert not got.exact
    assert round_places(got.value, 45, "half_up") == F(
        "25.992104989487316476721060727822835057025146470"
    )
    got = cagr(n(100), n(150), n("2.5"), L, None)  # 1.5^0.4 - 1
    assert round_places(got.value, 45, "half_up") == F(
        "17.607902252467357258497781394178525671402667224"
    )


def test_cagr_near_zero_keeps_its_digits() -> None:
    # (1 + 1e-30)^(1/2) - 1 = 5e-31 - 1.25e-61 + ...: 50 right digits need 80 working digits
    got = cagr(n(1), Num(1 + F(1, 10**30)), n(2), L, None)
    assert abs(got.value - (F(5, 10**31) - F(125, 10**63)) * 100) < F(1, 10**85)


def test_cagr_ignores_a_hostile_decimal_context() -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        got = cagr(n(100), n(200), n(3), L, None)
    assert round_places(got.value, 20, "half_up") == F("25.99210498948731647672")


def test_cagr_refusals() -> None:
    with pytest.raises(MathError, match="start value above 0"):
        cagr(n(0), n(5), n(2), L, None)
    with pytest.raises(MathError, match="end value of 0 or more"):
        cagr(n(5), n(-5), n(2), L, None)
    with pytest.raises(InvalidInput, match="periods"):
        cagr(n(5), n(6), n(0), L, None)
    with pytest.raises(LimitExceeded):
        cagr(n(1), n(10**10), Num(F(1, 10**6)), L, None)  # (10^10)^(10^6)


def test_cagr_trace() -> None:
    trace = Trace()
    cagr(n(100), n(121), n(2), L, trace)
    assert [s.op for s in trace.steps] == ["divide", "root", "subtract", "multiply"]
    assert trace.steps[-1].result == n(10)


def test_simple_interest() -> None:
    assert simple_interest(n(1000), n(12), n("1.5"), None) == (n(180), n(1180))
    assert simple_interest(n("2500.50"), n("3.5"), n(2), None) == (
        Num(F("175.035")),
        Num(F("2675.535")),
    )
    with pytest.raises(InvalidInput):
        simple_interest(n(1), n(1), n(-1), None)
    trace = Trace()
    simple_interest(n(1000), n(12), n("1.5"), trace)
    assert [s.op for s in trace.steps] == ["divide", "multiply", "multiply", "add"]


def test_cashflow_and_begin_kernel() -> None:
    # rate 100 %: growth 4, annuity factor 3
    assert future_value(n(-10), n(100), 2, n(-5), L, None, "cashflow") == n(55)
    assert future_value(n(-10), n(100), 2, n(-5), L, None, "cashflow", "begin") == n(70)
    assert future_value(n(10), n(100), 2, n(5), L, None, "plain", "begin") == n(70)
    assert present_value(n(0), n(100), 2, n(5), L, None, "cashflow") == Num(F(-15, 4))
    assert present_value(n(0), n(100), 2, n(5), L, None, "plain", "begin") == Num(F(15, 2))
    assert future_value(n(-1000), n(0), 10, n(-100), L, None, "cashflow") == n(2000)
