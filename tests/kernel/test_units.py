import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from behemath.kernel.unit_table import AMBIGUOUS, UNITS
from behemath.kernel.units import (
    calculate_units,
    convert,
    factor_of,
    lookup,
    parse_unit,
)
from tests.timing import budget

L = Limits()


def cv(
    value: str | int,
    source: str,
    target: str,
    factors: dict[str, str] | None = None,
    trace: Trace | None = None,
) -> Num:
    fs = [factor_of(k, t, "en") for k, t in (factors or {}).items()]
    return convert(Num(F(value)), parse_unit(source), parse_unit(target), fs, L, trace).value


def cu(
    text: str, to: str | None = None, locale: str = "en", trace: Trace | None = None
) -> tuple[F, str]:
    num, unit = calculate_units(text, parse_unit(to) if to else None, locale, L, trace)  # type: ignore[arg-type]
    return num.value, unit


@pytest.mark.parametrize(
    ("name", "factor"),
    [
        ("kg", F(1)),
        ("lb", F("0.45359237")),
        ("t", F(1000)),
        ("ton_short", F("907.18474")),
        ("ton_long", F("1016.0469088")),
        ("in", F("0.0254")),
        ("ft", F("0.3048")),
        ("yd", F("0.9144")),
        ("mi", F("1609.344")),
        ("nmi", F(1852)),
        ("acre", F("4046.8564224")),
        ("ha", F(10_000)),
        ("gal", F("0.003785411784")),
        ("gal_imp", F("0.00454609")),
        ("bbl", F("0.158987294928")),
        ("l", F(1, 1000)),
        ("h", F(3600)),
        ("d", F(86_400)),
        ("kWh", F(3_600_000)),
        ("cal_th", F("4.184")),
        ("cal_IT", F("4.1868")),
        ("hp_metric", F("735.49875")),
        ("hp_mech", F("745.69987158227022")),
        ("bar", F(100_000)),
        ("atm", F(101_325)),
        ("mmHg", F("133.322387415")),
        ("torr", F(101_325, 760)),
        ("psi", F("4.4482216152605") / F("0.00064516")),
        ("GJ", F(10**9)),
        ("hPa", F(100)),
        ("кВт", F(1000)),
        ("мм", F(1, 1000)),
    ],
)
def test_exact_factors_by_definition(name: str, factor: F) -> None:
    assert lookup(name).factor == factor


def test_table_is_consistent() -> None:
    for name, unit in UNITS.items():
        assert unit.factor > 0 and set(unit.prefixes) <= set("TGMkhdcmuµμn"), name
    for name, (options, _) in AMBIGUOUS.items():
        assert name not in UNITS
        for option in options:
            lookup(option)


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (5, "km", "m", F(5000)),
        (1, "mi", "km", F("1.609344")),
        (1, "in", "cm", F("2.54")),
        (1, "bbl", "l", F("158.987294928")),
        (1, "bbl", "gal", F(42)),
        (1, "t", "lb", F(1000) / F("0.45359237")),
        (1, "kWh", "MJ", F("3.6")),
        (1, "Gcal_IT", "GJ", F("4.1868")),
        (1, "atm", "bar", F("1.01325")),
        (1, "acre", "ha", F("0.40468564224")),
        (36, "km/h", "m/s", F(10)),
        (1, "m3", "л", F(1000)),
        (1, "м³", "л", F(1000)),
        (1, "кВт·ч", "МДж", F("3.6")),
        (5, "млн", "тыс", F(5000)),
        (2, "тыс t", "kg", F(2_000_000)),
        (3, "kg", "kg", F(3)),
    ],
)
def test_convert(value: int, source: str, target: str, expected: F) -> None:
    assert cv(value, source, target) == Num(expected)


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (100, "°C", "°F", F(212)),
        (-40, "°F", "°C", F(-40)),
        (0, "°C", "K", F("273.15")),
        (0, "K", "°F", F("-459.67")),
        (20, "℃", "degF", F(68)),
    ],
)
def test_temperature_is_affine(value: int, source: str, target: str, expected: F) -> None:
    assert cv(value, source, target) == Num(expected)


def test_bridges() -> None:
    assert cv(1000, "bbl", "t", {"density": "0.85 t/m3"}) == Num(F("135.1392006888"))
    assert cv(100, "USD", "KZT", {"rate": "510 KZT/USD"}) == Num(F(51_000))
    assert cv(51_000, "KZT", "USD", {"rate": "510 KZT/USD"}) == Num(F(100))
    two = {"density": "0.85 t/m3", "price": "75 USD/t", "unused": "3 m/s"}
    fs = [factor_of(k, t, "en") for k, t in two.items()]
    out = convert(Num(F(1000)), parse_unit("bbl"), parse_unit("USD"), fs, L, None)
    assert out.value == Num(F("10135.44005166")) and out.used == ["density", "price"]


