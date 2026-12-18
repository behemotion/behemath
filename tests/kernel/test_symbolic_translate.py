import time

import pytest
import sympy as sp

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.kernel.symbolic import printer
from behemath.kernel.symbolic.translate import Symbols, equation, expression
from tests.timing import budget

L = Limits()


def tr(text: str, locale: str = "en", **kw: bool) -> sp.Expr:
    return expression(text, locale, Symbols(**kw), L)  # type: ignore[arg-type]


def rt(text: str) -> str:
    """Parse, translate and print."""
    return printer.text(tr(text))


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("2x + 3x", "5*x"),
        ("0.1x + 0.2x", "3*x/10"),
        ("x / 2", "x/2"),
        ("x^2 - 5x + 6", "x^2 - 5*x + 6"),
        ("2(x + 1)", "2*x + 2"),
        ("x * y", "x*y"),
        ("x × y · 2", "2*x*y"),
        ("sqrt(x + 1)", "sqrt(x + 1)"),
        ("x^(1/2)", "sqrt(x)"),
        ("x^-2", "x^(-2)"),
        ("abs(x - 2)", "abs(x - 2)"),
        ("ln(x)", "ln(x)"),
        ("log(x)", "ln(x)"),
        ("log10(x)", "ln(x)/ln(10)"),
        ("log(x; 2)", "ln(x)/ln(2)"),
        ("e^(2x)", "exp(2*x)"),
        ("exp(x)", "exp(x)"),
        ("sin(x)^2 + cos(x)", "sin(x)^2 + cos(x)"),
        ("pi * r^2", "pi*r^2"),
        ("ceil(x) + floor(x)", "ceil(x) + floor(x)"),
        ("min(x, 3)", "min(3, x)"),
        ("1,5x", "3*x/2"),
        ("speed * time", "speed*time"),
    ],
)
def test_translate_and_print(text: str, out: str) -> None:
    locale = "ru" if "," in text and "(" not in text else "en"
    assert printer.text(tr(text, locale)) == out


def test_decimals_are_rationals_never_floats() -> None:
    expr = tr("0.1 + 0.2 * x")
    assert not expr.atoms(sp.Float)
    assert expr == sp.Rational(1, 10) + sp.Rational(1, 5) * sp.Symbol("x", real=True)


def test_x_is_a_symbol_and_k_is_not_a_scale_word() -> None:
    assert rt("3 * x * 4") == "12*x"
    assert rt("5k") == "5*k"


def test_symbols_are_shared_and_real() -> None:
    symbols = Symbols()
    a = expression("x + y", "en", symbols, L)
    b = expression("x - y", "en", symbols, L)
    assert sp.simplify(a + b) == 2 * symbols.get("x")
    assert symbols.names() == ["x", "y"]
    assert symbols.get("x").is_real is True
    assert Symbols(complex_domain=True).get("z").is_real is None


def test_imaginary_unit_only_in_the_complex_domain() -> None:
    assert tr("i^2", complex_domain=True) == -1
    assert printer.text(tr("i^2")) == "i^2"  # a plain symbol in the real domain
    assert printer.text(tr("2 + 3i", complex_domain=True)) == "2 + 3*i"


def test_equation_is_left_minus_right() -> None:
    symbols = Symbols()
    assert equation("2x + 1 = 7", "en", symbols, L) == 2 * symbols.get("x") - 6


@pytest.mark.parametrize(
    "text",
    [
        "2x + 3x",
        "x^2/3 - x/2",
        "sqrt(x + 1)/y",
        "exp(2*x)*ln(x)",
        "abs(x - 2)",
        "x^(3/2)",
        "-x - 1",
        "sin(2*x)/2",
        "min(3, x)",
        "pi*r^2",
        "1/x",
        "e",
        "inf",
        # round-trip additions
        "-3/4*x",
        "(x^2)^3",
        "x^(y^2)",
        "x^(-1/2)",
        "-inf",
        "max(x, 2, y)",
        "ceil(x/3) - floor(x)",
        "atan(x)*cosh(x)/tanh(y)",
        "ln(x)/ln(2)",
        "exp(-x^2)",
        "abs(sin(x)) + cos(x)^2",
        "(-2)^x",
        "1/(x + 1)^2",
    ],
)
def test_printed_text_parses_back_to_the_same_expression(text: str) -> None:
    symbols = Symbols()
    first = expression(text, "en", symbols, L)
    assert expression(printer.text(first), "en", symbols, L) == first
    assert printer.outside_grammar(first) == []


def test_latex() -> None:
    assert printer.latex(tr("x^2/3 - x/2")) == r"\frac{x^{2}}{3} - \frac{x}{2}"
    assert printer.latex(tr("sqrt(2)/2")) == r"\frac{\sqrt{2}}{2}"


def test_outside_grammar() -> None:
    x = sp.Symbol("x", real=True)
    assert printer.outside_grammar(sp.erf(x)) == ["erf"]
    assert "CRootOf" in printer.outside_grammar(sp.CRootOf(x**5 - x - 1, 0))


