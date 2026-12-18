import pytest

from behemath.kernel.expr import evaluate, functions
from behemath.kernel.expr.functions import LEGACY, NAMES, TABLE, fits, wanted

EVERYWHERE = (  # noqa: SIM905
    "sqrt abs min max round floor ceil trunc sign ln log log2 log10 exp root "
    "sin cos tan asin acos atan sinh cosh tanh factorial gcd lcm comb perm mod sum mean"
).split()


def test_the_table_holds_every_name_of_the_spec() -> None:
    assert sorted(NAMES) == sorted(EVERYWHERE) and len(NAMES) == 32


def test_legacy_is_the_ten_names_vars_refuses() -> None:
    assert LEGACY == frozenset("sqrt abs min max round floor ceil ln log10 exp".split())  # noqa: SIM300, SIM905
    assert LEGACY < NAMES


@pytest.mark.parametrize(
    ("name", "text", "good", "bad"),
    [
        ("sqrt", "1", [1], [0, 2]),
        ("round", "1 or 2", [1, 2], [0, 3]),
        ("log", "1 or 2", [1, 2], [0, 3]),
        ("min", "at least 1", [1, 5], [0]),
        ("sum", "at least 2", [2, 9], [1]),
        ("mean", "at least 2", [2, 9], [1]),
        ("gcd", "at least 2", [2, 4], [1]),
        ("lcm", "at least 2", [2, 4], [1]),
        ("root", "2", [2], [1, 3]),
        ("mod", "2", [2], [1, 3]),
        ("comb", "2", [2], [1, 3]),
        ("perm", "2", [2], [1, 3]),
        ("factorial", "1", [1], [2]),
        ("sin", "1", [1], [2]),
    ],
)
def test_arity(name: str, text: str, good: list[int], bad: list[int]) -> None:
    fn = TABLE[name]
    assert wanted(fn) == text
    assert all(fits(fn, n) for n in good) and not any(fits(fn, n) for n in bad)


def test_whole_number_rules() -> None:
    assert {n for n, f in TABLE.items() if f.whole == "nonnegative"} == {
        "factorial",
        "comb",
        "perm",
    }
    assert {n for n, f in TABLE.items() if f.whole == "any"} == {"gcd", "lcm"}


def test_both_evaluators_read_the_table() -> None:
    from behemath.kernel.symbolic import translate

    assert evaluate.FUNCTIONS is functions.NAMES
    assert translate.FUNCTIONS == functions.NAMES - {"round"}  # noqa: SIM300
    assert not hasattr(evaluate, "_ARITY")
