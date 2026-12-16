"""Fix round 3 self-check: 60 new problems where the reviews found the engine weak, each
checked independently (test code may use SymPy's parser and mpmath freely).

- parametric rows: substituted at grid values meeting their conditions, under the real reading
  of odd roots; completeness: real roots found by a numeric scan at fixed parameter values must
  be produced by a row whose conditions hold;
- odd fractional powers, identities, systems: the expected answers worked out by hand;
- numeric roots: every printed digit compared with mpmath `findroot` at 75 digits, and a scan
  for roots the search missed.
"""
# mypy: ignore-errors
# ruff: noqa

import itertools
import re
import time

import mpmath as mp
import pytest
import sympy as sp
from sympy.parsing.sympy_parser import parse_expr

from behemath.kernel.errors import BehemathError
from behemath.kernel.limits import Limits
from behemath.kernel.symbolic.ops import run

L = Limits()
FUN = {"sqrt", "ln", "exp", "sin", "cos", "tan", "abs", "e", "pi", "i", "atan", "asin", "acos"}


def sym(text, names):
    text = re.sub(r"\bln\(", "log(", text.replace("^", "**"))
    text = re.sub(r"\bi\b", "I", re.sub(r"\be\b", "E", text))
    return parse_expr(
        text, local_dict={**names, "I": sp.I, "E": sp.E, "abs": sp.Abs}, evaluate=True
    )


def realread(e):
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


def holds(text, names, point):
    for part in text.split(" or "):
        if " and " in part and part.startswith("(") and part.endswith(")"):
            part = part[1:-1]
        if all(bool(sym(c, names).subs(point)) for c in part.split(" and ")):
            return True
    return False


GRID = [
    sp.Rational(v)
    for v in (
        "-7",
        "-3",
        "-2",
        "-1",
        "-1/2",
        "-1/4",
        "0",
        "1/4",
        "1/2",
        "1",
        "5/4",
        "3/2",
        "2",
        "3",
        "7",
    )
]


def names_of(eqs):
    names = {}
    for eq in eqs:
        for n in re.findall(r"[A-Za-z_]\w*", eq):
            if n not in FUN:
                names.setdefault(n, sp.Symbol(n, real=True))
    return names


def sides(eqs, names):
    out = []
    for eq in eqs:
        l, r = eq.split("=")
        out.append(sym(l, names) - sym(r, names))
    return out


def scan_roots(f, x):
    g = sp.lambdify(x, f, modules="mpmath")

    def val(t):
        try:
            v = g(mp.mpf(t))
            if isinstance(v, mp.mpc):
                if abs(v.imag) > 1e-20:
                    return None
                v = v.real
            return v if mp.isfinite(v) else None
        except Exception:
            return None

    pts = [-60 + 120 * i / 6000 for i in range(6001)]
    vals = [val(t) for t in pts]
    roots = []
    for i in range(1, len(pts)):
        u, v = vals[i - 1], vals[i]
        if v is not None and v == 0:
            roots.append(mp.mpf(pts[i]))
            continue
        if u is None or v is None or u == 0 or (u > 0) == (v > 0):
            continue
        try:
            r = mp.findroot(
                lambda t: val(t) if val(t) is not None else mp.inf,
                (pts[i - 1], pts[i]),
                solver="illinois",
            )
        except Exception:
            continue
        fr = val(r)
        if fr is not None and abs(fr) < 1e-15:
            roots.append(r)
    return roots


def in_domain(f, x, root):
    for node in sp.preorder_traversal(f):
        if isinstance(node, sp.log) and sp.N(node.args[0].subs(x, root)) <= 0:
            return False
        if node.is_Pow and node.exp.is_Rational and node.exp.q % 2 == 0:
            if sp.N(node.base.subs(x, root)) < 0:
                return False
    return True


def run_solve(eqs, unknowns, domain="real"):
    return run("solve", {"equations": eqs, "for": unknowns, "domain": domain}, "en", L, False)[
        "result"
    ]


PROBLEMS = []


def P(cat, eq, unk=None, domain="real", expect=None):
    PROBLEMS.append((cat, eq, unk, domain, expect))


# parametric radicals / abs / logs
for eq in [
    "sqrt(x+a)=x-1",
    "sqrt(2*x+a)=x",
    "sqrt(x)=a-x",
    "sqrt(x^2+a)=x+1",
    "abs(x-a)=2",
    "abs(x-1)=a*x",
    "abs(2*x+1)=a",
    "ln(x)=ln(a)+1",
    "ln(x-a)=0",
    "ln(x^2)=a",
    "sqrt(x-a)=sqrt(2*x-1)",
    "x+sqrt(x)=a",
    "sqrt(a-x)=x",
    "exp(x)=a*exp(-x)",
    "sqrt(x)+sqrt(x+a)=1",
]:
    P("param", eq, "x")
