import json
import re
import time
from typing import Any

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.kernel.symbolic.ops import OPS, run
from tests.timing import budget

L = Limits()


def r(op: str, **args: Any) -> dict[str, Any]:
    """Run an op; `steps` and `locale` are taken out of the keyword arguments."""
    steps = bool(args.pop("steps", False))
    locale = args.pop("locale", "en")
    out = run(op, args, locale, L, steps)
    return out["result"] if not steps else out


def solve(
    equations: list[str] | str, for_: list[str] | None = None, domain: str = "real"
) -> dict[str, Any]:
    eqs = [equations] if isinstance(equations, str) else equations
    return r("solve", equations=eqs, **{"for": for_ or []}, domain=domain)


def exprs(result: dict[str, Any], name: str = "x") -> list[str | None]:
    return [s[name]["expression"] for s in result["solutions"]]


def test_ops_set() -> None:
    assert {
        "solve",
        "simplify",
        "expand",
        "factor",
        "differentiate",
        "integrate",
        "substitute",
    } == OPS


@pytest.mark.parametrize(
    ("op", "expression", "out"),
    [
        ("simplify", "(x^2 - 1) / (x - 1)", "x + 1"),
        ("simplify", "sin(x)^2 + cos(x)^2", "1"),
        ("simplify", "2x + 3x", "5*x"),
        ("expand", "(x + 1)^2", "x^2 + 2*x + 1"),
        ("expand", "(x + 2y)^3", "x^3 + 6*x^2*y + 12*x*y^2 + 8*y^3"),
        ("factor", "x^2 - 5x + 6", "(x - 3)*(x - 2)"),
        ("factor", "2x^2 + 4x", "2*x*(x + 2)"),
        ("factor", "x^4 - 1", "(x - 1)*(x + 1)*(x^2 + 1)"),
    ],
)
def test_rewrites(op: str, expression: str, out: str) -> None:
    assert r(op, expression=expression)["expression"] == out


def test_expression_result_shape() -> None:
    out = r("simplify", expression="sin(x)^2 + cos(x)^2")
    assert out == {"expression": "1", "latex": "1", "number": {"num": "1", "den": "1"}}
    out = r("expand", expression="(x + 1)^2")
    assert out == {"expression": "x^2 + 2*x + 1", "latex": "x^{2} + 2 x + 1"}


def test_differentiate() -> None:
    assert r("differentiate", expression="x^3", order=1)["expression"] == "3*x^2"
    assert (
        r("differentiate", expression="x^2 * sin(x)", order=2)["expression"]
        == "-x^2*sin(x) + 4*x*cos(x) + 2*sin(x)"
    )
    assert r("differentiate", expression="x^2 * y", by="y", order=1)["expression"] == "x^2"
    assert r("differentiate", expression="5", by="x", order=1)["expression"] == "0"
    with pytest.raises(InvalidInput, match="`by`") as caught:
        r("differentiate", expression="x * y", order=1)
    assert "x" in (caught.value.hint or "") and "y" in (caught.value.hint or "")
    with pytest.raises(InvalidInput):
        r("differentiate", expression="5", order=1)
    with pytest.raises(InvalidInput):
        r("differentiate", expression="x", by="x + 1", order=1)


def test_integrate() -> None:
    out = r("integrate", expression="x^2")
    assert out["expression"] == "x^3/3" and out["note"] == "the constant of integration is omitted"
    assert r("integrate", expression="cos(2x)")["expression"] == "sin(2*x)/2"
    assert r("integrate", expression="1/x")["expression"] == "ln(x)"
    out = r("integrate", expression="x^2", **{"from": "0", "to": "3"})
    assert (
        out["expression"] == "9" and out["number"] == {"num": "9", "den": "1"} and "note" not in out
    )
    out = r("integrate", expression="sqrt(x)", **{"from": "0", "to": "2"})
    assert out["expression"] == "4*sqrt(2)/3" and out["number"]["approx"].startswith(
        "1.8856180831641267"
    )
    assert r("integrate", expression="exp(-x)", **{"from": "0", "to": "inf"})["expression"] == "1"
    assert (
        r("integrate", expression="x * y", by="y", **{"from": "0", "to": "2"})["expression"]
        == "2*x"
    )


def test_integrate_failures() -> None:
    with pytest.raises(MathError, match="does not converge"):
        r("integrate", expression="1/x", **{"from": "0", "to": "1"})
    with pytest.raises(MathError, match="no closed-form"):
        r("integrate", expression="sin(x) / x^x")
    with pytest.raises(InvalidInput):
        r("integrate", expression="x", **{"from": "0"})
    with pytest.raises(InvalidInput):
        r("integrate", expression="x", **{"from": "0", "to": "x"})


def test_integrate_special_function_is_flagged() -> None:
    out = r("integrate", expression="exp(-x^2)")
    assert out["expression"] == "sqrt(pi)*erf(x)/2" and out["outside_grammar"] == ["erf"]


def test_substitute() -> None:
    assert r("substitute", expression="x^2 + y", values={"x": "3"})["expression"] == "y + 9"
    out = r("substitute", expression="x^2 + y", values={"x": "3", "y": "1/2"})
    assert out["expression"] == "19/2" and out["number"] == {"num": "19", "den": "2"}
    assert (
        r("substitute", expression="x + 2y", values={"x": "y", "y": "x"})["expression"] == "2*x + y"
    )  # simultaneous
    assert (
        r("substitute", expression="x * 2", values={"x": "1,5"}, locale="ru")["expression"] == "3"
    )
    with pytest.raises(InvalidInput):
        r("substitute", expression="x", values={})
    with pytest.raises(InvalidInput):
        r("substitute", expression="x", values={"2x": "1"})


