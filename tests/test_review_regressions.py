"""The 93 calls the independent review found correct (review-report.md, regression list).

Each row: (id, operation, arguments, expected). An expected key is a dotted path into the
document; a key ending in `~` means "contains". Row 84 changed on purpose in fix round 1:
a computed K value no longer converts to °C (it may be a difference). Row 27 now shows
50 significant digits (ruling 7) instead of the 52 it showed before.
"""

from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import execute

S = Settings()
OK = {"ok": True}


def e(code: str, **more: Any) -> dict[str, Any]:
    return {"ok": False, "error.code": code, **more}


def _loan_360() -> dict[str, Any]:
    return {
        **OK,
        "payment.value": "10.29",
        "periods_paid": 359,
        "rows.358.payment": "7.12",
        "rows.358.interest": "0.07",
        "rows.358.principal": "7.05",
        "rows.358.balance": "0",
        "totals.payment": "3690.94",
        "totals.interest": "2690.94",
        "totals.principal": "1000",
        "note~": "359 periods",
    }


ROWS: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = [
    (1, "npv", {"rate": 10, "cashflows": [-100, 110]}, {"value": "0", "exact": True}),
    (2, "npv", {"rate": 10, "cashflows": [-100, 55, 60.5]}, {"value": "0", "exact": True}),
    (3, "npv", {"rate": 0, "cashflows": [-100, 50, 50.5]}, {"value": "0.5", "exact": True}),
    (4, "npv", {"rate": -50, "cashflows": [-100, 50]}, {"value": "0", "exact": True}),
    (
        5,
        "npv",
        {"rate": -100, "cashflows": [-100, 50]},
        e("math_error", **{"error.message~": "-100%"}),
    ),
    (6, "npv", {"rate": 7, "cashflows": [42]}, {"value": "42", "exact": True}),
    (
        7,
        "npv",
        {"rate": 7, "cashflows": [-1000, 300, 400, 500]},
        {"value": "37.898262", "exact": False},
    ),
    (
        8,
        "npv",
        {"rate": 7, "cashflows": [-1000, 300, 400, 500], "places": 20},
        {"value": "37.89826153041158555251"},
    ),
    (9, "npv", {"rate": 1000, "cashflows": [1, 11, 121]}, {"value": "3", "exact": True}),
    (
        10,
        "npv",
        {"rate": "12,5", "cashflows": ["-1 000", "500,5"], "locale": "ru"},
        {"value": "-555.111111", "formatted": "-555,111111"},
    ),
    (
        11,
        "npv",
        {"rate": 1, "cashflows": [1] * 10_002},
        e("limit_exceeded", **{"error.message~": "too many cash flows"}),
    ),
    (
        12,
        "future-value",
        {"present": 1000, "rate": 5, "periods": 3},
        {"value": "1157.625", "exact": True},
    ),
    (
        13,
        "future-value",
        {"present": 1000, "rate": 5, "periods": 3, "payment": 100},
        {"value": "1472.875", "exact": True},
    ),
    (
        14,
        "future-value",
        {"present": 1000, "rate": 0, "periods": 3, "payment": 100},
        {"value": "1300", "exact": True},
    ),
    (
        15,
        "future-value",
        {"present": 1000, "rate": 5, "periods": 0, "payment": 100},
        {"value": "1000"},
    ),
    (
        16,
        "future-value",
        {"present": 1000, "rate": -5, "periods": 2},
        {"value": "902.5", "exact": True},
    ),
    (
        17,
        "future-value",
        {"present": 1, "rate": 10, "periods": 10_001},
        e("limit_exceeded", **{"error.message~": "too many periods"}),
    ),
    (
        18,
        "present-value",
        {"future": 1157.625, "rate": 5, "periods": 3},
        {"value": "1000", "exact": True},
    ),
    (
        19,
        "present-value",
        {"future": 100, "rate": 100, "periods": 4},
        {"value": "6.25", "exact": True},
    ),
    (
        20,
        "present-value",
        {"future": 0, "rate": 0, "periods": 3, "payment": 100},
        {"value": "300", "exact": True},
    ),
    (
        21,
        "present-value",
        {"future": 1000, "rate": 5, "periods": 3},
        {"value": "863.837599", "exact": False},
    ),
    (22, "cagr", {"start": 100, "end": 121, "periods": 2}, {"value": "10", "exact": True}),
    (23, "cagr", {"start": 100, "end": 121, "periods": 0.5}, {"value": "46.41", "exact": True}),
    (24, "cagr", {"start": 64, "end": 27, "periods": 3}, {"value": "-25", "exact": True}),
    (25, "cagr", {"start": 100, "end": 0, "periods": 3}, {"value": "-100", "exact": True}),
    (26, "cagr", {"start": 100, "end": 200, "periods": 3}, {"value": "25.992105", "exact": False}),
    (
        27,
        "cagr",
        {"start": 100, "end": 200, "periods": 3, "places": 60},
        {"value": "25.992104989487316476721060727822835057025146470151"},
    ),
    (28, "cagr", {"start": 0, "end": 10, "periods": 2}, e("math_error")),
    (29, "cagr", {"start": 10, "end": 10, "periods": 0}, e("invalid_input")),
    (
        30,
        "simple-interest",
        {"principal": 1000, "rate": 12, "periods": 0.5},
        {"value": "1060", "exact": True, "interest.value": "60", "interest.exact": True},
    ),
    (
        31,
        "simple-interest",
        {"principal": 1000, "rate": 7, "periods": 0.3333, "places": 2},
        {"value": "1023.33", "interest.value": "23.33", "exact": False},
    ),
    (32, "simple-interest", {"principal": 1000, "rate": 7, "periods": -2}, e("invalid_input")),
    (
        33,
        "loan-schedule",
        {"principal": 100000, "rate": 12, "periods": 12},
        {"payment.value": "8884.88", "periods_paid": 12, "rows.11.balance": "0"},
    ),
    (34, "loan-schedule", {"principal": 1000, "rate": 12, "periods": 360}, _loan_360()),
    (
        35,
        "loan-schedule",
        {"principal": 1000, "rate": 12, "periods": 360, "places": 3},
        {"payment.value": "10.286", "periods_paid": 360, "note": None},
    ),
    (
        36,
        "loan-schedule",
        {"principal": 1000, "rate": 12, "periods": 3},
        {
            "rows.0.payment": "340.02",
            "rows.0.interest": "10",
            "rows.0.principal": "330.02",
            "rows.0.balance": "669.98",
            "rows.1.interest": "6.7",
            "rows.1.principal": "333.32",
            "rows.1.balance": "336.66",
            "rows.2.payment": "340.03",
            "rows.2.interest": "3.37",
            "rows.2.principal": "336.66",
            "rows.2.balance": "0",
            "totals.payment": "1020.07",
            "totals.interest": "20.07",
            "totals.principal": "1000",
        },
    ),
    (
        37,
        "loan-schedule",
        {"principal": 1000, "rate": 12, "periods": 1},
        {"payment.value": "1010", "payment.exact": True},
    ),
    (
        38,
        "loan-schedule",
        {"principal": 1000, "rate": 0, "periods": 3},
        {"payment.value": "333.33", "payment.exact": False, "rows.2.payment": "333.34"},
    ),
    (
        39,
        "loan-schedule",
        {"principal": 100000, "rate": 12, "periods": 12, "kind": "differentiated"},
        {"payment.value": "9333.33"},
    ),
    (
        40,
        "loan-schedule",
        {"principal": 250000, "rate": 7.25, "periods": 360},
        {"payment.value": "1705.44", "periods_paid": 360},
    ),
    (
        41,
        "loan-schedule",
        {"principal": 10**30, "rate": 7.3, "periods": 10_000},
        e("limit_exceeded", **{"error.message~": "too large"}),
    ),
    (42, "loan-schedule", {"principal": 0, "rate": 12, "periods": 3}, e("invalid_input")),
    (43, "irr", {"cashflows": [-100, 110]}, {"value": "10", "exact": True}),
    (44, "irr", {"cashflows": [-100, 0, 121]}, {"value": "10", "exact": True}),
    (
        45,
        "irr",
        {"cashflows": [-100, 50, 60], "places": 60},
        {"value": "6.3941029804985319367650795499191657700420315669201", "exact": False},
    ),
    (46, "irr", {"cashflows": [-100, 230, -132]}, e("math_error", **{"error.hint~": "10%, 20%"})),
    (47, "irr", {"cashflows": [1, -2, 1]}, {"value": "0", "exact": True}),
    (48, "irr", {"cashflows": [-1000, 800, -10, 400]}, {"value": "11.358311", "exact": False}),
    (
        49,
        "irr",
        {"cashflows": [500, -1800, 2155, -858]},
        e("math_error", **{"error.message~": "there are 3", "error.hint~": "10%, 20%, 30%"}),
    ),
    (
        50,
        "irr",
        {"cashflows": [-1, 2, -2]},
        e("math_error", **{"error.message~": "there is no internal rate of return"}),
    ),
    (51, "irr", {"cashflows": [1, 1]}, e("math_error", **{"error.message~": "never change sign"})),
    (
        52,
        "irr",
        {"cashflows": [0, 0]},
        e("math_error", **{"error.message~": "every cash flow is 0"}),
    ),
    (53, "irr", {"cashflows": [0, 0, -100, 110, 0, 0]}, {"value": "10", "exact": True}),
    (
        54,
        "irr",
        {"cashflows": ["-100", "0.00000001"], "places": 20},
        {"value": "-99.99999999", "exact": True},
    ),
    (
        55,
        "irr",
        {"cashflows": ["-1000000", 0, 0, "3"], "places": 60},
        {"value": "-98.557750429692591617678361689219890411608130746501"},
    ),
    (
        56,
        "convert",
        {"value": 1, "from": "mi", "to": "km"},
        {"value": "1.609344", "exact": True, "formatted": "1.609344 km"},
    ),
    (57, "convert", {"value": 1, "from": "lb", "to": "kg"}, {"value": "0.45359237", "exact": True}),
    (
        58,
        "convert",
        {"value": 1, "from": "bbl", "to": "L"},
        {"value": "158.987294928", "exact": True},
    ),
    (
        59,
        "convert",
        {"value": 1, "from": "acre", "to": "m2"},
        {"value": "4046.8564224", "exact": True},
    ),
    (
        60,
        "convert",
        {"value": 1, "from": "mmHg", "to": "Pa"},
        {"value": "133.322387415", "exact": True},
    ),
    (
        61,
        "convert",
        {"value": 1, "from": "hp_mech", "to": "W"},
        {"value": "745.69987158227022", "exact": True},
    ),
    (62, "convert", {"value": -40, "from": "°C", "to": "°F"}, {"value": "-40", "exact": True}),
    (63, "convert", {"value": 98.6, "from": "°F", "to": "°C"}, {"value": "37", "exact": True}),
    (
        64,
        "convert",
        {"value": 1, "from": "km/h", "to": "m/s"},
        {"value": "0.277778", "exact": False},
    ),
    (
        65,
        "convert",
        {"value": 1000, "from": "bbl", "to": "t", "factors": {"density": "0.85 t/m3"}},
        {"value": "135.1392006888", "exact": True, "factors_used.0": "density"},
    ),
    (
        66,
        "convert",
        {"value": 1, "from": "m3", "to": "t", "factors": {"spec": "1.2 m3/t"}},
        {"value": "0.833333", "exact": False},
    ),
    (
        67,
        "convert",
        {"value": 51000, "from": "KZT", "to": "USD", "factors": {"rate": "510 KZT/USD"}},
        {"value": "100", "exact": True},
    ),
    (
        68,
        "convert",
        {"value": 1, "from": "t", "to": "m3"},
        e("math_error", **{"error.message~": "without a density"}),
    ),
    (
        69,
        "convert",
        {"value": 100, "from": "USD", "to": "KZT"},
        e("math_error", **{"error.hint~": "KZT/USD"}),
    ),
    (
        70,
        "convert",
        {
            "value": 1,
            "from": "m3",
            "to": "t",
            "factors": {"density": "0.85 t/m3", "d2": "0.9 t/m3"},
        },
        e("invalid_input", **{"error.message~": "more than one way"}),
    ),
    (
        71,
        "convert",
        {"value": 1, "from": "cal", "to": "J"},
        e("invalid_input", **{"error.hint~": "`cal_th` or `cal_IT`"}),
    ),
    (72, "convert", {"value": 1, "from": "°C/h", "to": "K/h"}, e("invalid_input")),
    (73, "convert", {"value": 1, "from": "м²", "to": "см²"}, {"value": "10000"}),
    (
        74,
        "convert",
        {"value": 1, "from": "млн m3", "to": "bbl", "places": 4},
        {"value": "6289810.7704"},
    ),
    (75, "calculate-units", {"expression": "1 km + 500 m"}, {"value": "1.5", "unit": "km"}),
    (76, "calculate-units", {"expression": "10 km / 2 h"}, {"value": "5", "unit": "km/h"}),
    (
        77,
        "calculate-units",
        {"expression": "10 km / 2 h", "to": "m/s"},
        {"value": "1.388889", "exact": False},
    ),
    (78, "calculate-units", {"expression": "2 h * 60 km/h"}, {"value": "120", "unit": "km"}),
    (79, "calculate-units", {"expression": "2 m * 300 cm"}, {"value": "6", "unit": "m2"}),
    (
        80,
        "calculate-units",
        {"expression": "1000 bbl * 0.85 t/m3"},
        {"value": "135.1392006888", "unit": "t"},
    ),
    (
        81,
        "calculate-units",
        {"expression": "100 USD * 510 KZT/USD"},
        {"value": "51000", "unit": "KZT"},
    ),
    (82, "calculate-units", {"expression": "5 K"}, {"value": "5", "unit": "K"}),
    (83, "calculate-units", {"expression": "5 k"}, {"value": "5000", "unit": ""}),
    # changed in fix round 1: a computed K value may be a difference, so it is not given in °C
    (
        84,
        "calculate-units",
        {"expression": "300 K - 10 K", "to": "°C"},
        e("invalid_input", **{"error.message~": "may be a difference"}),
    ),
    (85, "calculate-units", {"expression": "20 °C + 5 K"}, e("invalid_input")),
    (
        86,
        "calculate-units",
        {"expression": "1 m + 1 s"},
        e("math_error", **{"error.message~": "cannot add time (s) to length (m)"}),
    ),
    (
        87,
        "calculate-units",
        {"expression": "1,5 км + 500 м", "locale": "ru"},
        {"value": "2", "unit": "км"},
    ),
    (
        88,
        "calculate-units",
        {"expression": "1 ft + 1 in"},
        {"value": "1.083333", "exact": False, "unit": "ft"},
    ),
    (
        89,
        "calculate-units",
        {"expression": "1 m3 / 1 bbl", "places": 8},
        {"value": "6.28981077", "unit": ""},
    ),
    (
        90,
        "calculate-units",
        {"expression": "(" * 250 + "1 m" + ")" * 250},
        e("limit_exceeded", **{"error.message~": "nested too deeply"}),
    ),
    (91, "calculate-units", {"expression": "(2 m)^999999"}, e("limit_exceeded")),
]