# odd fractional powers
for eq, exp_ in [
    ("x^(1/3)=x^2", ["0", "1"]),
    ("(x+1)^(1/3)=-1", ["-2"]),
    ("x^(3/5)=x", ["-1", "0", "1"]),
    ("x^(2/3)+x^(1/3)-2=0", ["-8", "1"]),
    ("(x-2)^(1/5)=-1", ["1"]),
    ("x^(5/3)=x", ["-1", "0", "1"]),
    ("(2*x)^(1/3)=x", ["-sqrt(2)", "0", "sqrt(2)"]),
    ("x^(2/5)=x^(1/5)", ["0", "1"]),
]:
    P("odd", eq, None, "real", exp_)
P("odd-param", "x^(1/3)=a", "x")
P("odd-param", "x^(4/3)=a", "x")
# identities on restricted domains
for eq, d in [
    ("sqrt(x)^2=x", "x >= 0"),
    ("ln(exp(x))=x", "ALL"),
    ("1/(1/x)=x", "x != 0"),
    ("sqrt(x)/sqrt(x)=1", "x > 0"),
    ("ln(x*x)=ln(x^2)", "x != 0"),
    ("(x^2-4)/(x-2)=x+2", "x != 2"),
    ("acos(x)-acos(x)=0", "-1 <= x <= 1"),
    ("tan(x)/tan(x)=1", "REFUSE"),
    ("sqrt(x-1)*sqrt(x-1)=x-1", "x >= 1"),
    ("ln(x)+ln(x)=ln(x^2)", "x > 0"),
]:
    P("identity", eq, None, "real", d)
# systems
for eq, unk, exp_ in [
    ("x^2+(y-1)^2=0", "x,y", [("0", "1")]),
    ("(x-y)^2+(y-3)^2=0", "x,y", [("3", "3")]),
    ("x^2+y^2+z^2=0; x+y=z", "x,y,z", [("0", "0", "0")]),
    ("x^4+y^2+2=0", "x,y", "NONE"),
    ("x*(y-1)=0; y*(x-2)=0", "x,y", [("0", "0"), ("2", "1")]),
    ("x*y*z=0; x+y+z=0", "x,y,z", "COMP3"),
    ("(x-1)*(y-2)=0", "x,y", "COMP2"),
    ("x^2=y^2; x+y=2", "x,y", [("1", "1")]),
    ("x^2+y^2=4; x*y=0", "x,y", [("-2", "0"), ("0", "-2"), ("0", "2"), ("2", "0")]),
    ("abs(x)+abs(y)=0", "x,y", [("0", "0")]),
    ("sqrt(x)+sqrt(y)=0", "x,y", [("0", "0")]),
    ("x^2-y=0; x-y=0", "x,y", [("0", "0"), ("1", "1")]),
]:
    P("system", eq, unk, "real", exp_)
# numeric fallback
for eq in [
    "cos(x)=x/3",
    "sin(x)=1/(x+1)",
    "x*ln(x)=1",
    "exp(-x)=x^(1/3)",
    "tan(x)=1/x",
    "1/(x-2)=ln(x)",
    "x^x=2",
    "exp(x)=1/(x^2-1)",
    "sqrt(x)=cos(x)",
    "exp(x)=10*x^3",
    "atan(x)=x/2",
    "sin(x)/x=1/3",
]:
    P("numeric", eq)
P("numeric", "(x-1)/(x-3)=exp(-x)", None, "real", "REFUSE")  # no real root: an honest refusal
assert len(PROBLEMS) == 60, len(PROBLEMS)


