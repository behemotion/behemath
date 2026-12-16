"""The second review's 102-call regression list (review2-report.md): answers that were right.

Values are compared by their printed form; a number without a closed form by its leading digits
(`~` + prefix, `re|im` for a complex value). Fix round 3 normalised condition texts (ruling Minor 3):
`-a >= 0` is now `a <= 0`, `abs(a) > 0` is `a != 0`, `1 - y^2 >= 0` is `-1 <= y, y <= 1`, and
conditions that always hold are dropped; the expectations below carry the new texts.
"""

from typing import Any

import pytest

from behemath.kernel.errors import BehemathError
from behemath.kernel.limits import Limits
from behemath.kernel.symbolic.ops import run

L = Limits()


def _cell(c: dict[str, Any]) -> str:
    if c["expression"] is not None:
        return str(c["expression"])
    if "number" in c:
        return "~" + str(c["number"]["approx"])[:14]

    def part(p: dict[str, str]) -> str:
        return p.get("approx") or (p["num"] if p["den"] == "1" else p["num"] + "/" + p["den"])

    return "~" + part(c["complex"]["re"])[:10] + "|" + part(c["complex"]["im"])[:10]


def _row(r: dict[str, Any]) -> Any:
    cells = tuple(_cell(c) for c in r.values())
    conditions = tuple(next(iter(r.values())).get("conditions", []))
    return (cells, conditions) if conditions else cells