@pytest.mark.parametrize(
    ("source", "target", "factors", "word"),
    [
        ("m3", "t", None, "density"),
        ("USD", "KZT", None, "exchange rate"),
        ("bbl", "USD", {"density": "0.85 t/m3"}, "USD/bbl"),
        ("°C", "m", None, "temperature"),
        ("kg", "m", None, "kg"),
    ],
)
def test_missing_bridge_is_a_math_error_naming_it(
    source: str, target: str, factors: dict[str, str] | None, word: str
) -> None:
    with pytest.raises(MathError) as caught:
        cv(1, source, target, factors)
    assert word in caught.value.message + (caught.value.hint or "")


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Gcal", "Gcal_IT"),
        ("kcal", "kcal_th"),
        ("Гкал", "Gcal_IT"),
        ("ton", "ton_short"),
        ("hp", "hp_metric"),
        ("year", "`d`"),
        ("W/m2·K", "W/m2/K"),
        ("°C/h", "compound"),
        ("xyz", "unknown"),
        ("m^0", "exponent"),
        ("m^13", "exponent"),
        ("t / m3", "blank"),
    ],
)
def test_refused_units(text: str, word: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_unit(text)
    assert word in caught.value.message + (caught.value.hint or "")


def test_ambiguous_bridge_and_bad_factors() -> None:
    with pytest.raises(InvalidInput, match="more than one way"):
        cv(1, "m", "s", {"a": "2 m/s", "b": "4 s/m"})
    for text in ("0 t/m3", "5", "20 °C"):
        with pytest.raises(InvalidInput):
            factor_of("f", text, "en")


def test_convert_trace() -> None:
    trace = Trace()
    cv(100, "°C", "°F", trace=trace)
    assert [(s.op, s.result) for s in trace.steps] == [
        ("add", Num(F("373.15"))),
        ("divide", Num(F("671.67"))),
        ("subtract", Num(F(212))),
    ]
    trace = Trace()
    cv(3, "kg", "kg", trace=trace)
    assert [s.op for s in trace.steps] == ["value"]


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("120 t + 500 kg", F("120.5"), "t"),
        ("500 kg + 120 t", F(120_500), "kg"),
        ("10 km / 2 h", F(5), "km/h"),
        ("2 m × 3 m", F(6), "m2"),
        ("2 m x 3 m", F(6), "m2"),
        ("2 m * 300 cm", F(6), "m2"),
        ("1000 bbl × 0.85 t/m3", F("135.1392006888"), "t"),
        ("100 USD × 510 KZT/USD", F(51_000), "KZT"),
        ("5 kW × 3 h", F(15), "kW·h"),
        ("6 m / 200 cm", F(3), ""),
        ("1 h + 30 min", F("1.5"), "h"),
        ("(2 m)^2", F(4), "m2"),
        ("2 m/s * 10 s", F(20), "m"),
        ("5 тыс t", F(5000), "t"),
        ("300 K - 10 K", F(290), "K"),
        ("20 °C", F(20), "°C"),
        ("-5 kg", F(-5), "kg"),
        ("2 x 3", F(6), ""),
    ],
)
def test_calculate_units(text: str, value: F, unit: str) -> None:
    assert cu(text) == (value, unit)


def test_calculate_units_ru_and_to() -> None:
    assert cu("1,5 т + 500 кг", locale="ru") == (F(2), "т")
    assert cu("2,5 тыс т", "кг", locale="ru") == (F(2_500_000), "кг")
    assert cu("120 t + 500 kg", "kg") == (F(120_500), "kg")
    assert cu("300 K", "°C") == (F("26.85"), "°C")  # a computed K may be a difference: refused
    assert cu("20 °C", "°F") == (F(68), "°F")
    assert cu("5 K") == (F(5), "K")  # kelvin here, not 5 thousand
    assert cu("5 k") == (F(5000), "")


@pytest.mark.parametrize(
    ("text", "error", "word"),
    [
        ("1 t + 1 m", MathError, "cannot add"),
        ("1 kg / 0 m3", MathError, "division by zero"),
        ("20 °C + 5 K", InvalidInput, "K for arithmetic"),
        ("2 ^ 0.5", InvalidInput, "whole number"),
        ("abc + 1", InvalidInput, "stands alone"),
        ("1 Gcal", InvalidInput, "Gcal_IT"),
        ("(1 m", InvalidInput, "never closed"),
        ("", InvalidInput, "missing"),
    ],
)
def test_calculate_units_refusals(text: str, error: type[Exception], word: str) -> None:
    with pytest.raises(error) as caught:
        cu(text)
    assert word in str(caught.value) + (getattr(caught.value, "hint", None) or "")


def test_calculate_units_to_of_another_dimension() -> None:
    with pytest.raises(MathError, match="not length"):
        cu("1 t", "m")


def test_calculate_units_limits() -> None:
    started = time.monotonic()
    for text in ("(2 m)^100000", "1.12345678901234567^9999", "(" * 5000 + "1 m" + ")" * 5000):
        with pytest.raises(LimitExceeded):
            cu(text)
    with pytest.raises(InvalidInput, match="exponent"):
        cu("(1.5 m)^13")
    with pytest.raises(LimitExceeded, match="too long"):
        cu("1 m + " * 400 + "1 m")
    assert time.monotonic() - started < budget(1.0)


def test_calculate_units_trace() -> None:
    trace = Trace()
    cu("120 t + 500 kg", trace=trace)
    assert [(s.op, s.result, s.note) for s in trace.steps] == [
        ("convert", Num(F("0.5")), "kg to t"),
        ("add", Num(F("120.5")), "t"),
    ]
