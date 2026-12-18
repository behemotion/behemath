import asyncio
import json
from pathlib import Path

import pytest
from fastmcp import Client

from behemath.cli import app
from behemath.config import Settings
from behemath.mcp_surface import build_server
from behemath.run import SchemaError, execute

S = Settings()
EXAMPLE = {
    "define": {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100",
               "tax": "margin * 20%"},
    "vars": {"revenue": 1250.5, "cost": 830},
}  # fmt: skip


@pytest.fixture(autouse=True)
def no_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.delenv("BEHEMATH_LOCALE", raising=False)


def ok(**args: object) -> dict[str, object]:
    doc, code = execute("calculate", args, S)
    assert code == 0, doc
    return doc


def fail(**args: object) -> dict[str, str]:
    doc, code = execute("calculate", args, S)
    assert code != 0 and doc["ok"] is False
    return doc["error"]  # type: ignore[return-value]


def test_the_spec_example_returns_three_values_and_one_trace() -> None:
    doc = ok(**EXAMPLE, steps=True)
    assert "value" not in doc and "formatted" not in doc and "exact" not in doc
    assert list(doc["values"]) == ["margin", "margin_pct", "tax"]  # type: ignore[call-overload]
    assert doc["values"]["margin"] == {"value": "420.5", "exact": True, "formatted": "420.5"}  # type: ignore[index]
    assert doc["values"]["tax"]["value"] == "84.1"  # type: ignore[index]
    assert doc["values"]["margin_pct"] == {  # type: ignore[index]
        "value": "33.626549", "exact": False, "formatted": "33.626549"}  # fmt: skip
    notes = [s["note"] for s in doc["steps"] if s.get("note")]  # type: ignore[union-attr]
    assert notes == ["= margin", "= margin_pct", "= tax"]


def test_with_an_expression_the_headline_is_its_value() -> None:
    doc = ok(**EXAMPLE, expression="margin - tax")
    assert (doc["value"], doc["exact"]) == ("336.4", True)
    assert len(doc["values"]) == 3  # type: ignore[arg-type]


def test_without_define_the_document_is_as_before() -> None:
    assert ok(expression="0.1 + 0.2") == {
        "ok": True, "value": "0.3", "exact": True, "formatted": "0.3"}  # fmt: skip


def test_any_order_and_unrounded_passing() -> None:
    doc = ok(define={"one": "t * 3", "t": "1 / 3"})
    assert list(doc["values"]) == ["t", "one"]  # type: ignore[call-overload]
    assert doc["values"]["one"] == {"value": "1", "exact": True, "formatted": "1"}  # type: ignore[index]
    doc = ok(define={"a": "sqrt(2)", "b": "a ^ 2"}, expression="b", places=40)
    direct = ok(expression="sqrt(2) ^ 2", places=40)
    assert (doc["value"], doc["exact"]) == (direct["value"], direct["exact"]) == ("2", False)


def test_places_locale_and_numbers_apply_to_every_value() -> None:
    doc = ok(define={"a": "10000 / 3"}, places=2, locale="ru", numbers="json")
    assert doc["values"]["a"] == {"value": 3333.33, "exact": False, "formatted": "3 333,33"}  # type: ignore[index]


@pytest.mark.parametrize(
    ("args", "words"),
    [
        ({"define": {"a": "b", "b": "a"}}, "circle"),
        ({"define": {"a": "a + 1"}}, "circle"),
        ({"define": {"revenue": "1"}, "vars": {"revenue": 2}}, "also in vars"),
        ({"define": {"sin": "1"}}, "function"),
        ({"define": {"mean": "1"}}, "function"),
        ({"define": {"sqrt": "1"}}, "function"),
        ({"define": {"pi": "3"}}, "constant"),
        ({"define": {"2x": "1"}}, "bad name"),
        ({"define": {"a": "b + 1"}}, "unknown name `b`"),
        ({"define": {"a": ""}}, "empty expression"),
        ({"define": {"a": "2", "b": "a(3)"}}, "`b`: `a` is a variable, not a function"),
    ],
)
def test_invalid_input(args: dict[str, object], words: str) -> None:
    error = fail(**args)
    assert error["code"] == "invalid_input" and words in error["message"]


