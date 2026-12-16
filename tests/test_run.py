import pytest

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.run import SchemaError, execute, exit_code_of

S = Settings()


def test_catalogue_shape() -> None:
    names = [op.name for op in OPERATIONS]
    assert names == [
        "calculate",
        "percent-of",
        "percent-change",
        "percent-apply",
        "shares",
        "round",
        "format",
        "check",
        "verify",
        "aggregate",
        "stats",
        "diff",
        "rank",
        "anomalies",
        "trend",
        "correlate",
        "reconcile",
        "solve",
        "simplify",
        "expand",
        "factor",
        "differentiate",
        "integrate",
        "substitute",
        "npv",
        "irr",
        "loan-schedule",
        "future-value",
        "present-value",
        "cagr",
        "simple-interest",
        "convert",
        "calculate-units",
        "health",
    ]
    assert [op.name for op in OPERATIONS if op.pinned] == [
        "calculate",
        "check",
        "aggregate",
        "convert",
        "health",
    ]
    assert OPERATION["percent-of"].tool == "behemath_percent_of"
    for op in OPERATIONS:
        assert op.summary and not op.summary.endswith("\n") and len(op.summary) < 200


def test_success_document() -> None:
    doc, code = execute("calculate", {"expression": "620 × 24 × 30"}, S)
    assert (doc, code) == (
        {"ok": True, "value": "446400", "exact": True, "formatted": "446,400"},
        0,
    )
    assert next(iter(doc)) == "ok"
    assert "steps" not in doc


def test_locale_from_argument_then_settings() -> None:
    assert (
        execute("calculate", {"expression": "620 * 720", "locale": "ru"}, S)[0]["formatted"]
        == "446 400"
    )
    assert (
        execute("calculate", {"expression": "1 385,1 * 2"}, Settings(locale="ru"))[0]["value"]
        == "2770.2"
    )


@pytest.mark.parametrize(
    ("args", "code", "exit_code"),
    [
        ({"expression": "1 / 0"}, "math_error", 12),
        ({"expression": "1 +"}, "invalid_input", 11),
        ({"expression": "2 ^ 100000"}, "limit_exceeded", 13),
    ],
)
def test_domain_failures_are_data(args: dict[str, object], code: str, exit_code: int) -> None:
    doc, got = execute("calculate", args, S)
    assert got == exit_code == exit_code_of(doc)
    assert doc["ok"] is False and doc["error"]["code"] == code and doc["error"]["message"]
    assert set(doc) == {"ok", "error"}


def test_error_without_hint_has_no_hint_key() -> None:
    doc, _ = execute("calculate", {"expression": "1 / 0"}, S)
    assert doc["error"] == {
        "code": "math_error",
        "message": "division by zero",
        "hint": "the divisor `0` is 0",
    }


@pytest.mark.parametrize(
    ("args", "word"),
    [
        ({}, "expression"),
        ({"expression": 5}, "expression"),
        ({"expression": "1", "places": -1}, "places"),
        ({"expression": "1", "rounding": "up"}, "rounding"),
        ({"expression": "1", "locale": "de"}, "locale"),
        ({"expression": "1", "bogus": 1}, "bogus"),
        ({"expression": "1", "steps": "maybe"}, "steps"),
        ({"expression": "1", "vars": {"a": True}}, "vars"),
    ],
)
def test_schema_problems(args: dict[str, object], word: str) -> None:
    with pytest.raises(SchemaError) as caught:
        execute("calculate", args, S)
    assert word in caught.value.detail


def test_schema_error_does_not_echo_values() -> None:
    with pytest.raises(SchemaError) as caught:
        execute("calculate", {"expression": "1", "locale": "secret-value"}, S)
    assert "secret-value" not in caught.value.detail


def test_unknown_operation() -> None:
    with pytest.raises(KeyError):
        execute("nope", {}, S)


def test_steps() -> None:
    doc, _ = execute("calculate", {"expression": "620 × 24 × 30", "steps": True}, S)
    assert doc["steps"] == [
        {"n": 1, "op": "multiply", "inputs": ["620", "24"], "result": "14880"},
        {"n": 2, "op": "multiply", "inputs": ["14880", "30"], "result": "446400"},
    ]
    assert "steps_truncated" not in doc


def test_steps_end_at_the_answer_when_rounded() -> None:
    doc, _ = execute("calculate", {"expression": "10 / 3", "steps": True, "places": 2}, S)
    assert doc["value"] == "3.33" and doc["exact"] is False
    assert doc["steps"] == [
        {"n": 1, "op": "divide", "inputs": ["10", "3"], "result": "3.333333"},
        {"n": 2, "op": "round", "inputs": ["3.333333"], "result": "3.33"},
    ]


def test_steps_truncated() -> None:
    doc, _ = execute("calculate", {"expression": "+".join(["1"] * 250), "steps": True}, S)
    assert doc["value"] == "250" and len(doc["steps"]) == 200 and doc["steps_truncated"] is True


def test_numbers_json() -> None:
    doc, _ = execute("calculate", {"expression": "0.1 + 0.2", "numbers": "json", "steps": True}, S)
    assert doc["value"] == 0.3 and isinstance(doc["value"], float) and doc["exact"] is False
    assert doc["steps"][0] == {"n": 1, "op": "add", "inputs": [0.1, 0.2], "result": 0.3}
    doc, _ = execute("calculate", {"expression": "2 * 3", "numbers": "json"}, S)
    assert doc["value"] == 6 and isinstance(doc["value"], int)
    assert doc["formatted"] == "6"


def test_limits_come_from_settings() -> None:
    tight = Settings(limits=Limits(max_expression_chars=5))
    doc, code = execute("calculate", {"expression": "1 + 1 + 1"}, tight)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
def test_every_example_runs_and_fits_its_output_model(op) -> None:  # type: ignore[no-untyped-def]
    doc, code = execute(op.name, {**op.example, "steps": True}, S)
    assert code == 0 and doc["ok"] is True
    op.output_model.model_validate(doc)
    if "value" in doc:
        assert doc["steps"][-1]["result"] == doc["value"]


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
def test_failures_fit_the_output_model(op) -> None:  # type: ignore[no-untyped-def]
    op.output_model.model_validate({"ok": False, "error": {"code": "math_error", "message": "m"}})


def test_hintless_error_has_no_hint_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from behemath import run
    from behemath.kernel.errors import InvalidInput

    def boom(args: object, call: object) -> dict[str, object]:
        raise InvalidInput("no way out")

    patched = {**OPERATION, "calculate": replace(OPERATION["calculate"], handler=boom)}
    monkeypatch.setattr(run, "OPERATION", patched)
    doc, code = execute("calculate", {"expression": "1"}, S)
    assert (doc, code) == (
        {"ok": False, "error": {"code": "invalid_input", "message": "no way out"}},
        11,
    )


def test_non_mapping_arguments_are_a_schema_problem() -> None:
    with pytest.raises(SchemaError) as caught:
        execute("calculate", ["1"], S)  # type: ignore[arg-type]
    assert "object" in caught.value.detail
