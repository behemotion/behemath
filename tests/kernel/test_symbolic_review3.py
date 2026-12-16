"""Review 3 (review3-report.md): the critical and important items, each checked independently.

Test code may use SymPy's parser and mpmath freely. Every document produced here also goes
through the operations layer and the CLI's human rendering, and both are scanned for SymPy
class names (IM1).

- CR1: a parametric answer is checked at every special value it lists and at 12 ordinary values
  against an independent parameter-free solve (SymPy `solveset` / `linsolve` on the equation as
  written, with the domain of the written expression).
- CR3: `substitute` evaluates the expression as written.
- CR4/IM2/IM3/IM5: definite integrals with parameters carry their validity conditions; every
  value is checked against mpmath quadrature of the real function.
"""
# mypy: ignore-errors
# ruff: noqa

import json
import re
from pathlib import Path
from typing import Any

import mpmath as mp
import pytest
import sympy as sp
from sympy.parsing.sympy_parser import parse_expr

from behemath.config import Settings
from behemath.kernel.errors import BehemathError
from behemath.kernel.limits import Limits
from behemath.kernel.symbolic.ops import run
from behemath.run import execute
from tests.timing import budget

L = Limits()
S = Settings()
FUN = {"sqrt", "ln", "exp", "sin", "cos", "tan", "abs", "e", "pi", "i", "atan", "asin", "acos"}


class InProcess:
    """The kernel called in this process, in place of the worker."""

    def call(
        self, op: str, args: Any, locale: str, steps: bool, deadline: float | None = None
    ) -> dict[str, Any]:
        return run(op, args, locale, L, steps)


FORBIDDEN = re.compile(
    r"Interval|Union|Piecewise|ImageSet|ConditionSet|Lambda|\boo\b|exp_polar|\bre\(|\bim\("
    r"|Ne\(|BooleanTrue|(?<![A-Za-z0-9])_n|\\operatorname\{(re|im)\}"
)


def human(op: str, doc: dict[str, Any]) -> list[str]:
    from behemath.cli import _expression_lines, solve_lines

    if not doc.get("ok"):
        return [doc["error"]["message"], doc["error"].get("hint") or ""]
    if op == "solve":
        return solve_lines(doc)
    return _expression_lines(doc)


def scan(op: str, doc: dict[str, Any]) -> None:
    text = json.dumps(doc, ensure_ascii=False) + "\n" + "\n".join(human(op, doc))
    found = FORBIDDEN.findall(text)
    assert not found, (found, text[:600])


def call(op: str, **args: Any) -> dict[str, Any]:
    """Through the operations layer (the document a caller gets), scanned for SymPy names."""
    if "for_" in args:
        args["for"] = args.pop("for_")
    if "frm" in args:
        args["from"] = args.pop("frm")
    doc, _ = execute(op, args, S, InProcess())
    scan(op, doc)
    return doc


def solve(equations: str, for_: str | None = None, domain: str = "real") -> dict[str, Any]:
    args: dict[str, Any] = {"equations": equations, "domain": domain}
    if for_:
        args["for"] = for_
    return call("solve", **args)


# --- independent truth -----------------------------------------------------------------------


def names_of(text: str) -> dict[str, Any]:
    names: dict[str, Any] = {}
    for n in re.findall(r"[A-Za-z_]\w*", text):
        if n not in FUN and n not in ("and", "or", "log"):
            names.setdefault(n, sp.Symbol(n, real=True))
    return names


def sym(text: str, names: dict[str, Any], evaluate: bool = True) -> Any:
    text = re.sub(r"\bln\(", "log(", text.replace("^", "**"))
    text = re.sub(r"\bi\b", "I", re.sub(r"\be\b", "E", text))
    return parse_expr(
        text,
        local_dict={**names, "I": sp.I, "E": sp.E, "abs": sp.Abs, "inf": sp.oo},
        evaluate=evaluate,
    )


def realread(e: Any) -> Any:
    return e.replace(
        lambda n: (
            n.is_Pow
            and n.exp.is_Rational
            and not n.exp.is_Integer
            and n.exp.q % 2 == 1
            and n.base.free_symbols
        ),
        lambda n: sp.sign(n.base) ** n.exp.p * sp.Abs(n.base) ** n.exp,
    )


def domain_conditions(tree: Any) -> list[Any]:
    """Where an unevaluated expression is defined (the written domain, real reading)."""
    out = []
    for node in sp.preorder_traversal(tree):
        if node.is_Pow:
            base, ex = node.args
            if not base.free_symbols:
                continue
            if ex.free_symbols:
                out.append(sp.Gt(base, 0))
            elif ex.is_Rational and not ex.is_Integer and ex.q % 2 == 0:
                out.append(sp.Gt(base, 0) if ex.is_negative else sp.Ge(base, 0))
            elif ex.is_negative:
                out.append(sp.Ne(base, 0))
        elif isinstance(node, sp.log) and node.args[0].free_symbols:
            out.append(sp.Gt(node.args[0], 0))
    return out


_REL = {"<=": sp.Le, ">=": sp.Ge, "!=": sp.Ne, "<": sp.Lt, ">": sp.Gt, "=": sp.Eq}


def relation_holds(c: str, names: dict[str, Any], point: dict[Any, Any]) -> bool:
    parts = re.split(r"\s*(<=|>=|!=|<|>|=)\s*", c.strip())
    sides = [sym(t, names).subs(point) for t in parts[0::2]]
    ops = parts[1::2]
    ok = True
    for left, op, right in zip(sides, ops, sides[1:]):
        if op == "=":
            ok = ok and sp.simplify(left - right) == 0
        elif op == "!=":
            ok = ok and sp.simplify(left - right) != 0
        else:
            ok = ok and bool(_REL[op](left, right))
    return bool(ok)


