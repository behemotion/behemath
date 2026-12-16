"""Owner decision A: odd roots of negative numbers are real wherever arithmetic is evaluated,
with the same note the symbolic verbs give."""

from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

import mpmath  # type: ignore[import-untyped]
import pytest

from behemath.cli import app
from behemath.config import Settings
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.run import execute
from behemath.supervisor import Supervisor

S = Settings()
NOTE = "odd roots of negative numbers are taken as real"


def run(name: str, **args: Any) -> tuple[dict[str, Any], int]:
    return execute(name, args, S)


def ok(name: str, **args: Any) -> dict[str, Any]:
    doc, code = run(name, **args)
    assert code == 0, doc
    return doc


@pytest.mark.parametrize(
    ("text", "value", "exact"),
    [
        ("(-8)^(1/3)", "-2", True),
        ("(-8)^(2/3)", "4", True),
        ("(-8)^(-1/3)", "-0.5", True),
        ("(-32)^(3/5)", "-8", True),
        ("(-8)^0.2", "-1.515717", False),
        ("(-0.125)^(1/3)", "-0.5", True),
        ("((-8)^(1/3))^3", "-8", True),
        ("(-8)^(1/3) + 8^(1/3)", "0", True),
        ("(-27)^(1/3) * 2", "-6", True),
        ("(-2)^(1/3)", "-1.259921", False),
    ],
)
def test_calculate_reads_odd_roots_as_real(text: str, value: str, exact: bool) -> None:
    doc = ok("calculate", expression=text)
    assert (doc["value"], doc["exact"], doc["note"]) == (value, exact, NOTE)


def test_inexact_odd_root_has_fifty_digits() -> None:
    doc = ok("calculate", expression="(-2)^(1/3)", places=49)
    assert doc["value"] == "-1.2599210498948731647672106072782283505702514647015"
    assert doc["exact"] is False


def test_precedence_minus_is_not_the_odd_root_rule() -> None:
    doc = ok("calculate", expression="-8^(1/3)")
    assert (doc["value"], doc["exact"]) == ("-2", True)
    assert "note" not in doc


def test_positive_bases_carry_no_note() -> None:
    assert "note" not in ok("calculate", expression="8^(1/3)")
    assert "note" not in ok("calculate", expression="(-8)^2")


@pytest.mark.parametrize("text", ["(-8)^(1/2)", "(-8)^0.5", "(-8)^(3/4)", "sqrt(-4)"])
def test_even_roots_of_negatives_are_not_real(text: str) -> None:
    doc, code = run("calculate", expression=text)
    assert code == 12 and doc["error"]["code"] == "math_error"
    assert "not real" in doc["error"]["message"] or "not a real number" in doc["error"]["message"]
    if "sqrt" not in text:
        assert doc["error"]["message"] == "the result is not a real number"
        assert "even root of a negative number" in doc["error"]["hint"]


@pytest.mark.parametrize("text", ["(-8)^(sqrt(2))", "(-8)^(1/3 + pi - pi)", "(-8)^(ln(2))"])
def test_inexact_exponents_have_no_real_value(text: str) -> None:
    doc, code = run("calculate", expression=text)
    assert code == 12
    assert doc["error"]["message"] == "the result is not a real number"
    assert "principal" not in doc["error"]["hint"]


def test_old_refusal_is_gone() -> None:
    doc, _ = run("calculate", expression="(-8)^(1/3)")
    assert "principal values" not in str(doc)


def test_steps_carry_the_note() -> None:
    doc = ok("calculate", expression="(-8)^(1/3) + 1", steps=True)
    assert doc["value"] == "-1"
    power = [s for s in doc["steps"] if s["op"] == "power"]
    assert power and power[0]["note"] == NOTE
    assert power[0]["result"] == "-2"


