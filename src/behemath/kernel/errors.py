"""The three failures a caller can be told about (spec 8.1)."""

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
