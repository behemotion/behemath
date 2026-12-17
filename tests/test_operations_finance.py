from fractions import Fraction
from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.operations.finance import LoanScheduleResult
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, settings: Settings = S, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, settings)
    assert code == 0, doc
    return doc


def fail(name: str, settings: Settings = S, **args: Any) -> tuple[str, int, dict[str, Any]]:
    doc, code = execute(name, args, settings)
    assert doc["ok"] is False, doc
    return doc["error"]["code"], code, doc["error"]


def test_npv() -> None:
    assert ok("npv", rate=10, cashflows=[-1000, 500, 400, 300]) == {
        "ok": True,
        "value": "10.518407",
        "exact": False,
        "formatted": "10.518407",
    }
    assert ok("npv", rate="0", cashflows=["-1 000", "500,5", "500,5"], locale="ru") == {
        "ok": True,
        "value": "1",
        "exact": True,
        "formatted": "1",
    }
    assert ok("npv", rate=10, cashflows=[-100, 110])["value"] == "0"


def test_irr() -> None:
    assert ok("irr", cashflows=[-100, 110]) == {
        "ok": True,
        "value": "10",
        "exact": True,
        "formatted": "10",
    }
    doc = ok("irr", cashflows=[-1000, 300, 400, 500], places=10)
    assert (doc["value"], doc["exact"]) == ("8.8963394693", False)
    assert ok("irr", cashflows=["-1 000 000", "1 100 000"], locale="ru")["formatted"] == "10"


def test_future_and_present_value() -> None:
    assert ok("future-value", present=1000, rate=5, periods=3, payment=100)["value"] == "1472.875"
    assert (
        ok("future-value", present="1 000", rate="5", periods=3, locale="ru")["formatted"]
        == "1 157,625"
    )
    doc = ok("present-value", future=0, rate=5, periods=3, payment=100)
    assert (doc["value"], doc["exact"]) == ("272.324803", False)
    assert ok("present-value", future=1157.625, rate=5, periods=3)["value"] == "1000"


def test_cagr() -> None:
    assert ok("cagr", start=100, end=121, periods=2)["value"] == "10"
    doc = ok("cagr", start=100, end=200, periods=3)
    assert (doc["value"], doc["exact"]) == ("25.992105", False)
    assert (
        ok("cagr", start="100", end="150", periods="2,5", locale="ru")["formatted"] == "17,607902"
    )


def test_simple_interest() -> None:
    assert ok("simple-interest", principal=1000, rate=12, periods=1.5) == {
        "ok": True,
        "value": "1180",
        "exact": True,
        "formatted": "1,180",
        "interest": {"value": "180", "exact": True, "formatted": "180"},
    }


def test_loan_schedule_document() -> None:
    doc = ok("loan-schedule", principal=1000, rate=12, periods=3)
    assert doc == {
        "ok": True,
        "payment": {"value": "340.02", "exact": False, "formatted": "340.02"},
        "rate_per_period": {"value": "1", "exact": True, "formatted": "1"},
        "periods_paid": 3,
        "rows": [
            {
                "period": 1,
                "payment": "340.02",
                "interest": "10",
                "principal": "330.02",
                "balance": "669.98",
            },
            {
                "period": 2,
                "payment": "340.02",
                "interest": "6.7",
                "principal": "333.32",
                "balance": "336.66",
            },
            {
                "period": 3,
                "payment": "340.03",
                "interest": "3.37",
                "principal": "336.66",
                "balance": "0",
            },
        ],
        "totals": {"payment": "1020.07", "interest": "20.07", "principal": "1000"},
    }


def test_loan_schedule_ru_differentiated_and_early_payoff() -> None:
    doc = ok(
        "loan-schedule",
        principal="1 200",
        rate="12",
        periods=12,
        kind="differentiated",
        locale="ru",
    )
    assert doc["payment"] == {"value": "112", "exact": True, "formatted": "112"}
    assert doc["totals"] == {"payment": "1278", "interest": "78", "principal": "1200"}
    doc = ok("loan-schedule", principal=1000, rate=12, periods=360)
    assert doc["periods_paid"] == 359 and "359 periods" in doc["note"]
    assert doc["rows"][-1] == {
        "period": 359,
        "payment": "7.12",
        "interest": "0.07",
        "principal": "7.05",
        "balance": "0",
    }