def test_solve_linear_and_quadratic() -> None:
    out = solve("2x + 1 = 7")
    assert out["kind"] == "finite" and out["symbols"] == ["x"]
    assert out["solutions"] == [
        {"x": {"expression": "3", "latex": "3", "number": {"num": "3", "den": "1"}}}
    ]
    assert exprs(solve("x^2 - 5x + 6 = 0")) == ["2", "3"]
    out = solve("x^2 = 2")
    assert exprs(out) == ["-sqrt(2)", "sqrt(2)"]
    assert out["solutions"][1]["x"]["number"]["approx"].startswith("1.4142135623730950488")
    assert exprs(solve("(x - 1)*(x - 2)*(x - 3) = 0")) == ["1", "2", "3"]


def test_solve_none_all_and_excluded_points() -> None:
    assert solve("x^2 + 1 = 0") == {"kind": "none", "symbols": ["x"], "solutions": []}
    assert solve("x = x + 1")["kind"] == "none"
    assert solve("2(x + 1) = 2x + 2", ["x"])["kind"] == "all"
    assert solve("x / (x - 1) = 1 / (x - 1)")["kind"] == "none"  # x = 1 is not allowed
    assert solve("sqrt(x) = -1")["kind"] == "none"
    assert solve("2 = 2")["kind"] == "all" and solve("2 = 3")["kind"] == "none"


def test_solve_complex_domain() -> None:
    out = solve("z^2 + 2z + 5 = 0", domain="complex")
    assert exprs(out, "z") == ["-1 - 2*i", "-1 + 2*i"]
    first = out["solutions"][0]["z"]
    assert first["complex"] == {"re": {"num": "-1", "den": "1"}, "im": {"num": "-2", "den": "1"}}
    assert "number" not in first
    assert len(solve("z^3 = 1", domain="complex")["solutions"]) == 3


def test_solve_transcendental() -> None:
    assert exprs(solve("exp(x) = 5")) == ["ln(5)"]
    assert exprs(solve("2^x = 8")) == ["3"]
    assert exprs(solve("ln(x) = 2")) == ["exp(2)"]
    assert exprs(solve("abs(x - 2) = 3")) == ["-1", "5"]
    assert exprs(solve("sqrt(x + 1) = x - 1")) == ["3"]


def test_solve_family() -> None:
    out = solve("sin(x) = 0")
    assert out["kind"] == "family" and out["parameter"] == "n" and out["solutions"] == []
    assert out["families"] == ["2*pi*n", "2*pi*n + pi"]  # SymPy 1.14 prints pi before n
    assert solve("tan(x) = 1")["families"] == ["pi*n + pi/4"]


def test_solve_with_parameters() -> None:
    assert exprs(solve("a*x = b", ["x"])) == ["b/a"]
    assert len(solve("a*x^2 + b*x + c = 0", ["x"])["solutions"]) == 2
    with pytest.raises(InvalidInput, match="`for`") as caught:
        solve("a*x = b")
    assert "a" in (caught.value.hint or "")
    with pytest.raises(InvalidInput):
        solve("x = 1", ["y"])


def test_solve_roots_without_a_closed_form() -> None:
    out = solve("x^5 - x - 1 = 0")
    assert out["kind"] == "finite" and len(out["solutions"]) == 1
    root = out["solutions"][0]["x"]
    assert root["expression"] is None and root["latex"] is None
    assert (
        root["number"]["approx"] == "1.1673039782614186842560458998548421807205603715255"
    )  # 50 digits, rounded
    assert "x^5 - x - 1" in root["note"]


def test_solve_cubic_with_three_real_roots() -> None:
    out = solve("x^3 - 3x + 1 = 0")
    assert out["kind"] == "finite"
    values = [s["x"]["number"]["approx"][:8] for s in out["solutions"]]
    assert values == ["-1.87938", "0.347296", "1.532088"]


def test_solve_no_closed_form() -> None:
    # One real equation falls back to a numeric search (fix round 1, I8); these cannot.
    with pytest.raises(MathError, match="no closed-form solution") as caught:
        solve("z * exp(z) = cos(z)", domain="complex")
    assert caught.value.hint
    with pytest.raises(MathError, match="no closed-form solution"):
        solve("floor(x) = 2")
    assert solve("x * exp(x) = cos(x)")["kind"] == "numeric"
    with pytest.raises(InvalidInput, match="not an equation"):
        solve("x^2 - 4")


def test_solve_interval_is_a_set() -> None:
    out = solve("abs(x) = x")
    assert out["kind"] == "set" and out["solutions"] == [] and out["description"] == "x >= 0"


def test_solve_systems() -> None:
    out = solve(["x + y = 3", "x - y = 1"])
    assert out["kind"] == "finite" and out["symbols"] == ["x", "y"]
    assert [(s["x"]["expression"], s["y"]["expression"]) for s in out["solutions"]] == [("2", "1")]
    assert solve(["x + y = 3", "x + y = 4"])["kind"] == "none"
    out = solve(["x + y = 3", "2x + 2y = 6"])
    assert out["kind"] == "parametric" and out["free"] == ["y"]
    assert (out["solutions"][0]["x"]["expression"], out["solutions"][0]["y"]["expression"]) == (
        "3 - y",
        "y",
    )
    out = solve(["x * y = 6", "x + y = 5"])
    assert [(s["x"]["expression"], s["y"]["expression"]) for s in out["solutions"]] == [
        ("2", "3"),
        ("3", "2"),
    ]
    assert solve(["x^2 + y^2 + 1 = 0", "x = y"])["kind"] == "none"
    out = solve(["x + y + z = 6", "x = y", "z = 3"])
    assert [out["solutions"][0][n]["expression"] for n in ("x", "y", "z")] == ["3/2", "3/2", "3"]
    with pytest.raises(MathError, match="no closed-form"):
        solve(["sin(x) + y = 0", "exp(y) = x"])


