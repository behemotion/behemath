from fractions import Fraction as F

import pytest

from behemath.kernel.arith import balance, percent_apply, percent_change, percent_of, shares
from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace


def n(x: int | str) -> Num:
    return Num(F(x))


def test_percent_of() -> None:
    assert percent_of(n(45), n(180), None) == n(25)
    assert percent_of(n(1), n(3), None) == Num(F(100, 3))
    with pytest.raises(MathError):
        percent_of(n(1), n(0), None)


def test_percent_change() -> None:
    assert percent_change(n(200), n(250), None) == (n(50), n(25))
    assert percent_change(n(250), n(200), None) == (n(-50), n(-20))
    assert percent_change(n(-200), n(-100), None) == (n(100), n(50))  # a rise from a negative base
    with pytest.raises(MathError) as caught:
        percent_change(n(0), n(5), None)
    assert "from 0" in (caught.value.hint or "")


def test_percent_apply() -> None:
    assert percent_apply(n(200), n(15), None) == (n(30), n(230))
    assert percent_apply(n(-200), n(-10), None) == (n(20), n(-180))


def test_shares() -> None:
    total, pcts = shares([n(1), n(1), n(2)], None)
    assert total == n(4) and pcts == [n(25), n(25), n(50)]
    with pytest.raises(MathError):
        shares([n(0), n(0)], None)
    with pytest.raises(InvalidInput):
        shares([n(5), n(-1)], None)


def test_balance_largest_remainder() -> None:
    thirds = [F(100, 3)] * 3
    assert balance(thirds, 2) == [F("33.34"), F("33.33"), F("33.33")]
    assert sum(balance(thirds, 0)) == 100
    assert balance([F(50), F(50)], 2) == [F(50), F(50)]
    sevenths = [F(100, 7)] * 7
    out = balance(sevenths, 1)
    assert sum(out) == 100 and out[:6] == [F("14.3")] * 6 and out[6:] == [F("14.2")]


def test_traces() -> None:
    trace = Trace()
    percent_apply(n(200), n(15), trace)
    assert [s.op for s in trace.steps] == ["divide", "multiply", "add"]
    trace = Trace()
    percent_change(n(-200), n(-100), trace)
    assert [s.op for s in trace.steps] == ["subtract", "abs", "divide", "multiply"]
    trace = Trace()
    shares([n(1), n(3)], trace)
    assert [s.op for s in trace.steps] == ["sum", "share", "share"]