@pytest.mark.parametrize(
    ("name", "args", "code", "exit_code"),
    [
        ("npv", {"rate": -100, "cashflows": [-1, 2]}, "math_error", 12),
        ("npv", {"rate": "ten", "cashflows": [1]}, "invalid_input", 11),
        ("npv", {"rate": 1, "cashflows": [1] * 10_002}, "limit_exceeded", 13),
        ("irr", {"cashflows": [5, 6]}, "math_error", 12),
        ("irr", {"cashflows": [-100, 230, -132]}, "math_error", 12),
        ("irr", {"cashflows": ["-1", "x"]}, "invalid_input", 11),
        ("irr", {"cashflows": [(-1) ** i for i in range(62)]}, "limit_exceeded", 13),
        ("future-value", {"present": 1, "rate": -150, "periods": 1}, "math_error", 12),
        ("future-value", {"present": 1, "rate": 5, "periods": 10_001}, "limit_exceeded", 13),
        ("present-value", {"future": "a", "rate": 5, "periods": 1}, "invalid_input", 11),
        ("cagr", {"start": 0, "end": 5, "periods": 2}, "math_error", 12),
        ("cagr", {"start": 1, "end": 5, "periods": 0}, "invalid_input", 11),
        ("cagr", {"start": 1, "end": 10**10, "periods": 0.000001}, "limit_exceeded", 13),
        ("simple-interest", {"principal": 1, "rate": 1, "periods": -1}, "invalid_input", 11),
        ("loan-schedule", {"principal": "100.005", "rate": 5, "periods": 2}, "invalid_input", 11),
        ("loan-schedule", {"principal": 100, "rate": 5, "periods": 10_001}, "limit_exceeded", 13),
    ],
)
def test_error_codes(name: str, args: dict[str, Any], code: str, exit_code: int) -> None:
    got, exit_got, _ = fail(name, **args)
    assert (got, exit_got) == (code, exit_code)


@pytest.mark.parametrize(
    ("name", "args", "word"),
    [
        ("npv", {"rate": 1, "cashflows": []}, "cashflows"),
        ("irr", {"cashflows": [1]}, "cashflows"),
        ("future-value", {"present": 1, "rate": 1, "periods": -1}, "periods"),
        ("future-value", {"present": 1, "rate": 1, "periods": 1.5}, "periods"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 0}, "periods"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 1, "kind": "balloon"}, "kind"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 1, "per_year": 0}, "per_year"),
    ],
)
def test_schema_problems(name: str, args: dict[str, Any], word: str) -> None:
    with pytest.raises(SchemaError) as caught:
        execute(name, args, S)
    assert word in caught.value.detail


def test_steps_end_at_the_value() -> None:
    doc = ok("npv", rate=10, cashflows=[-1000, 500, 400, 300], steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "divide",
        "add",
        "discount",
        "discount",
        "discount",
        "discount",
        "sum",
    ]
    assert doc["steps"][-1]["result"] == doc["value"] == "10.518407"
    doc = ok("irr", cashflows=[-1000, 300, 400, 500], steps=True)
    assert doc["steps"][0] == {
        "n": 1,
        "op": "sign_changes",
        "inputs": [],
        "result": "1",
        "note": "Descartes: at most this many IRRs",
    }
    assert doc["steps"][-1]["op"] == "irr" and doc["steps"][-1]["result"] == doc["value"]
    doc = ok("simple-interest", principal=1000, rate=12, periods=1.5, steps=True)
    assert doc["steps"][-1] == {"n": 4, "op": "add", "inputs": ["1000", "180"], "result": "1180"}
    doc = ok("loan-schedule", principal=1000, rate=12, periods=2, steps=True)
    assert doc["steps"][-1]["op"] == "balance" and doc["steps"][-1]["result"] == "0"