def test_steps() -> None:
    out = r("expand", steps=True, expression="(x + 1)^2")
    assert out["steps"] == [
        {"op": "parse", "inputs": ["(x + 1)^2"], "result": "(x + 1)^2"},
        {"op": "expand", "inputs": ["(x + 1)^2"], "result": "x^2 + 2*x + 1"},
    ]
    out = r("differentiate", steps=True, expression="x^3", order=2)
    assert out["steps"][-1] == {
        "op": "differentiate",
        "inputs": ["x^3"],
        "result": "6*x",
        "note": "by x, order 2",
    }
    out = run("solve", {"equations": ["x^2 = 4"], "for": [], "domain": "real"}, "en", L, True)
    assert [s["op"] for s in out["steps"]] == ["parse", "solve"]
    assert out["steps"][-1]["result"] == "x = -2; x = 2" and out["steps"][-1]["note"] == "for x"
    out = r("substitute", steps=True, expression="x + 1", values={"x": "2"})
    assert [s["op"] for s in out["steps"]] == ["parse", "substitute", "evaluate"]
    assert run("expand", {"expression": "x"}, "en", L, False)["steps"] == []


def test_limits_reach_the_translator() -> None:
    with pytest.raises(LimitExceeded):
        r("expand", expression="(x + 1)^100000")
    with pytest.raises(LimitExceeded):
        r("simplify", expression="x + " * 1500 + "x")


def test_solve_drops_roots_outside_the_real_domain() -> None:
    # SymPy 1.14 solveset returns {-1, 3}; ln(-1) is not real, so -1 is extraneous.
    assert exprs(solve("ln(x) + ln(x - 2) = ln(3)")) == ["3"]
    assert exprs(solve("ln(x) + ln(x - 2) = ln(3)", domain="complex")) == ["3"]


def test_solve_with_a_parameter_inside_a_periodic_function_keeps_every_family() -> None:
    # `sympy.solve` returns only the principal values asin(a) and pi - asin(a).
    out = solve("sin(x) = a", ["x"])
    assert out["kind"] == "family" and out["conditions"] == ["-1 <= a", "a <= 1"]
    assert out["families"] == ["2*pi*n + asin(a)", "2*pi*n - asin(a) + pi"]
    assert "no special parameter value found" in out["note"]  # fix round 4
    out = solve("exp(z) = 5", domain="complex")
    assert out["kind"] == "family" and out["families"] == ["2*i*pi*n + ln(5)"]


def test_family_parameter_avoids_the_unknowns_name() -> None:
    out = solve("sin(n) = 0")
    assert out["parameter"] == "k" and out["families"] == ["2*pi*k", "2*pi*k + pi"]


def test_periodic_system_is_refused_not_truncated() -> None:
    with pytest.raises(MathError, match="infinitely many") as caught:
        solve(["sin(x) = y", "y = 1/2"])
    assert caught.value.hint


def test_solve_checks_every_candidate() -> None:
    assert exprs(solve("(x^2 - 4) / (x - 2) = 0")) == ["-2"]
    assert solve("1/(x - 1) + 1/(x + 1) = 2/(x^2 - 1)")["kind"] == "none"
    assert exprs(solve("sqrt(x) + 2 = x")) == ["4"]
    assert exprs(solve("abs(2x - 1) = abs(x + 2)")) == ["-1/3", "3"]
    out = solve(["x^2 + y^2 = 25", "x - y = 1"])
    assert [(s["x"]["expression"], s["y"]["expression"]) for s in out["solutions"]] == [
        ("-3", "-4"),
        ("4", "3"),
    ]


def test_solve_name_checks() -> None:
    with pytest.raises(InvalidInput, match="twice"):
        solve("x = 1", ["x", "x"])
    with pytest.raises(InvalidInput, match="not a variable name"):
        solve("x = 1", ["pi"])
    assert solve("x = x + 1", ["x"])["kind"] == "none"


def test_complex_roots_without_a_closed_form() -> None:
    out = solve("x^5 - x - 1 = 0", domain="complex")
    roots = [s["x"] for s in out["solutions"]]
    assert len(roots) == 5 and all(r["expression"] is None and r["note"] for r in roots)
    assert sum("complex" in r for r in roots) == 4 and "number" in roots[-1]


def test_undefined_results_are_math_errors() -> None:
    with pytest.raises(MathError, match="division by zero"):
        r("substitute", expression="1/x", values={"x": "0"})
    with pytest.raises(MathError, match="does not converge"):
        r("integrate", expression="sin(x)", **{"from": "0", "to": "inf"})
    with pytest.raises(MathError, match="does not converge"):
        r("integrate", expression="1/x", **{"from": "-1", "to": "1"})


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("simplify", {"expression": "(x^2 - 1) / (x - 1)"}),
        ("expand", {"expression": "(x + 1)^3"}),
        ("factor", {"expression": "x^2 - 1"}),
        ("differentiate", {"expression": "x^2 * sin(x)", "order": 2}),
        ("integrate", {"expression": "exp(-x^2)"}),
        ("integrate", {"expression": "sqrt(x)", "from": "0", "to": "2"}),
        ("substitute", {"expression": "x^2 + y", "values": {"x": "3", "y": "1/2"}}),
        ("solve", {"equations": ["x^5 - x - 1 = 0"], "for": [], "domain": "complex"}),
        ("solve", {"equations": ["sin(x) = 0"], "for": [], "domain": "real"}),
        ("solve", {"equations": ["abs(x) = x"], "for": [], "domain": "real"}),
        ("solve", {"equations": ["x + y = 3", "2x + 2y = 6"], "for": [], "domain": "real"}),
    ],
)
def test_output_is_json(op: str, args: dict[str, Any]) -> None:
    out = run(op, args, "en", L, True)
    assert json.loads(json.dumps(out, allow_nan=False)) == out


