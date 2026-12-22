"""What every operation shares: the argument base, the call context, the output base."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema

from behemath.config import Settings
from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.numbers import (
    Locale,
    Num,
    Rounding,
    canonical,
    is_terminating,
    localized,
    parse_number,
    render,
    round_places,
)
from behemath.kernel.trace import Trace

_MAX_DECIMAL_EXPONENT = 100_000


def _number_text(raw: object) -> str:
    if isinstance(raw, bool):
        raise ValueError("a number is expected, not a boolean")
    if isinstance(raw, str):
        return raw
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, float | Decimal):
        value = Decimal(repr(raw)) if isinstance(raw, float) else raw
        if not value.is_finite():
            raise ValueError("a finite number is expected")
        if abs(value.adjusted()) > _MAX_DECIMAL_EXPONENT:
            raise ValueError("the number is too large or too small")
        return format(value, "f")
    raise ValueError("a number or a string is expected")


Number = Annotated[
    str,
    BeforeValidator(_number_text),
    WithJsonSchema({"anyOf": [{"type": "number"}, {"type": "string"}]}),
]


def _no_bool(raw: object) -> object:
    if isinstance(raw, bool):
        raise ValueError("an integer is expected, not a boolean")
    return raw


Int = Annotated[int, BeforeValidator(_no_bool)]


class CommonArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    steps: bool = False
    locale: Literal["ru", "kk", "az", "en"] | None = None
    places: Int | None = Field(None, ge=0, le=1000)
    rounding: Literal["half_up", "half_even"] = "half_up"
    numbers: Literal["string", "json"] = "string"


def _double(value: int | str) -> float:
    """`value` as a finite double, or the data error that tells the caller to ask for strings."""
    try:
        result = float(value)
    except OverflowError:
        result = math.inf
    if not math.isfinite(result):
        raise LimitExceeded(
            "the value does not fit a JSON number",
            hint='use numbers: "string" (the default) to get every digit',
        )
    return result


class Runner(Protocol):
    """Runs one symbolic operation in the worker process and returns its plain-data reply."""

    def call(
        self,
        op: str,
        args: Mapping[str, Any],
        locale: str,
        steps: bool,
        deadline: float | None = None,
    ) -> dict[str, Any]: ...


@dataclass
class Call:
    """The per-call context: settings, presentation choices and the optional trace."""

    settings: Settings
    locale: Locale
    places: int | None
    rounding: Rounding
    numbers: Literal["string", "json"]
    trace: Trace | None
    runner: Runner | None = None
    # when the call must be answered (time.monotonic()); set when `execute` receives it
    deadline: float | None = None

    def expired(self) -> bool:
        """Whether the call's time is up: what an in-process evaluation asks as it goes."""
        return self.deadline is not None and time.monotonic() >= self.deadline

    def number(self, text: str, name: str) -> Num:
        try:
            return parse_number(text, self.locale)
        except InvalidInput as exc:
            raise InvalidInput(f"`{name}`: {exc.message}", hint=exc.hint) from None

    def percent(self, text: str, name: str) -> Num:
        """An argument that is already in percent: `12` and `12%` both mean 12 %. The number is
        read first and scaled after, so `12%%` stays a refusal."""
        num = self.number(text, name)
        return Num(num.value * 100, num.exact) if text.rstrip().endswith("%") else num

    def out(self, text: str) -> str | int | float:
        if self.numbers == "string":
            return text
        if "." not in text:
            number = int(text)
            _double(number)
            return number
        return _double(text)

    def lossless(self, text: str) -> bool:
        """Whether `out(text)` carries the value exactly."""
        if self.numbers == "string":
            return True
        if "." not in text:
            number = int(text)
            return int(_double(number)) == number
        return Fraction(_double(text)) == Fraction(text)

    def headline(self, num: Num, default_places: int = 6) -> dict[str, Any]:
        shown = render(num, self.locale, self.places, self.rounding, default_places)
        value = self.out(shown.value)
        exact = shown.exact and self.lossless(shown.value)
        return {"value": value, "exact": exact, "formatted": shown.formatted}

    def cell(self, num: Num, default_places: int = 4) -> str | int | float:
        shown = render(num, self.locale, self.places, self.rounding, default_places)
        return self.out(shown.value)

    def step(self, num: Num | str) -> str | int | float:
        """A trace number as text: whole when exact and terminating, else rounded."""
        if isinstance(num, str):
            return num
        if num.exact and is_terminating(num.value):
            return self.out(canonical(num.value))
        places = max(self.places or 0, 6)
        return self.out(canonical(round_places(num.value, places, self.rounding)))

    def written(self, value: Fraction) -> str:
        return localized(canonical(value), self.locale)


def with_notes(doc: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """`doc` with the readings its value depends on in `note` (the symbolic verbs' key)."""
    if notes:
        doc["note"] = "; ".join(notes)
    return doc


INEXACT = "≈"


def marked(headline: Mapping[str, Any], text: str | None = None) -> str:
    """A value for human mode: `≈ ` before it when it is not exact, the one mark every verb
    uses."""
    shown = str(headline["formatted"]) if text is None else text
    return shown if headline.get("exact", True) else f"{INEXACT} {shown}"


class ErrorInfo(BaseModel):
    code: str
    message: str
    hint: str | None = None


class StepOut(BaseModel):
    n: int
    op: str
    inputs: list[str | int | float]
    result: str | int | float
    note: str | None = None


class Result(BaseModel):
    ok: bool
    error: ErrorInfo | None = None
    steps: list[StepOut] | None = None
    steps_truncated: bool | None = None


class Headline(BaseModel):
    value: str | int | float
    exact: bool
    formatted: str


class ValueResult(Result):
    value: str | int | float | None = None
    exact: bool | None = None
    formatted: str | None = None
    note: str | None = None