def test_loan_rows_respect_the_output_limit() -> None:
    tight = Settings(limits=Limits(max_output_chars=5000))
    code, exit_code, _ = fail("loan-schedule", tight, principal=1000, rate=12, periods=360)
    assert (code, exit_code) == ("limit_exceeded", 13)


# --- review round 1 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        {"principal": "0.01", "rate": 36, "periods": 360},  # the payment rounds to 0
        {"principal": 1, "rate": 1000, "periods": 360},  # the payment is only the interest
        {"principal": "0.01", "rate": 0, "periods": 360},
        {"principal": "0.01", "rate": 36, "periods": 360, "kind": "differentiated"},
    ],
)
def test_a_payment_that_never_repays_is_refused(args: dict[str, Any]) -> None:
    code, exit_code, error = fail("loan-schedule", **args)
    assert (code, exit_code) == ("math_error", 12)
    assert error["message"] == "the rounded payment does not repay the loan"
    assert error["hint"] == "use more money places or a larger principal"


def test_rate_per_period_is_independent_of_the_money_places() -> None:
    doc = ok("loan-schedule", principal=100, rate=5, periods=40, kind="differentiated", places=0)
    assert doc["rate_per_period"]["value"] == "0.4166666667"
    assert doc["rate_per_period"]["exact"] is False
    doc = ok("loan-schedule", principal=1000, rate=12, periods=3, places=0)
    assert doc["rate_per_period"] == {"value": "1", "exact": True, "formatted": "1"}
    description = LoanScheduleResult.model_json_schema()["properties"]["rate_per_period"]
    assert "percent per period" in str(description)


def test_inexact_figures_carry_50_digits_at_most() -> None:
    doc = ok("cagr", start=100, end=200, periods=3, places=150)
    digits = doc["value"].replace(".", "")
    assert len(digits) == 50 and doc["exact"] is False
    assert doc["value"].startswith("25.99210498948731647672106072782283505702514647015")


def test_descriptions_state_the_conventions() -> None:
    from behemath.catalogue import OPERATION

    assert "not discounted" in OPERATION["npv"].summary
    assert "payment_at" in OPERATION["future-value"].summary
    assert "payment_at" in OPERATION["present-value"].summary
    assert "cashflow" in OPERATION["future-value"].summary
    assert "not annualised" in OPERATION["irr"].summary
    assert "spreadsheet" in OPERATION["npv"].summary


def test_rates_in_the_description_are_per_period() -> None:
    from behemath.operations.finance import NpvArgs

    text = str(NpvArgs.model_json_schema()["properties"]["rate"])
    assert "percent per period" in text


# --- decision C: npv `first_period` ------------------------------------------------------------


@pytest.mark.parametrize(
    ("rate", "flows", "first", "expected"),
    [
        # 10 + 20/2 + 40/4 = 30; from period 1: 10/2 + 20/4 + 40/8 = 15
        (100, [10, 20, 40], 0, Fraction(30)),
        (100, [10, 20, 40], 1, Fraction(15)),
        # -1000 + 500/1.1 + 400/1.21 + 300/1.331 = 14000/1331; from period 1: / 1.1 more
        (10, [-1000, 500, 400, 300], 0, Fraction(14000, 1331)),
        (10, [-1000, 500, 400, 300], 1, Fraction(140000, 14641)),
        # one flow: period 0 is the flow itself, period 1 is it discounted once
        (25, [100], 0, Fraction(100)),
        (25, [100], 1, Fraction(80)),
        (0, [1, 2, 3], 1, Fraction(6)),
    ],
)
def test_npv_both_conventions(rate: int, flows: list[int], first: int, expected: Fraction) -> None:
    doc = ok("npv", rate=rate, cashflows=flows, first_period=first, places=40)
    assert abs(Fraction(doc["value"]) - expected) <= Fraction(1, 2 * 10**40)
    terminating = expected.denominator in (1, 2, 4, 5, 8, 10)
    assert doc["exact"] is terminating


def test_npv_default_is_period_zero() -> None:
    flows = [-1000, 500, 400, 300]
    assert ok("npv", rate=10, cashflows=flows) == ok(
        "npv", rate=10, cashflows=flows, first_period=0
    )
    assert ok("npv", rate=10, cashflows=flows)["value"] == "10.518407"