def holds(text: str, names: dict[str, Any], point: dict[Any, Any]) -> bool:
    for part in text.split(" or "):
        part = part.strip()
        if part.startswith("(") and part.endswith(")"):
            part = part[1:-1]
        try:
            if all(relation_holds(c, names, point) for c in part.split(" and ")):
                return True
        except TypeError:
            continue
    return False


def truth_one(equation: str, x: Any, names: dict[str, Any], point: dict[Any, Any]) -> Any:
    """The real solution set of one equation at a parameter value, by SymPy alone."""
    left, right = equation.split("=")
    tree = sp.Add(sym(left, names, False), -sym(right, names, False), evaluate=False)
    conditions = [c.subs(point) for c in domain_conditions(tree)]
    if any(c is sp.false for c in conditions):
        return sp.S.EmptySet
    f = realread((sym(left, names) - sym(right, names)).subs(point))
    if f.has(sp.zoo, sp.nan):
        return sp.S.EmptySet
    found = sp.solveset(f, x, sp.S.Reals)
    plain = sp.solveset((sym(left, names) - sym(right, names)).subs(point), x, sp.S.Reals)
    if isinstance(plain, sp.FiniteSet) and (
        isinstance(found, (sp.FiniteSet, sp.ConditionSet)) or found == sp.S.EmptySet
    ):
        extra = [r for r in plain if r.is_real and abs(sp.N(f.subs(x, r), 40)) < 1e-30]
        base = found if isinstance(found, sp.FiniteSet) else sp.S.EmptySet
        found = base | sp.FiniteSet(*extra)
    for c in conditions:
        if c is sp.true:
            continue
        found = found.intersect(sp.solveset(c, x, sp.S.Reals))
    return found


def doc_set(result: dict[str, Any], x: Any, names: dict[str, Any], point: dict[Any, Any]) -> Any:
    """The documented answer of a one-unknown solve at a parameter value, as a SymPy set."""
    for case in sorted(
        result.get("special_cases", []), key=lambda c: -len(c["when"].split(" and "))
    ):
        if holds(case["when"], names, point):
            return doc_set(case["result"], x, names, point)
    kind = result["kind"]
    if kind == "none":
        return sp.S.EmptySet
    if kind == "all":
        if all(holds(c, names, point) for c in result.get("conditions", [])):
            return sp.S.Reals
        return sp.S.EmptySet
    if kind == "set":
        out = sp.S.EmptySet
        for piece in result["intervals"]:
            lo = sym(piece["lower"], names) if piece["lower"] is not None else -sp.oo
            hi = sym(piece["upper"], names) if piece["upper"] is not None else sp.oo
            out = out | sp.Interval(
                lo, hi, not piece["lower_closed"], not piece["upper_closed"]
            ).subs(point)
        for p in result.get("excluded", []):
            out = out - sp.FiniteSet(sym(p, names).subs(point))
        return out
    if kind == "family":
        if not all(holds(c, names, point) for c in result.get("conditions", [])):
            return sp.S.EmptySet
        n = sp.Symbol(result["parameter"], integer=True)
        values = set()
        for fam in result["families"]:
            e = sym(fam, {**names, result["parameter"]: n}).subs(point)
            for k in range(-4, 5):
                v = sp.N(e.subs(n, k), 30)
                if abs(v) < 12:
                    values.add(sp.Float(v, 20))
        return ("family", frozenset(round(float(v), 9) for v in values))
    values = []
    for row in result["solutions"]:
        cell = row[str(x)]
        if all(holds(c, names, point) for c in cell.get("conditions", [])):
            v = sym(cell["expression"], names).subs(point)
            if not v.has(sp.zoo, sp.nan):
                values.append(sp.nsimplify(sp.N(v, 40), rational=False) if False else v)
    return sp.FiniteSet(*values)


def same_set(a: Any, b: Any, x: Any) -> bool:
    if isinstance(a, tuple) or isinstance(b, tuple):
        if not (isinstance(a, tuple) and isinstance(b, tuple)):
            return False
        return a == b
    if isinstance(a, sp.FiniteSet) and isinstance(b, sp.FiniteSet):
        fa = sorted(float(sp.N(v)) for v in a)
        fb = sorted(float(sp.N(v)) for v in b)
        dedupe = lambda f: [v for i, v in enumerate(f) if i == 0 or abs(v - f[i - 1]) > 1e-12]
        fa, fb = dedupe(fa), dedupe(fb)
        return len(fa) == len(fb) and all(abs(u - v) < 1e-9 * (1 + abs(u)) for u, v in zip(fa, fb))
    return bool(sp.simplify(sp.Complement(a, b)) == sp.S.EmptySet) and bool(
        sp.simplify(sp.Complement(b, a)) == sp.S.EmptySet
    )


ORDINARY = [
    sp.Rational(v)
    for v in ("-7", "-5/2", "-3/2", "-2/3", "-1/5", "1/7", "1/3", "3/4", "3/2", "5/2", "4", "9")
]


def special_values(result: dict[str, Any], names: dict[str, Any]) -> list[dict[Any, Any]]:
    out = []
    for case in result.get("special_cases", []):
        point = {}
        for part in case["when"].split(" and "):
            l, r = part.split(" = ")
            point[names[l.strip()]] = sym(r, names)
        out.append(point)
    return out


def check_one_parameter(equation: str, unknown: str, result: dict[str, Any]) -> None:
    names = names_of(equation)
    x = names[unknown]
    params = [s for n, s in names.items() if n != unknown]
    points = special_values(result, names)
    for p in params:
        points += [{p: v} for v in ORDINARY]
    for point in points:
        point = {**{p: sp.Rational(3, 7) for p in params}, **point}
        want = truth_one(equation, x, names, point)
        got = doc_set(result, x, names, point)
        if isinstance(got, tuple):  # families: compare members in a window
            members = set()
            if isinstance(want, sp.Union) or isinstance(want, sp.ImageSet):
                parts = want.args if isinstance(want, sp.Union) else [want]
                for part in parts:
                    if isinstance(part, sp.ImageSet):
                        lam = part.lamda
                        for k in range(-6, 7):
                            v = sp.N(lam(k), 30)
                            if abs(v) < 12:
                                members.add(round(float(v), 9))
            if want == sp.S.Reals:
                assert got[0] == "all", (equation, point)
            want = ("family", frozenset(members))
            got = ("family", frozenset(v for v in got[1] if abs(v) < 11.9))
            want = ("family", frozenset(v for v in want[1] if abs(v) < 11.9))
        assert same_set(got, want, x), (equation, point, got, want)