def test_unknown_op_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="unknown symbolic operation"):
        run("nope", {}, "en", L, False)


# --- fix round 1 -----------------------------------------------------------------------------


def approx(cell: dict[str, Any]) -> str:
    return str(cell["number"]["approx"])


def test_c1_no_non_real_values_in_the_real_domain() -> None:
    out = solve("x^2 + a^2 = 0", ["x"])
    assert out["kind"] == "none" and out["solutions"] == []
    assert [c["when"] for c in out["special_cases"]] == ["a = 0"]  # fix round 4: x = 0 there
    assert exprs(out["special_cases"][0]["result"]) == ["0"]
    out = solve(["x^3 + y = 0", "y = x - 1"])
    assert out["kind"] == "finite" and len(out["solutions"]) == 1
    row = out["solutions"][0]
    assert approx(row["x"]).startswith("0.682327803828019327369")
    assert approx(row["y"]).startswith("-0.317672196171980672630")
    assert "complex" not in row["x"] and "complex" not in row["y"]


def test_c2_piecewise_roots_are_unpacked_with_their_conditions() -> None:
    out = solve("abs(x) = a", ["x"])
    assert out["kind"] == "parametric" and exprs(out) == ["-a", "a"]
    assert "a > 0" in out["solutions"][0]["x"]["conditions"]
    assert "a >= 0" in out["solutions"][1]["x"]["conditions"]
    assert exprs(solve("abs(x) = 2a", ["x"])) == ["-2*a", "2*a"]
    assert exprs(solve("abs(x) + a = 0", ["x"])) == ["-a", "a"]
    found = sorted(str(e) for e in exprs(solve("abs(x - 1) = abs(a)", ["x"])))
    assert found == ["1 - abs(a)", "abs(a) + 1"]


def test_c3_empty_answers_from_sympy_are_not_trusted() -> None:
    out = solve(["y = x^5 - x", "y = 1"])
    assert out["kind"] == "finite" and len(out["solutions"]) == 1
    row = out["solutions"][0]
    assert approx(row["x"]) == "1.1673039782614186842560458998548421807205603715255"
    assert row["y"]["expression"] == "1"
    assert len(solve(["y = x^5 - x", "y = 1"], domain="complex")["solutions"]) == 5
    with pytest.raises(MathError) as caught:
        solve(["exp(x) + y = 0", "y = 1"])
    assert caught.value.hint


def test_i1_real_roots_of_a_system_carry_numbers() -> None:
    out = solve(["y = x^3 - 3x", "y = -1"])
    assert out["kind"] == "finite" and len(out["solutions"]) == 3
    for row in out["solutions"]:
        assert "number" in row["x"] and "complex" not in row["x"]
        assert row["x"]["expression"] is None and "closed form" in row["x"]["note"]
        assert row["y"]["expression"] == "-1"


def test_i2_non_real_roots_carry_complex_numbers() -> None:
    out = solve("x^4 + x + 1 = 0", domain="complex")
    assert len(out["solutions"]) == 4
    for row in out["solutions"]:
        assert set(row["x"]["complex"]) == {"re", "im"}
    text = json.dumps(out)
    assert not re.search(r'"-0(\.0*)?"', text)


def test_i3_parameter_conditions() -> None:
    note = (
        "at each parameter value the solutions are the rows whose conditions hold, "
        "except at the parameter values in special_cases, solved there"
    )  # fix round 4: special values are analysed
    out = solve("a*x = b", ["x"])
    assert out["kind"] == "parametric" and out["note"] == note
    assert [(c["when"], c["result"]["kind"]) for c in out["special_cases"]] == [
        ("a = 0 and b = 0", "all")
    ]
    assert out["solutions"][0]["x"]["conditions"] == ["a != 0"]
    out = solve("x^2 = a", ["x"])
    assert exprs(out) == ["-sqrt(a)", "sqrt(a)"]
    assert all(s["x"]["conditions"] == ["a >= 0"] for s in out["solutions"])
    out = solve("sqrt(x) = a", ["x"])
    assert exprs(out) == ["a^2"] and "a >= 0" in out["solutions"][0]["x"]["conditions"]
    out = solve(["a*x + y = 1", "x - y = 0"], ["x", "y"])
    assert out["kind"] == "parametric" and exprs(out) == ["1/(a + 1)"]
    assert out["solutions"][0]["x"]["conditions"] == ["a != -1"]  # normalised in fix round 3


def test_i4_the_imaginary_unit_outside_the_complex_domain() -> None:
    with pytest.raises(MathError, match="not a real number") as caught:
        r("substitute", expression="sqrt(x)", values={"x": "-1"})
    assert "i" in (caught.value.hint or "")
    with pytest.raises(MathError, match="not a real number"):
        r("simplify", expression="ln(-1)")
    out = r("integrate", expression="exp(x^3)")
    assert "i" in out["outside_grammar"] and "imaginary unit" in out["note"]


def test_i5_no_sympy_reprs_anywhere() -> None:
    out = solve("(x - 1)*sin(x) = 0")
    assert out["kind"] == "family" and exprs(out) == ["1"]
    assert out["families"] == ["2*pi*n", "2*pi*n + pi"]
    calls = [
        ("sin(x) = a", ["x"], "real"),
        ("(x - 1)*sin(x) = 0", None, "real"),
        ("abs(x) = x", None, "real"),
        ("exp(z) = a", ["z"], "complex"),
        ("tan(x) = 1", None, "real"),
        ("x^5 - x - 1 = 0", None, "complex"),
    ]
    for equation, for_, domain in calls:
        try:
            out = run(
                "solve",
                {"equations": [equation], "for": for_ or [], "domain": domain},
                "en",
                L,
                True,
            )
        except MathError:
            continue
        text = json.dumps(out)
        for bad in ("Lambda", "ImageSet", "ConditionSet", "Dummy", "Complement"):
            assert bad not in text, (equation, text)
        assert not re.search(r"\boo\b", text) and not re.search(r"(?<!\w)_\w", text), text


