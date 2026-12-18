from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.tokens import Kind, tokenize
from behemath.kernel.expr.tree import Binary, Call, Name, Number
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, parse_number, scan_exponent

L = Limits()


def kinds(text: str, **kw: object) -> list[Kind]:
    return [t.kind for t in tokenize(text, "en", **kw)][:-1]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1e3", F(1000)), ("2.5E-4", F(25, 100000)), ("1e+2", F(100)), ("7e0", F(7)),
        ("1.5e−1", F(15, 100)), ("1e3%", F(10)),
    ],
)  # fmt: skip
def test_e_notation_is_one_number_token(text: str, value: F) -> None:
    for symbolic in (False, True):
        if "%" in text and symbolic:
            continue
        tokens = tokenize(text, "en", symbolic=symbolic)
        assert [t.kind for t in tokens] == [Kind.NUM, Kind.END] and tokens[0].value == value


def test_a_declared_name_of_that_spelling_wins() -> None:
    assert kinds("1e3", declared={"e3"}) == [Kind.NUM, Kind.NAME]
    assert kinds("1e3", declared={"e3"}, symbolic=True) == [Kind.NUM, Kind.NAME]
    assert kinds("1e3x", symbolic=True) == [Kind.NUM, Kind.NAME]  # `e3x` is a name
    assert kinds("2e - 3", symbolic=True) == [Kind.NUM, Kind.NAME, Kind.OP, Kind.NUM]
    assert kinds("2e", symbolic=True) == [Kind.NUM, Kind.NAME]


def test_exponent_is_bounded() -> None:
    assert scan_exponent("e1000", 0) == (1000, 5)
    with pytest.raises(InvalidInput, match="exponent is too large"):
        scan_exponent("e1001", 0)
    with pytest.raises(InvalidInput, match="exponent is too large"):
        tokenize("1e99999999", "en")


@pytest.mark.parametrize(
    ("text", "locale", "value"),
    [("1e3", "en", F(1000)), ("-2.5E-4", "en", F(-25, 100000)), ("1,5e2", "ru", F(150)),
     ("1e3 k", "en", F(10**6))],
)  # fmt: skip
def test_parse_number_reads_e_notation(text: str, locale: str, value: F) -> None:
    assert parse_number(text, locale) == Num(value, True)  # type: ignore[arg-type]
    with pytest.raises(InvalidInput):
        parse_number(text, locale, exponent=False)  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["1e", "e3", "1e3.5", "1 e3", "1e 3"])
def test_parse_number_refuses(text: str) -> None:
    with pytest.raises(InvalidInput):
        parse_number(text, "en")


def test_bang_and_degree_tokens() -> None:
    assert kinds("5!") == [Kind.NUM, Kind.BANG]
    assert kinds("(2+1)!") == [Kind.LPAREN, Kind.NUM, Kind.OP, Kind.NUM, Kind.RPAREN, Kind.BANG]
    assert (
        kinds("30°") == kinds("30 °") == kinds("30deg") == kinds("30 deg") == [Kind.NUM, Kind.DEG]
    )
    assert kinds("30 deg", declared={"deg"}) == [Kind.NUM, Kind.NAME]
    assert kinds("30 degrees") == [Kind.NUM, Kind.NAME]
    assert kinds("30°", symbolic=True) == [Kind.NUM, Kind.DEG]
    assert kinds("30 deg", symbolic=True) == [Kind.NUM, Kind.NAME]  # D1 keeps `30 * deg`


def test_factorial_parses_as_a_call() -> None:
    node = parse_expression("5!", "en", L)
    assert node == Call("factorial", (Number(F(5), 0, 1),), 0, 2)
    node = parse_expression("2^3!", "en", L)
    assert isinstance(node, Binary) and node.op == "^" and isinstance(node.right, Call)
    node = parse_expression("-3!", "en", L)
    assert node.op == "-" and isinstance(node.operand, Call)  # type: ignore[union-attr]
    node = parse_expression("n!", "en", L, declared={"n"})
    assert node == Call("factorial", (Name("n", 0, 1),), 0, 2)
    assert isinstance(parse_expression("(3!)!", "en", L), Call)
    assert isinstance(parse_expression("max(1; 2)!", "en", L), Call)


@pytest.mark.parametrize("text", ["5!!", "5! !", "!5", "5 + !"])
def test_factorial_refusals(text: str) -> None:
    with pytest.raises(InvalidInput):
        parse_expression(text, "en", L)


def test_double_bang_hint() -> None:
    with pytest.raises(InvalidInput) as info:
        parse_expression("5!!", "en", L)
    assert info.value.hint is not None and "(5!)!" in info.value.hint


def test_degrees_parse_as_times_pi_over_180() -> None:
    node = parse_expression("30°", "en", L)
    assert isinstance(node, Binary) and node.op == "*" and (node.pos, node.end) == (0, 3)
    assert node.left == Number(F(30), 0, 2)
    ratio = node.right
    assert isinstance(ratio, Binary) and ratio.op == "/"
    assert ratio.left == Name("pi", 2, 3) and ratio.right == Number(F(180), 2, 3)
    with pytest.raises(InvalidInput):
        parse_expression("(30)°", "en", L)  # only directly after a number
    with pytest.raises(InvalidInput):
        parse_expression("x°", "en", L, declared={"x"})


def test_double_bang_hint_keeps_the_parentheses() -> None:
    with pytest.raises(InvalidInput) as info:
        parse_expression("(2+1)!!", "en", L)
    assert info.value.hint is not None and "((2+1)!)!" in info.value.hint


def test_a_stray_degree_mark_has_its_own_hint() -> None:
    with pytest.raises(InvalidInput) as info:
        parse_expression("(30)°", "en", L)
    assert info.value.hint is not None and "directly after a number" in info.value.hint


def test_factorial_of_a_parenthesised_operand_spans_the_parentheses() -> None:
    for text in ("(2+1)!", "((2+1))!", "f(2)!", "3!", "x!"):
        node = parse_expression(text, "en", L, declared={"x"})
        assert isinstance(node, Call) and text[node.pos : node.end] == text
    node = parse_expression("1 + (2+1)!", "en", L)
    assert isinstance(node, Binary)
    assert "1 + (2+1)!"[node.right.pos : node.right.end] == "(2+1)!"


def test_symbolic_e_before_minus_keeps_the_old_reading() -> None:
    assert kinds("2e-3x", symbolic=True) == [Kind.NUM, Kind.NAME, Kind.OP, Kind.NUM, Kind.NAME]


def test_ru_grouped_number_takes_an_exponent() -> None:
    tokens = tokenize("1 000e3", "ru")
    assert [t.kind for t in tokens] == [Kind.NUM, Kind.END] and tokens[0].value == F(1000000)


def test_a_declared_e_wins_over_e_notation() -> None:
    assert kinds("2e-3", declared={"e"}, symbolic=True) == [
        Kind.NUM, Kind.NAME, Kind.OP, Kind.NUM,
    ]  # fmt: skip