# --- CR1: special parameter values -------------------------------------------------------------

CR1_EQUATIONS = [
    ("(a-1)*x=a^2-1", {"a = 1": "all"}),
    ("(a^2-1)*x=a+1", {"a = -1": "all"}),
    ("a*x=a", {"a = 0": "all"}),
    ("(a-1)*x=0", {"a = 1": "all"}),
    ("a*(x-1)=0", {"a = 0": "all"}),
    ("(a-2)*x=a-2", {"a = 2": "all"}),
    ("a*x^2=a*x", {"a = 0": "all"}),
    ("a*(x^2-1)=0", {"a = 0": "all"}),
    ("exp(a*x)=exp(2*x)", {"a = 2": "all"}),
    ("exp(a*x)=1", {"a = 0": "all"}),
    ("x^a=1", {"a = 0": "set"}),
    ("a*ln(x)=a", {"a = 0": "set"}),
    ("a*sin(x)=a", {"a = 0": "all"}),
    ("(x-a)^2=(x-1)^2", {"a = 1": "all"}),
    ("abs(a*x-1)=1", {"a = 0": "all"}),
    ("abs(x-a)=x", {"a = 0": "set"}),
    ("abs(x)+abs(x-1)=a", {"a = 1": "set"}),
    ("abs(x-a)=abs(x+a)", {"a = 0": "all"}),
]


@pytest.mark.parametrize(("equation", "specials"), CR1_EQUATIONS, ids=[e for e, _ in CR1_EQUATIONS])
def test_cr1_special_values_one_parameter(equation: str, specials: dict[str, str]) -> None:
    result = solve(equation, "x")
    assert result["ok"], result
    got = {c["when"]: c["result"]["kind"] for c in result.get("special_cases", [])}
    for when, kind in specials.items():
        assert got.get(when) == kind, (equation, got)
    assert "not analysed" not in result.get("note", "")
    check_one_parameter(equation, "x", result)


def test_cr1_the_ruling_examples() -> None:
    result = solve("(a-1)*x=a^2-1", "x")
    assert [r["x"]["expression"] for r in result["solutions"]] == ["a + 1"]
    assert result["solutions"][0]["x"]["conditions"] == ["a != 1"]
    (case,) = result["special_cases"]
    assert case["when"] == "a = 1" and case["result"]["kind"] == "all"
    result = solve("abs(x)+abs(x-1)=a", "x")
    case = next(c for c in result["special_cases"] if c["when"] == "a = 1")
    assert case["result"]["kind"] == "set"
    assert case["result"]["description"] == "0 <= x <= 1"
    assert case["result"]["intervals"] == [
        {"lower": "0", "upper": "1", "lower_closed": True, "upper_closed": True}
    ]


def test_cr1_two_parameters_joint_values() -> None:
    result = solve("a*x^2+b*x=0", "x")
    whens = {c["when"]: c["result"]["kind"] for c in result["special_cases"]}
    assert whens.get("a = 0 and b = 0") == "all", whens
    zero_row = next(r for r in result["solutions"] if r["x"]["expression"] == "0")
    assert zero_row["x"]["conditions"] == ["a != 0 or b != 0"]
    names = names_of("a*x^2+b*x=0")
    x, a, b = names["x"], names["a"], names["b"]
    for point in [{a: 0, b: 0}, {a: 0, b: 2}, {a: 3, b: 0}, {a: 2, b: -3}, {a: -1, b: 1}]:
        assert same_set(
            doc_set(result, x, names, point), truth_one("a*x^2+b*x=0", x, names, point), x
        ), point


SYSTEMS = [
    ("a*x+y=1; x+a*y=1", {"a = 1": "parametric", "a = -1": "none"}, ["a != -1", "a != 1"]),
    ("a*x+2*y=3; 2*x+a*y=3", {"a = 2": "parametric", "a = -2": "none"}, ["a != -2", "a != 2"]),
    ("x+a*y=2; a*x+4*y=4", {"a = 2": "parametric", "a = -2": "none"}, ["a != -2", "a != 2"]),
]


def truth_system(equations: str, names: dict[str, Any], unknowns: list[Any], point: dict) -> Any:
    exprs = []
    for eq in equations.split(";"):
        l, r = eq.split("=")
        exprs.append((sym(l, names) - sym(r, names)).subs(point))
    return sp.linsolve(exprs, unknowns)


@pytest.mark.parametrize(("equations", "specials", "conditions"), SYSTEMS)
def test_cr1_linear_systems(
    equations: str, specials: dict[str, str], conditions: list[str]
) -> None:
    result = solve(equations, "x,y")
    got = {c["when"]: c["result"]["kind"] for c in result["special_cases"]}
    assert got == specials
    (row,) = result["solutions"]
    assert sorted(row["x"]["conditions"]) == sorted(conditions)
    names = names_of(equations)
    x, y, a = names["x"], names["y"], names["a"]
    for value in [*(sp.Integer(w.split(" = ")[1]) for w in specials), *ORDINARY]:
        point = {a: value}
        want = truth_system(equations, names, [x, y], point)
        case = next((c for c in result["special_cases"] if holds(c["when"], names, point)), None)
        if case is not None:
            doc = case["result"]
            if want == sp.S.EmptySet:
                assert doc["kind"] == "none"
                continue
            (tup,) = list(want)
            assert doc["kind"] == "parametric" and doc.get("free")
            for r in doc["solutions"]:
                vals = {names[k]: sym(c["expression"], names) for k, c in r.items()}
                for eq in equations.split(";"):
                    l, rr = eq.split("=")
                    res = (sym(l, names) - sym(rr, names)).subs(point).subs(vals)
                    assert sp.simplify(res) == 0
            continue
        (tup,) = list(want)
        vals = [sym(row[n]["expression"], names).subs(point) for n in ("x", "y")]
        assert all(sp.simplify(u - v) == 0 for u, v in zip(vals, tup)), (point, vals, tup)