def test_i6_logarithms_in_antiderivatives_state_their_domain() -> None:
    for expression in ("1/x", "1/(x^2 - 1)"):
        out = r("integrate", expression=expression)
        assert "ln(abs(u))" in out["note"] and "constant of integration" in out["note"]
    assert r("integrate", expression="x^2")["note"] == "the constant of integration is omitted"


def test_i7_odd_roots_of_negative_numbers_are_real() -> None:
    out = solve("x^(1/3) = -2")
    assert exprs(out) == ["-8"] and "taken as real" in out["note"]
    assert exprs(solve("x^(2/3) = 4")) == ["-8", "8"]


def test_i8_numeric_fallback() -> None:
    out = solve("2^x = x^2")
    assert out["kind"] == "numeric" and out["complete"] is False
    assert "found numerically on [-1000, 1000]" in out["note"]
    cells = [s["x"] for s in out["solutions"]]
    assert approx(cells[0]).startswith("-0.76666469596212309311120442251031484800667534666983")
    assert [c["expression"] for c in cells[1:]] == ["2", "4"]
    out = solve("cos(x) = x")
    assert [approx(s["x"])[:22] for s in out["solutions"]] == ["0.73908513321516064165"]
    out = solve("exp(x) = x + 2")
    assert [approx(s["x"])[:20] for s in out["solutions"]] == [
        "-1.84140566043696063",
        "1.146193220620582585",
    ]


def test_i9_high_degree_polynomials_are_fast() -> None:
    for equation, count in (("x^8 - x - 1 = 0", 8), ("x^7 - 7x + 3 = 0", 7)):
        start = time.perf_counter()
        out = solve(equation, domain="complex")
        assert time.perf_counter() - start < budget(2) and len(out["solutions"]) == count


def test_minor_fixes() -> None:
    assert exprs(solve(["x = 1", "x = 1"])) == ["1"]
    with pytest.raises(InvalidInput, match="inequalities are not supported") as caught:
        solve("x > 1")
    assert caught.value.hint
    assert "not expressed in closed form" in solve("x^5 - x - 1 = 0")["solutions"][0]["x"]["note"]
    assert r("factor", expression="360")["expression"] == "2^3*3^2*5"
    assert r("factor", expression="-360")["expression"] == "-2^3*3^2*5"
    assert r("factor", expression="7")["expression"] == "7"
    assert r("factor", expression="0")["expression"] == "0"
    assert r("factor", expression="1")["expression"] == "1"
    assert r("factor", expression="360")["number"] == {"num": "360", "den": "1"}
    with pytest.raises(LimitExceeded) as limit:
        r("factor", expression="1" + "0" * 40 + "1")
    assert limit.value.hint


def test_condition_sampling_survives_undefined_sides() -> None:
    # The sample grid holds a = 2, where `1/(a - 2) >= 0` compares zoo (SymPy raises TypeError).
    out = solve("x^2 = 1/(a - 2)", ["x"])
    assert out["kind"] == "parametric" and len(out["solutions"]) == 2
    assert all(s["x"]["conditions"] == ["a > 2"] for s in out["solutions"])  # fix round 3


def test_denominators_cancelled_by_sympy_still_exclude_points() -> None:
    # SymPy evaluates (x - 2)^2/(x - 2) to x - 2 and x/x to 1 while translating.
    assert solve("(x - 2)^2/(x - 2) = 0")["kind"] == "none"
    out = solve("x/x = 1")
    assert out["kind"] == "set"
    assert out["description"] == "x != 0" and out["excluded"] == ["0"]
    assert exprs(solve("x*(x - 1)/(x - 1) = 1")) == []
    out = solve("a*x/a = 1", ["x"])
    assert exprs(out) == ["1"] and out["solutions"][0]["x"]["conditions"] == ["a != 0"]


# --- fix round 2 -----------------------------------------------------------------------------


def test_numeric_search_keeps_the_roots_nearest_to_zero() -> None:
    start = time.perf_counter()
    out = solve("x * exp(x) = cos(x)")
    assert time.perf_counter() - start < budget(2)
    values = [float(approx(s["x"])) for s in out["solutions"]]
    assert len(values) == 40 and values == sorted(values)
    # 0.51775736368245829832…; the float 0.5177573636824583 is that value rounded.
    assert any(approx(s["x"]).startswith("0.517757363682458") for s in out["solutions"])
    assert max(values) < 1  # the window around 0: every positive-side root is the one root
    assert -max(abs(v) for v in values) == values[0] and values[0] > -200
    assert out["note"] == (
        "found numerically on [-1000, 1000]; showing the 40 solutions nearest to 0; "
        "other solutions exist"
    )
    out = solve("cos(x) = x")
    assert [approx(s["x"]) for s in out["solutions"]] == [
        "0.73908513321516064165531208767387340401341175890076"
    ]
    assert out["note"] == "found numerically on [-1000, 1000]; other solutions may exist"


def test_conditions_implied_by_another_are_dropped() -> None:
    out = solve("abs(x) = a", ["x"])
    assert [s["x"]["conditions"] for s in out["solutions"]] == [["a > 0"], ["a >= 0"]]
    out = solve("abs(x) + a = 0", ["x"])
    assert [s["x"]["conditions"] for s in out["solutions"]] == [["a <= 0"], ["a < 0"]]
    out = solve("sqrt(x) = a", ["x"])
    assert out["solutions"][0]["x"]["conditions"] == ["a >= 0"]


