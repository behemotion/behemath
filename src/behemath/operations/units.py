"""Area D3: convert and calculate-units (spec 6 D3)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import Field

from behemath.kernel.units import calculate_units, convert, factor_of, parse_unit
from behemath.operations.common import (
    INEXACT,
    Call,
    CommonArgs,
    Number,
    ValueResult,
    marked,
)


def _with_unit(doc: dict[str, Any], unit: str) -> dict[str, Any]:
    if unit:
        doc["formatted"] = f"{doc['formatted']} {unit}"
    return {**doc, "unit": unit}


class ConvertArgs(CommonArgs):
    value: Number
    from_: str = Field(alias="from", description="a unit such as km, bbl, kWh, °C or t/m3")
    to: str = Field(description="the unit to convert to")
    factors: dict[str, str] = Field(
        default_factory=dict,
        max_length=8,
        description='bridges such as {"density": "0.85 t/m3"} or {"rate": "510 KZT/USD"}',
    )


class ConvertResult(ValueResult):
    unit: str | None = None
    factors_used: list[str] | None = None


def convert_op(args: ConvertArgs, call: Call) -> dict[str, Any]:
    value = call.number(args.value, "value")
    source = parse_unit(args.from_)
    target = parse_unit(args.to)
    factors = [factor_of(name, text, call.locale) for name, text in args.factors.items()]
    result = convert(value, source, target, factors, call.settings.limits, call.trace)
    doc = _with_unit(call.headline(result.value), target.text)
    doc["factors_used"] = result.used
    return doc


def convert_lines(doc: Mapping[str, Any], given: Mapping[str, Any]) -> list[str]:
    """`1 km = 1000 m`; `1 mi ≈ 1.61 km` when the result is not exact."""
    start = f"{given.get('value', '')} {given.get('from', '')}".strip()
    return [f"{start} {'=' if doc['exact'] else INEXACT} {doc['formatted']}"]


class CalculateUnitsArgs(CommonArgs):
    expression: str
    to: str | None = Field(None, description="the unit of the result, of the same dimension")


def calculate_units_lines(doc: Mapping[str, Any]) -> list[str]:
    """The value with its unit, `≈` before it when it is not exact."""
    return [marked(doc)]


class CalculateUnitsResult(ValueResult):
    unit: str | None = None


def calculate_units_op(args: CalculateUnitsArgs, call: Call) -> dict[str, Any]:
    target = None if args.to is None else parse_unit(args.to)
    value, unit = calculate_units(
        args.expression, target, call.locale, call.settings.limits, call.trace
    )
    return _with_unit(call.headline(value), unit)
