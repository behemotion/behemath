import contextlib
import decimal
import math
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import comb_bits, evaluate, factorial_bits, perm_bits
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


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("5!", F(120)), ("0!", F(1)), ("factorial(6)", F(720)), ("(2 + 1)! ^ 2", F(36)),
        ("2 ^ 3!", F(64)), ("-3!", F(-6)), ("sqrt(16)!", F(24)),
        ("gcd(12; 18)", F(6)), ("gcd(12; 18; 8)", F(2)), ("gcd(-12; 18)", F(6)), ("gcd(0; 5)", F(5)),
        ("lcm(4; 6)", F(12)), ("lcm(4; 6; 10)", F(60)), ("lcm(-4; 6)", F(12)), ("lcm(0; 6)", F(0)),
        ("comb(5; 2)", F(10)), ("comb(5; 0)", F(1)), ("comb(3; 5)", F(0)),
        ("perm(5; 2)", F(20)), ("perm(5; 5)", F(120)), ("perm(3; 5)", F(0)),
        ("mod(7; 3)", F(1)), ("mod(-7; 3)", F(2)), ("mod(7; -3)", F(-2)), ("mod(7.5; 2)", F(3, 2)),
        ("mod(6; 3)", F(0)),
        ("trunc(2.7)", F(2)), ("trunc(-2.7)", F(-2)),
        ("sign(-3.5)", F(-1)), ("sign(0)", F(0)), ("sign(1 / 3)", F(1)),
        ("sum(1; 2; 3.5)", F(13, 2)), ("mean(1; 2; 6)", F(3)), ("mean(1; 2)", F(3, 2)),
        ("root(27; 3)", F(3)), ("root(16; 4)", F(2)), ("root(-8; 3)", F(-2)), ("root(1 / 4; 2)", F(1, 2)),
        ("root(8; -3)", F(1, 2)),
    ],
)  # fmt: skip
def test_exact_w1(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


def test_inexact_inputs_stay_inexact() -> None:
    assert run("sum(sqrt(2); 1)").exact is False
    assert run("mean(1 / 3; 1)") == Num(F(2, 3), True)
    assert run("root(2; 2)").exact is False
    assert run("sign(sqrt(2))") == Num(F(1), False)
    assert run("trunc(sqrt(2))") == Num(F(1), False)


@pytest.mark.parametrize(
    "text",
    ["(-1)!", "2.5!", "factorial(1 / 2)", "gcd(1.5; 3)", "lcm(2; 0.5)", "comb(-1; 2)",
     "comb(5; 2.5)", "perm(5; -1)", "sqrt(2)!", "factorial(sqrt(2) ^ 2)", "mod(5; 0)",
     "root(4; 0)", "root(-4; 2)", "root(8; 1.5)"],
)  # fmt: skip
def test_w1_domain_errors(text: str) -> None:
    with pytest.raises(MathError):
        run(text)


@pytest.mark.parametrize(
    "text",
    [
        "factorial(10 ^ 9)",
        "100000!",
        "comb(10 ^ 9; 5 * 10 ^ 8)",
        "perm(10 ^ 9; 10 ^ 8)",
        "2 ^ (30!)",
    ],
)
def test_w1_size_limits_are_checked_before_computing(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        run(text)
    assert time.monotonic() - started < budget(0.5)


def test_small_big_numbers_still_work() -> None:
    assert run("comb(10 ^ 9; 1)") == Num(F(10**9), True)
    assert len(str(run("1000!").value.numerator)) == 2568


def test_w1_trace_names_the_function() -> None:
    trace = Trace()
    run("gcd(12; 18) + 5!", trace=trace)
    assert [s.op for s in trace.steps] == ["gcd", "factorial", "add"]


def test_size_guards_are_lower_bounds_of_the_result() -> None:
    for n in range(60):
        assert factorial_bits(n) <= math.factorial(n).bit_length()
        for k in range(n + 1):
            assert comb_bits(n, k) <= math.comb(n, k).bit_length(), (n, k)
            assert perm_bits(n, k) <= math.perm(n, k).bit_length(), (n, k)


def test_lcm_of_equal_large_values_is_not_refused() -> None:
    big = 10**200
    assert run(f"lcm({big}; {big}; {big})") == Num(F(big), True)


# -- carried over from the Task 4 review ---------------------------------------------------------


def test_lcm_of_large_coprime_values_is_refused_fast() -> None:
    # Each argument is within the limits (max_exponent 10000, so the powers are nested); their
    # lcm, the product, is not.
    parts = ["(2 ^ 10000) ^ 12", "(3 ^ 10000) ^ 8", "(5 ^ 10000) ^ 6", "(7 ^ 10000) ^ 5"]
    for part in parts:
        assert run(part).exact
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        run(f"lcm({'; '.join(parts)})")
    assert time.monotonic() - started < budget(0.5)


@pytest.mark.parametrize(
    ("text", "value"),
    [("root(-8; -3)", F(-1, 2)), ("mod(7.5; -2)", F(-1, 2)), ("mod(-7.5; 2)", F(1, 2)),
     ("gcd(0; 0)", F(0))],
)  # fmt: skip
def test_w1_exact_edge_cases(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


@pytest.mark.parametrize("text", ["root(0; -3)", "gcd(sqrt(2); 2)", "comb(sqrt(2) ^ 2; 1)"])
def test_w1_edge_domain_errors(text: str) -> None:
    with pytest.raises(MathError):
        run(text)


def test_root_of_zero_to_a_negative_degree_is_division_by_zero() -> None:
    with pytest.raises(MathError, match="division by zero"):
        run("root(0; -3)")


# -- Task 5: 50-digit functions -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [("sin(0)", F(0)), ("cos(0)", F(1)), ("tan(0)", F(0)), ("asin(0)", F(0)), ("acos(1)", F(0)),
     ("atan(0)", F(0)), ("sinh(0)", F(0)), ("cosh(0)", F(1)), ("tanh(0)", F(0)),
     ("log(1)", F(0)), ("log(8; 2)", F(3)), ("log(2; 8)", F(1, 3)), ("log(8; 4)", F(3, 2)),
     ("log(1 / 8; 2)", F(-3)), ("log(0.001; 10)", F(-3)), ("log2(1024)", F(10)), ("log2(1)", F(0)),
     ("log(1; 7)", F(0))],
)  # fmt: skip
def test_provably_rational_cases_are_exact(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


def _fifty_of(got: Num) -> str:
    ctx = decimal.Context(prec=50)  # the value already has at most 50 significant digits
    quotient = ctx.divide(
        decimal.Decimal(got.value.numerator), decimal.Decimal(got.value.denominator)
    )
    return format(quotient, ".49e")


@pytest.mark.parametrize(
    ("text", "fn", "at"),
    [("sin(1)", "sin", "1"), ("cos(2.5)", "cos", "2.5"), ("tan(1)", "tan", "1"),
     ("asin(0.5)", "asin", "0.5"), ("acos(0.5)", "acos", "0.5"), ("acos(-0.999)", "acos", "-0.999"),
     ("atan(3)", "atan", "3"), ("sinh(1)", "sinh", "1"), ("cosh(1)", "cosh", "1"),
     ("tanh(0.5)", "tanh", "0.5"), ("tanh(300)", "tanh", "300"), ("log(10)", "log", "10"),
     ("log2(10)", "log2", "10"), ("sin(10 ^ 30)", "sin", "1e30"), ("cos(10 ^ -40)", "cos", "1e-40"),
     ("sinh(10 ^ -30)", "sinh", "1e-30"), ("asin(1 - 10 ^ -40)", "asin", None),
     ("log(5; 3)", "log", "5;3"), ("tan(-7.25)", "tan", "-7.25"), ("atan(-10 ^ 40)", "atan", "-1e40"),
     ("acos(-1 + 10 ^ -40)", "acos", "-1+"), ("tanh(-0.001)", "tanh", "-0.001"),
     ("cosh(-150.25)", "cosh", "-150.25"), ("asin(-0.25)", "asin", "-0.25")],
)  # fmt: skip
def test_fifty_digits_against_mpmath(text: str, fn: str, at: str | None) -> None:
    import mpmath

    got = run(text)
    assert got.exact is False
    with mpmath.workdps(200):
        if at is None:
            want = mpmath.asin(mpmath.mpf(1) - mpmath.mpf(10) ** -40)
        elif at == "-1+":
            want = mpmath.acos(mpmath.mpf(-1) + mpmath.mpf(10) ** -40)
        elif fn == "log2":
            want = mpmath.log(mpmath.mpf(at), 2)
        elif ";" in at:
            x, b = at.split(";")
            want = mpmath.log(mpmath.mpf(x), mpmath.mpf(b))
        else:
            want = getattr(mpmath, fn)(mpmath.mpf(at))
        text_want = mpmath.nstr(want, 70, strip_zeros=False)
    assert _fifty_of(got) == format(decimal.Context(prec=50).create_decimal(text_want), ".49e")


@pytest.mark.parametrize(
    ("text", "fn"), [("sin(sqrt(2))", "sin"), ("cos(sqrt(2))", "cos"), ("tan(sqrt(2))", "tan"),
                     ("atan(sqrt(2))", "atan"), ("sinh(sqrt(2))", "sinh")]
)  # fmt: skip
def test_functions_of_an_inexact_argument(text: str, fn: str) -> None:
    import mpmath

    got = run(text)
    assert got.exact is False
    with mpmath.workdps(200):
        want = mpmath.nstr(getattr(mpmath, fn)(mpmath.sqrt(2)), 70, strip_zeros=False)
    assert _fifty_of(got) == format(decimal.Context(prec=50).create_decimal(want), ".49e")


def test_degrees() -> None:
    got = run("sin(30°)")
    assert got == Num(F(1, 2), False)  # 50 digits of 0.5, not provably exact
    assert run("cos(60 deg)") == Num(F(1, 2), False)
    assert run("180° / pi") == Num(F(1), False)


@pytest.mark.parametrize(
    "text", ["asin(2)", "acos(-1.5)", "log(0)", "log(-1; 2)", "log(8; 1)", "log(8; 0)",
             "log(8; -2)", "log2(0)", "tan(pi / 2)", "tan(90°)", "log(-1)", "log2(-4)",
             "asin(1 + 10 ^ -40)"],
)  # fmt: skip
def test_w1_real_domain_errors(text: str) -> None:
    with pytest.raises(MathError):
        run(text)


def test_trig_argument_limit() -> None:
    with pytest.raises(LimitExceeded):
        run("sin(10 ^ 1001)")
    assert run("sin(10 ^ 1000)").exact is False


def test_exact_special_values_at_the_ends() -> None:
    assert run("asin(1)").exact is False and run("acos(-1)").exact is False
    assert run("acos(-1) - pi").value == 0


def test_hyperbolic_size_limits() -> None:
    with pytest.raises(LimitExceeded):
        run("sinh(10 ^ 6)")
    assert run("tanh(10 ^ 6)") == Num(F(1), False)
    assert run("tanh(-10 ^ 6)") == Num(F(-1), False)


def test_every_function_of_the_table_is_implemented() -> None:
    for name in ("sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "log2"):
        assert run(f"{name}(0.3)").exact is False
    assert run("log(0.5; 3)").exact is False


@pytest.mark.parametrize("prec", [3, 200])
def test_new_functions_do_not_depend_on_the_thread_context(prec: int) -> None:
    texts = ["sin(1)", "atan(3)", "sinh(0.05)", "asin(0.5)", "log(5; 3)", "tanh(2)"]
    want = [run(text) for text in texts]
    with decimal.localcontext() as ctx:
        ctx.prec = prec
        ctx.rounding = decimal.ROUND_DOWN
        assert [run(text) for text in texts] == want


def test_calculate_imports_neither_sympy_nor_mpmath() -> None:
    import subprocess
    import sys

    code = (
        "import sys\n"
        "from behemath.run import execute\nfrom behemath.config import Settings\n"
        "for e in ('1+1', 'sin(30°) + 5! + log(8; 2) + atan(1) + sinh(1)'):\n"
        "    assert execute('calculate', {'expression': e}, Settings())[1] == 0\n"
        "assert 'sympy' not in sys.modules and 'mpmath' not in sys.modules\n"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_to_decimal_rounds_once() -> None:
    from behemath.kernel.expr.evaluate import to_decimal

    # cosh(150.25) to 80 digits; its denominator is 2 * 10^14: rounding the numerator to 50 digits
    # first, then dividing, gave ...600 (two roundings); the value rounds to ...601
    value = F(
        decimal.Decimal(
            "89477926252842282171898936066803939933774941359601411851773327447.562465010922145"
        )
    )
    assert str(to_decimal(value)) == "8.9477926252842282171898936066803939933774941359601E+64"


def test_no_name_of_the_table_falls_through() -> None:
    from behemath.kernel.expr import evaluate as ev
    from behemath.kernel.expr.functions import NAMES

    handled = set(ev._Evaluator._EXACT) | set(ev._Evaluator._REAL)
    plain = {"abs", "floor", "ceil", "min", "max", "round", "sqrt", "exp", "ln", "log10"}
    assert NAMES - handled == plain


# -- review round 1: trig arguments near a multiple of π/2, and inexact arguments --------------


def _mp_pi(digits: int) -> str:
    import mpmath

    with mpmath.workdps(digits + 50):
        return mpmath.nstr(mpmath.pi, digits, strip_zeros=False)


def _mp_half_pi(digits: int) -> str:
    import mpmath

    with mpmath.workdps(digits + 50):
        return mpmath.nstr(mpmath.pi / 2, digits, strip_zeros=False)


def _pi_convergent(min_digits: int) -> tuple[int, int]:
    """The first continued-fraction convergent h/k of π with k of at least `min_digits` digits."""
    import mpmath

    with mpmath.workdps(4 * min_digits + 100):
        x = mpmath.pi
        h0, h1, k0, k1 = 0, 1, 1, 0
        while len(str(k1)) < min_digits:
            a = int(mpmath.floor(x))
            h0, h1, k0, k1 = h1, a * h1 + h0, k1, a * k1 + k0
            x = 1 / (x - a)
    return h1, k1


_H, _K = _pi_convergent(151)


@pytest.mark.parametrize(
    ("text", "fn", "at"),
    [(f"sin({_mp_pi(200)})", "sin", _mp_pi(200)), (f"cos({_mp_half_pi(200)})", "cos", _mp_half_pi(200)),
     (f"tan({_mp_half_pi(200)})", "tan", _mp_half_pi(200)), (f"sin({_H} / {_K})", "sin", f"{_H}/{_K}"),
     (f"cos({_H} / (2 * {_K}))", "cos", f"{_H}/{2 * _K}"), (f"tan(-{_mp_pi(150)})", "tan", "-" + _mp_pi(150))],
    ids=["sin-pi200", "cos-halfpi200", "tan-halfpi200", "sin-convergent", "cos-convergent", "tan-pi150"],
)  # fmt: skip
def test_exact_arguments_near_a_multiple_of_half_pi(text: str, fn: str, at: str) -> None:
    import mpmath

    got = run(text)
    assert got.exact is False
    with mpmath.workdps(1500):
        if "/" in at:
            top, bottom = at.split("/")
            x = mpmath.mpf(int(top)) / mpmath.mpf(int(bottom))
        else:
            x = mpmath.mpf(at)
        want = mpmath.nstr(getattr(mpmath, fn)(x), 70, strip_zeros=False)
    assert _fifty_of(got) == format(decimal.Context(prec=50).create_decimal(want), ".49e")


def test_exact_argument_too_close_to_a_multiple_of_half_pi_is_refused() -> None:
    # π to 3000 digits, written as two literals (a literal has at most 2000 digits)
    text = _mp_pi(3000)
    head, tail = text[:1500], text[1500:]
    places = len(head) - 2 + len(tail)
    wide = Limits(max_expression_chars=10_000)
    started = time.monotonic()
    with pytest.raises(LimitExceeded, match="too close to a multiple"):
        run(f"sin({head} + {tail} / 10 ^ {places})", limits=wide)
    assert time.monotonic() - started < budget(2)


@pytest.mark.parametrize(
    "text", ["sin(sqrt(2) * 10 ^ 40)", "sin(sqrt(2) * 10 ^ 60)", "cos(exp(1) * 10 ^ 45)", "sin(pi * 10 ^ 40)",
             "tan(sqrt(2) * 10 ^ 30)"],
)  # fmt: skip
def test_inexact_arguments_known_to_too_few_digits_are_refused(text: str) -> None:
    with pytest.raises(LimitExceeded, match="known to too few digits"):
        run(text)


@pytest.mark.parametrize(
    "text", ["tan(pi / 2 + 10 ^ -40)", "tan(pi / 2 - 10 ^ -20)", "tan(3 * pi / 2)"]
)
def test_tan_too_close_to_a_pole_is_refused(text: str) -> None:
    with pytest.raises(MathError) as caught:
        run(text)
    assert caught.value.hint is not None and "pole" in caught.value.hint


@pytest.mark.parametrize(
    ("text", "value"),
    [("sin(pi)", F(0)), ("cos(pi / 2)", F(0)), ("sin(180°)", F(0)), ("cos(90°)", F(0)),
     ("sin(pi / 6)", F(1, 2)), ("tan(pi / 4)", F(1)), ("cos(pi)", F(-1)), ("sin(-pi)", F(0))],
)  # fmt: skip
def test_inexact_arguments_show_only_the_supported_places(text: str, value: F) -> None:
    assert run(text) == Num(value, False)


def test_inexact_argument_with_fewer_places() -> None:
    import mpmath

    from behemath.kernel.expr.evaluate import square_root

    got = run("sin(sqrt(2) * 10 ^ 20)")  # D = 58 places
    assert got.exact is False
    root = square_root(Num(F(2)), L).value  # the 80-digit value the evaluator multiplies
    with mpmath.workdps(400):
        same = mpmath.sin(mpmath.mpf(root.numerator) / root.denominator * mpmath.mpf(10) ** 20)
        true = mpmath.sin(mpmath.sqrt(2) * mpmath.mpf(10) ** 20)
        mine = mpmath.mpf(got.value.numerator) / got.value.denominator
        assert abs(mine - true) < mpmath.mpf(10) ** -50
        want = mpmath.nstr(same, 70, strip_zeros=False)
    places = decimal.Decimal("1e-50")
    ctx = decimal.Context(prec=100)
    assert ctx.quantize(ctx.create_decimal(want), places) == ctx.quantize(
        ctx.divide(decimal.Decimal(got.value.numerator), decimal.Decimal(got.value.denominator)),
        places,
    )


# -- final review C2: tight size bounds, and a deadline inside the evaluator ----------------------

_GRID_N = [*range(0, 40), 63, 64, 65, 100, 255, 256, 257, 1000, 1023, 1024, 2500, 4096, 6000]


def _grid_k(n: int) -> list[int]:
    picks = {0, 1, 2, 3, n // 100, n // 10, n // 3, n // 2 - 1, n // 2, n // 2 + 1, n - 3, n - 1, n}
    return sorted(k for k in picks if 0 <= k <= n)


def test_size_bounds_are_lower_bounds_and_tight_on_a_grid() -> None:
    for n in _GRID_N:
        true = math.factorial(n).bit_length()
        assert factorial_bits(n) <= true, n
        if true > 2000:
            assert factorial_bits(n) * 100 >= true * 97, n
        for k in _grid_k(n):
            for bound, exact in ((comb_bits, math.comb), (perm_bits, math.perm)):
                true = exact(n, k).bit_length()
                got = bound(n, k)
                assert got <= true, (bound.__name__, n, k, got, true)
                if true > 2000:
                    assert got * 100 >= true * 95, (bound.__name__, n, k, got, true)


@pytest.mark.parametrize(
    ("n", "k"),
    [(2**70, 50), (2**70 + 12345, 2**70 + 12300), (10**30, 3000), (3 * 10**18, 5000),
     (332_000, 166_000), (332_001, 166_000), (10**6, 20_000), (10**7, 13_000)],
)  # fmt: skip
def test_size_bounds_on_large_arguments(n: int, k: int) -> None:
    true = math.comb(n, k).bit_length()
    assert true * 95 <= comb_bits(n, k) * 100 <= true * 100, (comb_bits(n, k), true)
    if k < 30_000:
        true = math.perm(n, k).bit_length()
        assert true * 95 <= perm_bits(n, k) * 100 <= true * 100, (perm_bits(n, k), true)


def test_factorial_bound_on_a_large_argument() -> None:
    true = math.factorial(25_000).bit_length()
    assert true * 99 <= factorial_bits(25_000) * 100 <= true * 100


@pytest.mark.parametrize(
    "text",
    ["comb(660000; 330000)", "comb(400000; 200000)", "comb(350000; 175000)",
     "comb(10 ^ 6; 10 ^ 5)", "perm(60000; 30000)", "perm(40000; 40000)", "27000!",
     "perm(10 ^ 6; 20000)"],
)  # fmt: skip
def test_a_result_over_the_digit_limit_is_refused_before_it_is_computed(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(LimitExceeded, match="too many digits"):
        run(text)
    assert time.monotonic() - started < budget(0.5)


def test_results_that_fit_are_still_computed() -> None:
    assert run("comb(40000; 20000)").value == math.comb(40000, 20000)
    assert run("perm(3000; 2990)").value == math.perm(3000, 2990)
    assert run("5000!").value == math.factorial(5000)


class _Clock:
    """`expired` for the evaluator: true from the `after`-th question on."""

    def __init__(self, after: int) -> None:
        self.after = after
        self.asked = 0

    def __call__(self) -> bool:
        self.asked += 1
        return self.asked > self.after


def _timed(text: str, clock: _Clock) -> Num:
    node = parse_expression(text, "en", L)
    return evaluate(node, text, {}, L, "half_up", None, None, clock)


@pytest.mark.parametrize("text", ["comb(5; 2)", "2 ^ 10", "1 + 2", "5!", "root(8; 3) - sqrt(4)"])
def test_the_evaluator_stops_when_the_time_is_up(text: str) -> None:
    with pytest.raises(LimitExceeded, match="did not finish in time") as caught:
        _timed(text, _Clock(0))
    assert caught.value.hint == (
        "the limit is 10 s; simplify the input or raise BEHEMATH_TIME_LIMIT_S"
    )


def test_the_evaluator_asks_the_clock_at_every_call_and_operation() -> None:
    clock = _Clock(10**9)
    assert _timed("comb(5; 2) - comb(5; 2) + 2 ^ 3", clock) == Num(F(8), True)
    assert clock.asked >= 5  # two calls, a power, two additive steps
    with pytest.raises(LimitExceeded, match="did not finish in time"):
        _timed("comb(5; 2) - comb(5; 2) + 2 ^ 3", _Clock(clock.asked - 1))


def test_without_a_clock_nothing_changes() -> None:
    assert run("comb(5; 2) - comb(5; 2) + 2 ^ 3") == Num(F(8), True)


def test_sum_and_mean_of_huge_fractions_are_refused_at_the_first_oversized_partial_sum() -> None:
    # 20 fractions with coprime 48,000-digit denominators: the sum has a million digits. It was
    # computed in full before the size check (one long step no time limit could interrupt).
    terms = "; ".join(f"1/((3^10000)^10+{i})" for i in range(1, 21))
    for name in ("sum", "mean"):
        started = time.monotonic()
        with pytest.raises(LimitExceeded, match="too many digits"):
            run(f"{name}({terms})")
        assert time.monotonic() - started < budget(0.5)


def test_sum_and_mean_ask_the_clock_between_terms() -> None:
    clock = _Clock(10**9)
    assert _timed("sum(1; 2; 3; 4)", clock) == Num(F(10), True)
    assert clock.asked >= 4
    assert _timed("mean(1; 2; 4)", _Clock(10**9)) == Num(F(7, 3), True)
    clock = _Clock(10**9)
    assert _timed("lcm(4; 6; 10)", clock) == Num(F(60), True)
    assert clock.asked >= 3
