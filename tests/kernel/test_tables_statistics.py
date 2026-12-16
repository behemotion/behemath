import statistics
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import MathError
from behemath.kernel.expr.evaluate import square_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, round_places
from behemath.kernel.tables.statistics import (
    average_ranks,
    beyond,
    competition_ranks,
    mean,
    median,
    quantile,
    standard_deviation,
    total,
    variance,
)

L = Limits()
SALES = [F(120), F("95.5"), F("80.25"), F("64.5"), F(40)]
SCORES = [F(x) for x in [72, 75, 71, 74, 73, 98, 70, 74, 40, 73]]


def test_total_and_mean() -> None:
    assert total(SALES) == F("400.25") and mean(SALES) == F("80.05")
    assert total([]) == 0


def test_quantiles_interpolate_between_closest_ranks() -> None:
    ordered = sorted(SALES)
    assert [quantile(ordered, F(k, 4)) for k in range(5)] == [
        F(40),
        F("64.5"),
        F("80.25"),
        F("95.5"),
        F(120),
    ]
    pair = [F("80.25"), F(120)]
    assert quantile(pair, F(1, 4)) == F("90.1875") and median(pair) == F("100.125")
    assert quantile([F(7)], F(3, 4)) == F(7)
    expected = statistics.quantiles(SCORES, n=4, method="inclusive")
    assert [quantile(sorted(SCORES), F(k, 4)) for k in (1, 2, 3)] == expected
    assert expected == [F(285, 4), F(73), F(74)]


def test_variance_population_and_sample() -> None:
    assert variance(SALES, 0) == F(73611, 100) == statistics.pvariance(SALES)
    assert variance(SALES, 1) == F(73611, 80) == statistics.variance(SALES)
    assert variance([F(5)], 0) == 0 and variance([F(5)], 1) is None


def test_standard_deviation() -> None:
    assert standard_deviation([F(120), F("80.25")], 0, L) == Num(F("19.875"), True)
    sd = standard_deviation(SALES, 0, L)
    assert sd is not None and sd.exact is False
    assert round_places(sd.value, 20, "half_up") == F("27.13134718365455585878")
    assert standard_deviation([F(5)], 1, L) is None


def test_square_root_is_the_evaluators() -> None:
    assert square_root(Num(F(9, 4)), L) == Num(F(3, 2), True)
    assert square_root(Num(F(9, 4), False), L) == Num(F(3, 2), False)
    root = square_root(Num(F(2)), L)
    assert root.exact is False
    assert round_places(root.value, 30, "half_up") == F("1.414213562373095048801688724210")
    with pytest.raises(MathError):
        square_root(Num(F(-1)), L)


def test_beyond_decides_exactly() -> None:
    var = F(862, 5)  # the population variance of SCORES, whose mean is 72
    assert variance(SCORES, 0) == var and mean(SCORES) == 72
    assert beyond(F(40 - 72), F(2), var) is True  # z = 2.437
    assert beyond(F(98 - 72), F(2), var) is False  # z = 1.980
    assert beyond(F(3), F(1), F(9)) is False  # on the threshold is not beyond it


def test_average_ranks_share_ties() -> None:
    assert average_ranks([F(1), F(2), F(2), F(3)]) == [F(1), F(5, 2), F(5, 2), F(4)]
    assert average_ranks([F(30), F(10), F(20)]) == [F(3), F(1), F(2)]


def test_competition_ranks_largest_first() -> None:
    assert competition_ranks([F(5), F(9), F(5), F(1)]) == [2, 1, 2, 4]
    assert competition_ranks([F(3)]) == [1]