def test_a_failing_definition_is_named() -> None:
    error = fail(define={"a": "5", "bad": "1 / (a - a)"})
    assert error["code"] == "math_error" and error["message"].startswith("`bad`: division by zero")
    error = fail(define={"a": "1 +"})
    assert error["code"] == "invalid_input" and error["message"].startswith("`a`: ")


def test_limits() -> None:
    assert ok(define={f"d{i}": "1" for i in range(200)})["ok"] is True
    error = fail(define={f"d{i}": "1" for i in range(201)})
    assert error["code"] == "limit_exceeded" and "200" in error["hint"]
    error = fail(define={"a": "1 + " * 600 + "1"})
    assert error["code"] == "limit_exceeded" and error["message"].startswith("`a`: ")


def test_neither_expression_nor_define_is_a_schema_error() -> None:
    with pytest.raises(SchemaError):
        execute("calculate", {}, S)
    with pytest.raises(SchemaError):
        execute("calculate", {"define": {}}, S)


def test_neither_is_a_usage_error_on_the_cli_and_a_tool_error_on_mcp(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert app.main(["calculate"]) == 2
    assert "invalid arguments" in capsys.readouterr().err

    async def go() -> bool:
        async with Client(build_server(S)) as client:
            return (await client.call_tool("behemath_calculate", {}, raise_on_error=False)).is_error

    assert asyncio.run(go()) is True


def test_verify_and_calculate_units_do_not_take_define() -> None:
    with pytest.raises(SchemaError):
        execute("verify", {"expression": "1", "claimed": "1", "define": {"a": "1"}}, S)
    with pytest.raises(SchemaError):
        execute("calculate-units", {"expression": "1 m", "define": {"a": "1"}}, S)


def test_human_mode_of_a_plain_expression_is_unchanged(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for expression, lines in [
        ("1 / 3", ["≈ 0.333333"]),
        ("0.1 + 0.2", ["0.3"]),
        ("(-8)^(1/3)", ["-2", "note: odd roots of negative numbers are taken as real"]),
    ]:
        assert app.main(["calculate", "--expression", expression]) == 0
        assert capsys.readouterr().out.splitlines() == lines


def test_define_has_no_command_line_option(capsys: pytest.CaptureFixture[str]) -> None:
    app.main(["calculate", "--help"])
    out = capsys.readouterr().out
    assert "--expression" in out and "--define" not in out


def test_human_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "args.json"
    path.write_text(json.dumps(EXAMPLE))
    app.main(["calculate", "--input", str(path)])
    assert capsys.readouterr().out.splitlines() == [
        "margin = 420.5", "margin_pct ≈ 33.626549", "tax = 84.1"]  # fmt: skip
    path.write_text(json.dumps({**EXAMPLE, "expression": "margin - tax"}))
    app.main(["calculate", "--input", str(path)])
    assert capsys.readouterr().out.splitlines() == [
        "margin = 420.5", "margin_pct ≈ 33.626549", "tax = 84.1", "336.4"]  # fmt: skip


# -- final review C2: `calculate` honours the call's time limit ------------------------------------

_HEAVY = "-".join(["comb(90000;45000)"] * 110)  # far more work than the 0.05 s the tests allow


def _tight() -> Settings:
    from behemath.kernel.limits import Limits

    return Settings(limits=Limits(time_limit_s=0.05))


def test_calculate_stops_at_the_time_limit() -> None:
    import time

    from tests.timing import budget

    started = time.monotonic()
    doc, code = execute("calculate", {"expression": _HEAVY}, _tight())
    assert time.monotonic() - started < budget(0.5)
    assert code == 13 and doc["error"] == {
        "code": "limit_exceeded",
        "message": "the calculation did not finish in time",
        "hint": "the limit is 0.05 s; simplify the input or raise BEHEMATH_TIME_LIMIT_S",
    }, doc


def test_a_heavy_sheet_stops_at_the_time_limit_and_names_the_definition() -> None:
    import time

    from tests.timing import budget

    started = time.monotonic()
    args = {"define": {f"d{i}": _HEAVY for i in range(200)}}
    doc, code = execute("calculate", args, _tight())
    assert time.monotonic() - started < budget(1.0)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded", doc
    assert doc["error"]["message"] == "`d0`: the calculation did not finish in time", doc


def test_verify_with_vars_stops_at_the_time_limit() -> None:
    args = {"expression": _HEAVY + " + k", "claimed": "1", "vars": {"k": 1}}
    doc, code = execute("verify", args, _tight())
    assert code == 13 and doc["error"]["message"] == "the calculation did not finish in time", doc


def test_the_time_limit_leaves_a_quick_calculation_alone() -> None:
    doc, code = execute("calculate", {"expression": "comb(40000;20000) - comb(40000;20000)"}, S)
    assert code == 0 and doc["value"] == "0", doc


def test_rendering_the_values_stops_at_the_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    # 200 values of 99,000 digits are quick to evaluate and slow to print (0.1 s and more
    # each): the time limit is asked before each one is rendered. The evaluation is given no
    # clock here, and the call's deadline has passed when it returns.
    from typing import Any

    from behemath.kernel.errors import LimitExceeded
    from behemath.operations import arith
    from behemath.operations.common import Call

    real = arith.evaluate_sheet

    def unhurried(*args: Any) -> Any:
        return real(*args[:-1], None)

    monkeypatch.setattr(arith, "evaluate_sheet", unhurried)
    call = Call(
        settings=S, locale="en", places=None, rounding="half_up", numbers="string", trace=None,
        deadline=0.0,
    )  # fmt: skip
    args = arith.CalculateArgs(define={f"d{i}": f"(2^10000)^33 + {i}" for i in range(3)})
    with pytest.raises(LimitExceeded) as caught:
        arith.calculate(args, call)
    assert caught.value.message == "`d0`: the calculation did not finish in time"
    assert caught.value.hint == (
        "the limit is 10 s; simplify the input or raise BEHEMATH_TIME_LIMIT_S"
    )


# -- final review I1: a declared name, as written, wins over a scale word --------------------------


@pytest.mark.parametrize("name", ["K", "Млн", "MLN", "Thousand", "Bn", "Тыс", "k", "млн"])
def test_a_declared_name_is_never_read_as_a_scale_word(name: str) -> None:
    for args in (
        {"expression": f"2 {name} + {name}", "vars": {name: 3}},
        {"define": {name: "3", "r": f"2 {name}"}},
        {"define": {name: "3"}, "expression": f"2{name}"},
    ):
        doc, code = execute("calculate", args, S)
        assert code == 11, (args, doc)
        assert doc["error"]["message"].startswith(
            ("an operator is missing", "`r`: an operator is missing")
        ), (args, doc)
    assert ok(expression=f"2 * {name} + {name}", vars={name: 3})["value"] == "9"


def test_verify_reads_a_declared_capital_name_as_the_name() -> None:
    doc, code = execute("verify", {"expression": "2 K", "claimed": "2000", "vars": {"K": 3}}, S)
    assert code == 11 and doc["error"]["message"].startswith("an operator is missing"), doc


@pytest.mark.parametrize(
    ("text", "value"), [("2 K", "2000"), ("2 Млн", "2000000"), ("2 MLN + 1", "2000001")]
)
def test_an_undeclared_scale_word_keeps_its_reading_in_any_case(text: str, value: str) -> None:
    assert ok(expression=text)["value"] == value
    assert ok(expression=text, vars={"other": 1})["value"] == value