def verify(cat, eq, unk, domain, expect):
    eqs = [p.strip() for p in eq.split(";")]
    unknowns = unk.split(",") if unk else []
    t = time.perf_counter()
    try:
        out = run_solve(eqs, unknowns, domain)
    except BehemathError as e:
        dt = time.perf_counter() - t
        ok = expect == "REFUSE"
        return ok, dt, f"refused: {e} ({e.hint})"
    dt = time.perf_counter() - t
    names = names_of(eqs)
    S = [realread(s) for s in sides(eqs, names)]
    syms = [names[u] for u in (unknowns or out["symbols"])]
    summary = (
        out["kind"]
        + ": "
        + " | ".join(
            ", ".join(
                (c["expression"] or "~" + c.get("number", {}).get("approx", "?")[:16])
                for c in r.values()
            )
            + (
                " if " + ", ".join(next(iter(r.values()))["conditions"])
                if next(iter(r.values())).get("conditions")
                else ""
            )
            for r in out["solutions"]
        )
        + (f" {out.get('description', '')}" if out["kind"] == "set" else "")
        + (" [incomplete]" if out.get("complete") is False else "")
    )
    problems = []
    # every row: substitute at grid points meeting its conditions
    if out["kind"] in ("finite", "parametric", "numeric"):
        for r in out["solutions"]:
            conds = next(iter(r.values())).get("conditions", [])
            if any(c["expression"] is None for c in r.values()):
                vals = {names[n]: sp.Float(c["number"]["approx"], 60) for n, c in r.items()}
                for s in S:
                    res = sp.N(s.xreplace(vals), 50)
                    if not abs(res) < 1e-40:
                        problems.append(f"residual {res} at {vals}")
                continue
            vals = {names[n]: sym(c["expression"], names) for n, c in r.items()}
            params = sorted(
                {s for v in vals.values() for s in v.free_symbols}
                | {names[n] for c in conds for n in re.findall(r"[A-Za-z_]\w*", c) if n in names},
                key=str,
            )
            tested = 0
            for combo in itertools.islice(itertools.product(GRID, repeat=len(params)), 800):
                point = dict(zip(params, combo))
                try:
                    if not all(holds(c, names, point) for c in conds):
                        continue
                except TypeError:
                    continue
                full = {**point, **{u: v.subs(point) for u, v in vals.items()}}
                for s in S:
                    res = sp.N(s.xreplace(full), 50)
                    if not abs(res) < 1e-40:
                        problems.append(
                            f"row {r and [c['expression'] for c in r.values()]} fails at {point}: {res}"
                        )
                tested += 1
            if params and tested == 0:
                problems.append(f"row never testable {conds}")
    # completeness for one-unknown equations with a parameter: scan at grid values
    if cat in ("param", "odd-param") and out["kind"] in ("parametric", "none", "finite"):
        x = names[unknowns[0]]
        a = [s for s in names.values() if s != x]
        for av in [sp.Rational(v) for v in ("-3", "-1/2", "0", "1/3", "1", "2", "5")]:
            f = S[0].subs({a[0]: av}) if a else S[0]
            if f.has(sp.zoo, sp.nan):
                continue
            roots = [rt for rt in scan_roots(f, x) if in_domain(f, x, rt)]
            active = []
            for r in out["solutions"]:
                conds = r["x"].get("conditions", [])
                try:
                    if all(holds(c, names, {a[0]: av}) for c in conds):
                        v = sp.N(sym(r["x"]["expression"], names).subs({a[0]: av}), 30)
                        if v.is_real or abs(sp.im(v)) < 1e-25:
                            active.append(sp.re(v))
                except TypeError:
                    pass
            for root in roots:
                if not any(abs(root - float(v)) < 1e-8 for v in active):
                    if out.get("complete") is False:
                        continue
                    problems.append(f"missing root {mp.nstr(root, 12)} at a={av}")
    if cat == "odd":
        got = [r["x"]["expression"] for r in out["solutions"]]
        if got != expect or out["kind"] != "finite":
            problems.append(f"expected {expect}")
    if cat == "identity":
        if expect == "ALL" and out["kind"] != "all":
            problems.append("expected all")
        elif expect not in ("ALL", "REFUSE") and out.get("description") != expect:
            problems.append(f"expected {expect}")
        elif expect == "REFUSE":
            problems.append("expected refusal")
    if cat == "system":
        got = sorted(tuple(r[n]["expression"] for n in out["symbols"]) for r in out["solutions"])
        if expect == "NONE":
            if out["kind"] != "none":
                problems.append("expected none")
        elif expect == "COMP3":
            if len(got) != 3 or out.get("complete") is False:
                problems.append("expected 3 components")
        elif expect == "COMP2":
            if len(got) != 2 or out.get("complete") is False:
                problems.append("expected 2 components")
        elif got != sorted(expect):
            problems.append(f"expected {expect}")
    if cat == "numeric":
        x = names["x"]
        f = sp.lambdify(x, S[0], modules="mpmath")
        mp.mp.dps = 75
        for r in out["solutions"]:
            c = r["x"]
            if c["expression"] is not None:
                continue
            v = mp.mpf(c["number"]["approx"])
            try:
                ref = mp.findroot(f, v)
            except Exception as e:
                problems.append(f"findroot failed near {c['number']['approx'][:12]}")
                continue
            want = mp.nstr(ref, 50)
            mine = c["number"]["approx"]
            if abs(ref - v) > mp.mpf(10) ** -48 * max(1, abs(ref)):
                problems.append(f"digits differ: {mine[:30]} vs {want[:30]}")
        mp.mp.dps = 15
        roots = scan_roots(S[0], x)
        got = [
            float(
                r["x"]["number"].get("approx")
                or sp.Rational(int(r["x"]["number"]["num"]), int(r["x"]["number"]["den"]))
            )
            for r in out["solutions"]
        ]
        miss = [
            float(rt)
            for rt in roots
            if abs(rt) < 20 and not any(abs(float(rt) - g) < 1e-6 for g in got)
        ]
        if miss and len(out["solutions"]) < 40:
            problems.append(f"scan finds roots not returned (|x|<20): {miss[:5]}")
    return (
        not problems,
        dt,
        summary + ("  PROBLEMS: " + "; ".join(problems[:4]) if problems else ""),
    )


@pytest.mark.parametrize("problem", PROBLEMS, ids=[p[1] for p in PROBLEMS])
def test_self_check(problem) -> None:
    ok, seconds, text = verify(*problem)
    assert ok, text
    assert seconds < 2, (seconds, text)