SOLVE = [
    ("x^2+a^2=0", "x", "real", "none", [], {}),
    ("x^2+a^2=0", "x", "complex", "parametric", [("-i*a",), ("i*a",)], {}),
    ("x^3+y=0; y=x-1", None, "real", "finite", [("~0.682327803828", "~-0.31767219617")], {}),
    (
        "x^3+y=0; y=x-1",
        None,
        "complex",
        "finite",
        [
            ("~-0.3411639|-1.1615413", "~-1.3411639|-1.1615413"),
            ("~-0.3411639|1.16154139", "~-1.3411639|1.16154139"),
            ("~0.682327803828", "~-0.31767219617"),
        ],
        {},
    ),
    ("abs(x)=a", "x", "real", "parametric", [(("-a",), ("a > 0",)), (("a",), ("a >= 0",))], {}),
    (
        "abs(x)=2*a",
        "x",
        "real",
        "parametric",
        [(("-2*a",), ("a > 0",)), (("2*a",), ("a >= 0",))],
        {},
    ),
    ("abs(x)+a=0", "x", "real", "parametric", [(("-a",), ("a <= 0",)), (("a",), ("a < 0",))], {}),
    (
        "abs(x-1)=abs(a)",
        "x",
        "real",
        "parametric",
        [(("1 - abs(a)",), ("a != 0",)), ("abs(a) + 1",)],
        {},
    ),
    ("y=x^5-x; y=1", None, "real", "finite", [("~1.167303978261", "1")], {}),
    (
        "y=x^5-x; y=1",
        None,
        "complex",
        "finite",
        [
            ("~-0.7648844|-0.3524715", "1"),
            ("~-0.7648844|0.35247154", "1"),
            ("~0.18123244|-1.0839541", "1"),
            ("~0.18123244|1.08395410", "1"),
            ("~1.167303978261", "1"),
        ],
        {},
    ),
    (
        "y=x^3-3*x; y=-1",
        None,
        "real",
        "finite",
        [("~-1.87938524157", "-1"), ("~0.347296355333", "-1"), ("~1.532088886237", "-1")],
        {},
    ),
    (
        "x^3-3*x+1=0",
        None,
        "complex",
        "finite",
        [("~-1.87938524157",), ("~0.347296355333",), ("~1.532088886237",)],
        {},
    ),
    (
        "x^4+x+1=0",
        None,
        "complex",
        "finite",
        [
            ("~-0.7271360|-0.4300142",),
            ("~-0.7271360|0.43001428",),
            ("~0.72713608|-0.9340992",),
            ("~0.72713608|0.93409928",),
        ],
        {},
    ),
    ("a*x=b", "x", "real", "parametric", [(("b/a",), ("a != 0",))], {}),
    (
        "x^2=a",
        "x",
        "real",
        "parametric",
        [(("-sqrt(a)",), ("a >= 0",)), (("sqrt(a)",), ("a >= 0",))],
        {},
    ),
    ("sqrt(x)=a", "x", "real", "parametric", [(("a^2",), ("a >= 0",))], {}),
    (
        "x^3+a*x=0",
        "x",
        "real",
        "parametric",
        [(("-sqrt(-a)",), ("a <= 0",)), ("0",), (("sqrt(-a)",), ("a <= 0",))],
        {},
    ),
    (
        "a*x+y=1; x-y=0",
        "x,y",
        "real",
        "parametric",
        [(("1/(a + 1)", "1/(a + 1)"), ("a != -1",))],
        {},
    ),
    (
        "x^2+y^2=1",
        "x",
        "real",
        "parametric",
        [(("-sqrt(1 - y^2)",), ("-1 <= y", "y <= 1")), (("sqrt(1 - y^2)",), ("-1 <= y", "y <= 1"))],
        {},
    ),
    (
        "sin(x)=a",
        "x",
        "real",
        "family",
        [],
        {
            "families": ["2*pi*n + asin(a)", "2*pi*n - asin(a) + pi"],
            "conditions": ["-1 <= a", "a <= 1"],
        },
    ),
    ("(x-1)*sin(x)=0", None, "real", "family", [("1",)], {"families": ["2*pi*n", "2*pi*n + pi"]}),
    ("x^(1/3)=-2", None, "real", "finite", [("-8",)], {}),
    ("x^(2/3)=4", None, "real", "finite", [("-8",), ("8",)], {}),
    ("2^x=x^2", None, "real", "numeric", [("~-0.76666469596",), ("2",), ("4",)], {}),
    ("cos(x)=x", None, "real", "numeric", [("~0.739085133215",)], {}),
    ("exp(x)=x+2", None, "real", "numeric", [("~-1.84140566043",), ("~1.146193220620",)], {}),
    (
        "x^8-x-1=0",
        None,
        "complex",
        "finite",
        [
            ("~-0.81165232002",),
            ("~-0.7542801|-0.5622412",),
            ("~-0.7542801|0.56224123",),
            ("~-0.1116209|-1.0334401",),
            ("~-0.1116209|1.03344013",),
            ("~0.72323656|-0.8071116",),
            ("~0.72323656|0.80711168",),
            ("~1.096981557798",),
        ],
        {},
    ),
    (
        "x^7-7*x+3=0",
        None,
        "complex",
        "finite",
        [
            ("~-1.44430220271",),
            ("~-0.7556610|-1.2061282",),
            ("~-0.7556610|1.20612825",),
            ("~0.428953171624",),
            ("~0.61666312|-1.2115803",),
            ("~0.61666312|1.21158033",),
            ("~1.293344853567",),
        ],
        {},
    ),
    ("x=1; x=1", None, "real", "finite", [("1",)], {}),
    ("(x-2)^2/(x-2)=0", None, "real", "none", [], {}),
    (
        "x/x=1",
        None,
        "real",
        "set",
        [],
        {"description": "x != 0"},
    ),
    ("sqrt(x-a)=b", "x", "real", "parametric", [(("a + b^2",), ("b >= 0",))], {}),
    (
        "x^2=a*b",
        "x",
        "real",
        "parametric",
        [(("-sqrt(a*b)",), ("a*b >= 0",)), (("sqrt(a*b)",), ("a*b >= 0",))],
        {},
    ),
    (
        "a*x^2+b*x+c=0",
        "x",
        "real",
        "parametric",
        [
            (("(-b + sqrt(-4*a*c + b^2))/(2*a)",), ("a != 0", "-4*a*c + b^2 >= 0")),
            (("(-b - sqrt(-4*a*c + b^2))/(2*a)",), ("a != 0", "-4*a*c + b^2 >= 0")),
        ],
        {},
    ),
    ("ln(x)=a", "x", "real", "parametric", [("exp(a)",)], {}),
    ("exp(x)=a", "x", "real", "parametric", [(("ln(a)",), ("a > 0",))], {}),
    ("a^x=2", "x", "real", "parametric", [(("ln(2)/ln(a)",), ("a > 0", "a != 1"))], {}),
    ("2^x=a", "x", "real", "parametric", [(("ln(a)/ln(2)",), ("a > 0",))], {}),
    ("1/x=a", "x", "real", "parametric", [(("1/a",), ("a != 0",))], {}),
    ("(x-a)*(x-b)=0", "x", "real", "parametric", [("a",), ("b",)], {}),
    (
        "ln(x)+ln(x-a)=0",
        "x",
        "real",
        "parametric",
        [("a/2 + sqrt(a^2 + 4)/2",)],
        {},
    ),
    ("exp(a*x)=b", "x", "real", "parametric", [(("ln(b)/a",), ("a != 0", "b > 0"))], {}),
    ("sqrt(x)=a-1", "x", "real", "parametric", [(("(a - 1)^2",), ("a >= 1",))], {}),
    ("sqrt(x-1)=sqrt(a-x)", "x", "real", "parametric", [(("a/2 + 1/2",), ("a >= 1",))], {}),
    (
        "x*y=a; x+y=b",
        "x,y",
        "real",
        "parametric",
        [
            (("b/2 + sqrt(-4*a + b^2)/2", "b/2 - sqrt(-4*a + b^2)/2"), ("-4*a + b^2 >= 0",)),
            (("b/2 - sqrt(-4*a + b^2)/2", "b/2 + sqrt(-4*a + b^2)/2"), ("-4*a + b^2 >= 0",)),
        ],
        {},
    ),
    (
        "x^2+y^2=a; x=y",
        "x,y",
        "real",
        "parametric",
        [
            (("-sqrt(2)*sqrt(a)/2", "-sqrt(2)*sqrt(a)/2"), ("a >= 0",)),
            (("sqrt(2)*sqrt(a)/2", "sqrt(2)*sqrt(a)/2"), ("a >= 0",)),
        ],
        {},
    ),
    (
        "sqrt(x)=a*x",
        "x",
        "real",
        "parametric",
        [("0",), (("a^(-2)",), ("a > 0",))],
        {},
    ),
    (
        "abs(2*x-a)=x",
        "x",
        "real",
        "parametric",
        [(("a",), ("a > 0",)), (("a/3",), ("a >= 0",))],
        {},
    ),
    ("abs(x)=x+a", "x", "real", "parametric", [(("-a/2",), ("a > 0",))], {}),
    (
        "sin(x)=sin(2*x)",
        None,
        "real",
        "family",
        [],
        {"families": ["2*pi*n", "2*pi*n + 5*pi/3", "2*pi*n + pi", "2*pi*n + pi/3"]},
    ),
    (
        "cos(3*x)=1/2",
        None,
        "real",
        "family",
        [],
        {"families": ["2*pi*n/3 + 5*pi/9", "2*pi*n/3 + pi/9"]},
    ),
    ("tan(x)^2=3", None, "real", "family", [], {"families": ["pi*n + 2*pi/3", "pi*n + pi/3"]}),
    ("sin(x)+cos(x)=1", None, "real", "family", [], {"families": ["2*pi*n", "2*pi*n + pi/2"]}),
    ("sin(x)=1/2", None, "real", "family", [], {"families": ["2*pi*n + 5*pi/6", "2*pi*n + pi/6"]}),
    ("cos(x)=2", None, "real", "none", [], {}),
    (
        "sin(2*x)=cos(x)",
        None,
        "real",
        "family",
        [],
        {"families": ["2*pi*n + 3*pi/2", "2*pi*n + 5*pi/6", "2*pi*n + pi/2", "2*pi*n + pi/6"]},
    ),
    ("sqrt(x^2)=x", None, "real", "set", [], {"description": "x >= 0"}),
    (
        "(x^2-1)/(x-1)=x+1",
        None,
        "real",
        "set",
        [],
        {"description": "x != 1"},
    ),
    ("abs(x)=x", None, "real", "set", [], {"description": "x >= 0"}),
    ("1/x=0", None, "real", "none", [], {}),
    ("x^2=2", None, "real", "finite", [("-sqrt(2)",), ("sqrt(2)",)], {}),
    ("(x-1)^2=0; y=x", None, "real", "finite", [("1", "1")], {}),
    (
        "x^2+y^2+z^2=14; x+y+z=6; x*y*z=6",
        None,
        "real",
        "finite",
        [
            ("1", "2", "3"),
            ("1", "3", "2"),
            ("2", "1", "3"),
            ("2", "3", "1"),
            ("3", "1", "2"),
            ("3", "2", "1"),
        ],
        {},
    ),
    ("x^2+y^2=-1; x=y", None, "real", "none", [], {}),
    (
        "x^2+y^2=-1; x=y",
        None,
        "complex",
        "finite",
        [("-sqrt(2)*i/2", "-sqrt(2)*i/2"), ("sqrt(2)*i/2", "sqrt(2)*i/2")],
        {},
    ),
    ("x^3-y=0; y^3-x=0", None, "real", "finite", [("-1", "-1"), ("0", "0"), ("1", "1")], {}),
    ("x^2+y^2=1; x^2+y^2=4", None, "real", "none", [], {}),
    ("x*y*z=1; x+y+z=3; x*y+y*z+z*x=3", None, "real", "finite", [("1", "1", "1")], {}),
    (
        "x^2+y=1; x+y^2=1",
        None,
        "real",
        "finite",
        [
            ("-sqrt(5)/2 - 1/2", "-sqrt(5)/2 - 1/2"),
            ("0", "1"),
            ("-1/2 + sqrt(5)/2", "-1/2 + sqrt(5)/2"),
            ("1", "0"),
        ],
        {},
    ),
    ("x+y=1; 2*x+2*y=2", None, "real", "parametric", [("1 - y", "y")], {"free": ["y"]}),
    ("x+y=2; x-y=0; x*y=3", None, "real", "none", [], {}),
    ("1/(x-1)+1/(x+1)=2/(x^2-1)", None, "real", "none", [], {}),
    ("ln(x)+ln(x-2)=ln(3)", None, "real", "finite", [("3",)], {}),
    ("ln(x^2)=2", None, "real", "finite", [("-e",), ("e",)], {}),
    ("abs(x^2-1)=x", None, "real", "finite", [("-1/2 + sqrt(5)/2",), ("1/2 + sqrt(5)/2",)], {}),
    ("sqrt(2*x+3)-sqrt(x+1)=1", None, "real", "finite", [("-1",), ("3",)], {}),
    ("3^(2*x)-4*3^x+3=0", None, "real", "finite", [("0",), ("1",)], {}),
    ("exp(2*x)-3*exp(x)+2=0", None, "real", "finite", [("0",), ("ln(2)",)], {}),
    ("x^4+1=0", None, "real", "none", [], {}),
    (
        "(x+2)^(1/3)=x",
        None,
        "real",
        "finite",
        [("1/(3*(sqrt(78)/9 + 1)^(1/3)) + (sqrt(78)/9 + 1)^(1/3)",)],
        {},
    ),
    ("x^(1/3)+x^(1/2)=2", None, "real", "finite", [("1",)], {}),
    ("(x-1)^(2/3)=1", None, "real", "finite", [("0",), ("2",)], {}),
]


