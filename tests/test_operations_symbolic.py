from typing import Any

import pytest

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.run import SchemaError, execute
from behemath.supervisor import Supervisor

S = Settings()


@pytest.fixture(scope="module")
def runner():  # type: ignore[no-untyped-def]
    with Supervisor(S.limits) as supervisor:
        yield supervisor


def ok(runner: Supervisor, name: str, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, S, runner)
    assert code == 0, doc
    return doc


def fail(runner: Supervisor, name: str, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, S, runner)
    assert (
        doc["ok"] is False
        and code
        == {"invalid_input": 11, "math_error": 12, "limit_exceeded": 13}[doc["error"]["code"]]
    )
    return doc["error"]  # type: ignore[no-any-return]


def test_catalogue() -> None:
    names = [op.name for op in OPERATIONS]
    start = names.index("solve")
    symbolic = names[start : start + 7]
    assert symbolic == [
        "solve",
        "simplify",
        "expand",
        "factor",
        "differentiate",
        "integrate",
        "substitute",
    ]
    assert names[-1] == "health"
    assert all(OPERATION[n].needs_worker and not OPERATION[n].pinned for n in symbolic)
    assert OPERATION["calculate"].needs_worker is False


def test_solve_document(runner: Supervisor) -> None:
    doc = ok(runner, "solve", equations="x^2 - 5x + 6 = 0")
    assert doc == {
        "ok": True,
        "kind": "finite",
        "symbols": ["x"],
        "count": 2,
        "solutions": [
            {"x": {"expression": "2", "latex": "2", "value": "2", "exact": True, "formatted": "2"}},
            {"x": {"expression": "3", "latex": "3", "value": "3", "exact": True, "formatted": "3"}},
        ],
    }


def test_solve_irrational_values_are_not_exact(runner: Supervisor) -> None:
    doc = ok(runner, "solve", equations="x^2 = 2", places=4)
    assert doc["solutions"][1]["x"] == {
        "expression": "sqrt(2)",
        "latex": r"\sqrt{2}",
        "value": "1.4142",
        "exact": False,
        "formatted": "1.4142",
    }


def test_solve_wire_names_and_string_forms(runner: Supervisor) -> None:
    doc = ok(runner, "solve", equations="x + y = 3; x - y = 1", **{"for": "x, y"})
    assert doc["solutions"] == [
        {
            "x": {"expression": "2", "latex": "2", "value": "2", "exact": True, "formatted": "2"},
            "y": {"expression": "1", "latex": "1", "value": "1", "exact": True, "formatted": "1"},
        }
    ]
    assert ok(runner, "solve", equations=["a*x = b"], **{"for": ["x"]})["solutions"][0]["x"] == {
        "expression": "b/a",
        "latex": r"\frac{b}{a}",
        "conditions": ["a != 0"],
    }
    assert (
        ok(runner, "solve", equations="0,5x = 2", locale="ru")["solutions"][0]["x"]["value"] == "4"
    )


def test_solve_kinds(runner: Supervisor) -> None:
    assert ok(runner, "solve", equations="x^2 + 1 = 0") == {
        "ok": True,
        "kind": "none",
        "symbols": ["x"],
        "count": 0,
        "solutions": [],
    }
    assert ok(runner, "solve", equations="x = x")["kind"] == "all"
    doc = ok(runner, "solve", equations="sin(x) = 0")
    assert (doc["kind"], doc["families"], doc["parameter"]) == (
        "family",
        ["2*pi*n", "2*pi*n + pi"],
        "n",
    )
    doc = ok(runner, "solve", equations="z^2 + 2z + 5 = 0", domain="complex")
    assert doc["solutions"][0]["z"] == {
        "expression": "-1 - 2*i",
        "latex": "-1 - 2 i",
        "complex": {"re": "-1", "im": "-2"},
    }
    doc = ok(runner, "solve", equations="x^5 - x - 1 = 0")
    root = doc["solutions"][0]["x"]
    assert (
        root["expression"] is None
        and root["value"] == "1.167304"
        and root["exact"] is False
        and root["note"]
    )


def test_solve_failures(runner: Supervisor) -> None:
    system = "sin(x) + y = 0; exp(y) = x"
    assert fail(runner, "solve", equations=system)["code"] == "math_error"
    assert fail(runner, "solve", equations="x^2 - 4")["code"] == "invalid_input"
    assert fail(runner, "solve", equations="x +* 2 = 1")["code"] == "invalid_input"
    assert fail(runner, "solve", equations="a*x = b")["code"] == "invalid_input"
    with pytest.raises(SchemaError):
        execute("solve", {}, S, runner)
    with pytest.raises(SchemaError):
        execute("solve", {"equations": "x = 1", "domain": "quaternion"}, S, runner)
    with pytest.raises(SchemaError):
        execute("solve", {"equations": []}, S, runner)


