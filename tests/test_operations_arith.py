import pytest

from behemath.config import Settings
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, **args: object) -> dict[str, object]:
    doc, code = execute(name, args, S)
    assert code == 0, doc
    return doc


def fail(name: str, **args: object) -> tuple[str, dict[str, object]]:
    doc, code = execute(name, args, S)
    assert code != 0 and doc["ok"] is False
    return doc["error"]["code"], doc["error"]  # type: ignore[index,return-value]


# --- calculate ---------------------------------------------------------------------------


def test_calculate_acceptance_cases() -> None:
    assert ok("calculate", expression="0.1 + 0.2") == {
        "ok": True,
        "value": "0.3",
        "exact": True,
        "formatted": "0.3",
    }
    assert ok("calculate", expression="620 × 24 × 30")["value"] == "446400"


def test_calculate_inexact() -> None:
    doc = ok("calculate", expression="1 / 3")
    assert (doc["value"], doc["exact"]) == ("0.333333", False)
    doc = ok("calculate", expression="sqrt(2)", places=10)
    assert (doc["value"], doc["exact"]) == ("1.4142135624", False)
    doc = ok("calculate", expression="2 / 3", places=2, rounding="half_even")
    assert doc["value"] == "0.67"


def test_calculate_vars_as_json_numbers_and_strings() -> None:
    assert ok("calculate", expression="a + b", vars={"a": 0.1, "b": 0.2})["value"] == "0.3"
    assert ok("calculate", expression="a + b", vars={"a": 0.1, "b": 0.2})["exact"] is True
    assert (
        ok("calculate", expression="price * qty", vars={"price": "1 385,1", "qty": 2}, locale="ru")[
            "formatted"
        ]
        == "2 770,2"
    )
    assert ok("calculate", expression="x * 2", vars={"x": 21})["value"] == "42"


def test_calculate_ru_forms() -> None:
    doc = ok("calculate", expression="1 385,1 + 2,5 млн", locale="ru")
    assert (doc["value"], doc["formatted"]) == ("2501385.1", "2 501 385,1")


@pytest.mark.parametrize("name", ["sqrt", "pi", "2a", "a-b", ""])
def test_calculate_bad_variable_names(name: str) -> None:
    code, error = fail("calculate", expression="1", vars={name: 1})
    assert code == "invalid_input" and error["hint"]


def test_calculate_bad_variable_value() -> None:
    code, error = fail("calculate", expression="a", vars={"a": "abc"})
    assert code == "invalid_input" and "`vars.a`" in str(error["message"])


def test_calculate_ambiguous_comma_is_refused_with_a_way_out() -> None:
    code, error = fail("calculate", expression="max(1,5)")
    assert code == "invalid_input" and "max(1, 5)" in str(error["hint"])
    code, error = fail("calculate", expression="1,5 + 1")
    assert code == "invalid_input" and "locale" in str(error["hint"])


def test_float_arguments_do_not_leak_float_error() -> None:
    doc = ok("percent-of", part=0.1, whole=0.3)
    assert doc["value"] == "33.333333"
    assert ok("percent-apply", base=0.1, percent=200)["value"] == "0.3"
    assert ok("format", value=1e21)["value"] == "1000000000000000000000"
    assert ok("format", value=1.5e-7)["value"] == "0.00000015"


def test_nan_is_a_schema_problem() -> None:
    with pytest.raises(SchemaError):
        execute("format", {"value": float("nan")}, S)
    with pytest.raises(SchemaError):
        execute("format", {"value": True}, S)


# --- percent-* ---------------------------------------------------------------------------


def test_percent_of() -> None:
    assert ok("percent-of", part=45, whole=180) == {
        "ok": True,
        "value": "25",
        "exact": True,
        "formatted": "25",
    }
    assert ok("percent-of", part="45", whole="1 800", locale="ru")["value"] == "2.5"
    assert fail("percent-of", part=1, whole=0)[0] == "math_error"
    code, error = fail("percent-of", part="abc", whole=1)
    assert code == "invalid_input" and "`part`" in str(error["message"])


def test_percent_of_steps() -> None:
    doc = ok("percent-of", part=45, whole=180, steps=True)
    assert doc["steps"] == [
        {"n": 1, "op": "divide", "inputs": ["45", "180"], "result": "0.25"},
        {"n": 2, "op": "multiply", "inputs": ["0.25", "100"], "result": "25"},
    ]


def test_percent_change() -> None:
    doc = ok("percent-change", old=200, new=250)
    assert (doc["value"], doc["exact"]) == ("25", True)
    assert doc["difference"] == {"value": "50", "exact": True, "formatted": "50"}
    assert ok("percent-change", old=3, new=4)["value"] == "33.333333"
    assert fail("percent-change", old=0, new=4)[0] == "math_error"
    steps = ok("percent-change", old=200, new=250, steps=True)["steps"]
    assert [s["op"] for s in steps] == ["subtract", "divide", "multiply"]  # type: ignore[union-attr,index]
    assert steps[-1]["result"] == "25"  # type: ignore[index]


