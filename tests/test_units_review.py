"""Review round 1 (units): absolute zero, bounded unit strings, spellings, grammar gaps."""

import json
from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.units import parse_unit
from behemath.run import execute

S = Settings()
DIMS = {
    "length": (("length", 1),),
    "time": (("time", 1),),
    "mass": (("mass", 1),),
    "volume": (("length", 3),),
}


def run(name: str, **args: Any) -> tuple[dict[str, Any], int]:
    return execute(name, args, S)


def ok(name: str, **args: Any) -> dict[str, Any]:
    doc, code = run(name, **args)
    assert code == 0, doc
    return doc


def fail(name: str, **args: Any) -> tuple[str, int, dict[str, Any]]:
    doc, code = run(name, **args)
    assert doc["ok"] is False, doc
    return doc["error"]["code"], code, doc["error"]


# --- absolute zero -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "source", "target"),
    [(-300, "°C", "K"), (-500, "°F", "K"), (-1, "K", "°C"), ("-273.16", "°C", "°F")],
)
def test_below_absolute_zero_is_refused(value: Any, source: str, target: str) -> None:
    code, exit_code, error = fail("convert", value=value, **{"from": source, "to": target})
    assert (code, exit_code) == ("math_error", 12)
    assert error["message"] == "the temperature is below absolute zero"
    assert error["hint"]


@pytest.mark.parametrize(
    ("value", "source", "target", "result"),
    [("-273.15", "°C", "K", "0"), ("-459.67", "°F", "K", "0"), (0, "K", "°C", "-273.15")],
)
def test_absolute_zero_itself_converts(value: Any, source: str, target: str, result: str) -> None:
    assert ok("convert", value=value, **{"from": source, "to": target})["value"] == result


def test_temperature_arithmetic_may_go_negative_but_not_into_celsius() -> None:
    assert ok("calculate-units", expression="10 K - 20 K")["value"] == "-10"
    for target in ("°C", "°F"):
        code, exit_code, error = fail("calculate-units", expression="10 K - 20 K", to=target)
        assert (code, exit_code) == ("invalid_input", 11)
        assert "may be a difference" in error["message"] and "`convert`" in error["message"]
    code, _, _ = fail("calculate-units", expression="300 K - 10 K", to="°C")
    assert code == "invalid_input"
    assert ok("calculate-units", expression="300 K", to="°C")["value"] == "26.85"
    assert fail("calculate-units", expression="-300 °C", to="K")[0] == "math_error"
    assert ok("calculate-units", expression="300 K - 10 K", to="K")["value"] == "290"


# --- unit strings are bounded and never echoed whole ----------------------------------------


def test_unit_strings_are_limited_to_200_characters() -> None:
    for args in (
        {"value": 1, "from": "x" * 100_000, "to": "m"},
        {"value": 1, "from": "m", "to": "m" + "/m" * 100},
        {"value": 1, "from": "m", "to": "km", "factors": {"f": "1 " + "m/" * 150 + "s"}},
    ):
        code, exit_code, error = fail("convert", **args)
        assert (code, exit_code) == ("limit_exceeded", 13)
        assert len(json.dumps(error)) < 400
    code, _, _ = fail("calculate-units", expression="5 " + "m/" * 150 + "s")
    assert code == "limit_exceeded"


def test_the_exponent_bound_applies_to_the_combined_exponent() -> None:
    for text in ("m" + "/m" * 30, "m2/s/s/s/s/s/s/s/s/s/s/s/s/s", "m6·m7"):
        with pytest.raises(InvalidInput, match="exponent"):
            parse_unit(text)
    assert parse_unit("m6·m6").dims == (("length", 12),)
    code, _, _ = fail("calculate-units", expression="(2 m^6 * 3 m^6) * 1 m")
    assert code == "invalid_input"


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("convert", {"value": 1, "from": "m^" + "9" * 5000, "to": "m"}),
        ("convert", {"value": 1, "from": "q" * 150, "to": "m"}),
        ("convert", {"value": 1, "from": "m", "to": "km", "factors": {"f" * 150: "x"}}),
        ("convert", {"value": 1, "from": "m", "to": "m", "factors": {"f": "1 " + "z" * 150}}),
        ("calculate-units", {"expression": "1 m + 2 " + "q" * 150}),
        ("calculate-units", {"expression": "1 " + "q" * 150 + " + 1 m"}),
    ],
)
def test_text_quoted_in_errors_is_cut_to_40_characters(name: str, args: dict[str, Any]) -> None:
    doc, _ = run(name, **args)
    assert doc["ok"] is False
    for part in (doc["error"]["message"], doc["error"].get("hint") or ""):
        assert len(part) < 300, part
        assert "q" * 41 not in part and "9" * 41 not in part and "z" * 41 not in part
    assert len(json.dumps(doc)) < 700