def test_solve_numeric_answer(runner: Supervisor) -> None:
    doc = ok(runner, "solve", equations="x * exp(x) = cos(x)")
    assert doc["kind"] == "numeric" and doc["complete"] is False and doc["note"]
    assert doc["count"] == len(doc["solutions"]) > 0
    doc = ok(runner, "solve", equations="cos(x) = x", places=20)
    cell = doc["solutions"][0]["x"]
    assert cell["expression"] is None and cell["exact"] is False
    assert cell["value"].startswith("0.7390851332151606416")
    assert "note" in cell


def test_solve_conditions_and_notes_reach_the_document(runner: Supervisor) -> None:
    doc = ok(runner, "solve", equations="a*x = b", **{"for": "x"})
    assert doc["kind"] == "parametric" and doc["note"]
    assert doc["solutions"][0]["x"]["conditions"] == ["a != 0"]
    doc = ok(runner, "solve", equations="(x-1)*sin(x) = 0")
    assert doc["kind"] == "family" and doc["count"] == 1 and doc["families"]
    doc = ok(runner, "integrate", expression="log(x)")
    assert "ln" in doc["note"] and "constant" in doc["note"]


def test_rewrites(runner: Supervisor) -> None:
    assert ok(runner, "expand", expression="(x + 1)^2") == {
        "ok": True,
        "expression": "x^2 + 2*x + 1",
        "latex": "x^{2} + 2 x + 1",
    }
    assert ok(runner, "factor", expression="x^2 - 5x + 6")["expression"] == "(x - 3)*(x - 2)"
    doc = ok(runner, "simplify", expression="sin(x)^2 + cos(x)^2")
    assert doc == {
        "ok": True,
        "expression": "1",
        "latex": "1",
        "value": "1",
        "exact": True,
        "formatted": "1",
    }
    assert fail(runner, "simplify", expression="1 / 0")["code"] == "math_error"
    assert fail(runner, "expand", expression="(x + 1)^100000")["code"] == "limit_exceeded"


def test_calculus(runner: Supervisor) -> None:
    assert ok(runner, "differentiate", expression="x^3")["expression"] == "3*x^2"
    assert ok(runner, "differentiate", expression="x^3", order=2, by="x")["latex"] == "6 x"
    assert fail(runner, "differentiate", expression="x * y")["code"] == "invalid_input"
    doc = ok(runner, "integrate", expression="x^2")
    assert doc == {
        "ok": True,
        "expression": "x^3/3",
        "latex": r"\frac{x^{3}}{3}",
        "note": "the constant of integration is omitted",
    }
    doc = ok(runner, "integrate", expression="x^2", **{"from": 0, "to": 3})
    assert doc == {
        "ok": True,
        "expression": "9",
        "latex": "9",
        "value": "9",
        "exact": True,
        "formatted": "9",
    }
    doc = ok(runner, "integrate", expression="sqrt(x)", **{"from": "0", "to": "2"}, places=3)
    assert (doc["expression"], doc["value"], doc["exact"]) == ("4*sqrt(2)/3", "1.886", False)
    assert ok(runner, "integrate", expression="exp(-x)", **{"from": 0, "to": "inf"})["value"] == "1"
    assert fail(runner, "integrate", expression="x", **{"from": 0})["code"] == "invalid_input"
    assert (
        fail(runner, "integrate", expression="1/x", **{"from": 0, "to": 1})["code"] == "math_error"
    )
    with pytest.raises(SchemaError):
        execute("differentiate", {"expression": "x", "order": 0}, S, runner)


def test_substitute(runner: Supervisor) -> None:
    doc = ok(runner, "substitute", expression="x^2 + y", values={"x": 3})
    assert doc == {"ok": True, "expression": "y + 9", "latex": "y + 9"}
    doc = ok(runner, "substitute", expression="x^2 + y", values={"x": 3, "y": 0.5})
    assert doc == {
        "ok": True,
        "expression": "19/2",
        "latex": r"\frac{19}{2}",
        "value": "9.5",
        "exact": True,
        "formatted": "9.5",
    }
    doc = ok(
        runner, "substitute", expression="2 * r * pi", values={"r": "1 000"}, locale="ru", places=2
    )
    assert (doc["expression"], doc["value"], doc["formatted"]) == ("2000*pi", "6283.19", "6 283,19")
    assert (
        ok(runner, "substitute", expression="x + 1", values={"x": "y^2"})["expression"] == "y^2 + 1"
    )