def test_cr1_overdetermined_linear_system_special_value() -> None:
    result = solve("a*x=1; x=2", "x")
    assert result["kind"] == "none"
    (case,) = result["special_cases"]
    assert case["when"] == "a = 1/2" and case["result"]["kind"] == "finite"
    assert case["result"]["solutions"][0]["x"]["expression"] == "2"


def test_cr1_parameter_in_both_equations_two_parameters() -> None:
    result = solve("a*x+b=c", "x")
    whens = {c["when"]: c["result"]["kind"] for c in result["special_cases"]}
    assert whens == {"a = 0 and b = c": "all"}, whens


def test_cr1_degree_drop_is_a_special_case() -> None:
    result = solve("a*x^2+x+1=0", "x")
    case = next(c for c in result["special_cases"] if c["when"] == "a = 0")
    assert [r["x"]["expression"] for r in case["result"]["solutions"]] == ["-1"]
    check_one_parameter("a*x^2+x+1=0", "x", result)


def test_cr1_human_mode_prints_special_cases() -> None:
    from behemath.cli import solve_lines

    doc = solve("(a-1)*x=a^2-1", "x")
    lines = solve_lines(doc)
    assert "x = a + 1  (when a != 1)" in lines
    assert "when a = 1: every x" in lines
    doc = solve("abs(x)+abs(x-1)=a", "x")
    assert "when a = 1: 0 <= x <= 1" in solve_lines(doc)


def test_cr1_accurate_note() -> None:
    result = solve("sqrt(x+a)=x", "x")
    note = result.get("note", "")
    assert "not analysed" not in note
    assert "special" in note


# --- CR2: constant bases -----------------------------------------------------------------------


def test_cr2_zero_to_a_variable_power() -> None:
    result = solve("0^x=0")
    assert result["kind"] == "set" and result["description"] == "x > 0"
    assert result["intervals"] == [
        {"lower": "0", "upper": None, "lower_closed": False, "upper_closed": False}
    ]
    assert solve("0^x=1")["kind"] == "finite"
    assert [r["x"]["expression"] for r in solve("0^x=1")["solutions"]] == ["0"]


def test_cr2_one_and_negative_bases() -> None:
    assert solve("1^x=1")["kind"] == "all"
    assert solve("1^x=2")["kind"] == "none"
    doc = solve("(-1)^x=1")
    assert doc["ok"] is False and doc["error"]["code"] == "math_error"
    doc = solve("(-2)^x=4")
    assert doc["ok"] is False


def test_minor4_positive_base_reading_is_noted() -> None:
    result = solve("x^a=8", "x")
    assert "x > 0" in result["note"]


# --- CR3: substitute evaluates the expression as written ----------------------------------------

CR3 = [
    ("x/x", {"x": "0"}),
    ("(x-1)/(x-1)", {"x": "1"}),
    ("x^2/x", {"x": "0"}),
    ("x/x+y", {"x": "0", "y": "1"}),
    ("sqrt(x)^2", {"x": "-4"}),
    ("sqrt(x)*sqrt(x)", {"x": "-4"}),
    ("sqrt(x-1)^2+1", {"x": "0"}),
    ("sqrt(x)-sqrt(x)", {"x": "-1"}),
    ("exp(ln(x))", {"x": "-1"}),
    ("ln(x)-ln(x)", {"x": "-2"}),
    ("0*ln(x)", {"x": "-1"}),
    ("(x^2-1)/(x-1)", {"x": "1"}),
]


@pytest.mark.parametrize(("expression", "values"), CR3)
def test_cr3_substitute_as_written(expression: str, values: dict[str, str]) -> None:
    doc = call("substitute", expression=expression, values=values)
    assert doc["ok"] is False and doc["error"]["code"] == "math_error", doc
    hint = doc["error"].get("hint") or ""
    assert "`" in hint  # names the part that is undefined


def test_cr3_messages() -> None:
    doc = call("substitute", expression="x/x", values={"x": "0"})
    assert doc["error"]["message"] == "division by zero" and "`x`" in doc["error"]["hint"]
    doc = call("substitute", expression="sqrt(x)^2", values={"x": "-4"})
    assert doc["error"]["message"] == "the result is not a real number"
    assert "sqrt(x)" in doc["error"]["hint"]
    doc = call("substitute", expression="ln(x)", values={"x": "0"})  # minor 5
    assert "division" not in doc["error"]["message"]
    assert "ln(x)" in doc["error"]["hint"]


def test_cr3_ordinary_substitutions_still_work() -> None:
    assert call("substitute", expression="x/x", values={"x": "2"})["expression"] == "1"
    assert call("substitute", expression="x^(1/3)", values={"x": "-8"})["expression"] == "-2"
    assert call("substitute", expression="a*x+b", values={"x": "t+1"})["expression"] == (
        "a*(t + 1) + b"
    )
    assert (
        call("substitute", expression="sqrt(x)+y", values={"x": "4", "y": "-2"})["expression"]
        == "0"
    )
    assert call("substitute", expression="0^x", values={"x": "0"})["expression"] == "1"
    doc = call("substitute", expression="x^y", values={"x": "-8", "y": "1/3"})  # minor 6
    assert doc["ok"] and doc["expression"] == "-2"


# --- IM4: no re( / im( in hints ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "value"), [("asin(x)", "2"), ("acos(x)", "3"), ("ln(x)", "-1")]
)
def test_im4_non_real_hints(expression: str, value: str) -> None:
    doc = call("substitute", expression=expression, values={"x": value})
    assert doc["ok"] is False and doc["error"]["message"] == "the result is not a real number"
    assert "re(" not in doc["error"]["hint"] and "im(" not in doc["error"]["hint"]