def test_human_mode_prints_the_note(capsys: pytest.CaptureFixture[str]) -> None:
    assert app.main(["calculate", "--expression", "(-8)^(1/3)"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "-2"
    assert f"note: {NOTE}" in out


def test_verify_uses_the_same_reading() -> None:
    doc = ok("verify", expression="(-8)^(1/3)", claimed="-2")
    assert doc["right"] is True and doc["note"] == NOTE
    doc = ok("verify", expression="x^(1/3)", claimed="-2", vars={"x": -8})
    assert doc["right"] is True and doc["note"] == NOTE
    doc, code = run("verify", expression="(-8)^(1/3)", claimed="2")
    assert code == 10 and doc["right"] is False


def test_vars_negative_base() -> None:
    doc = ok("calculate", expression="x^(1/3)", vars={"x": "-27"})
    assert (doc["value"], doc["note"]) == ("-3", NOTE)


# --- cross-check: calculate = substitute = an independent computation ------------------------

_BASES = ["-8", "-27", "-2", "-0.125", "-1000", "-3", "-0.5", "-64", "-7", "-243"]
_EXPONENTS = ["1/3", "2/3", "-1/3", "1/5", "3/5", "-2/5", "1/2", "4/7"]
PAIRS = [(b, e) for b in _BASES for e in _EXPONENTS[:6]] + [
    ("-8", "1/2"),
    ("-16", "3/4"),
    ("-2", "4/7"),
    ("-128", "4/7"),
    ("8", "1/3"),
    ("2", "1/3"),
]


def _independent(base: str, exponent: str) -> tuple[Decimal | None, bool]:
    """The real value at 60 digits with `fractions`/`mpmath`, and whether it is rational."""
    b, e = Fraction(base), Fraction(exponent)
    p, q = e.numerator, e.denominator
    if b < 0 and q % 2 == 0:
        return None, False
    sign = -1 if b < 0 and p % 2 else 1
    m = abs(b)
    # exact when both parts of m are perfect q-th powers
    top = round(m.numerator ** (1 / q))
    bottom = round(m.denominator ** (1 / q))
    exact = any(
        (t**q == m.numerator and d**q == m.denominator)
        for t in (top - 1, top, top + 1)
        for d in (bottom - 1, bottom, bottom + 1)
        if t >= 0 and d > 0
    )
    with mpmath.workdps(70):
        value = mpmath.mpf(m.numerator) / m.denominator
        root = mpmath.power(value, mpmath.mpf(p) / q) * sign
        text = mpmath.nstr(root, 60, strip_zeros=False, min_fixed=-100, max_fixed=100)
    return Decimal(text), exact


@pytest.fixture(scope="module")
def runner():  # type: ignore[no-untyped-def]
    with Supervisor(S.limits) as supervisor:
        yield supervisor


def test_cross_check_has_sixty_pairs() -> None:
    assert len(PAIRS) >= 60


@pytest.mark.parametrize(("base", "exponent"), PAIRS)
def test_calculate_equals_substitute_and_mpmath(
    runner: Supervisor, base: str, exponent: str
) -> None:
    calc, ccode = execute(
        "calculate", {"expression": f"x^({exponent})", "vars": {"x": base}, "places": 30}, S
    )
    sub, scode = execute(
        "substitute",
        {"expression": f"x^({exponent})", "values": {"x": base}, "places": 30},
        S,
        runner,
    )
    expected, rational = _independent(base, exponent)
    if expected is None:
        assert ccode == scode == 12
        assert (
            calc["error"]["message"] == sub["error"]["message"] == "the result is not a real number"
        )
        return
    assert ccode == scode == 0, (calc, sub)
    assert calc["value"] == sub["value"]
    assert calc["exact"] == sub["exact"]
    assert calc.get("note") == sub.get("note")
    assert calc.get("note") == (NOTE if base.startswith("-") else None)
    with localcontext() as ctx:
        ctx.prec = 60
        assert abs(Decimal(calc["value"]) - expected) <= Decimal("0.5e-30")
    text = f"({base})^({exponent})"
    num = evaluate(parse_expression(text, "en", S.limits), text, {}, S.limits)
    assert num.exact is rational  # perfect odd powers are exact, the others are not
    assert abs(num.value - Fraction(expected)) < Fraction(1, 10**45) * max(1, abs(num.value))


def test_check_reads_odd_roots_as_real_with_the_note() -> None:
    doc = ok("check", text="(-8) ^ (1/3) = -2", locale="ru")
    item = doc["calculations"][0]
    assert item["right"] is True and item["note"] == NOTE
    assert "note" not in ok("check", text="8 ^ (1/3) = 2", locale="ru")["calculations"][0]