def test_steps_end_at_the_value(runner: Supervisor) -> None:
    doc = ok(runner, "substitute", expression="x / 3", values={"x": 1}, steps=True)
    assert [s["op"] for s in doc["steps"]] == ["parse", "substitute", "evaluate"]
    assert doc["steps"][-1]["result"] == doc["value"] == "0.333333"
    doc = ok(runner, "solve", equations="x^2 = 4", steps=True)
    assert doc["steps"][-1] == {
        "n": 2,
        "op": "solve",
        "inputs": ["x^2 - 4 = 0"],
        "result": "x = -2; x = 2",
        "note": "for x",
    }
    assert "steps" not in ok(runner, "expand", expression="(x + 1)^2")


def test_time_limit_is_data_and_leaves_no_process() -> None:
    import os

    tight = Settings(limits=Limits(time_limit_s=0.3))
    with Supervisor(tight.limits) as sup:
        sup.start()
        pid = sup.pid
        assert pid is not None
        # A slow call (expand of a large power is now refused up front by its size estimate).
        slow = {"expression": "exp(x^2)*sin(x^3)*ln(x)/(1+x^7)"}
        doc, code = execute("integrate", slow, tight, sup)
        assert code == 13 and doc["error"]["code"] == "limit_exceeded"
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_large_symbolic_results_are_refused(runner: Supervisor) -> None:
    doc, code = execute("expand", {"expression": "(1+x)^5000"}, S, runner)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"
    assert "limit is 2000000" in doc["error"]["hint"]


def test_one_shot_worker_when_no_runner_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    spawned: list[int] = []

    class Recording(Supervisor):
        def _ensure(self, slot: Any) -> None:
            super()._ensure(slot)
            spawned.append(slot.pid)

    monkeypatch.setattr("behemath.run.Supervisor", Recording)
    doc, code = execute("factor", {"expression": "x^2 - 1"}, S)
    assert code == 0 and doc["expression"] == "(x - 1)*(x + 1)"
    assert len(set(spawned)) == 1
    with pytest.raises(ProcessLookupError):
        os.kill(spawned[0], 0)


def test_a_syntax_error_starts_no_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a worker was started")

    monkeypatch.setattr("behemath.supervisor.Supervisor.start", boom)
    monkeypatch.setattr("behemath.supervisor.Supervisor._ensure", boom)
    doc, code = execute("simplify", {"expression": "x +* 2"}, S)
    assert code == 11 and doc["error"]["code"] == "invalid_input"
    doc, code = execute("calculate", {"expression": "1 + 1"}, S)
    assert code == 0


# --- every kernel key reaches the document (item: no silent drops) ------------------------------