# --- fix round 3 (review 2) -------------------------------------------------------------------
#
# `independent` re-reads the printed answer with SymPy's own parser (test code only) and checks
# it at many parameter values, under the real reading of odd roots, as the reviewer did.

import itertools as _it  # noqa: E402

import sympy as _sp  # noqa: E402
from sympy.parsing.sympy_parser import parse_expr as _parse  # noqa: E402

_GRID = [
    _sp.Rational(v)
    for v in ("-1000", "-7", "-3", "-2", "-1", "-1/2", "-1/4", "-1/5", "-1/1000", "0", "1/1000",
              "1/5", "1/4", "1/2", "1", "5/4", "2", "3", "7", "1000")
]  # fmt: skip


def _sym(text: str, names: dict[str, Any]) -> Any:
    text = re.sub(r"\bln\(", "log(", text.replace("^", "**"))
    text = re.sub(r"\bi\b", "I", re.sub(r"\be\b", "E", text))
    return _parse(text, local_dict={**names, "I": _sp.I, "E": _sp.E}, evaluate=True)


def _realread(e: Any) -> Any:
    return e.replace(
        lambda n: n.is_Pow and n.exp.is_Rational and not n.exp.is_Integer and n.exp.q % 2 == 1
        and n.base.free_symbols,
        lambda n: _sp.sign(n.base) ** n.exp.p * _sp.Abs(n.base) ** n.exp,
    )  # fmt: skip


def _holds(text: str, names: dict[str, Any], point: dict[Any, Any]) -> bool:
    for part in text.split(" or "):
        if " and " in part and part.startswith("(") and part.endswith(")"):
            part = part[1:-1]
        if all(bool(_sym(c, names).subs(point)) for c in part.split(" and ")):
            return True
    return False


def independent(equations: list[str], unknowns: list[str], out: dict[str, Any]) -> int:
    """Every row solves every equation at every grid point meeting its conditions; rows tested."""
    names: dict[str, Any] = {}
    sides = []
    for eq in equations:
        left, right = eq.split("=")
        for t in (left, right):
            for n in re.findall(r"[A-Za-z_]\w*", t):
                if n not in ("sqrt", "ln", "exp", "sin", "cos", "tan", "abs", "e", "pi", "i"):
                    names.setdefault(n, _sp.Symbol(n, real=True))
        names["abs"] = _sp.Abs
        sides.append(_realread(_sym(left, names) - _sym(right, names)))
    tested = 0
    for row in out["solutions"]:
        conditions = next(iter(row.values())).get("conditions", [])
        values = {names[u]: _sym(row[u]["expression"], names) for u in unknowns}
        params = sorted(
            {s for v in values.values() for s in v.free_symbols}
            | {names[n] for c in conditions for n in re.findall(r"[A-Za-z_]\w*", c) if n in names},
            key=str,
        )
        for combo in _it.islice(_it.product(_GRID, repeat=len(params)), 3000):
            point = dict(zip(params, combo, strict=True))
            try:
                if not all(_holds(c, names, point) for c in conditions):
                    continue
            except TypeError:
                continue
            at = {u: v.subs(point) for u, v in values.items()}
            full = {**point, **at}
            for side in sides:
                res = _sp.N(side.xreplace(full), 60)
                assert abs(res) < 1e-40, (row, point, res)
            tested += 1
    return tested


def test_c1_parametric_rows_are_checked_at_parameter_values() -> None:
    for equation in ("sqrt(x+a)=x", "sqrt(x)=x-a", "sqrt(x+a)=x-a", "sqrt(x)=x+a",
                     "sqrt(1-x)=x-a", "sqrt(x-a)=sqrt(x)-1", "x*sqrt(x)=a"):  # fmt: skip
        out = solve(equation, ["x"])
        assert independent([equation], ["x"], out) > 0, equation
        assert "i" not in re.findall(r"\b\w+\b", json.dumps(out["solutions"])), out
    out = solve("sqrt(x+a)=x", ["x"])
    rows = {s["x"]["expression"]: s["x"]["conditions"] for s in out["solutions"]}
    assert rows["1/2 - sqrt(4*a + 1)/2"] == ["-1/4 <= a", "a <= 0"]
    assert rows["sqrt(4*a + 1)/2 + 1/2"] == ["a >= -1/4"]
    out = solve("sqrt(1-x)=x-a", ["x"])
    assert len(out["solutions"]) == 1 and out["solutions"][0]["x"]["conditions"] == ["a <= 1"]
    out = solve("x*sqrt(x)=a", ["x"])
    assert exprs(out) == ["a^(2/3)"] and out["solutions"][0]["x"]["conditions"] == ["a >= 0"]


def test_c2_parametric_none_needs_proof() -> None:
    for equation in ("sqrt(x)+a=0", "sqrt(x)=-a"):
        out = solve(equation, ["x"])
        assert exprs(out) == ["a^2"] and out["solutions"][0]["x"]["conditions"] == ["a <= 0"]
    out = solve("x^7+a=0", ["x"])
    assert independent(["x^7+a=0"], ["x"], out) >= 15  # a row for every grid value of a
    for equation, unknown in (("x^5+a*x+1=0", "x"), ("x^5-x+a=0", "x"),
                              ("x^9+a*x^4+b*x+c=0", "x")):  # fmt: skip
        with pytest.raises(MathError, match="general parameter values") as caught:
            solve(equation, [unknown])
        assert caught.value.hint
    assert solve("x^2+a^2=0", ["x"])["kind"] == "none"  # roots ±i*a: proven for a != 0