def test_percent_apply() -> None:
    doc = ok("percent-apply", base=200, percent=15)
    assert doc["value"] == "230" and doc["delta"] == {
        "value": "30",
        "exact": True,
        "formatted": "30",
    }
    assert ok("percent-apply", base="-200", percent="-10")["value"] == "-180"
    assert ok("percent-apply", base=1000, percent="12,5", locale="ru")["formatted"] == "1 125"


# --- shares ------------------------------------------------------------------------------


def test_shares() -> None:
    doc = ok("shares", values=[1, 1, 2], labels=["a", "b", "c"])
    assert doc["total"] == {"value": "4", "exact": True, "formatted": "4"}
    assert doc["shares"] == [
        {"label": "a", "value": "1", "share_pct": "25", "exact": True},
        {"label": "b", "value": "1", "share_pct": "25", "exact": True},
        {"label": "c", "value": "2", "share_pct": "50", "exact": True},
    ]
    assert doc["balanced"] is False


def test_shares_unbalanced_thirds_do_not_sum_to_100() -> None:
    doc = ok("shares", values=[1, 1, 1])
    assert [s["share_pct"] for s in doc["shares"]] == ["33.3333"] * 3  # type: ignore[union-attr]
    assert all(s["exact"] is False for s in doc["shares"])  # type: ignore[union-attr]
    assert "label" not in doc["shares"][0]  # type: ignore[index]


def test_shares_balanced() -> None:
    doc = ok("shares", values=[1, 1, 1], balance=True, places=2)
    assert [s["share_pct"] for s in doc["shares"]] == ["33.34", "33.33", "33.33"]  # type: ignore[union-attr]
    assert doc["balanced"] is True
    steps = ok("shares", values=[1, 1, 1], balance=True, places=2, steps=True)["steps"]
    assert [s["op"] for s in steps] == ["sum", "share", "share", "share", "balance"]  # type: ignore[union-attr]
    assert steps[-1]["note"]  # type: ignore[index]


