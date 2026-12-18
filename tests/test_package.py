from importlib.metadata import version

import pytest

import behemath
from behemath.kernel.errors import BehemathError, InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits


def test_version_comes_from_metadata() -> None:
    assert behemath.__version__ == version("behemath") == "0.1.4"


@pytest.mark.parametrize(
    ("cls", "code", "exit_code"),
    [
        (InvalidInput, "invalid_input", 11),
        (MathError, "math_error", 12),
        (LimitExceeded, "limit_exceeded", 13),
    ],
)
def test_domain_errors(cls: type[BehemathError], code: str, exit_code: int) -> None:
    err = cls("division by zero", hint="the divisor is 0")
    assert (err.code, err.exit_code, err.message, err.hint) == (
        code,
        exit_code,
        "division by zero",
        "the divisor is 0",
    )
    assert str(err) == "division by zero"
    assert cls("x").hint is None


def test_limit_defaults() -> None:
    limits = Limits()
    assert (limits.max_expression_chars, limits.max_exponent, limits.max_digits) == (
        2000,
        10_000,
        100_000,
    )
    assert (limits.max_rows, limits.max_input_bytes, limits.time_limit_s) == (
        50_000,
        10_000_000,
        10.0,
    )
    assert (limits.max_text_chars, limits.worker_memory_mb, limits.max_depth) == (
        200_000,
        1024,
        200,
    )
