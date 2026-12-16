import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.finance import loan_schedule
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def n(x: int | str) -> Num:
    return Num(F(x))


def table(schedule) -> list[tuple[int, str, str, str, str]]:  # type: ignore[no-untyped-def]
    return [
        (r.period, str(F(r.payment)), str(r.interest), str(r.principal), str(r.balance))
        for r in schedule.rows
    ]


def money(rows: list[tuple[int, str, str, str, str]]) -> list[tuple[int, F, F, F, F]]:
    return [(p, F(a), F(b), F(c), F(d)) for p, a, b, c, d in rows]


def test_annuity_last_payment_absorbs_rounding() -> None:
    # exact payment 1000 * 0.01 / (1 - 1.01^-12) = 88.84878867834...; rounded 88.85
    s = loan_schedule(n(1000), n(12), 12, 12, "annuity", 2, "half_up", L, None)
    assert s.payment == Num(F("88.85"), False)
    assert s.rate == Num(F("0.01"))
    got = [(r.period, r.payment, r.interest, r.principal, r.balance) for r in s.rows]
    assert got == money(
        [
            (1, "88.85", "10.00", "78.85", "921.15"),
            (2, "88.85", "9.21", "79.64", "841.51"),
            (3, "88.85", "8.42", "80.43", "761.08"),
            (4, "88.85", "7.61", "81.24", "679.84"),
            (5, "88.85", "6.80", "82.05", "597.79"),
            (6, "88.85", "5.98", "82.87", "514.92"),
            (7, "88.85", "5.15", "83.70", "431.22"),
            (8, "88.85", "4.31", "84.54", "346.68"),
            (9, "88.85", "3.47", "85.38", "261.30"),
            (10, "88.85", "2.61", "86.24", "175.06"),
            (11, "88.85", "1.75", "87.10", "87.96"),
            (12, "88.84", "0.88", "87.96", "0"),
        ]
    )
    assert s.total_payment == F("1066.19") and s.total_interest == F("66.19")


def test_differentiated() -> None:
    s = loan_schedule(n(1200), n(12), 12, 12, "differentiated", 2, "half_up", L, None)
    assert s.payment == n(112)
    assert [(r.payment, r.interest, r.principal) for r in s.rows[:3]] == [
        (F(112), F(12), F(100)),
        (F(111), F(11), F(100)),
        (F(110), F(10), F(100)),
    ]
    assert (s.rows[-1].payment, s.rows[-1].balance) == (F(101), F(0))
    assert s.total_payment == F(1278) and s.total_interest == F(78)


def test_three_periods_and_zero_rate() -> None:
    s = loan_schedule(n(1000), n(12), 3, 12, "annuity", 2, "half_up", L, None)
    assert [(r.payment, r.balance) for r in s.rows] == [
        (F("340.02"), F("669.98")),
        (F("340.02"), F("336.66")),
        (F("340.03"), F(0)),
    ]
    s = loan_schedule(n(100), n(0), 3, 12, "annuity", 2, "half_up", L, None)
    assert [r.payment for r in s.rows] == [F("33.33"), F("33.33"), F("33.34")]
    assert s.total_interest == 0 and s.payment == Num(F("33.33"), False)


def test_rounded_payment_can_repay_early_and_says_so() -> None:
    # 1000 at 12% over 360 months: 10.2861... rounds to 10.29, which repays in 359 periods
    s = loan_schedule(n(1000), n(12), 360, 12, "annuity", 2, "half_up", L, None)
    assert len(s.rows) == 359
    assert (s.rows[-2].payment, s.rows[-2].balance) == (F("10.29"), F("7.05"))
    assert (s.rows[-1].payment, s.rows[-1].interest, s.rows[-1].balance) == (
        F("7.12"),
        F("0.07"),
        F(0),
    )


def test_every_schedule_ends_at_exactly_zero() -> None:
    for kind in ("annuity", "differentiated"):
        for principal, rate, periods in [
            ("999.99", "7.3", 37),
            ("15", "1", 1000),
            ("250000", "19.9", 240),
        ]:
            s = loan_schedule(n(principal), n(rate), periods, 12, kind, 2, "half_up", L, None)  # type: ignore[arg-type]
            assert s.rows[-1].balance == 0
            assert sum(r.principal for r in s.rows) == F(principal)
            assert all(r.principal >= 0 and r.balance >= 0 for r in s.rows)


def test_places_and_rounding_mode() -> None:
    s = loan_schedule(n(1000), n(12), 12, 12, "annuity", 4, "half_up", L, None)
    assert s.payment == Num(F("88.8488"), False)
    s = loan_schedule(n(1000), n(12), 12, 4, "annuity", 0, "half_even", L, None)
    assert s.rate == Num(F("0.03")) and s.payment.value.denominator == 1


def test_refusals() -> None:
    with pytest.raises(InvalidInput, match="more decimals"):
        loan_schedule(n("100.005"), n(5), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(InvalidInput, match="rate"):
        loan_schedule(n(100), n(-1), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(InvalidInput, match="principal"):
        loan_schedule(n(0), n(1), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(LimitExceeded, match="too many periods"):
        loan_schedule(n(100), n(1), 10_001, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(LimitExceeded, match="too large"):
        loan_schedule(
            n(10), n(1), 100, 12, "annuity", 2, "half_up", Limits(max_output_chars=1000), None
        )


def test_largest_schedule_is_fast() -> None:
    started = time.monotonic()
    s = loan_schedule(n(1_000_000), n("0.5"), 10_000, 12, "annuity", 2, "half_up", L, None)
    assert time.monotonic() - started < budget(2.0)
    assert len(s.rows) == 10_000 and s.rows[-1].balance == 0


def test_trace() -> None:
    trace = Trace()
    loan_schedule(n(1000), n(12), 2, 12, "annuity", 2, "half_up", L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "divide",
        "power",
        "multiply",
        "multiply",
        "subtract",
        "divide",
        "round",
        "interest",
        "principal",
        "balance",
        "interest",
        "principal",
        "balance",
    ]
    assert trace.steps[-1].result == Num(F(0))