def test_shares_failures() -> None:
    assert fail("shares", values=[0, 0])[0] == "math_error"
    code, error = fail("shares", values=[5, -1], labels=["a", "b"])
    assert code == "invalid_input" and "b" in str(error["hint"])
    assert fail("shares", values=[1, 2], labels=["a"])[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute("shares", {"values": []}, S)
    with pytest.raises(SchemaError):
        execute("shares", {"values": "1,2"}, S)


# --- round, format -----------------------------------------------------------------------


def test_round() -> None:
    assert ok("round", value="2.5") == {"ok": True, "value": "3", "exact": False, "formatted": "3"}
    assert ok("round", value="2.5", rounding="half_even")["value"] == "2"
    assert ok("round", value="1385.149", places=1)["value"] == "1385.1"
    assert ok("round", value="1385.1", places=3) == {
        "ok": True,
        "value": "1385.1",
        "exact": True,
        "formatted": "1,385.1",
    }
    assert ok("round", value=123456, significant=2)["value"] == "120000"
    assert ok("round", value="0.00125", significant=2)["value"] == "0.0013"
    code, error = fail("round", value=1, places=1, significant=1)
    assert code == "invalid_input" and error["hint"]
    with pytest.raises(SchemaError):
        execute("round", {"value": 1, "significant": 0}, S)
    assert ok("round", value="2.5", steps=True)["steps"] == [
        {"n": 1, "op": "round", "inputs": ["2.5"], "result": "3"}
    ]


def test_format() -> None:
    assert ok("format", value="1385.1", locale="ru") == {
        "ok": True,
        "value": "1385.1",
        "exact": True,
        "formatted": "1 385,1",
    }
    assert ok("format", value="1 385,1", locale="kk")["formatted"] == "1 385,1"
    assert ok("format", value=446400)["formatted"] == "446,400"
    assert ok("format", value="5 тыс", locale="ru")["formatted"] == "5 000"
    assert ok("format", value="1234.5678", places=2)["formatted"] == "1,234.57"
    assert fail("format", value="12 apples")[0] == "invalid_input"


def test_shares_echo_values_unrounded_by_places() -> None:
    doc = ok("shares", values=["1.5", "2.5"], places=0)
    assert [s["value"] for s in doc["shares"]] == ["1.5", "2.5"]  # type: ignore[union-attr]
    assert [s["share_pct"] for s in doc["shares"]] == ["38", "63"]  # type: ignore[union-attr]
    assert doc["balanced"] is False


def test_json_numbers_in_every_table() -> None:
    doc = ok("shares", values=[1, 2], numbers="json", balance=True, places=0)
    assert doc["shares"] == [  # type: ignore[comparison-overlap]
        {"value": 1, "share_pct": 33, "exact": False},
        {"value": 2, "share_pct": 67, "exact": False},
    ]
    assert ok("percent-change", old=3, new=4, numbers="json")["difference"] == {
        "value": 1,
        "exact": True,
        "formatted": "1",
    }


# --- bounds, bools, numbers: json --------------------------------------------------------


def test_significant_is_bounded() -> None:
    with pytest.raises(SchemaError):
        execute("round", {"value": "5", "significant": 1001}, S)
    with pytest.raises(SchemaError):
        execute("round", {"value": "5", "significant": 10**8}, S)
    assert ok("round", value="0.5", significant=1000)["value"] == "0.5"


@pytest.mark.parametrize(
    ("name", "args"),
    [("round", {"value": 1, "significant": True}), ("format", {"value": 1, "places": True})],
)
def test_bool_is_not_an_integer(name: str, args: dict[str, object]) -> None:
    with pytest.raises(SchemaError):
        execute(name, args, S)


def test_json_exact_flag_tracks_the_double() -> None:
    doc = ok("calculate", expression="0.1 + 0.2", numbers="json")
    assert (doc["value"], doc["exact"], doc["formatted"]) == (0.3, False, "0.3")
    doc = ok("calculate", expression="1 / 4", numbers="json")
    assert (doc["value"], doc["exact"]) == (0.25, True)
    doc = ok("calculate", expression="2 * 3", numbers="json")
    assert (doc["value"], doc["exact"]) == (6, True)
    doc = ok("calculate", expression="2^53", numbers="json")
    assert doc["value"] == 2**53 and doc["exact"] is True
    doc = ok("calculate", expression="2^53 + 1", numbers="json")
    assert doc["value"] == 2**53 + 1 and isinstance(doc["value"], int) and doc["exact"] is False
    doc = ok("round", value="9007199254740993", numbers="json")
    assert doc["exact"] is False
    doc = ok("shares", values=[2**53 + 1, 1], numbers="json")
    assert doc["shares"][0]["exact"] is False  # type: ignore[index]


def test_json_non_finite_is_a_limit_error() -> None:
    doc, code = execute("calculate", {"expression": "10^400+0.5", "numbers": "json"}, S)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"
    assert "string" in doc["error"]["hint"]
    doc, code = execute(
        "calculate", {"expression": "10^400+0.5", "numbers": "json", "steps": True, "places": 1}, S
    )
    assert code == 13
    doc, code = execute("shares", {"values": ["1" + "0" * 400 + ".5", 1], "numbers": "json"}, S)
    assert code == 13
    doc, code = execute("format", {"value": "1" + "0" * 400 + ".5", "numbers": "json"}, S)
    assert code == 13


def test_json_shares_exact_flags() -> None:
    doc = ok("shares", values=[1, 1], numbers="json", places=1)
    assert [r["share_pct"] for r in doc["shares"]] == [50, 50]  # type: ignore[union-attr]
    doc = ok("shares", values=[1, 3], numbers="json")
    assert [(r["share_pct"], r["exact"]) for r in doc["shares"]] == [(25, True), (75, True)]  # type: ignore[union-attr]
    doc = ok("shares", values=[3, 997], numbers="json", places=1)
    assert [(r["share_pct"], r["exact"]) for r in doc["shares"]] == [(0.3, False), (99.7, False)]  # type: ignore[union-attr]


def test_json_huge_integer_is_a_limit_error() -> None:
    for name, args in [
        ("calculate", {"expression": "10^400"}),
        ("calculate", {"expression": "2^1100", "steps": True}),
        ("format", {"value": "1" + "0" * 400}),
        ("round", {"value": "1" + "0" * 400}),
        ("shares", {"values": ["1" + "0" * 400, 1]}),
    ]:
        doc, code = execute(name, {**args, "numbers": "json"}, S)
        assert code == 13 and doc["error"]["code"] == "limit_exceeded", name
    assert ok("calculate", expression="10^400")["value"] == "1" + "0" * 400


def test_shares_row_and_size_limits() -> None:
    from behemath.kernel.limits import Limits

    # 300 bytes hold the three-row document (263 bytes as the CLI prints it), not 50 places
    tight = Settings(limits=Limits(max_rows=3, max_output_chars=300))
    doc, code = execute("shares", {"values": [1, 2, 3, 4]}, tight)
    assert code == 13 and doc["error"]["message"] == "too many values"
    assert doc["error"]["hint"] == "the limit is 3"
    doc, code = execute("shares", {"values": [1, 2, 3], "places": 50}, tight)
    assert code == 13 and doc["error"]["message"] == "the table would be too large"
    assert execute("shares", {"values": [1, 2, 3]}, tight)[1] == 0


def test_steps_stop_at_the_output_budget() -> None:
    import json
    import time

    big = "(2^9999)^33"
    expression = big + "+1" * 150
    started = time.monotonic()
    doc, code = execute("calculate", {"expression": expression, "steps": True}, S)
    elapsed = time.monotonic() - started
    assert code == 0 and doc["steps_truncated"] is True
    assert doc["steps"][-1]["result"] == doc["value"]
    assert len(json.dumps(doc)) < 2_500_000
    print(f"steps budget call took {elapsed:.2f}s")


def test_a_variable_named_like_a_new_function_still_works() -> None:
    doc = ok("calculate", expression="sum + mean * log", vars={"sum": 5, "mean": 2, "log": 3})
    assert doc["value"] == "11"


@pytest.mark.parametrize("name", ["sqrt", "round", "exp", "pi", "e"])
def test_vars_refuses_the_old_function_names_and_constants(name: str) -> None:
    assert fail("calculate", expression="1", vars={name: 1})[0] == "invalid_input"
