from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.tokens import Kind, tokenize


def kinds(text: str, locale: str = "en", **kw: object) -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    for t in tokenize(text, locale, **kw)[:-1]:  # type: ignore[arg-type]
        out.append((t.kind.name, t.value if t.kind is Kind.NUM else t.text))
    return out


def test_ends_with_end() -> None:
    assert tokenize("1", "en")[-1].kind is Kind.END


def test_operator_spellings() -> None:
    assert kinds("620 × 24 · 30 ÷ 2 − 1 ** 2 ^ 3") == [
        ("NUM", F(620)),
        ("OP", "*"),
        ("NUM", F(24)),
        ("OP", "*"),
        ("NUM", F(30)),
        ("OP", "/"),
        ("NUM", F(2)),
        ("OP", "-"),
        ("NUM", F(1)),
        ("OP", "^"),
        ("NUM", F(2)),
        ("OP", "^"),
        ("NUM", F(3)),
    ]


@pytest.mark.parametrize("text", ["620x24", "620 x 24", "620 х 24", "620Х24", "620 X 24"])
def test_x_between_operands_multiplies(text: str) -> None:
    assert kinds(text) == [("NUM", F(620)), ("OP", "*"), ("NUM", F(24))]


def test_x_after_a_parenthesis_and_before_one() -> None:
    assert kinds("(2+3) x (4)")[5] == ("OP", "*")


def test_declared_x_is_a_name() -> None:
    assert kinds("2 * x", declared={"x"}) == [("NUM", F(2)), ("OP", "*"), ("NAME", "x")]
    assert ("NAME", "x") in kinds("3 x 4", declared={"x"})


def test_x_is_a_symbol_in_symbolic_mode() -> None:
    assert kinds("2x + 1", symbolic=True) == [
        ("NUM", F(2)),
        ("NAME", "x"),
        ("OP", "+"),
        ("NUM", F(1)),
    ]
    assert kinds("5k", symbolic=True) == [("NUM", F(5)), ("NAME", "k")]


def test_names_and_scale_words() -> None:
    assert kinds("price * 5 тыс", "ru") == [("NAME", "price"), ("OP", "*"), ("NUM", F(5000))]
    assert kinds("тыс + 1", "ru")[0] == ("NAME", "тыс")  # not after a number: an ordinary name
    assert kinds("50% * 80") == [("NUM", F(1, 2)), ("OP", "*"), ("NUM", F(80))]


def test_separators() -> None:
    assert kinds("max(1; 5)") == [
        ("NAME", "max"),
        ("LPAREN", "("),
        ("NUM", F(1)),
        ("SEP", ";"),
        ("NUM", F(5)),
        ("RPAREN", ")"),
    ]
    assert kinds("max(1, 5)")[3] == ("SEP", ",")


def test_comma_in_a_call_is_refused() -> None:
    for locale in ("ru", "en"):
        with pytest.raises(InvalidInput, match="ambiguous comma"):
            tokenize("max(1,5)", locale)  # type: ignore[arg-type]
    with pytest.raises(InvalidInput, match="ambiguous comma"):
        tokenize("max((1,5); 2)", "ru")  # nested parentheses are still inside the call


def test_decimal_comma_outside_a_call() -> None:
    assert kinds("(1,5 + 2,5) * 2", "ru") == [
        ("LPAREN", "("),
        ("NUM", F(3, 2)),
        ("OP", "+"),
        ("NUM", F(5, 2)),
        ("RPAREN", ")"),
        ("OP", "*"),
        ("NUM", F(2)),
    ]


def test_positions() -> None:
    tokens = tokenize("12 + abc", "en")
    assert [(t.pos, t.end) for t in tokens[:-1]] == [(0, 2), (3, 4), (5, 8)]


@pytest.mark.parametrize("text", ["2 $ 3", "2 # 3", ".5 + 1", "a ~ b", "2 & 3"])
def test_unexpected_character(text: str) -> None:
    with pytest.raises(InvalidInput, match="unexpected character") as caught:
        tokenize(text, "en")
    assert caught.value.hint


def test_leading_dot_hint_and_one_based_position() -> None:
    with pytest.raises(InvalidInput, match="at position 5") as caught:
        tokenize("1 + .5", "en")
    assert caught.value.hint == "write 0.5, not .5"


def test_names_may_contain_x_and_unicode_letters() -> None:
    assert kinds("2 * xy + max + Цена_1") == [
        ("NUM", F(2)),
        ("OP", "*"),
        ("NAME", "xy"),
        ("OP", "+"),
        ("NAME", "max"),
        ("OP", "+"),
        ("NAME", "Цена_1"),
    ]


def test_x_followed_by_a_letter_is_not_multiplication() -> None:
    assert kinds("2 xy") == [("NUM", F(2)), ("NAME", "xy")]
    assert kinds("a x b") == [("NAME", "a"), ("OP", "*"), ("NAME", "b")]


def test_num_token_text_is_the_source_slice() -> None:
    token = tokenize("5 тыс", "ru")[0]
    assert token.text == "5 тыс" and token.value == F(5000) and (token.pos, token.end) == (0, 5)


def test_tabs_and_newlines_are_skipped() -> None:
    assert kinds("1\t+\n2") == [("NUM", F(1)), ("OP", "+"), ("NUM", F(2))]


def test_declared_identifier_wins_over_the_x_operator() -> None:
    assert kinds("2 * x1", declared={"x1"}) == [("NUM", F(2)), ("OP", "*"), ("NAME", "x1")]
    assert kinds("2 x1", declared={"x1"}) == [("NUM", F(2)), ("NAME", "x1")]


def test_declared_check_is_exact_for_the_single_character() -> None:
    assert kinds("2 X 3", declared={"X"}) == [("NUM", F(2)), ("NAME", "X"), ("NUM", F(3))]
    assert kinds("2 x 3", declared={"X"}) == [("NUM", F(2)), ("OP", "*"), ("NUM", F(3))]


@pytest.mark.parametrize("text", ["2 x1", "a x1", "(2+3) x4"])
def test_spaced_x_with_digit_is_ambiguous(text: str) -> None:
    with pytest.raises(InvalidInput, match=r"ambiguous `x[14]`") as caught:
        tokenize(text, "en")
    assert caught.value.hint and "in vars" in caught.value.hint


def test_ambiguous_hint_uses_the_actual_text() -> None:
    with pytest.raises(InvalidInput) as caught:
        tokenize("2 x15", "en")
    assert caught.value.hint == "write `*` to multiply, or pass `x15` in vars"


def test_x_between_operands_before_a_name_multiplies() -> None:
    assert kinds("2 x y") == [("NUM", F(2)), ("OP", "*"), ("NAME", "y")]