_SOLVE_CELL = {"expression": "b/a", "latex": "\\frac{b}{a}", "conditions": ["a != 0"]}
KERNEL_RESULTS: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
    (
        "solve",
        {"equations": "ln(x)/ln(x) = 1"},
        {
            "kind": "set",
            "symbols": ["x"],
            "solutions": [],
            "description": "x > 0 and x != 1",
            "latex": "x > 0 \\land x \\neq 1",
            "intervals": [
                {"lower": "0", "upper": None, "lower_closed": False, "upper_closed": False}
            ],
            "excluded": ["1"],
        },
    ),
    (
        "solve",
        {"equations": "a*x+y=1; x+a*y=1", "for": "x,y"},
        {
            "kind": "parametric",
            "symbols": ["x", "y"],
            "solutions": [
                {
                    "x": {
                        "expression": "1/(a + 1)",
                        "latex": "\\frac{1}{a + 1}",
                        "conditions": ["a != -1", "a != 1"],
                    },
                    "y": {
                        "expression": "1/(a + 1)",
                        "latex": "\\frac{1}{a + 1}",
                        "conditions": ["a != -1", "a != 1"],
                    },
                }
            ],
            "special_cases": [
                {
                    "when": "a = -1",
                    "result": {"kind": "none", "symbols": ["x", "y"], "solutions": []},
                },
                {
                    "when": "a = 1",
                    "result": {
                        "kind": "parametric",
                        "symbols": ["x", "y"],
                        "solutions": [
                            {
                                "x": {"expression": "1 - y", "latex": "1 - y"},
                                "y": {"expression": "y", "latex": "y"},
                            }
                        ],
                        "free": ["y"],
                    },
                },
            ],
            "note": "at each parameter value the solutions are the rows whose conditions hold, "
            "except at the parameter values in special_cases, solved there",
        },
    ),
    (
        "integrate",
        {"expression": "1/x^2", "by": "x", "from": "1", "to": "a"},
        {
            "expression": "1 - 1/a",
            "latex": "1 - \\frac{1}{a}",
            "conditions": ["a > 0"],
            "note": "outside these conditions the integral is not given",
        },
    ),
    (
        "integrate",
        {"expression": "1/(x-a)", "by": "x", "from": "0", "to": "1"},
        {
            "expression": None,
            "latex": None,
            "cases": [
                {"expression": "ln(1 - a) - ln(-a)", "latex": "x", "conditions": ["a < 0"]},
                {"expression": "ln(a - 1) - ln(a)", "latex": "y", "conditions": ["a > 1"]},
            ],
        },
    ),
    (
        "solve",
        {"equations": "a*x = b", "for": "x"},
        {
            "kind": "parametric",
            "symbols": ["x"],
            "solutions": [{"x": _SOLVE_CELL}],
            "free": ["x"],
            "special_cases": [
                {
                    "when": "a = 0 and b = 0",
                    "result": {"kind": "all", "symbols": ["x"], "solutions": []},
                }
            ],
            "note": "at each parameter value the solutions are the rows whose conditions hold, "
            "except at the parameter values in special_cases, solved there",
        },
    ),
    (
        "solve",
        {"equations": "(x-1)*sin(x) = 0"},
        {
            "kind": "family",
            "symbols": ["x"],
            "solutions": [
                {"x": {"expression": "1", "latex": "1", "number": {"num": "1", "den": "1"}}}
            ],
            "parameter": "n",
            "families": ["2*pi*n", "2*pi*n + pi"],
        },
    ),
    (
        "solve",
        {"equations": "sin(x) = a"},
        {
            "kind": "family",
            "symbols": ["x"],
            "solutions": [],
            "parameter": "n",
            "families": ["2*pi*n + asin(a)", "2*pi*n - asin(a) + pi"],
            "conditions": ["-1 <= a", "a <= 1"],
            "note": "at each parameter value the solutions are the rows whose conditions hold, "
            "except at the parameter values in special_cases, solved there",
        },
    ),
    (
        "solve",
        {"equations": "cos(x) = x"},
        {
            "kind": "numeric",
            "symbols": ["x"],
            "solutions": [
                {
                    "x": {
                        "expression": None,
                        "latex": None,
                        "number": {"approx": "0.7390851332151606416553120876738734"},
                        "note": "not expressed in closed form",
                    }
                }
            ],
            "complete": False,
            "note": "found numerically on [-1000, 1000]; other solutions may exist",
        },
    ),
    (
        "solve",
        {"equations": "x^2 + a^2 = 0"},
        {
            "kind": "none",
            "symbols": ["x"],
            "solutions": [],
            "note": "no solution for generic parameter values; parameter values that break the "
            "conditions are not analysed",
        },
    ),
    (
        "solve",
        {"equations": "z^2 + 1 = 0", "domain": "complex"},
        {
            "kind": "finite",
            "symbols": ["z"],
            "solutions": [
                {
                    "z": {
                        "expression": "-i",
                        "latex": "- i",
                        "complex": {
                            "re": {"num": "0", "den": "1"},
                            "im": {"num": "-1", "den": "1"},
                        },
                    }
                }
            ],
        },
    ),
    (
        "integrate",
        {"expression": "x^2"},
        {
            "expression": "x^3/3",
            "latex": "x",
            "outside_grammar": ["exp_polar", "i"],
            "note": "the constant of integration is omitted; the result is not real; "
            "`i` is the imaginary unit",
        },
    ),
    (
        "simplify",
        {"expression": "x"},
        {"expression": "2", "latex": "2", "number": {"num": "2", "den": "1"}, "note": "n"},
    ),
    (
        "solve",
        {"equations": "x*y = 0; x*z = 0", "for": "x,y,z"},
        {
            "kind": "parametric",
            "symbols": ["x", "y", "z"],
            "solutions": [{"x": _SOLVE_CELL, "y": _SOLVE_CELL, "z": _SOLVE_CELL}],
            "free": ["x"],
            "complete": False,
            "note": "a conditional solution could not be verified and was omitted; "
            "other solution components may exist",
        },
    ),
]