# --- CR4, IM2, IM5: definite integrals with parameters -------------------------------------------


def quad(expression: str, var: str, lo: str, hi: str, point: dict[str, Any]) -> Any:
    names = names_of(expression + " " + lo + " " + hi)
    names.setdefault(var, sp.Symbol(var, real=True))
    f = realread(sym(expression, names)).subs({names[k]: v for k, v in point.items()})
    h = sp.lambdify(names[var], f, modules="mpmath")

    def g(t):
        try:
            return h(t)
        except (ZeroDivisionError, ValueError):
            return mp.mpf(0)

    a = sym(lo, names).subs({names[k]: v for k, v in point.items()})
    b = sym(hi, names).subs({names[k]: v for k, v in point.items()})
    end = lambda v: mp.mpf(str(sp.N(v, 50))) if v.is_finite else (mp.inf if v > 0 else -mp.inf)
    mp.mp.dps = 50
    ends = [end(a), end(b)]
    if a.is_finite and b.is_finite and min(a, b) < 0 < max(a, b):
        ends = [end(a), mp.mpf(0), end(b)]
    if a.is_finite and b.is_finite and min(a, b) < 1 < max(a, b):
        ends = sorted({*ends, mp.mpf(1)}, reverse=bool(a > b))
    try:
        return sp.Float(mp.nstr(mp.quad(g, ends), 30), 30)
    finally:
        mp.mp.dps = 15


PARAMETRIC_INTEGRALS = [
    ("1/x^2", "x", "1", "a", "1 - 1/a", ["a > 0"]),
    ("1/x^2", "x", "a", "1", "-1 + 1/a", ["a > 0"]),
    ("exp(-a*x)", "x", "0", "inf", "1/a", ["a > 0"]),
    ("1/(x^2+a^2)", "x", "0", "inf", "pi/(2*abs(a))", ["a != 0"]),
    ("x^a", "x", "0", "1", "1/(a + 1)", ["a > -1"]),
    ("1/x", "x", "1", "a", "ln(a)", ["a > 0"]),
    ("sqrt(x)", "x", "0", "a", "2*a^(3/2)/3", ["a >= 0"]),
]


@pytest.mark.parametrize(
    ("expression", "by", "lo", "hi", "value", "conditions"), PARAMETRIC_INTEGRALS
)
def test_cr4_parametric_integrals_carry_conditions(
    expression: str, by: str, lo: str, hi: str, value: str, conditions: list[str]
) -> None:
    doc = call("integrate", expression=expression, by=by, frm=lo, to=hi)
    assert doc["ok"], doc
    assert doc["expression"] == value and doc["conditions"] == conditions, doc
    names = names_of(value + " " + " ".join(conditions))
    for v in ("1/3", "2", "7/2", "-1/2", "-3", "5"):
        point = {"a": sp.Rational(v)}
        if not all(holds(c, names, {names["a"]: point["a"]}) for c in conditions):
            continue
        want = quad(expression, by, lo, hi, point)
        got = sp.N(sym(value, names).subs(names["a"], point["a"]), 30)
        assert abs(float(got) - float(want)) < 1e-12 * (1 + abs(float(want))), (v, got, want)


def test_cr4_crossing_a_pole_is_stated() -> None:
    doc = call("integrate", expression="1/(x-a)", by="x", frm="0", to="1")
    assert doc["ok"], doc
    names = names_of("a x")
    assert doc["conditions"] == ["a < 0 or a > 1"]
    for v in ("-3", "-1/2", "3/2", "4"):
        want = quad("1/(x-a)", "x", "0", "1", {"a": sp.Rational(v)})
        got = sp.N(sym(doc["expression"], names).subs(names["a"], sp.Rational(v)), 30)
        assert abs(float(got) - float(want)) < 1e-12, (v, got, want)


def test_im2_no_piecewise_and_divergence_is_noted() -> None:
    doc = call("integrate", expression="x^a", by="x", frm="0", to="1")
    assert doc["expression"] == "1/(a + 1)" and doc["conditions"] == ["a > -1"]
    assert "diverges" in doc["note"] and "a <= -1" in doc["note"]
    assert "outside_grammar" not in doc


def test_human_mode_prints_integral_conditions() -> None:
    doc = call("integrate", expression="1/x^2", frm="1", to="a")
    assert "when a > 0" in "\n".join(human("integrate", doc))


# --- IM3: odd roots in definite integrals ----------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "lo", "hi", "value"),
    [
        ("x^(1/3)", "-8", "8", "0"),
        ("x^(1/3)", "-8", "0", "-12"),
        ("x^(-1/3)", "-1", "1", "0"),
        ("x^(2/3)", "-1", "1", "6/5"),
        ("(x-1)^(1/3)", "0", "2", "0"),
    ],
)
def test_im3_odd_roots_in_integrals(expression: str, lo: str, hi: str, value: str) -> None:
    doc = call("integrate", expression=expression, frm=lo, to=hi)
    assert doc["ok"] and doc["expression"] == value, doc
    assert "odd roots" in doc["note"]
    want = quad(expression, "x", lo, hi, {})
    assert abs(float(want) - float(sp.Rational(value))) < 1e-20


# --- IM1: set results ------------------------------------------------------------------------------

