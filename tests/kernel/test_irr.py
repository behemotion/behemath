import decimal
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import LimitExceeded, MathError
from behemath.kernel.irr import irr, sign_changes
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def flows(*xs: int | str) -> list[Num]:
    return [Num(F(x)) for x in xs]


def poly_flows(roots: list[F]) -> list[Num]:
    """Cash flows whose IRRs are exactly the given y = 1 + r values."""
    coefficients = [F(1)]
    for root in roots:
        nxt = [F(0)] * (len(coefficients) + 1)
        for i, c in enumerate(coefficients):
            nxt[i] += c
            nxt[i + 1] -= c * root
        coefficients = nxt
    return [Num(c) for c in coefficients]


def test_sign_changes() -> None:
    assert sign_changes([F(-1), F(0), F(2), F(3), F(-1)]) == 2
    assert sign_changes([F(5), F(6)]) == 0


@pytest.mark.parametrize(
    ("cash", "rate"),
    [
        (("-100", "110"), F(10)),
        (("100", "-110"), F(10)),
        (("-100", "50"), F(-50)),
        (("-100", "100"), F(0)),
        (("-1", "1000"), F(99_900)),
        (("-700", "0", "800"), None),  # sqrt(8/7) - 1: irrational
        (("-1000", "0", "0", "1331"), F(10)),
        (("-7", "8"), F(100, 7)),  # 14.285714...% exactly
    ],
)
def test_one_sign_change(cash: tuple[str, ...], rate: F | None) -> None:
    got = irr(flows(*cash), L, None)
    if rate is None:
        assert not got.exact
    else:
        assert got == Num(rate)


def test_irrational_irr_has_50_right_digits() -> None:
    got = irr(flows(-1000, 300, 400, 500), L, None)
    assert not got.exact
    # mpmath at 80 digits: 8.896339469334993531776567968686894276082779102759860526...
    assert got.value == F("8.8963394693349935317765679686868942760827791027599")
    got = irr(flows(-100, 0, 0, 121), L, None)
    assert got.value == F("6.5602236766610712398717115279309157475854432245804")


def test_a_hostile_decimal_context_changes_nothing() -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        got = irr(flows(-1000, 300, 400, 500), L, None)
    assert got.value == F("8.8963394693349935317765679686868942760827791027599")


def test_no_sign_change_is_a_math_error() -> None:
    with pytest.raises(MathError, match="never change sign"):
        irr(flows(5, 6), L, None)
    with pytest.raises(MathError, match="every cash flow is 0"):
        irr(flows(0, 0), L, None)


def test_several_rates_are_named_not_guessed() -> None:
    with pytest.raises(MathError, match="not unique: there are 2") as caught:
        irr(flows(-100, 230, -132), L, None)  # 10% and 20%
    assert caught.value.hint is not None and "10%, 20%" in caught.value.hint
    with pytest.raises(MathError, match="not unique") as caught:
        irr(poly_flows([F(11, 10), F(11, 10) + F(1, 10**30)]), L, None)
    assert caught.value.hint is not None and "about" in caught.value.hint


def test_several_sign_changes_with_one_rate() -> None:
    # three sign changes, one real rate (the other two roots are complex); mpmath at 60 digits:
    # 11.358310738826164886143977670166871437984913165840214886930...
    got = irr(flows(-1000, 800, -10, 400), L, None)
    assert got == Num(F("11.358310738826164886143977670166871437984913165840"), False)
    assert irr(flows(1, -2, 1), L, None) == Num(F(0))  # a repeated root is one rate


def test_several_sign_changes_without_a_rate() -> None:
    with pytest.raises(MathError, match="no internal rate of return"):
        irr([Num(F((-1) ** i * (1000 + 37 * i))) for i in range(61)], L, None)


def test_limits() -> None:
    with pytest.raises(LimitExceeded, match="separating several rates"):
        irr([Num(F((-1) ** i)) for i in range(62)], L, None)
    with pytest.raises(LimitExceeded, match="too many cash flows"):
        irr([Num(F(-1))] + [Num(F(1))] * 10_001, L, None)


def test_worst_cases_are_fast() -> None:
    started = time.monotonic()
    irr([Num(F(-1_000_000))] + [Num(F("12345.6"))] * 10_000, L, None)
    with pytest.raises(MathError):
        irr(poly_flows([F(1000 + k, 1000) for k in range(1, 61)]), L, None)  # 60 close roots
    irr([Num(F(-1))] + [Num(F(0))] * 9_999 + [Num(F(10) ** 2000)], L, None)
    assert time.monotonic() - started < budget(5.0)


def test_trace_ends_with_the_rate() -> None:
    trace = Trace()
    got = irr(flows(-1000, 300, 400, 500), L, trace)
    ops = [s.op for s in trace.steps]
    assert ops[:2] == ["sign_changes", "bracket"] and ops[-1] == "irr"
    assert set(ops[2:-1]) <= {"newton", "bisect"} and len(ops) < 40
    assert trace.steps[-1].result == got


# --- review round 1: repeated roots are one rate -------------------------------------------


@pytest.mark.parametrize(
    ("cash", "rate"),
    [
        ([4, -12, 9], 50),
        ([-4, 12, -9], 50),
        ([16, -40, 25], 25),
        ([8, -36, 54, -27], 50),  # a triple root
        ([-1, "2.2", "-1.21"], 10),  # a double root at a non-dyadic rate
        ([100, -120, -99, 121], 10),  # a double root and a simple root below zero
    ],
)
def test_a_repeated_root_is_one_exact_rate(cash: list[int | str], rate: int) -> None:
    assert irr(flows(*cash), L, None) == Num(F(rate))


def test_a_double_and_a_simple_root_are_two_rates() -> None:
    with pytest.raises(MathError, match="not unique: there are 2") as caught:
        irr(flows(500, -1700, 1925, -726), L, None)  # (y - 1.1)^2 (y - 1.2)
    assert caught.value.hint is not None and "10%, 20%" in caught.value.hint
    with pytest.raises(MathError, match="not unique: there are 2") as caught:
        # (y - 1.1)^3 (y - 1.2)
        irr(poly_flows([F(11, 10)] * 3 + [F(6, 5)]), L, None)
    assert caught.value.hint is not None and "10%, 20%" in caught.value.hint


def test_close_rates_are_never_shown_as_the_same_number() -> None:
    with pytest.raises(MathError, match="not unique") as caught:
        irr(flows("10000000000000", "-22000000000010", "12100000000011"), L, None)
    hint = caught.value.hint or ""
    listed = hint.split("the rates are ")[1].split(";")[0].replace("about ", "").split(", ")
    assert len(set(listed)) == len(listed) == 2


def test_zero_flows_do_not_count_toward_the_multi_sign_limit() -> None:
    padded = flows(500, -1800, 2155, -858) + flows(*[0] * 58)  # 62 flows, a cubic
    with pytest.raises(MathError, match="not unique: there are 3"):
        irr(padded, L, None)
