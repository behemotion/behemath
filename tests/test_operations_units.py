from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, S)
    assert code == 0, doc
    return doc


def fail(name: str, **args: Any) -> tuple[str, int, dict[str, Any]]:
    doc, code = execute(name, args, S)
    assert doc["ok"] is False, doc
    return doc["error"]["code"], code, doc["error"]


def test_convert_document() -> None:
    assert ok("convert", value=1, **{"from": "bbl", "to": "l"}) == {
        "ok": True,
        "value": "158.987294928",
        "exact": True,
        "formatted": "158.987294928 l",
        "unit": "l",
        "factors_used": [],
    }
    doc = ok(
        "convert",
        value="1 000",
        factors={"density": "0,85 t/m3"},
        locale="ru",
        **{"from": "bbl", "to": "t"},
    )
    assert (doc["value"], doc["formatted"], doc["factors_used"]) == (
        "135.1392006888",
        "135,1392006888 t",
        ["density"],
    )


def test_convert_inexact_and_temperature() -> None:
    doc = ok("convert", value=1, **{"from": "psi", "to": "Pa"})
    assert (doc["value"], doc["exact"]) == ("6894.757293", False)
    assert ok("convert", value=100, **{"from": "°C", "to": "°F"})["value"] == "212"
    assert ok("convert", value=-40, **{"from": "°F", "to": "°C"})["formatted"] == "-40 °C"


def test_convert_currency_needs_a_rate() -> None:
    code, exit_code, error = fail("convert", value=100, **{"from": "USD", "to": "KZT"})
    assert (code, exit_code) == ("math_error", 12)
    assert "exchange rate" in error["message"] and "KZT/USD" in error["hint"]
    assert (
        ok("convert", value=100, factors={"rate": "510 KZT/USD"}, **{"from": "USD", "to": "KZT"})[
            "value"
        ]
        == "51000"
    )


def test_calculate_units_document() -> None:
    assert ok("calculate-units", expression="120 t + 500 kg") == {
        "ok": True,
        "value": "120.5",
        "exact": True,
        "formatted": "120.5 t",
        "unit": "t",
    }
    doc = ok("calculate-units", expression="1,5 т + 500 кг", locale="ru", to="кг")
    assert (doc["value"], doc["formatted"], doc["unit"]) == ("2000", "2 000 кг", "кг")
    doc = ok("calculate-units", expression="6 m / 200 cm")
    assert (doc["formatted"], doc["unit"]) == ("3", "")


@pytest.mark.parametrize(
    ("name", "args", "code", "exit_code"),
    [
        ("convert", {"value": 1, "from": "m3", "to": "t"}, "math_error", 12),
        ("convert", {"value": 1, "from": "Gcal", "to": "GJ"}, "invalid_input", 11),
        ("convert", {"value": "lots", "from": "m", "to": "km"}, "invalid_input", 11),
        (
            "convert",
            {"value": 1, "from": "m", "to": "km", "factors": {"f": "5"}},
            "invalid_input",
            11,
        ),
        ("calculate-units", {"expression": "1 t + 1 m"}, "math_error", 12),
        ("calculate-units", {"expression": "1 t", "to": "m"}, "math_error", 12),
        ("calculate-units", {"expression": "1 ton"}, "invalid_input", 11),
        ("calculate-units", {"expression": "(2 m)^100000"}, "limit_exceeded", 13),
    ],
)
def test_error_codes(name: str, args: dict[str, Any], code: str, exit_code: int) -> None:
    got, exit_got, _ = fail(name, **args)
    assert (got, exit_got) == (code, exit_code)


def test_convert_digit_limit() -> None:
    from behemath.kernel.limits import Limits

    tight = Settings(limits=Limits(max_digits=200))
    args = {"value": "1" + "0" * 150, "from": "Tm^12", "to": "nm^12"}  # 10^150 * 10^252
    doc, code = execute("convert", args, tight)
    assert (doc["error"]["code"], code) == ("limit_exceeded", 13)


def test_schema_problems() -> None:
    for args, word in [
        ({"value": 1, "to": "m"}, "from"),
        (
            {"value": 1, "from": "m", "to": "km", "factors": {str(i): "1 m/s" for i in range(9)}},
            "factors",
        ),
        ({"expression": 5}, "expression"),
    ]:
        name = "calculate-units" if "expression" in args else "convert"
        with pytest.raises(SchemaError) as caught:
            execute(name, args, S)
        assert word in caught.value.detail


def test_steps() -> None:
    doc = ok("convert", value=100, steps=True, **{"from": "°C", "to": "°F"})
    assert doc["steps"] == [
        {
            "n": 1,
            "op": "add",
            "inputs": ["100", "273.15"],
            "result": "373.15",
            "note": "°C to the absolute scale",
        },
        {
            "n": 2,
            "op": "divide",
            "inputs": ["373.15", "0.555556"],
            "result": "671.67",
            "note": "SI units in °F",
        },
        {
            "n": 3,
            "op": "subtract",
            "inputs": ["671.67", "459.67"],
            "result": "212",
            "note": "the absolute scale in °F",
        },
    ]
    doc = ok("calculate-units", expression="120 t + 500 kg", steps=True)
    assert doc["steps"] == [
        {"n": 1, "op": "convert", "inputs": ["500"], "result": "0.5", "note": "kg to t"},
        {"n": 2, "op": "add", "inputs": ["120", "0.5"], "result": "120.5", "note": "t"},
    ]