SETS = [
    (
        "ln(x^2)=2*ln(x)",
        "x > 0",
        [{"lower": "0", "upper": None, "lower_closed": False, "upper_closed": False}],
        None,
    ),
    (
        "abs(x-1)=1-x",
        "x <= 1",
        [{"lower": None, "upper": "1", "lower_closed": False, "upper_closed": True}],
        None,
    ),
    (
        "1/x-1/x=0",
        "x != 0",
        [{"lower": None, "upper": None, "lower_closed": False, "upper_closed": False}],
        ["0"],
    ),
    (
        "abs(x)+abs(x-1)=1",
        "0 <= x <= 1",
        [{"lower": "0", "upper": "1", "lower_closed": True, "upper_closed": True}],
        None,
    ),
    (
        "ln(x)/ln(x)=1",
        "x > 0 and x != 1",
        [{"lower": "0", "upper": None, "lower_closed": False, "upper_closed": False}],
        ["1"],
    ),
    (
        "(x^2-1)/(x^2-1)=1",
        "x != -1 and x != 1",
        [{"lower": None, "upper": None, "lower_closed": False, "upper_closed": False}],
        ["-1", "1"],
    ),
    (
        "sqrt(x^2-1)^2=x^2-1",
        "x <= -1 or x >= 1",
        [
            {"lower": None, "upper": "-1", "lower_closed": False, "upper_closed": True},
            {"lower": "1", "upper": None, "lower_closed": True, "upper_closed": False},
        ],
        None,
    ),
]


@pytest.mark.parametrize(("equation", "description", "intervals", "excluded"), SETS)
def test_im1_sets(equation: str, description: str, intervals: list, excluded: list | None) -> None:
    doc = solve(equation)
    assert doc["kind"] == "set"
    assert doc["description"] == description
    assert doc["intervals"] == intervals
    assert doc.get("excluded") == excluded
    assert doc["latex"]
    from behemath.cli import solve_lines

    assert solve_lines(doc)[0] == description


# --- IM5: routine problems --------------------------------------------------------------------------


def test_im5_ln_with_a_parameter_on_the_right() -> None:
    for equation, value in [("ln(x-a)=b", "a + exp(b)"), ("ln(x-1)=b", "exp(b) + 1")]:
        result = solve(equation, "x")
        assert result["ok"], result
        assert [r["x"]["expression"] for r in result["solutions"]] == [value]
        assert not result["solutions"][0]["x"].get("conditions")


def test_im5_biquadratic() -> None:
    result = solve("x^4+a*x^2+1=0", "x")
    assert result["ok"], result
    check_one_parameter("x^4+a*x^2+1=0", "x", result)
    assert len(result["solutions"]) == 4


def test_im5_perfect_square_under_a_root() -> None:
    doc = solve("sqrt(x^2-4*x+4)=x-2")
    assert doc["kind"] == "set" and doc["description"] == "x >= 2"


def test_im5_identities() -> None:
    doc = solve("asin(x)+acos(x)=pi/2")
    assert doc["kind"] == "set" and doc["description"] == "-1 <= x <= 1"
    doc = solve("ln(x^2)=2*ln(abs(x))")
    assert doc["kind"] == "set" and doc["description"] == "x != 0"


def test_im5_cos_squared_families() -> None:
    result = solve("cos(x)^2=a", "x")
    assert result["ok"] and result["kind"] == "family", result
    check_one_parameter("cos(x)^2=a", "x", result)


# --- IM6 and minors -----------------------------------------------------------------------------------


def test_im6_nested_radical_is_fast() -> None:
    import time

    run("solve", {"equations": ["x^2=4"]}, "en", L, False)
    t = time.perf_counter()
    out = run("solve", {"equations": ["sqrt(1+sqrt(x))=x"]}, "en", L, False)["result"]
    assert time.perf_counter() - t < budget(2)
    assert out["kind"] == "finite" and len(out["solutions"]) == 1


def test_minor1_conditions_and_rows() -> None:
    result = solve("(x^2-a^2)/(x-a)=0", "x")
    assert [(r["x"]["expression"], r["x"].get("conditions")) for r in result["solutions"]] == [
        ("-a", ["a != 0"])
    ]
    result = solve("2*sin(x)+a=0", "x")
    assert result["conditions"] == ["-2 <= a", "a <= 2"]
    result = solve("abs(x-a)=abs(x+a)", "x")
    assert [(r["x"]["expression"], r["x"].get("conditions")) for r in result["solutions"]] == [
        ("0", ["a != 0"])
    ]


def test_minor2_odd_root_of_a_square() -> None:
    result = solve("(x^2)^(1/3)=4")
    assert result["kind"] == "finite"
    assert [r["x"]["expression"] for r in result["solutions"]] == ["-8", "8"]


def test_minor3_tangential_root() -> None:
    result = solve("x^x=x")
    assert result["ok"], result
    assert "1" in [r["x"].get("expression") for r in result["solutions"]]


def test_minor7_complex_rows_in_human_mode() -> None:
    from behemath.cli import solve_lines

    doc = solve("x^7-x-1=0", domain="complex")
    lines = solve_lines(doc)
    assert not any("+ (-" in line for line in lines), lines
    assert any(" - 0.26287" in line for line in lines), lines


def test_minor9_expand_refuses_promptly() -> None:
    import time

    for text in ("(x+y+z)^165", "(a+b+c+d+1)^25*(a+b+c+d+2)^25"):
        t = time.perf_counter()
        with pytest.raises(BehemathError):
            run("expand", {"expression": text}, "en", L, False)
        assert time.perf_counter() - t < budget(1), text


# --- self-check: 80 new problems, each verified independently --------------------------------
# 30 parametric (one equation: the documented answer equals SymPy's own solution set at every
# special value and at 12 ordinary values; systems: equal to `linsolve` at the same values),
# 15 substitutions (exact value, or a math_error naming the undefined part), 15 definite
# integrals (each row equal to 30-digit quadrature where its conditions hold), 20 sets.

