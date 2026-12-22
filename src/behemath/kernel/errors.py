"""The failures a caller can be told about (spec 8.1)."""

from __future__ import annotations

from typing import ClassVar


class BehemathError(Exception):
    code: ClassVar[str] = "internal"
    exit_code: ClassVar[int] = 1

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class InvalidInput(BehemathError):
    code = "invalid_input"
    exit_code = 11


class MathError(BehemathError):
    code = "math_error"
    exit_code = 12


class LimitExceeded(BehemathError):
    code = "limit_exceeded"
    exit_code = 13


class Busy(BehemathError):
    """Every worker was taken: retry the same call. Not a `LimitExceeded`, whose remedy is a
    simpler input."""

    code = "busy"
    exit_code = 14


def out_of_time(time_limit_s: float) -> LimitExceeded:
    """The error of a calculation stopped at the call's time limit."""
    return LimitExceeded(
        "the calculation did not finish in time",
        hint=f"the limit is {time_limit_s:g} s; simplify the input or raise BEHEMATH_TIME_LIMIT_S",
    )