def test_c3_odd_fractional_powers_keep_every_real_root() -> None:
    cases = {
        "x^(3/5)=-8": ["-32"], "x^(5/3)=-32": ["-8"], "x^(1/3)=x": ["-1", "0", "1"],
        "x^(1/3)+x^(1/2)=2": ["1"], "(x-1)^(2/3)=1": ["0", "2"], "x^(2/3)=4": ["-8", "8"],
        "x^(4/3)=16": ["-8", "8"], "x^(2/5)=4": ["-32", "32"], "x^(1/5)=x^(1/3)": ["-1", "0", "1"],
    }  # fmt: skip
    for equation, expected in cases.items():
        out = solve(equation)
        assert out["kind"] == "finite" and exprs(out) == expected, (equation, out)
        assert "complete" not in out


def test_c4_real_points_of_sums_of_squares() -> None:
    def rows(out: dict[str, Any]) -> list[tuple[str, ...]]:
        return [tuple(s[n]["expression"] for n in out["symbols"]) for s in out["solutions"]]

    assert rows(solve("(x-1)^2+(y-2)^2=0", ["x", "y"])) == [("1", "2")]
    assert rows(solve("x^2+y^2=0", ["x", "y"])) == [("0", "0")]
    out = solve(["(x-1)^2+(y-2)^2+z^2=0", "x+y+z=3"], ["x", "y", "z"])
    assert rows(out) == [("1", "2", "0")]
    assert solve("x^2+y^2+1=0", ["x", "y"])["kind"] == "none"


def test_c5_every_component_of_a_positive_dimensional_system() -> None:
    out = solve(["x*y=0", "x*z=0"], ["x", "y", "z"])
    found = sorted(tuple(s[n]["expression"] for n in "xyz") for s in out["solutions"])
    assert found == [("0", "y", "z"), ("x", "0", "0")] and out.get("complete") is not False
    out = solve(["(x-y)^2=0", "x^2=y^2"], ["x", "y"])
    assert [tuple(s[n]["expression"] for n in "xy") for s in out["solutions"]] == [("y", "y")]


def test_c6_identities_hold_on_their_domain_only() -> None:
    cases = {
        "ln(x^2)=2*ln(x)": "x > 0", "ln(x)+ln(1/x)=0": "x > 0",
        "sqrt(x-1)^2=x-1": "x >= 1", "sqrt(-x)^2=-x": "x <= 0",
        "x^(3/2)=x*sqrt(x)": "x >= 0", "ln(x)-ln(x)=0": "x > 0",
        "sqrt(x)-sqrt(x)=0": "x >= 0", "sqrt(x)*sqrt(x)=x": "x >= 0",
        "exp(ln(x))=x": "x > 0", "0*ln(x)=0": "x > 0",
    }  # fmt: skip
    for equation, description in cases.items():
        out = solve(equation)
        assert (out["kind"], out.get("description")) == ("set", description), equation
    assert solve("2(x + 1) = 2x + 2")["kind"] == "all"
    with pytest.raises(MathError):
        solve("ln(x^2)=2*ln(x)", domain="complex")
    assert exprs(solve("sqrt(x)^2 = x^2 - 2")) == ["2"]  # -1 is outside sqrt's domain
    assert exprs(solve("ln(x) - ln(x) + x^2 = 4")) == ["2"]


_SIN = "2.852341894450091648325219940702758448066852520466"
_CBRT = "0.58244007115820753370474700414853267063685247895131"


def test_c7_numeric_roots_are_right_to_every_printed_digit() -> None:
    out = solve("sin(x) = x/10")
    found = [s["x"]["number"].get("approx") for s in out["solutions"]]
    assert _SIN in found and "-" + _SIN in found and len(found) == 7
    assert [approx(s["x"]) for s in solve("x^(1/3) = cos(x)")["solutions"]] == [_CBRT]


def test_i1_output_limit() -> None:
    start = time.perf_counter()
    with pytest.raises(LimitExceeded, match="too large") as caught:
        r("expand", expression="(1+x)^5000")
    assert time.perf_counter() - start < budget(1) and "limit is 2000000" in (
        caught.value.hint or ""
    )
    small = Limits(max_output_chars=100_000)
    with pytest.raises(LimitExceeded, match="too large"):
        run("expand", {"expression": "(x+y+z)^120"}, "en", small, False)


def test_i2_numeric_fallback_after_any_exact_failure() -> None:
    cases = {
        "sin(x)/x=1/2": ["-1.89549426703398094714403573809", "1.89549426703398094714403573809"],
        "exp(x)=1/(x-2)": ["2.12002823898764122948468797527"],
        "x=1/ln(x)": ["1.76322283435189671022520177695"],
        "1/(x-1)=exp(x)": ["1.27846454276107379510935873902"],
    }
    for equation, prefixes in cases.items():
        out = solve(equation)
        assert out["kind"] == "numeric" and out["complete"] is False, equation
        assert [
            approx(s["x"])[: len(p)] for s, p in zip(out["solutions"], prefixes, strict=False)
        ] == prefixes
        assert len(out["solutions"]) == len(prefixes), (equation, out)
    out = solve("1/cos(x)=x")
    assert any(
        approx(s["x"]).startswith("-2.07393280909121490116777629779") for s in out["solutions"]
    )
    assert "poles" in out["note"]
    with pytest.raises(MathError, match=r"numeric search .* found no root") as caught:
        solve("(x-1)/(x-3)=exp(-x)")  # no real root: (0, 1) for x < 1, < 0 on (1, 3), > 1 after
    assert "cannot prove" in str(caught.value.hint)


def test_i3_substitute_reads_odd_roots_as_solve_does() -> None:
    out = r("substitute", expression="x^(1/3)", values={"x": "-8"})
    assert out["expression"] == "-2" and "taken as real" in out["note"]
    assert r("simplify", expression="(-8)^(1/3)")["expression"] == "-2"
    with pytest.raises(MathError) as caught:
        r("substitute", expression="sqrt(x)", values={"x": "-2"})
    assert "(-1)^" not in str(caught.value.hint) and "i" in str(caught.value.hint)


