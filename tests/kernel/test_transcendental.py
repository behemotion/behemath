"""The decimal series against mpmath (a test-only oracle) to 50 significant digits."""

import decimal
from decimal import Context, Decimal

import mpmath
import pytest

from behemath.kernel.expr import transcendental as t

PREC = 80
ARGS = ["0.5", "1", "-1", "2", "3.14159", "0.7853981633974483", "1.5707963267948966", "10",
        "-123.456", "1e-10", "1e-40", "12345678901234567890.5", "1e30", "0.001", "6.283185307179586"]  # fmt: skip


def fifty(value: object) -> str:
    """50 significant digits of `value` (a Decimal, or the text of a number), rounded once."""
    return format(Context(prec=50).create_decimal(str(value)), ".49e")


def oracle(fn: str, text: str) -> str:
    """`fn(text)` by mpmath with far more digits than compared (70 significant digits shown)."""
    with mpmath.workdps(1200):
        return str(mpmath.nstr(getattr(mpmath, fn)(mpmath.mpf(text)), 70, strip_zeros=False))


def arg(text: str) -> Decimal:
    return Decimal(text)  # exact construction; no context rounding


def test_pi() -> None:
    with mpmath.workdps(1100):
        assert str(t.pi(1000)) == mpmath.nstr(mpmath.pi, 1000, strip_zeros=False)
    assert t.pi(50) is t.pi(50)  # cached


@pytest.mark.parametrize("text", ARGS)
def test_sin_cos(text: str) -> None:
    s, c = t.sin_cos(arg(text), PREC)
    assert fifty(s) == fifty(oracle("sin", text))
    assert fifty(c) == fifty(oracle("cos", text))


@pytest.mark.parametrize("text", [*ARGS, "0.05", "0.0499", "1e100", "-1e-100", "0.99", "1.01"])
def test_atan(text: str) -> None:
    assert fifty(t.atan(arg(text), PREC)) == fifty(oracle("atan", text))


@pytest.mark.parametrize(
    "text", ["0.5", "1", "-1", "0.1", "0.0999", "1e-30", "20", "-150.25", "0.001"]
)
def test_sinh_cosh(text: str) -> None:
    s, c = t.sinh_cosh(arg(text), PREC)
    assert fifty(s) == fifty(oracle("sinh", text))
    assert fifty(c) == fifty(oracle("cosh", text))


def test_results_carry_prec_digits() -> None:
    s, c = t.sin_cos(Decimal(1), PREC)
    assert len(s.as_tuple().digits) == PREC and len(c.as_tuple().digits) == PREC
    assert len(t.atan(Decimal(3), PREC).as_tuple().digits) == PREC


def test_zero() -> None:
    assert t.sin_cos(Decimal(0), PREC) == (Decimal(0), Decimal(1))
    assert t.atan(Decimal(0), PREC) == Decimal(0)
    assert t.sinh_cosh(Decimal(0), PREC) == (Decimal(0), Decimal(1))


@pytest.mark.parametrize("prec", [1, 5, 200])
def test_no_dependence_on_the_thread_context(prec: int) -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = prec
        ctx.rounding = decimal.ROUND_FLOOR
        s, c = t.sin_cos(Decimal("123.456"), PREC)
        a = t.atan(Decimal("3.5"), PREC)
        sh, ch = t.sinh_cosh(Decimal("0.03"), PREC)
        big_sh, _ = t.sinh_cosh(Decimal("2.5"), PREC)
    assert fifty(s) == fifty(oracle("sin", "123.456"))
    assert fifty(c) == fifty(oracle("cos", "123.456"))
    assert fifty(a) == fifty(oracle("atan", "3.5"))
    assert fifty(sh) == fifty(oracle("sinh", "0.03"))
    assert fifty(ch) == fifty(oracle("cosh", "0.03"))
    assert fifty(big_sh) == fifty(oracle("sinh", "2.5"))


NEAR_POLES = [
    # π and π/2 to 101 digits: the reduction cancels about 100 leading digits
    "3.1415926535897932384626433832795028841971693993751058209749445923078164062862089986280348253421170680",
    "1.5707963267948966192313216916397514420985846996875529104874722961539082031431044993140174126710585340",
    "1e1000",
    "-7e999",
    "710", "355",  # 355/113 is close to π: 355 is close to a multiple of π
]  # fmt: skip


@pytest.mark.parametrize("text", NEAR_POLES)
def test_sin_cos_where_the_reduction_cancels(text: str) -> None:
    s, c = t.sin_cos(arg(text), PREC)
    with mpmath.workdps(2500):
        x = mpmath.mpf(text)
        want_s = mpmath.nstr(mpmath.sin(x), 70, strip_zeros=False)
        want_c = mpmath.nstr(mpmath.cos(x), 70, strip_zeros=False)
    assert fifty(s) == fifty(want_s)
    assert fifty(c) == fifty(want_c)


def _pi_text(digits: int) -> str:
    with mpmath.workdps(digits + 50):
        return mpmath.nstr(mpmath.pi, digits, strip_zeros=False)


def _near_multiple_of_pi(integer_digits: int, digits: int) -> str:
    """N·π to `digits` significant digits, with N ≈ 10^integer_digits / π (invented N)."""
    with mpmath.workdps(digits + integer_digits + 100):
        n = mpmath.nint(mpmath.mpf(10) ** integer_digits / mpmath.pi)
        return mpmath.nstr(n * mpmath.pi, digits, strip_zeros=False)


@pytest.mark.parametrize(
    "text",
    [_pi_text(400), _near_multiple_of_pi(999, 2100), _pi_text(2400)],
    ids=["pi400", "near999", "pi2400"],
)
def test_sin_cos_resolve_deep_cancellation(text: str) -> None:
    """Found by review: four widenings were not enough; the kernel returned an unchecked r."""
    s, c = t.sin_cos(arg(text), PREC)
    with mpmath.workdps(len(text) + 300):
        x = mpmath.mpf(text)
        want_s = mpmath.nstr(mpmath.sin(x), 70, strip_zeros=False)
        want_c = mpmath.nstr(mpmath.cos(x), 70, strip_zeros=False)
    assert fifty(s) == fifty(want_s)
    assert fifty(c) == fifty(want_c)


def test_sin_cos_give_up_rather_than_return_an_unresolved_value() -> None:
    # π to 3000 digits is within 10^-3000 of π: more cancellation than the kernel resolves
    assert t.MAX_CANCELLED < 3000
    with pytest.raises(t.TooClose):
        t.sin_cos(arg(_pi_text(3000)), PREC)
    assert t.cancellation(arg(_pi_text(400))) in range(398, 402)
    assert t.cancellation(Decimal("0.5")) == 0 and t.cancellation(Decimal("1e-40")) == 0