SELF_PARAMETRIC = [
    "(a+1)*x=a+1",
    "a^2*x=a",
    "(a-3)*x=a^2-9",
    "a*x^2-4*a=0",
    "x^2=a+1",
    "x^2-2*a*x+a^2=0",
    "x^2+a*x=0",
    "(x-a)*(x-2)=0",
    "sqrt(x)=a-1",
    "abs(x)=a",
    "abs(x-1)=a",
    "exp(x)=a",
    "ln(x)=a",
    "x^3=a",
    "a/x=1",
    "(a-1)/x=2",
    "1/(x-a)=1",
    "x/(x-a)=2",
    "a*x+1=x+a",
    "a*abs(x)=1",
    "a*exp(x)=1",
    "a*x^2+2*x+1=0",
    "sqrt(x-a)=2",
    "exp(a*x)=exp(a)",
    "(a^2-4)*x=a-2",
    "a*(a-1)*x=a",
]


@pytest.mark.parametrize("equation", SELF_PARAMETRIC)
def test_self_check_parametric(equation: str) -> None:
    result = solve(equation, "x")
    assert result["ok"], result
    check_one_parameter(equation, "x", result)


SELF_SYSTEMS = [
    "a*x+y=2; x+y=2",
    "x+y=a; x-y=1",
    "x+a*y=1; a*x+y=a",
    "(a-1)*x+y=0; x+y=1",
]


def check_system(equations: str, result: dict[str, Any]) -> None:
    names = names_of(equations)
    x, y, a = names["x"], names["y"], names["a"]
    specials = [sp.Rational(w["when"].split(" = ")[1]) for w in result.get("special_cases", [])]
    for value in [*specials, *ORDINARY]:
        point = {a: value}
        want = truth_system(equations, names, [x, y], point)
        case = next(
            (c for c in result.get("special_cases", []) if holds(c["when"], names, point)), None
        )
        doc = case["result"] if case is not None else result
        if want == sp.S.EmptySet:
            rows = [
                r
                for r in doc["solutions"]
                if all(holds(c, names, point) for c in r["x"].get("conditions", []))
            ]
            assert doc["kind"] == "none" or not rows, (equations, value)
            continue
        (tup,) = list(want)
        if tup.free_symbols - {a}:
            assert case is not None and doc.get("free"), (equations, value)
            for r in doc["solutions"]:
                vals = {names[k]: sym(c["expression"], names) for k, c in r.items()}
                for eq in equations.split(";"):
                    left, right = eq.split("=")
                    residual = (sym(left, names) - sym(right, names)).subs(point).subs(vals)
                    assert sp.simplify(residual) == 0
            continue
        rows = [
            r
            for r in doc["solutions"]
            if all(holds(c, names, point) for c in r["x"].get("conditions", []))
        ]
        assert len(rows) == 1, (equations, value, doc)
        got = [sym(rows[0][n]["expression"], names).subs(point) for n in ("x", "y")]
        assert all(sp.simplify(u - v) == 0 for u, v in zip(got, tup, strict=True)), (value, got)


@pytest.mark.parametrize("equations", SELF_SYSTEMS)
def test_self_check_parametric_systems(equations: str) -> None:
    result = solve(equations, "x,y")
    assert result["ok"], result
    check_system(equations, result)


SELF_SUBSTITUTE = [
    ("sqrt(x^2-9)", {"x": "5"}, "4"),
    ("ln(x)/ln(2)", {"x": "8"}, "3"),
    ("(x^3-8)/(x-2)", {"x": "3"}, "19"),
    ("(x^3-8)/(x-2)", {"x": "2"}, None),
    ("1/(x^2-1)", {"x": "1"}, None),
    ("sqrt(x-3)", {"x": "2"}, None),
    ("ln(x-1)", {"x": "1"}, None),
    ("x^(1/3)", {"x": "-27"}, "-3"),
    ("x^y", {"x": "0", "y": "0"}, "1"),
    ("x^y", {"x": "0", "y": "-1"}, None),
    ("x^y", {"x": "4", "y": "1/2"}, "2"),
    ("tan(x)", {"x": "pi/2"}, None),
    ("asin(x)", {"x": "1"}, "pi/2"),
    ("x/y + y/x", {"x": "1", "y": "2"}, "5/2"),
    ("abs(x-5)*sqrt(x)", {"x": "4"}, "2"),
]


@pytest.mark.parametrize(("expression", "values", "value"), SELF_SUBSTITUTE)
def test_self_check_substitute(expression: str, values: dict[str, str], value: str | None) -> None:
    out = call("substitute", expression=expression, values=values)
    if value is None:
        assert not out["ok"] and out["error"]["code"] == "math_error", out
        return
    assert out["ok"], out
    assert sp.simplify(sp.sympify(out["expression"].replace("^", "**")) - sp.sympify(value)) == 0


SELF_INTEGRALS = [
    ("1/x^3", "x", "1", "a", ["a > 0"]),
    ("exp(-x/a)", "x", "0", "inf", ["a > 0"]),
    ("x*exp(-a*x)", "x", "0", "inf", ["a > 0"]),
    ("1/sqrt(x)", "x", "0", "a", ["a >= 0"]),
    ("cos(a*x)", "x", "0", "pi", None),
    ("a*x^2+1", "x", "0", "2", None),
    ("1/(x+a)", "x", "0", "1", None),
    ("x^(a-1)", "x", "0", "1", ["a > 0"]),
    ("1/(1+x^2)", "x", "0", "a", None),
    ("exp(a*x)", "x", "0", "1", None),
]


@pytest.mark.parametrize(("expression", "var", "lo", "hi", "conditions"), SELF_INTEGRALS)
def test_self_check_parametric_integrals(
    expression: str, var: str, lo: str, hi: str, conditions: list[str] | None
) -> None:
    out = call("integrate", expression=expression, by=var, **{"from": lo, "to": hi})
    assert out["ok"], out
    if conditions is not None:
        assert out.get("conditions") == conditions, out
    names = names_of(expression + "+" + lo + "+" + hi)
    a = names["a"]
    rows = out.get("cases") or [out]
    checked = 0
    for value in ("1/2", "3/2", "2", "3", "-1/2", "-3"):
        point = {a: sp.Rational(value)}
        live = [r for r in rows if all(holds(c, names, point) for c in r.get("conditions", []))]
        if not live:
            continue
        (row,) = live
        reference = quad(expression, var, lo, hi, {"a": point[a]})
        got = sp.N(sym(row["expression"], names).subs(point), 30)
        assert abs(got - reference) < 1e-20 * (1 + abs(reference)), (value, got, reference)
        checked += 1
    assert checked >= 2