def test_irr_is_the_same_for_both_conventions() -> None:
    flows = [-100, 50, 60]
    rate = ok("irr", cashflows=flows, places=30)["value"]
    zero = ok("npv", rate=rate, cashflows=flows, first_period=0, places=20)["value"]
    one = ok("npv", rate=rate, cashflows=flows, first_period=1, places=20)["value"]
    assert Fraction(zero) == Fraction(one) == 0
    assert ok("npv", rate=10, cashflows=[-100, 110], first_period=1)["value"] == "0"


@pytest.mark.parametrize("bad", [2, -1, "1", True, 0.5])
def test_npv_first_period_must_be_0_or_1(bad: Any) -> None:
    with pytest.raises(SchemaError):
        execute("npv", {"rate": 10, "cashflows": [1, 2], "first_period": bad}, S)


def test_npv_steps_show_the_extra_discount() -> None:
    doc = ok("npv", rate=100, cashflows=[10, 20, 40], first_period=1, steps=True)
    assert doc["value"] == "15"
    assert doc["steps"][-1]["result"] == "15"
    assert "period 1" in doc["steps"][-1]["note"]


def test_npv_description_names_both_conventions() -> None:
    from behemath.catalogue import OPERATION

    assert "for a spreadsheet's NPV(rate; flows) pass first_period 1" in OPERATION["npv"].summary


# --- future-value / present-value: `convention` and `payment_at` --------------------------------


def _value(name: str, **args: Any) -> Fraction:
    doc = ok(name, places=60, **args)
    return Fraction(doc["value"])


def test_fv_pv_defaults_are_the_plain_end_of_period_ones() -> None:
    fv = {"present": 1000, "rate": 5, "periods": 3, "payment": 100}
    pv = {"future": 1000, "rate": 10, "periods": 2, "payment": 50}
    assert ok("future-value", **fv) == ok(
        "future-value", **fv, convention="plain", payment_at="end"
    )
    assert ok("present-value", **pv) == ok(
        "present-value", **pv, convention="plain", payment_at="end"
    )
    assert ok("future-value", **fv)["value"] == "1472.875"


def test_cashflow_fv_matches_the_spreadsheet() -> None:
    # FV(5%, 10, -100, -1000) = 2886.68388033...
    args = {"present": -1000, "rate": 5, "periods": 10, "payment": -100, "convention": "cashflow"}
    doc = ok("future-value", places=10, **args)
    assert doc["value"] == "2886.6838803323"
    assert _value("future-value", **args) == Fraction(29559642934603, 10240000000)
    begin = _value("future-value", **args, payment_at="begin")
    assert begin == Fraction(302036310324231, 102400000000)  # 2949.573343...
    assert ok("future-value", places=4, **args, payment_at="begin")["value"] == "2949.5733"


def test_cashflow_zero_rate() -> None:
    assert (
        ok("future-value", present=-1000, rate=0, periods=10, payment=-100, convention="cashflow")[
            "value"
        ]
        == "2000"
    )
    assert (
        ok("present-value", future=2000, rate=0, periods=10, payment=-100, convention="cashflow")[
            "value"
        ]
        == "-1000"
    )
    # at a zero rate the timing makes no difference
    assert (
        ok(
            "future-value",
            present=-1000,
            rate=0,
            periods=10,
            payment=-100,
            convention="cashflow",
            payment_at="begin",
        )["value"]
        == "2000"
    )


