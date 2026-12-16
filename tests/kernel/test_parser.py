import contextlib
import inspect
import sys
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.parser import parse_equation, parse_expression
from behemath.kernel.expr.tree import Binary, Call, Equation, Name, Node, Number, Unary
from behemath.kernel.limits import Limits

L = Limits()


def show(node: Node) -> str:
    """A fully parenthesised rendering, so precedence is visible."""
    match node:
        case Number(value=v):
            return str(v)
        case Name(name=n):
            return n
        case Unary(op=op, operand=x):
            return f"({op}{show(x)})"
        case Binary(op=op, left=a, right=b):
            return f"({show(a)}{op}{show(b)})"
        case Call(name=n, args=args):
            return f"{n}[{';'.join(show(a) for a in args)}]"
    raise AssertionError(node)


def p(text: str, **kw: object) -> str:
    return show(parse_expression(text, "en", L, **kw))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("1 + 2 * 3", "(1+(2*3))"),
        ("(1 + 2) * 3", "((1+2)*3)"),
        ("8 / 4 / 2", "((8/4)/2)"),
        ("8 - 4 - 2", "((8-4)-2)"),
        ("2 ^ 3 ^ 2", "(2^(3^2))"),
        ("-2 ^ 2", "(-(2^2))"),
        ("2 ^ -1", "(2^(-1))"),
        ("-3 + 5", "((-3)+5)"),
        ("--3", "(-(-3))"),
        ("+3", "(+3)"),
        ("2 * -3", "(2*(-3))"),
        ("620 x 24 x 30", "((620*24)*30)"),
        ("sqrt(16) + 1", "(sqrt[16]+1)"),
        ("max(1; 2; 3)", "max[1;2;3]"),
        ("max(1, 2)", "max[1;2]"),
        ("round(10 / 3; 2)", "round[(10/3);2]"),
        ("pi * r ^ 2", "(pi*(r^2))"),
        ("1 - 2 * 3 + 4 / 5 - 6", "(((1-(2*3))+(4/5))-6)"),
        ("2 * 3 - 4", "((2*3)-4)"),
        ("2 - 3 * 4 * 5", "(2-((3*4)*5))"),
    ],
)
def test_precedence(text: str, tree: str) -> None:
    assert p(text) == tree


def test_number_values_and_spans() -> None:
    node = parse_expression("1.5 + 20", "en", L)
    assert isinstance(node, Binary) and isinstance(node.left, Number)
    assert node.left.value == F(3, 2) and (node.left.pos, node.left.end) == (0, 3)
    assert (node.pos, node.end) == (0, 8)
    inner = parse_expression("2 * (b - 4)", "en", L)
    assert isinstance(inner, Binary) and (inner.right.pos, inner.right.end) == (5, 10)


def test_call_and_unary_spans() -> None:
    call = parse_expression("max(1; 2)", "en", L)
    assert (call.pos, call.end) == (0, 9)
    neg = parse_expression("-x", "en", L)
    assert (neg.pos, neg.end) == (0, 2)


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("2x", "(2*x)"),
        ("2x^2", "(2*(x^2))"),
        ("2(x + 1)", "(2*(x+1))"),
        ("3x + 2y", "((3*x)+(2*y))"),
        ("ab", "ab"),
        ("x * y", "(x*y)"),
        ("-2x", "((-2)*x)"),
        ("x^2y", "((x^2)*y)"),
        ("6 / 2x", "((6/2)*x)"),
        ("2sin(x)", "(2*sin[x])"),
    ],
)
def test_implicit_multiplication_in_symbolic_mode(text: str, tree: str) -> None:
    assert p(text, symbolic=True) == tree


def test_no_implicit_multiplication_outside_symbolic_mode() -> None:
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("2 (3 + 1)", "en", L)
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("2 3", "en", L)
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("x y", "en", L, symbolic=True)  # only number-then-symbol is implicit


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "1 +",
        "* 2",
        "(1 + 2",
        "1 + 2)",
        "max(1; )",
        "max()",
        "1 ; 2",
        "1 = 1",
        "()",
        "2 ^",
    ],
)
def test_syntax_errors(text: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_expression(text, "en", L)
    assert caught.value.hint


def test_error_messages_name_the_problem() -> None:
    cases = {
        "": "empty expression",
        "1 +": "an operand is missing",
        "(1 + 2": "unbalanced",
        "1 + 2)": "unbalanced",
        "1 ; 2": "separator",
        "1 = 1": "unexpected `=`",
        "2 3": "between `2` and `3`",
    }
    for text, fragment in cases.items():
        with pytest.raises(InvalidInput, match=fragment):
            parse_expression(text, "en", L)
    with pytest.raises(InvalidInput, match="position 4"):
        parse_expression("1 +", "en", L)


def test_equation() -> None:
    eq = parse_equation("2x + 1 = 7", "en", L)
    assert isinstance(eq, Equation)
    assert (show(eq.left), show(eq.right)) == ("((2*x)+1)", "7")
    assert (eq.pos, eq.end) == (0, 10)
    for bad in ("2x + 1", "1 = 2 = 3", "= 2", "x ="):
        with pytest.raises(InvalidInput):
            parse_equation(bad, "en", L)


def test_length_limit() -> None:
    with pytest.raises(LimitExceeded, match="too long"):
        parse_expression("1+" * 1000 + "1", "en", L)
    assert parse_expression("1+" * 999 + "1", "en", L) is not None


@pytest.mark.parametrize(
    "text",
    [
        "(" * 5000 + "1" + ")" * 5000,
        "-" * 1999 + "1",
        "2^" * 900 + "2",
        "abs(" * 400 + "1" + ")" * 400,
    ],
)
def test_deep_nesting_is_a_limit_not_a_crash(text: str) -> None:
    big = Limits(max_expression_chars=100_000)
    with pytest.raises(LimitExceeded, match="nested too deeply"):
        parse_expression(text, "en", big)


def test_nesting_just_under_the_limit_parses() -> None:
    big = Limits(max_expression_chars=100_000)
    assert parse_expression("(" * 99 + "1" + ")" * 99, "en", big) is not None
    assert parse_expression("abs(" * 99 + "1" + ")" * 99, "en", big) is not None


def test_long_flat_expressions_are_fine() -> None:
    node = parse_expression("+".join(["1"] * 900), "en", L)  # 899 additions, left-nested
    assert isinstance(node, Binary)


def test_cyrillic_names_and_locale_numbers() -> None:
    node = parse_expression("цена * 1,5", "ru", L)
    assert show(node) == "(цена*3/2)"


def _recurse(depth: int, text: str) -> Node:
    if depth:
        return _recurse(depth - 1, text)
    return parse_expression(text, "en", L)


def test_parsing_from_a_deep_stack_never_raises_recursion_error() -> None:
    with contextlib.suppress(LimitExceeded):
        _recurse(300, "abs(" * 90 + "1" + ")" * 90)


def test_recursion_error_becomes_a_limit() -> None:
    with pytest.raises(LimitExceeded, match="nested too deeply"):
        _recurse(
            sys.getrecursionlimit() - len(inspect.stack(0)) - 150, "abs(" * 150 + "1" + ")" * 150
        )  # nearly out of stack already


def test_moderate_nesting_parses_at_default_limits() -> None:
    assert parse_expression("(" * 60 + "1" + ")" * 60, "en", L) is not None


def test_hint_after_a_trailing_x() -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_expression("2 x", "en", L)
    assert caught.value.hint and "pass x in vars" in caught.value.hint