@pytest.mark.parametrize(("equations", "for_", "domain", "kind", "rows", "extra"), SOLVE)
def test_solve_regression(
    equations: str, for_: str | None, domain: str, kind: str, rows: list[Any], extra: dict[str, Any]
) -> None:
    args = {
        "equations": [p.strip() for p in equations.split(";")],
        "for": for_.split(",") if for_ else [],
        "domain": domain,
    }
    out = run("solve", args, "en", L, False)["result"]
    assert out["kind"] == kind
    got = [_row(r) for r in out["solutions"]]
    assert sorted(map(repr, got)) == sorted(map(repr, rows))
    for key, value in extra.items():
        assert out[key] == value, key


REWRITES = [
    ("simplify", {"expression": "(x^2-1)/(x+1)"}, "x - 1"),
    ("simplify", {"expression": "sin(x)^2+cos(x)^2"}, "1"),
    ("simplify", {"expression": "sqrt(x^2)"}, "abs(x)"),
    ("simplify", {"expression": "2*sin(x)*cos(x)"}, "sin(2*x)"),
    (
        "expand",
        {"expression": "(x+y)^5"},
        "x^5 + 5*x^4*y + 10*x^3*y^2 + 10*x^2*y^3 + 5*x*y^4 + y^5",
    ),
    ("expand", {"expression": "(x-1)*(x+1)*(x^2+1)"}, "x^4 - 1"),
    ("factor", {"expression": "x^4-1"}, "(x - 1)*(x + 1)*(x^2 + 1)"),
    ("factor", {"expression": "x^3-6*x^2+11*x-6"}, "(x - 3)*(x - 2)*(x - 1)"),
    ("factor", {"expression": "2^64-1"}, "3*5*17*257*641*65537*6700417"),
    ("factor", {"expression": "360"}, "2^3*3^2*5"),
    ("differentiate", {"expression": "x^x"}, "x^x*(ln(x) + 1)"),
    ("differentiate", {"expression": "ln(x)/x", "order": 3}, "(11 - 6*ln(x))/x^4"),
    ("integrate", {"expression": "x^2*exp(x)"}, "(x^2 - 2*x + 2)*exp(x)"),
    ("integrate", {"expression": "sqrt(1-x^2)"}, "x*sqrt(1 - x^2)/2 + asin(x)/2"),
    ("integrate", {"expression": "1/x", "from": "1", "to": "e"}, "1"),
    ("integrate", {"expression": "1/sqrt(x)", "from": "0", "to": "1"}, "2"),
    ("integrate", {"expression": "1/x^2", "from": "1", "to": "inf"}, "1"),
    (
        "integrate",
        {"expression": "1/x", "from": "-1", "to": "1"},
        "!the integral does not converge",
    ),
    ("substitute", {"expression": "x^2+y", "values": {"x": "3", "y": "4"}}, "13"),
    ("substitute", {"expression": "1/x", "values": {"x": "0"}}, "!division by zero"),
]


@pytest.mark.parametrize(("op", "args", "expected"), REWRITES)
def test_rewrite_regression(op: str, args: dict[str, Any], expected: str) -> None:
    if expected.startswith("!"):
        with pytest.raises(BehemathError, match=expected[1:]):
            run(op, args, "en", L, False)
        return
    assert run(op, args, "en", L, False)["result"]["expression"] == expected


def test_the_list_has_102_calls() -> None:
    assert len(SOLVE) + len(REWRITES) == 102