# --- currencies and the right spelling -----------------------------------------------------


@pytest.mark.parametrize(
    ("token", "spelling"),
    [("KWH", "kWh"), ("BBL", "bbl"), ("KPA", "kPa"), ("MPA", "MPa")],
)
def test_three_capitals_that_spell_a_unit_are_refused(token: str, spelling: str) -> None:
    code, exit_code, error = fail("convert", value=1, **{"from": token, "to": "J"})
    assert (code, exit_code) == ("invalid_input", 11)
    assert f"`{spelling}`" in error["hint"]
    assert fail("calculate-units", expression=f"2 {token} + 3 {token}")[0] == "invalid_input"


@pytest.mark.parametrize(
    "code", ["USD", "EUR", "KZT", "RUB", "GBP", "JPY", "CNY", "CHF", "CAD", "AUD", "KGS", "UZS"]
)
def test_real_currency_codes_stay_currencies(code: str) -> None:
    assert (
        ok(
            "convert",
            value=2,
            factors={"rate": f"3 EUR/{code}" if code != "EUR" else "3 USD/EUR"},
            **{"from": code, "to": "USD" if code == "EUR" else "EUR"},
        )["value"]
        == "6"
    )


def test_the_descriptions_name_the_currency_rule() -> None:
    from behemath.catalogue import OPERATION

    assert "ISO 4217" in OPERATION["convert"].summary  # decision D (was: three-letter code)
    assert "ISO 4217" in OPERATION["calculate-units"].summary


# --- factors, signs, blanks ----------------------------------------------------------------


@pytest.mark.parametrize("factor", ["-1 t/m3", "0 t/m3", "-0,5 t/m3"])
def test_a_factor_must_be_above_zero(factor: str) -> None:
    code, exit_code, error = fail(
        "convert", value=1, factors={"density": factor}, locale="ru", **{"from": "m3", "to": "t"}
    )
    assert (code, exit_code) == ("invalid_input", 11)
    assert "a factor must be above 0" in error["message"]


def test_a_negative_temperature_quantity_works() -> None:
    assert ok("calculate-units", expression="-5 °C")["formatted"] == "-5 °C"
    assert ok("calculate-units", expression="5 °C")["formatted"] == "5 °C"
    assert ok("calculate-units", expression="-5 °C", to="K")["value"] == "268.15"
    assert fail("calculate-units", expression="-5 °C + 1 K")[0] == "invalid_input"


def test_two_blanks_before_a_unit() -> None:
    assert ok("calculate-units", expression="5  km + 1  m")["value"] == "5.001"


def test_a_bare_percent_has_a_hint() -> None:
    code, _, error = fail("calculate-units", expression="5 %")
    assert code == "invalid_input" and "a bare percent has no unit; use calculate" in error["hint"]
    assert ok("calculate-units", expression="5% * 200 t")["value"] == "10"


# --- aliases and suggestions ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "factor", "dims"),
    [
        ("мкм", "0.000001", "length"),
        ("мкс", "0.000001", "time"),
        ("мкг", "0.000000001", "mass"),
        ("мкл", "0.000000001", "volume"),
        ("dal", "0.01", "volume"),
        ("дал", "0.01", "volume"),
        ("dam", "10", "length"),
    ],
)
def test_more_prefixes(text: str, factor: str, dims: str) -> None:
    from fractions import Fraction

    unit = parse_unit(text)
    assert unit.factor == Fraction(factor) and unit.dims == DIMS[dims]


@pytest.mark.parametrize(
    ("text", "symbol"),
    [
        ("meters", "m"),
        ("metres", "m"),
        ("kilometers", "km"),
        ("Hours", "h"),
        ("Kg", "kg"),
        ("KM", "km"),
        ("kilograms", "kg"),
        ("barrels", "bbl"),
    ],
)
def test_long_names_and_wrong_case_get_a_suggestion(text: str, symbol: str) -> None:
    code, exit_code, error = fail("convert", value=1, **{"from": text, "to": "m"})
    assert (code, exit_code) == ("invalid_input", 11)
    assert f"did you mean `{symbol}`?" in error["hint"]


def test_nothing_is_accepted_silently() -> None:
    for text in ("meters", "Kg", "Hours"):
        with pytest.raises(InvalidInput):
            parse_unit(text)
    with pytest.raises(LimitExceeded):
        parse_unit("m" * 201)