def test_minor_round_3() -> None:
    assert "poles" in solve("tan(x)=x")["note"]
    out = solve("x^3+a*x=0", ["x"])
    assert [s["x"]["conditions"] for s in out["solutions"] if "conditions" in s["x"]] == [
        ["a <= 0"],
        ["a <= 0"],
    ]
    out = solve("a*x^2=1", ["x"])
    assert all(s["x"]["conditions"] == ["a > 0"] for s in out["solutions"])
    for equation in ("x^a=2", "abs(x)=a-b"):
        out = solve(equation, ["x"])
        assert not any(
            c.endswith("= 0") and "!=" not in c and ">" not in c and "<" not in c
            for s in out["solutions"]
            for c in s["x"].get("conditions", [])
        ), out
    out = r("simplify", expression="(x^3-8)/(x-2)")
    assert out["expression"] == "x^2 + 2*x + 4" and "x != 2" in out["note"]
    out = r("simplify", expression="(x-2)^2/(x-2)")
    assert out["expression"] == "x - 2" and "x != 2" in out["note"]
    for name in ("oo", "zoo", "nan", "Lambda"):
        with pytest.raises(InvalidInput) as caught:
            solve(f"{name} + x = 1", ["x"])
        assert caught.value.hint


def test_round_3_probe_findings() -> None:
    # A plain-number row of a parametric equation is checked at parameter values (it was
    # dropped: the equation still held `a` when the row had no symbol).
    assert sorted(str(e) for e in exprs(solve("x^3-a*x^2-x+a=0", ["x"]))) == ["-1", "1", "a"]
    # Real cubics and quartics with parameters: no principal-branch Cardano/Ferrari rows.
    for equation in ("x^3+a*x+b=0", "x^4+a*x+1=0", "x^(1/3)=x+a"):
        start = time.perf_counter()
        with pytest.raises(MathError, match="general parameter values"):
            solve(equation, ["x"])
        assert time.perf_counter() - start < budget(1)
    assert len(solve("x^3+a*x+b=0", ["x"], domain="complex")["solutions"]) == 3
    # Rows the same on both sides of a condition merge; `b^(p/q) >= 0` is `b >= 0`.
    out = solve("x^(1/3)=a", ["x"])
    assert exprs(out) == ["a^3"] and "conditions" not in out["solutions"][0]["x"]
    out = solve("x^(4/3)=a", ["x"])
    assert all(s["x"]["conditions"] == ["a >= 0"] for s in out["solutions"])
    # A sum of squares with a parameter term; a condition that holds only at special values.
    assert solve("x^2+y^2=-a^2", ["x", "y"])["kind"] == "none"
    assert solve("x^2+y^2+a^2=0", ["x"])["kind"] == "none"
    # One equation, two unknowns: one in terms of the other, complete.
    out = solve("x^2+y^2=1", ["x", "y"])
    assert exprs(out) == ["-sqrt(1 - y^2)", "sqrt(1 - y^2)"] and "complete" not in out
    # A positive-dimensional quartic is refused at once, with the right hint.
    start = time.perf_counter()
    with pytest.raises(MathError, match="cannot prove") as caught:
        solve("x^4+x^2*y^2+y^4-x*y=0", ["x", "y"])
    assert time.perf_counter() - start < budget(1) and "not polynomial" not in str(
        caught.value.hint
    )


# --- final review C1: a sampled value that is NaN or a pole is "cannot decide", not a crash ---

_COUNT_EQUATIONS = [
    "comb(n; n) = 1",
    "perm(n; n) = 1",
    "comb(n; n - 1) = 5",
    "comb(2*n; n) = 6",
    "factorial(n) / factorial(n - 1) = 5",
    "comb(n; 2) = comb(n; n - 2)",
    "perm(n; n) = n!",
    "abs(comb(n; n)) = 1",
    "comb(n; n) = 2",
    "comb(n; n) + n = 3",
]


@pytest.mark.parametrize("equation", _COUNT_EQUATIONS)
def test_solve_with_the_unknown_in_both_arguments_is_refused_cleanly(equation: str) -> None:
    # none of these has a finite explicit list SymPy can prove: a clean refusal, never a crash
    with pytest.raises(MathError):
        solve(equation)


def test_solve_comb_with_a_parameter_is_refused_cleanly() -> None:
    with pytest.raises(MathError):
        solve("comb(n; k) = 1", ["n"])


def test_solve_comb_n_n_in_the_complex_domain_is_refused_cleanly() -> None:
    with pytest.raises(MathError):
        solve("comb(n; n) = 1", domain="complex")


@pytest.mark.parametrize(
    "expression",
    ["comb(n; n)", "perm(n; n)", "comb(n; n - 1)", "comb(2*n; n)", "comb(n; k)",
     "factorial(n) / factorial(n - 1)", "comb(n; 2) - comb(n; n - 2)", "perm(n; n) - n!"],
)  # fmt: skip
@pytest.mark.parametrize("op", ["simplify", "expand", "factor"])
def test_rewrites_of_counting_functions_answer(op: str, expression: str) -> None:
    assert r(op, expression=expression)["expression"]


def test_a_nan_sample_never_makes_an_identity() -> None:
    import sympy

    from behemath.kernel.symbolic import ops

    n = sympy.Symbol("n", real=True)
    # SymPy: binomial(n, n) at a negative whole Float is NaN
    assert ops._sampled(sympy.binomial(n, n) - 1, {n: sympy.Float(-2, 70)}) is None
    assert ops._sampled(sympy.factorial(n), {n: sympy.Float(-2, 70)}) is None  # a pole
    assert ops._sampled(n - 1, {n: sympy.Float(1, 70)}) == 0