SELF_ODD_INTEGRALS = [
    ("x^(1/3)", "-1", "8"),
    ("x^(2/3)", "-8", "1"),
    ("x^(1/5)", "-32", "1"),
    ("(x+1)^(1/3)", "-2", "0"),
    ("x*x^(1/3)", "-1", "1"),
]


@pytest.mark.parametrize(("expression", "lo", "hi"), SELF_ODD_INTEGRALS)
def test_self_check_odd_root_integrals(expression: str, lo: str, hi: str) -> None:
    out = call("integrate", expression=expression, by="x", **{"from": lo, "to": hi})
    assert out["ok"] and "odd roots" in out["note"], out
    reference = quad(expression, "x", lo, hi, {})
    got = sp.N(sym(out["expression"], {}), 30)
    assert abs(got - reference) < 1e-20 * (1 + abs(reference)), (got, reference)


SELF_SETS = [
    ("sqrt(x)^2=x", "x >= 0"),
    ("ln(x)+ln(x)=2*ln(x)", "x > 0"),
    ("abs(x)=-x", "x <= 0"),
    ("abs(x-3)=x-3", "x >= 3"),
    ("abs(x+1)=-(x+1)", "x <= -1"),
    ("(x^2-9)/(x-3)=x+3", "x != 3"),
    ("x/x=1", "x != 0"),
    ("(x^2-1)/(x^2-1)=1", "x != -1 and x != 1"),
    ("sqrt(x)*sqrt(x)=x", "x >= 0"),
    ("sqrt(1-x^2)^2=1-x^2", "-1 <= x <= 1"),
    ("acos(x)+asin(x)=pi/2", "-1 <= x <= 1"),
    ("exp(ln(x))=x", "x > 0"),
    ("sqrt(x^2+2*x+1)=x+1", "x >= -1"),
    ("abs(x)+abs(x-2)=2", "0 <= x <= 2"),
    ("abs(x-1)+abs(x+1)=2", "-1 <= x <= 1"),
    ("sqrt(x-2)^2=x-2", "x >= 2"),
    ("ln(x^2)=2*ln(abs(x))", "x != 0"),
    ("atan(x)+atan(1/x)=pi/2", "x > 0"),
    ("0^x=0", "x > 0"),
    ("x^2/x=x", "x != 0"),
]


@pytest.mark.parametrize(("equation", "description"), SELF_SETS)
def test_self_check_sets(equation: str, description: str) -> None:
    out = solve(equation)
    assert out["ok"] and out["kind"] == "set", out
    assert out["description"] == description
    names = names_of(equation)
    x = names["x"]
    got = doc_set(out, x, names, {})
    for t in ("-7", "-2", "-1", "-1/2", "0", "1/3", "1", "3/2", "2", "3", "5", "10"):
        v = sp.Rational(t)
        left, right = equation.split("=")
        tree = sp.Add(sym(left, names, False), -sym(right, names, False), evaluate=False)
        defined = all(c.subs(x, v) is not sp.false for c in domain_conditions(tree))
        if defined:
            sides = [realread(sym(side, names)).subs(x, v) for side in (left, right)]
            defined = all(
                not node.has(sp.zoo, sp.nan) and abs(sp.im(sp.N(node, 40))) < 1e-30
                for side in sides
                for node in sp.preorder_traversal(side)
                if node.is_number
            )  # asin(-7) is not real
            residual = sides[0] - sides[1]
        member = defined and abs(sp.N(residual, 40)) < 1e-30
        assert (v in got) == bool(member), (equation, t)


# --- the third review's 417 calls ----------------------------------------------------------------
# Every call the reviewer made (beyond the second review's list), with today's answer as the
# expectation. The 140 answers that changed since the review were checked one by one: set
# descriptions in plain text, special parameter values, the review's wrong answers corrected,
# and the refusals it asked for answered. Each document is also scanned for SymPy names.

CALLS = json.loads((Path(__file__).parent / "review3_calls.json").read_text())


def fingerprint(doc: dict[str, Any]) -> dict[str, Any]:
    if not doc.get("ok", True):
        return {"error": doc["error"]["code"]}
    if "kind" in doc:
        rows = sorted(
            sorted(
                [
                    k,
                    c.get("expression")
                    or (c.get("number") or {}).get("approx")
                    or json.dumps(c.get("complex")),
                    c.get("conditions", []),
                ]
                for k, c in row.items()
            )
            for row in doc["solutions"]
        )
        out: dict[str, Any] = {"kind": doc["kind"], "rows": rows}
        for key in ("families", "description", "conditions"):
            if doc.get(key):
                out[key] = doc[key]
        if doc.get("special_cases"):
            out["special"] = [c["when"] for c in doc["special_cases"]]
        if doc.get("complete") is False:
            out["complete"] = False
        return out
    out = {"expression": doc.get("expression")}
    if doc.get("conditions"):
        out["conditions"] = doc["conditions"]
    return out


def test_the_list_has_417_calls() -> None:
    assert len(CALLS) == 417


@pytest.mark.parametrize(
    "item",
    [c for c in CALLS if not c.get("slow")],
    ids=lambda c: c["op"] + " " + json.dumps(c["args"])[:60],
)
def test_review3_calls(item: dict[str, Any]) -> None:
    from behemath.kernel.symbolic.ops import run

    try:
        doc = {"ok": True, **run(item["op"], dict(item["args"]), "en", L, False)["result"]}
    except BehemathError as e:
        doc = {"ok": False, "error": {"code": e.code}}
    if doc["ok"]:
        scan(item["op"], doc)
    got = json.loads(json.dumps(fingerprint(doc)))
    assert got == item["expect"]