class FakeRunner:
    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result

    def call(
        self, op: str, args: Any, locale: str, steps: bool, deadline: float | None = None
    ) -> dict[str, Any]:
        return {"result": self.result, "steps": []}


def _kernel_keys_are_kept(doc: dict[str, Any], kernel: dict[str, Any]) -> None:
    for key in kernel:
        assert key in doc or (key == "number" and "value" in doc), f"{key} was dropped"
    for row_kernel, row_doc in zip(
        kernel.get("solutions", []), doc.get("solutions", []), strict=True
    ):
        for name, item in row_kernel.items():
            for key in item:
                present = key in row_doc[name] or (key == "number" and "value" in row_doc[name])
                assert present, f"{name}.{key} was dropped"


@pytest.mark.parametrize(("op", "args", "kernel"), KERNEL_RESULTS)
def test_no_kernel_key_is_dropped(op: str, args: dict[str, Any], kernel: dict[str, Any]) -> None:
    doc, code = execute(op, args, S, FakeRunner(kernel))
    assert code == 0, doc
    _kernel_keys_are_kept(doc, kernel)
    model = OPERATION[op].output_model
    assert set(doc) <= set(model.model_fields), set(doc) - set(model.model_fields)
    model.model_validate(doc)


@pytest.mark.parametrize(("op", "args", "kernel"), KERNEL_RESULTS)
def test_the_mcp_schema_accepts_every_kernel_shape(
    op: str, args: dict[str, Any], kernel: dict[str, Any]
) -> None:
    import asyncio

    from fastmcp import Client

    from behemath.mcp_surface import build_server

    async def go() -> Any:
        async with Client(build_server(S, FakeRunner(kernel))) as client:
            return await client.call_tool(OPERATION[op].tool, args, raise_on_error=False)

    result = asyncio.run(go())
    assert result.is_error is False, result
    _kernel_keys_are_kept(result.structured_content, kernel)


# --- human mode and substitute's string form -----------------------------------------------------


def test_human_solve_lines() -> None:
    from behemath.cli import solve_lines

    doc, _ = execute(
        "solve", {"equations": "a*x = b", "for": "x"}, S, FakeRunner(KERNEL_RESULTS[4][2])
    )
    lines = solve_lines(doc)
    assert lines[0] == "x = b/a  (when a != 0)"
    assert "when a = 0 and b = 0: every x" in lines  # fix round 4: special cases
    assert lines[-1].startswith("note: at each parameter value")
    doc, _ = execute("solve", {"equations": "sin(x) = a"}, S, FakeRunner(KERNEL_RESULTS[6][2]))
    assert "x = 2*pi*n + asin(a)" in solve_lines(doc)
    assert "n is an integer  (when -1 <= a, a <= 1)" in solve_lines(doc)
    doc, _ = execute("solve", {"equations": "cos(x) = x"}, S, FakeRunner(KERNEL_RESULTS[7][2]))
    lines = solve_lines(doc)
    assert lines[0] == "numeric, possibly incomplete" and lines[1].startswith("x ≈ 0.739085")
    assert lines[-1].startswith("note: found numerically")


def test_human_expression_never_hides_a_note(capsys: pytest.CaptureFixture[str]) -> None:
    from behemath.cli import app

    app.main(["integrate", "--expression", "log(x)"])
    out = capsys.readouterr().out
    assert "note:" in out and "ln" in out
    app.main(["integrate", "--expression", "x^2", "--from", "0", "--to", "2", "--places", "3"])
    assert capsys.readouterr().out.startswith("8/3\n≈ 2.667")


def test_substitute_values_as_a_string(capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from behemath.cli import app

    code = app.main(["substitute", "--expression", "x^2 + y", "--values", "x=3", "--json"])
    assert code == 0 and json.loads(capsys.readouterr().out)["expression"] == "y + 9"
    code = app.main(["substitute", "--expression", "x^2 + y", "--values", "x=3; y=a+1", "--json"])
    assert code == 0 and json.loads(capsys.readouterr().out)["expression"] == "a + 10"
    code = app.main(["substitute", "--expression", "x", "--values", "x 3", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert (
        code == 11
        and out["error"]["code"] == "invalid_input"
        and "x=3; y=a+1" in out["error"]["hint"]
    )


def test_substitute_values_object_and_string_in_execute(runner: Supervisor) -> None:
    assert ok(runner, "substitute", expression="x + y", values="x=1; y=2")["expression"] == "3"
    assert fail(runner, "substitute", expression="x", values="x=1; x=2")["code"] == "invalid_input"