def _get(doc: Any, path: str) -> Any:
    for part in path.split("."):
        doc = doc[int(part)] if isinstance(doc, list) else doc.get(part)
        if doc is None:
            return None
    return doc


@pytest.mark.parametrize(("row", "name", "args", "expected"), ROWS, ids=[str(r[0]) for r in ROWS])
def test_the_reviewed_call_still_answers(
    row: int, name: str, args: dict[str, Any], expected: dict[str, Any]
) -> None:
    doc, code = execute(name, args, S)
    assert doc["ok"] is expected.get("ok", True), doc
    assert (code == 0) is doc["ok"] and code in (0, 11, 12, 13)
    for key, want in expected.items():
        if key.endswith("~"):
            assert want in str(_get(doc, key[:-1])), (key, doc)
        elif key != "ok":
            assert _get(doc, key) == want, (key, doc)


def test_row_90_text_is_hostile_but_bounded() -> None:
    doc, _ = execute("calculate-units", ROWS[89][2], S)
    assert len(str(doc)) < 600


def test_cli_exits_for_a_bad_number_and_a_bad_kind(capsys: pytest.CaptureFixture[str]) -> None:
    from behemath.cli import app

    assert app.main(["future-value", "--present", "1", "--rate", "1", "--periods", "abc"]) == 2
    capsys.readouterr()
    assert (
        app.main(
            [
                "loan-schedule",
                "--principal",
                "1",
                "--rate",
                "1",
                "--periods",
                "3",
                "--kind",
                "weird",
            ]
        )
        == 2
    )
