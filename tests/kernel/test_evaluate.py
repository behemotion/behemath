import contextlib
import decimal
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, round_places
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def run(
    text: str, variables: dict[str, F] | None = None, trace: Trace | None = None, limits: Limits = L
) -> Num:
    vs = {k: Num(v) for k, v in (variables or {}).items()}
    node = parse_expression(text, "en", limits, declared=set(vs))
    return evaluate(node, text, vs, limits, "half_up", trace)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("620 × 24 × 30", F(446400)),
        ("0.1 + 0.2", F(3, 10)),
        ("1 / 3 + 1 / 6", F(1, 2)),
        ("2 ^ 10", F(1024)),
        ("2 ^ -2", F(1, 4)),
        ("(2 / 3) ^ 3", F(8, 27)),
        ("-2 ^ 2", F(-4)),
        ("0 ^ 0", F(1)),
        ("10 - 4 - 3", F(3)),
        ("sqrt(16)", F(4)),
        ("sqrt(2.25)", F(3, 2)),
        ("8 ^ (1 / 3)", F(2)),
        ("(9 / 4) ^ 0.5", F(3, 2)),
        ("abs(-7.5)", F(15, 2)),
        ("min(3; 1; 2)", F(1)),
        ("max(3, 1, 2)", F(3)),
        ("round(2.5)", F(3)),
        ("round(10 / 3; 2)", F(333, 100)),
        ("round(1250; -2)", F(1300)),
        ("floor(-2.5)", F(-3)),
        ("ceil(-2.5)", F(-2)),
        ("ceil(2.1)", F(3)),
        ("ln(1)", F(0)),
        ("log10(1000)", F(3)),
        ("log10(0.01)", F(-2)),
        ("exp(0)", F(1)),
        ("50% * 80", F(40)),
    ],
)
def test_exact(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


@pytest.mark.parametrize(
    ("text", "approx"),
    [
        ("sqrt(2)", "1.41421356237309504880"),
        ("pi", "3.14159265358979323846"),
        ("e", "2.71828182845904523536"),
        ("ln(2)", "0.69314718055994530942"),
        ("log10(2)", "0.30102999566398119521"),
        ("exp(1)", "2.71828182845904523536"),
        ("2 ^ 0.5", "1.41421356237309504880"),
        ("10 ^ -0.5", "0.31622776601683793320"),
    ],
)
def test_inexact_to_20_places(text: str, approx: str) -> None:
    got = run(text)
    assert not got.exact
    assert round_places(got.value, 20, "half_up") == F(approx)


def test_inexactness_spreads() -> None:
    got = run("sqrt(2) * sqrt(2)")
    assert not got.exact
    assert round_places(got.value, 30, "half_up") == F(2)
    assert run("sqrt(2) * 0").exact is False


def test_variables() -> None:
    assert run("a + b", {"a": F(1, 10), "b": F(2, 10)}) == Num(F(3, 10))
    assert run("price * qty", {"price": F(1999, 100), "qty": F(3)}) == Num(F(5997, 100))
    assert run("2 * x", {"x": F(21)}) == Num(F(42))  # a declared x is a variable


def test_division_by_zero_names_the_divisor() -> None:
    with pytest.raises(MathError, match="division by zero") as caught:
        run("10 / (b - 4)", {"b": F(4)})
    assert caught.value.hint == "the divisor `b - 4` is 0 for b = 4"
    with pytest.raises(MathError) as caught:
        run("1 / 0")
    assert caught.value.hint == "the divisor `0` is 0"
    with pytest.raises(MathError, match="division by zero"):
        run("0 ^ -1")


@pytest.mark.parametrize("text", ["sqrt(-1)", "ln(0)", "ln(-5)", "log10(0)", "(-8) ^ 0.5"])
def test_math_errors(text: str) -> None:
    with pytest.raises(MathError) as caught:
        run(text)
    assert caught.value.hint


@pytest.mark.parametrize(
    "text",
    [
        "y + 1",
        "sqrt(1; 2)",
        "sqrt()",
        "round(1; 2; 3)",
        "round(1; 0.5)",
        "foo(1)",
        "sqrt + 1",
        "min()",
    ],
)
def test_invalid_input(text: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        run(text)
    assert caught.value.hint


def test_unknown_name_hint_lists_what_exists() -> None:
    with pytest.raises(InvalidInput, match="unknown name `y`") as caught:
        run("y + 1")
    assert "vars" in (caught.value.hint or "") and "sqrt" in (caught.value.hint or "")


@pytest.mark.parametrize(
    "text",
    ["9 ^ 9 ^ 9", "2 ^ 100000", "2 ^ 10001", "10 ^ 9999 ^ 2", "exp(1000000)", "(1 / 3) ^ 9000 ^ 2"],
)
def test_huge_powers_are_refused_fast(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        run(text)
    assert time.monotonic() - started < budget(1.0)


def test_digit_limit_on_ordinary_operations() -> None:
    small = Limits(max_digits=50)
    with pytest.raises(LimitExceeded, match="too many digits"):
        run("99999999999 ^ 9", limits=small)
    assert run("99999999999 ^ 4", limits=small).exact


def test_exponent_at_the_limit_is_allowed() -> None:
    assert run("2 ^ 10000").value == F(2**10000)


def test_long_flat_chain() -> None:
    assert run("+".join(["1"] * 900)) == Num(F(900))


def steps(text: str, variables: dict[str, F] | None = None) -> list[tuple[str, list[F], F]]:
    trace = Trace()
    run(text, variables, trace)
    out = []
    for s in trace.steps:
        assert isinstance(s.result, Num)
        out.append((s.op, [i.value for i in s.inputs if isinstance(i, Num)], s.result.value))
    return out


def test_trace_in_evaluation_order() -> None:
    assert steps("620 × 24 × 30") == [
        ("multiply", [F(620), F(24)], F(14880)),
        ("multiply", [F(14880), F(30)], F(446400)),
    ]
    assert steps("1 + 2 * 3") == [("multiply", [F(2), F(3)], F(6)), ("add", [F(1), F(6)], F(7))]
    assert steps("(10 - 4) / 3") == [
        ("subtract", [F(10), F(4)], F(6)),
        ("divide", [F(6), F(3)], F(2)),
    ]


def test_trace_folds_a_literal_minus() -> None:
    assert steps("-3 + 5") == [("add", [F(-3), F(5)], F(2))]
    assert steps("-(1 + 2)") == [("add", [F(1), F(2)], F(3)), ("negate", [F(3)], F(-3))]


def test_trace_functions_and_variables() -> None:
    assert steps("sqrt(16) + a", {"a": F(1)}) == [
        ("sqrt", [F(16)], F(4)),
        ("add", [F(4), F(1)], F(5)),
    ]
    assert steps("max(1; 2 ^ 3)") == [("power", [F(2), F(3)], F(8)), ("max", [F(1), F(8)], F(8))]


def test_trace_of_a_bare_value() -> None:
    assert steps("5") == [("value", [F(5)], F(5))]
    assert steps("a", {"a": F(7)}) == [("value", [F(7)], F(7))]
    assert steps("-5") == [("value", [F(-5)], F(-5))]


def test_no_trace_object_no_work() -> None:
    assert run("1 + 1", trace=None) == Num(F(2))


def test_ln_near_one_keeps_its_digits() -> None:
    got = run("ln(1000000000001 / 1000000000000)")
    # ln(1 + d) = d - d^2/2 + d^3/3 - ... with d = 1e-12, computed independently
    d = F(1, 10**12)
    series = d - d**2 / 2 + d**3 / 3 - d**4 / 4 + d**5 / 5
    assert abs(got.value - series) / series < F(1, 10**45)


def test_exact_roots_of_fractions_and_inexact_flag() -> None:
    assert run("(8 / 27) ^ (2 / 3)") == Num(F(4, 9))
    assert run("1 ^ 0.5") == Num(F(1))
    assert run("0 ^ 0.5") == Num(F(0))
    assert run("sqrt(2) ^ 2").exact is False
    with pytest.raises(MathError, match="division by zero"):
        run("0 ^ -0.5")


def test_names_called_wrongly_are_refused() -> None:
    with pytest.raises(InvalidInput, match="variable"):
        run("a(2)", {"a": F(1)})
    with pytest.raises(InvalidInput, match="constant"):
        run("pi(2)")


def test_nothing_but_the_three_errors_escapes() -> None:
    small = Limits(max_digits=100)
    for text in [
        "exp(100000)",
        "10 ^ 0.5 ^ 0.000001",
        "ln(10 ^ 9999)",
        "9 ^ 99 ^ 9",
        "2 ^ 999 ^ 2 ^ 2",
    ]:
        with contextlib.suppress(InvalidInput, MathError, LimitExceeded):
            run(text, limits=small)


def test_deep_nesting_does_not_overflow_the_stack() -> None:
    depth = 60
    assert run("(" * depth + "1" + "+1)" * depth) == Num(F(depth + 1))
    assert run("-" * 150 + "5") == Num(F(5))
    assert run("1 ^ " * 100 + "1") == Num(F(1))


BIG = "(10 ^ 9999) ^ 10"


@pytest.mark.parametrize(
    "text",
    [
        f"({BIG}) ^ (1 / 10007)",
        f"({BIG}) ^ (1 / 30011)",
        f"({BIG}) ^ (1 / 1009)",
        f"({BIG} + 1) ^ (1 / 10007)",
        f"(1 / ({BIG})) ^ (1 / 10007)",
    ],
)
def test_exact_root_shortcut_is_fast(text: str) -> None:
    started = time.monotonic()
    run(text)
    assert time.monotonic() - started < budget(0.5)


@pytest.mark.parametrize(
    ("text", "value", "exact"),
    [
        ("8 ^ (-2 / 3)", F(1, 4), True),
        ("(4 / 9) ^ (3 / 2)", F(8, 27), True),
        ("(10 ^ 9999) ^ (1 / 9999)", F(10), True),
        ("(10 ^ 9999) ^ (5 / 9999)", F(100000), True),
        ("0 ^ 20000", F(0), True),
        ("1 ^ 20001", F(1), True),
        ("(-1) ^ 20001", F(-1), True),
        ("(-1) ^ 20000", F(1), True),
        ("1 ^ (20001 / 2)", F(1), True),
    ],
)
def test_exact_roots_and_trivial_bases(text: str, value: F, exact: bool) -> None:
    assert run(text) == Num(value, exact)


def _decimal_power(base: str, exponent: int, digits: int) -> decimal.Decimal:
    ctx = decimal.Context(prec=digits + 20)
    return ctx.power(ctx.sqrt(decimal.Decimal(base)) if base != "pi" else PI, exponent)


PI = decimal.Decimal("3.14159265358979323846264338327950288419716939937510582097494459")


@pytest.mark.parametrize(
    ("text", "base", "exponent"), [("sqrt(2) ^ 2100", "2", 2100), ("pi ^ 3000", "pi", 3000)]
)
def test_powers_of_inexact_bases_stay_small(text: str, base: str, exponent: int) -> None:
    got = run(text)
    assert not got.exact
    want = _decimal_power(base, exponent, 60)
    ctx = decimal.Context(prec=120)
    have = ctx.divide(decimal.Decimal(got.value.numerator), decimal.Decimal(got.value.denominator))
    assert abs(have - want) / want < decimal.Decimal(10) ** -40


def test_inexact_results_have_at_most_60_digits() -> None:
    # sqrt(2) ^ 1000 is about 2^500: a 60-digit mantissa times a power of ten, not 50 000 digits
    big = run("sqrt(2) ^ 1000").value
    assert big.denominator == 1 and big.numerator.bit_length() < 600
    assert len(str(big.numerator).rstrip("0")) <= 60
    small = run("sqrt(2) + 1").value
    assert small.numerator.bit_length() < 300 and small.denominator.bit_length() < 300


def test_hostile_global_decimal_context() -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        for text, approx in [
            ("exp(1)", "2.71828182845904523536"),
            ("ln(2)", "0.69314718055994530942"),
            ("2 ^ 0.5", "1.41421356237309504880"),
            ("exp(1000)", None),
        ]:
            got = run(text)
            assert not got.exact
            if approx:
                assert round_places(got.value, 20, "half_up") == F(approx)


def test_iroot_is_exact_for_random_roots() -> None:
    import random

    from behemath.kernel.expr.evaluate import _iroot

    rng = random.Random(11)
    for _ in range(200):
        k = rng.randrange(2, 101)
        digits = rng.choice([1, 2, 5, 20, 61, 70, 100, 300, 1000, 5000])
        r = rng.randrange(max(2, 10 ** (digits - 1)), 10**digits)
        n = r**k
        if n.bit_length() > 400_000:
            continue
        assert _iroot(n, k) == r
        assert _iroot(n + 1, k) is None
        assert _iroot(n - 1, k) is None


@pytest.mark.parametrize("prec", [None, 5, 200])
def test_exact_roots_do_not_depend_on_the_global_decimal_context(prec: int | None) -> None:
    with decimal.localcontext() as ctx:
        if prec is not None:
            ctx.prec = prec
        assert run("((2 ^ 1000) ^ 100) ^ (1 / 100)") == Num(F(2**1000))
        assert run("((3 ^ 2000 + 1) ^ 9) ^ (1 / 9)") == Num(F(3**2000 + 1))


def _machin_pi(digits: int) -> decimal.Decimal:
    scale = 10 ** (digits + 10)

    def arctan_inverse(x: int) -> int:
        term = total = scale // x
        n, sign = 3, -1
        while term:
            term //= x * x
            total += sign * (term // n)
            n, sign = n + 2, -sign
        return total

    pi = 4 * (4 * arctan_inverse(5) - arctan_inverse(239))
    return decimal.Context(prec=digits).divide(decimal.Decimal(pi), decimal.Decimal(scale))


def _check_50_digits(got: Num, want: decimal.Decimal) -> None:
    assert not got.exact
    ctx = decimal.Context(prec=400)
    have = ctx.divide(decimal.Decimal(got.value.numerator), decimal.Decimal(got.value.denominator))
    rounded = decimal.Context(prec=50).plus(want)
    assert have == rounded  # the first 50 significant digits agree, the rest are zero


def test_inexact_results_are_right_to_50_digits_and_zero_after() -> None:
    ref = decimal.Context(prec=140)
    pi = _machin_pi(130)
    e = ref.exp(decimal.Decimal(1))
    _check_50_digits(run("pi * 10 ^ 70"), ref.multiply(pi, decimal.Decimal(10) ** 70))
    _check_50_digits(run("pi ^ 3000"), ref.power(pi, 3000))
    _check_50_digits(run("e ^ 10000"), ref.power(e, 10000))
    _check_50_digits(run("sqrt(2) ^ 2100"), ref.power(ref.sqrt(decimal.Decimal(2)), 2100))
    _check_50_digits(run("exp(ln(2) * 100000)"), ref.power(decimal.Decimal(2), 100000))
    tiny = ref.multiply(
        ref.ln(ref.divide(decimal.Decimal(1), decimal.Decimal(3))),
        ref.power(decimal.Decimal(2), -9000),
    )
    _check_50_digits(run("(1 / 3) ^ 0.5 ^ 9000"), ref.exp(tiny))
    _check_50_digits(run("pi"), pi)
    _check_50_digits(run("e"), e)


def test_trace_shows_inexact_values_to_50_digits() -> None:
    trace = Trace()
    run("sqrt(2) * 3", trace=trace)
    ctx = decimal.Context(prec=400)
    for step in trace.steps:
        for value in (*step.inputs, step.result):
            assert isinstance(value, Num)
            if not value.exact:
                dec = ctx.divide(
                    decimal.Decimal(value.value.numerator), decimal.Decimal(value.value.denominator)
                )
                assert len(dec.as_tuple().digits) <= 50
    assert any(
        not v.exact for s in trace.steps for v in (*s.inputs, s.result) if isinstance(v, Num)
    )


def test_negative_base_odd_root_is_real_and_noted() -> None:
    notes: list[str] = []
    node = parse_expression("(-8) ^ (1 / 3)", "en", L)
    assert evaluate(node, "(-8) ^ (1 / 3)", {}, L, "half_up", None, notes) == Num(F(-2), True)
    assert notes == ["odd roots of negative numbers are taken as real"]
    value = run("(-8) ^ (1 / 3) ^ 2")  # (1/3)^2 = 1/9: an odd denominator again
    assert value.exact is False and value.value < 0


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("(-8)^(2/3)", F(4)),
        ("(-8)^(-1/3)", F(-1, 2)),
        ("(-0.125)^(1/3)", F(-1, 2)),
        ("(-32)^(3/5)", F(-8)),
    ],
)
def test_negative_base_real_reading(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("(-8)^0.5", "an even root of a negative number"),
        ("(-8)^(3/4)", "an even root of a negative number"),
        ("(-8)^sqrt(2)", "inexact exponent"),
    ],
)
def test_negative_base_without_a_real_value(text: str, hint: str) -> None:
    with pytest.raises(MathError, match="the result is not a real number") as caught:
        run(text)
    assert caught.value.hint is not None and hint in caught.value.hint