def test_number_carriers() -> None:
    assert printer.number(tr("3/2")) == {"num": "3", "den": "2"}
    assert printer.number(tr("-4")) == {"num": "-4", "den": "1"}
    approx = printer.number(tr("sqrt(2)"))
    assert approx is not None
    assert approx["approx"].startswith("1.41421356237309504880168872420969807856967187537")
    assert "e" not in approx["approx"].lower()
    assert printer.number(tr("x + 1")) is None
    assert printer.number(sp.I) is None
    assert printer.number(sp.oo) is None
    tiny = printer.number(tr("exp(-40)"))
    assert tiny is not None
    assert tiny["approx"].startswith("0.0000000000000000042483542552915889953")


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("round(x)", InvalidInput),
        ("foo(x)", InvalidInput),
        ("sqrt(x; 2)", InvalidInput),
        ("sin + 1", InvalidInput),
        ("2 x y", InvalidInput),
        ("1 / 0", MathError),
        ("x / (2 - 2)", MathError),
        ("9 ^ 9 ^ 9", LimitExceeded),
        ("x ^ 100000", LimitExceeded),
        ("2 ^ -100000", LimitExceeded),
    ],
)
def test_refusals(text: str, error: type[Exception]) -> None:
    with pytest.raises(error) as caught:
        tr(text)
    assert caught.value.hint  # type: ignore[attr-defined]


def test_moderate_powers_are_fine() -> None:
    assert tr("9 ^ 9") == 387420489
    assert printer.text(tr("x ^ 10000")) == "x^10000"


@pytest.mark.parametrize(
    "text",
    [
        "2^(99999999/2)",
        "2^(100000000.5)",
        "(2^100)^(10^6/3)",
        "7^(1000000001/3)",
        "2^(-99999999/2)",
        "x^(99999999/2)",
    ],
)
def test_non_integer_exponents_are_guarded_quickly(text: str) -> None:
    started = time.perf_counter()
    with pytest.raises(LimitExceeded):
        tr(text)
    assert time.perf_counter() - started < budget(0.2)


def test_fractional_powers_still_work() -> None:
    assert rt("2^(1/2)") == "sqrt(2)"
    assert rt("8^(2/3)") == "4"
    assert rt("x^(3/2)") == "x^(3/2)"
    assert tr("2^(9999/2)") == sp.Integer(2) ** sp.Rational(9999, 2)


@pytest.mark.parametrize("value", [sp.exp(sp.exp(30)), sp.exp(10**9), -sp.exp(-sp.exp(30))])
def test_number_refuses_out_of_range_magnitudes(value: sp.Expr) -> None:
    assert printer.number(value) is None


def test_number_large_and_small_within_range() -> None:
    big = printer.number(sp.exp(2000))
    assert big is not None
    digits = big["approx"]
    assert "e" not in digits.lower()
    assert (
        digits.startswith("38811801942843685764823220753718514670913826697043")
        and len(digits.rstrip("0").replace(".", "")) <= 50
    )
    small = printer.number(sp.exp(-2000))
    assert small is not None
    assert small["approx"].startswith("0.000")
    assert small["approx"].lstrip("0.").startswith("2576")
    assert printer.number(sp.Integer(10) ** 5000) == {"num": str(10**5000), "den": "1"}


@pytest.mark.parametrize(
    ("text", "want"),
    [("5!", "120"), ("factorial(4)", "24"), ("gcd(12; 18)", "6"), ("lcm(4; 6)", "12"),
     ("comb(5; 2)", "10"), ("perm(5; 2)", "20"), ("mod(-7; 3)", "2"), ("mod(7; -3)", "-2"),
     ("mod(7.5; -2)", "-1/2"),
     ("trunc(-5/2)", "-2"), ("trunc(5/2)", "2"), ("sign(-3)", "-1"), ("sum(1; 2; 3)", "6"),
     ("mean(1; 2; 6)", "3"), ("root(27; 3)", "3"), ("root(-8; 3)", "-2"), ("log2(8)", "3"),
     ("log(8; 2)", "3"), ("sin(30°)", "1/2"), ("cos(pi/3)", "1/2")],
)  # fmt: skip
def test_w1_functions_at_numbers(text: str, want: str) -> None:
    assert printer.text(tr(text)) == want


@pytest.mark.parametrize(
    "text",
    ["factorial(n)", "n!", "comb(n, k)", "perm(n, k)", "mod(x, 3)", "sign(x)", "x!/(x - 1)!"],
)
def test_w1_symbolic_forms_print_in_the_input_grammar(text: str) -> None:
    expr = tr(text)
    written = printer.text(expr)
    assert printer.outside_grammar(expr) == []
    assert tr(written) == expr  # the printed text parses back to the same object


def test_sum_and_mean_are_plain_arithmetic() -> None:
    assert printer.text(tr("sum(x; y; 1)")) == "x + y + 1"
    assert printer.text(tr("mean(x; y)")) == "x/2 + y/2"
    assert printer.text(tr("root(x; 3)")) == "x^(1/3)"
    assert printer.text(tr("log2(x)")) == "ln(x)/ln(2)"


def test_a_new_name_is_a_symbol_unless_called() -> None:
    assert printer.text(tr("sum + mean")) == "mean + sum"
    assert printer.text(tr("2*gcd + root")) == "2*gcd + root"
    for old in ("sin", "log", "sqrt", "max"):
        with pytest.raises(InvalidInput, match="is a function"):
            tr(f"{old} + 1")


@pytest.mark.parametrize("text", ["gcd(x; 6)", "lcm(2; y)", "gcd(1/2; 3)", "factorial(-1)", "(-2)!",
                                  "comb(-1; 2)", "mod(5; 0)", "root(x; 0)", "root(x; y)", "round(x)"])  # fmt: skip
def test_w1_symbolic_refusals(text: str) -> None:
    with pytest.raises((InvalidInput, MathError)):
        tr(text)