@pytest.mark.parametrize(
    ("name", "args", "expected"),
    [
        # rate 100 %: (1 + r)^2 = 4, ((1 + r)^2 - 1) / r = 3
        ("future-value", {"present": -10, "payment": -5}, "55"),
        ("future-value", {"present": -10, "payment": -5, "payment_at": "begin"}, "70"),
        ("future-value", {"present": 10, "payment": 5, "convention": "plain"}, "55"),
        ("future-value", {"present": 10, "payment": 5, "payment_at": "begin"}, "70"),
        ("present-value", {"future": 0, "payment": 5}, "-3.75"),
        ("present-value", {"future": 0, "payment": 5, "payment_at": "begin"}, "-7.5"),
        ("present-value", {"future": 0, "payment": 5, "convention": "plain"}, "3.75"),
        (
            "present-value",
            {"future": 0, "payment": 5, "convention": "plain", "payment_at": "begin"},
            "7.5",
        ),
    ],
)
def test_begin_and_end_by_hand(name: str, args: dict[str, Any], expected: str) -> None:
    if name == "future-value" and "convention" not in args and args["present"] < 0:
        args = {**args, "convention": "cashflow"}
    if name == "present-value" and "convention" not in args:
        args = {**args, "convention": "cashflow"}
    doc = ok(name, rate=100, periods=2, **args)
    assert doc["value"] == expected and doc["exact"] is True


def test_cashflow_round_trip() -> None:
    for at in ("end", "begin"):
        args = {"rate": "7.5", "periods": 12, "payment": "-35", "convention": "cashflow"}
        fv = ok("future-value", present="-400", payment_at=at, **args)
        assert fv["exact"] is True
        back = ok("present-value", future=fv["value"], payment_at=at, places=40, **args)
        assert Fraction(back["value"]) == -400
    # and the other way round
    pv = ok(
        "present-value",
        future="900",
        rate=4,
        periods=6,
        payment="-20",
        convention="cashflow",
        payment_at="begin",
        places=60,
    )
    fv = ok(
        "future-value",
        present=pv["value"],
        rate=4,
        periods=6,
        payment="-20",
        convention="cashflow",
        payment_at="begin",
        places=60,
    )
    assert abs(Fraction(fv["value"]) - 900) < Fraction(1, 10**50)


@pytest.mark.parametrize("name", ["future-value", "present-value"])
@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("convention", "spreadsheet"),
        ("convention", "CASHFLOW"),
        ("payment_at", "middle"),
        ("payment_at", 1),
        ("convention", None),
    ],
)
def test_bad_convention_or_timing_is_invalid_input(name: str, field: str, bad: Any) -> None:
    amount = "present" if name == "future-value" else "future"
    with pytest.raises(SchemaError) as caught:
        execute(name, {amount: 1, "rate": 1, "periods": 1, field: bad}, S)
    assert field in caught.value.detail
    allowed = ("plain", "cashflow") if field == "convention" else ("end", "begin")
    assert all(word in caught.value.detail for word in allowed)


def test_bad_value_is_a_usage_error_naming_the_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Like npv's first_period, a schema problem is the CLI's usage error (exit 2), the same
    path as loan-schedule's `kind`."""
    from behemath.cli import app

    code = app.main(
        [
            "future-value",
            "--present",
            "1",
            "--rate",
            "1",
            "--periods",
            "1",
            "--convention",
            "nope",
            "--json",
        ]
    )
    assert code == 2
    assert "'plain' or 'cashflow'" in capsys.readouterr().err


def test_steps_show_the_sign_and_the_due_factor() -> None:
    doc = ok(
        "future-value",
        present=-10,
        rate=100,
        periods=2,
        payment=-5,
        convention="cashflow",
        payment_at="begin",
        steps=True,
    )
    ops = [s["op"] for s in doc["steps"]]
    assert "negate" in ops and doc["steps"][-1]["op"] == "negate"
    assert doc["steps"][-1]["result"] == "55" or doc["steps"][-1]["result"] == "70"
    assert any("beginning" in (s.get("note") or "") for s in doc["steps"])
    assert doc["steps"][-1]["result"] == doc["value"]
    plain = ok("future-value", present=10, rate=100, periods=2, payment=5, steps=True)
    assert "negate" not in [s["op"] for s in plain["steps"]]
    assert not any("beginning" in (s.get("note") or "") for s in plain["steps"])


def test_descriptions_name_the_arguments_and_drop_the_old_limit() -> None:
    from behemath.catalogue import OPERATION

    for name in ("future-value", "present-value"):
        text = OPERATION[name].summary
        assert "no sign convention" not in text
        assert "convention" in text and "payment_at" in text
        assert "plain" in text and "cashflow" in text and "end" in text and "begin" in text
