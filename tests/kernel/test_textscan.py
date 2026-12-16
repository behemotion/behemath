import time
from fractions import Fraction as F

import pytest

from behemath.kernel.claims import Written
from behemath.kernel.textscan import Kind, TextToken, scan_text
from tests.timing import budget


def show(text: str, locale: str = "en") -> list[str]:
    """Each token as a short string: NUM(text=value[~ when ranged]), OP*, WORD(text), ..."""
    out: list[str] = []
    for t in scan_text(text, locale):  # type: ignore[arg-type]
        piece = text[t.start : t.end]
        if t.kind is Kind.NUM:
            out.append(f"NUM({piece}={t.value}{'~' if t.ranged else ''})")
        elif t.kind is Kind.OP:
            out.append(f"OP{t.op}")
        else:
            out.append(f"{t.kind.name}({piece})")
    return out


def test_operators_and_a_number_with_a_scale_word() -> None:
    assert show("430 thousand (620 × 24 × 30)") == [
        "NUM(430 thousand=430000)",
        "LPAREN(()",
        "NUM(620=620)",
        "OP*",
        "NUM(24=24)",
        "OP*",
        "NUM(30=30)",
        "RPAREN())",
    ]
    assert show("5 * 2 ^ 3 ÷ 4 · 1 − 2 / 1 + 0") == [
        "NUM(5=5)",
        "OP*",
        "NUM(2=2)",
        "OP^",
        "NUM(3=3)",
        "OP/",
        "NUM(4=4)",
        "OP*",
        "NUM(1=1)",
        "OP-",
        "NUM(2=2)",
        "OP/",
        "NUM(1=1)",
        "OP+",
        "NUM(0=0)",
    ]


def test_names_are_words() -> None:
    assert show("Plant A 199,1 + Plant B 203,3 = 402,4", "ru") == [
        "WORD(Plant)",
        "WORD(A)",
        "NUM(199,1=1991/10)",
        "OP+",
        "WORD(Plant)",
        "WORD(B)",
        "NUM(203,3=2033/10)",
        "EQ(=)",
        "NUM(402,4=2012/5)",
    ]


@pytest.mark.parametrize(
    "text", ["620x24", "620 x 24", "620 х 24", "620Х24", "(620) X 24", "620 x (24)"]
)
def test_standalone_x_between_operands_multiplies(text: str) -> None:
    assert "OP*" in show(text)


def test_x_that_is_not_a_multiplication() -> None:
    assert show("2x growth") == [
        "NUM(2x=2)",
        "WORD(growth)",
    ]  # a glued suffix: judged only when shared
    assert show("x5 x 5") == ["WORD(x5)", "WORD(x)", "NUM(5=5)"]
    assert show("Plant x 5") == ["WORD(Plant)", "WORD(x)", "NUM(5=5)"]


def test_markdown_emphasis_and_currency_are_skipped() -> None:
    assert show("**446 400** (5)") == ["NUM(446 400=446400)", "LPAREN(()", "NUM(5=5)", "RPAREN())"]
    assert show("__8__ = 5") == ["NUM(8=8)", "EQ(=)", "NUM(5=5)"]
    assert show("$5 + $3 = 8 ₽") == ["NUM(5=5)", "OP+", "NUM(3=3)", "EQ(=)", "NUM(8=8)"]
    # `**` between digits is not emphasis (no flanking): an operator that cannot be read
    assert show("5 ** 2") == ["NUM(5=5)", "OP^", "NUM(2=2)"]
    assert scan_text("2**3", "en")[1].message == "`**` is ambiguous"
    assert show("**5** + 2") == ["NUM(5=5)", "OP+", "NUM(2=2)"]


def test_hyphens_and_dashes() -> None:
    assert show("5 - 3") == ["NUM(5=5)", "OP-", "NUM(3=3)"]
    assert show("-5 + 3 = -2") == ["OP-", "NUM(5=5)", "OP+", "NUM(3=3)", "EQ(=)", "OP-", "NUM(2=2)"]
    assert show("10-15") == ["NUM(10=10~)", "RANGE(-)", "NUM(15=15~)"]
    assert show("10–15") == ["NUM(10=10~)", "RANGE(–)", "NUM(15=15~)"]
    assert show("5–3") == ["NUM(5=5~)", "RANGE(–)", "NUM(3=3~)"]  # unspaced: a range
    (dash,) = [t for t in scan_text("5 – 3", "en") if t.kind is Kind.OP]
    assert (dash.op, dash.dash, dash.infix) == ("-", True, True)  # spaced: a possible minus
    assert show("Выручка — 446 400", "ru") == ["WORD(Выручка)", "OP-", "NUM(446 400=446400)"]
    assert show("- 5") == ["BREAK(-)", "NUM(5=5)"]  # a list bullet
    assert show("a-5") == ["WORD(a-5)"]


def test_dates_times_list_numbers_versions_and_names() -> None:
    assert show("1. Revenue 5\n2) 7") == [
        "LABEL(1.)",
        "WORD(Revenue)",
        "NUM(5=5)",
        "NL(\n)",
        "LABEL(2))",
        "NUM(7=7)",
    ]
    assert show("on 14.12.2026 at 10:30, 14/12/26") == [
        "WORD(on)",
        "LABEL(14.12.2026)",
        "WORD(at)",
        "LABEL(10:30)",
        "BREAK(,)",
        "LABEL(14/12/26)",
    ]
    assert show("2026-12-14") == [
        "NUM(2026=2026~)",
        "RANGE(-)",
        "NUM(12=12~)",
        "RANGE(-)",
        "NUM(14=14~)",
    ]
    assert show("v1.2.3 1.2.3") == ["WORD(v1.2.3)", "LABEL(1.2.3)"]
    assert show("CO2 5G 3D 20-й Ту-154", "ru") == [
        "WORD(CO2)",
        "NUM(5G=5)",
        "NUM(3D=3)",
        "WORD(20-й)",
        "WORD(Ту-154)",
    ]
    assert show("1.5 + 2") == [
        "NUM(1.5=3/2)",
        "OP+",
        "NUM(2=2)",
    ]  # not a list number: a digit follows the dot


def test_scale_words_percent_and_abbreviation_dots() -> None:
    assert show("5 тыс. руб. + 3 тыс. = 8 тыс.", "ru") == [
        "NUM(5 тыс.=5000)",
        "WORD(руб.)",
        "OP+",
        "NUM(3 тыс.=3000)",
        "EQ(=)",
        "NUM(8 тыс.=8000)",
    ]
    assert show("45 / 180 = 25 %", "ru")[-1] == "NUM(25 %=1/4)"
    assert show("25\u00a0%", "ru") == ["NUM(25\u00a0%=1/4)"]  # Russian typography: a no-break space
    assert show("5 + 3 = 8.") == ["NUM(5=5)", "OP+", "NUM(3=3)", "EQ(=)", "NUM(8=8)", "BREAK(.)"]


def test_written_form_of_a_number() -> None:
    (token,) = scan_text("446,4 тыс", "ru")
    assert token.written == Written(F(2232, 5), 1, 1000, "тыс", " ")
    (token,) = scan_text("12 345 678", "ru")
    assert (token.value, token.first_group) == (F(12345678), F(12))
    (token,) = scan_text("1,385", "en")
    assert (token.value, token.first_group) == (F(1385), None)  # grouped by a comma, not a space


def test_ambiguous_numbers_are_bad_tokens() -> None:
    tokens = scan_text("1,5 + 2 = 3,5", "en")
    assert [t.kind for t in tokens] == [Kind.BAD, Kind.OP, Kind.NUM, Kind.EQ, Kind.BAD]
    assert tokens[0].message == "ambiguous comma" and "locale ru" in (tokens[0].hint or "")
    assert show("items 1,2,3", "ru") == ["WORD(items)", "BAD(1,2,3)"]
    assert scan_text("1,5 + 2", "ru")[0].value == F(3, 2)


def test_offsets_are_string_indices() -> None:
    text = "Итого: 5 + 3"
    token: TextToken = scan_text(text, "ru")[2]
    assert (token.start, token.end, text[token.start : token.end]) == (7, 8, "5")


def test_linear_time_on_the_largest_text() -> None:
    worst = [
        "1 + 1 = 2. " * 18_000,
        "(" * 100_000,
        "1" + " 000" * 49_999,
        "+ " * 99_999,
        "1,5,6 " * 33_000,
        "14.12.2026 10:30 " * 11_000,
    ]
    for text in worst:
        assert len(text) <= 200_000
        started = time.perf_counter()
        scan_text(text, "ru")
        assert time.perf_counter() - started < budget(1.0)


def test_fix2_grouping_characters_and_ignorable_ones() -> None:
    # ruling 7: any mix of space-class characters between digit groups is grouping
    assert show("18 450 000 + 1", "ru")[0] == "NUM(18 450 000=18450000)"
    assert show("1 250", "ru") == ["NUM(1 250=1250)"]
    # ruling 8: apostrophes group; the author's grouping character is kept for suggestions
    (token,) = scan_text("1’250", "ru")
    assert (token.value, token.written.group if token.written else None) == (F(1250), "’")
    assert show("1'250'000", "en") == ["NUM(1'250'000=1250000)"]
    # soft hyphens and zero-width characters are dropped; offsets stay in the given text
    text = "1­000 + 1​2"
    tokens = scan_text(text, "ru")
    assert [text[t.start : t.end] for t in tokens] == ["1­000", "+", "1​2"]
    assert [t.value for t in tokens if t.kind is Kind.NUM] == [F(1000), F(12)]
    assert show("1\t000", "ru") == ["NUM(1=1)", "NUM(000=0)"]  # a tab never groups


def test_fix2_new_number_forms() -> None:
    assert show("0,(6) 0,1(6) 3,(3)", "ru") == [
        "NUM(0,(6)=2/3)",
        "NUM(0,1(6)=1/6)",
        "NUM(3,(3)=10/3)",
    ]
    (token,) = scan_text("0,(3)", "ru")
    assert token.written is not None and (token.written.period, token.written.tolerance) == (
        "3",
        0,
    )
    assert show("4e3", "en") == ["NUM(4e3=4000)"]
    assert show("1.5E3 4e-2", "en") == ["NUM(1.5E3=1500)", "NUM(4e-2=1/25)"]
    assert show("3,2e5", "ru") == ["NUM(3,2e5=320000)"]
    (bang,) = scan_text("5!", "ru")
    assert (bang.kind, bang.bang, bang.value) == (Kind.NUM, True, F(5))
    assert show("$4/kg", "en") == ["NUM(4/kg=4)"]
    assert show("3 п.п.", "ru") == ["NUM(3 п.п.=3/100)"]
    assert show("3 percentage points", "en") == ["NUM(3 percentage points=3/100)"]


def test_fix2_operators_and_marks() -> None:
    assert show("√16 + √(9)", "ru") == [
        "ROOT(√)",
        "NUM(16=16)",
        "OP+",
        "ROOT(√)",
        "LPAREN(()",
        "NUM(9=9)",
        "RPAREN())",
    ]
    assert show("max(3, 7; 2)", "en") == [
        "WORD(max)",
        "LPAREN(()",
        "NUM(3=3)",
        "SEP(,)",
        "NUM(7=7)",
        "SEP(;)",
        "NUM(2=2)",
        "RPAREN())",
    ]
    assert show("max(3,7)", "ru")[2].startswith("BAD")  # no `;`: the comma is ambiguous
    assert show("round(2,567; 2)", "ru")[2] == "NUM(2,567=2567/1000)"
    assert show("(2)²", "ru")[-1] == "RPAREN()²)"
    assert show("$3 \\times 3$", "en") == ["NUM(3=3)", "OP*", "NUM(3=3)"]
    assert [t.kind for t in scan_text("\\frac{1}{2}", "en")] == [
        Kind.LPAREN,
        Kind.LPAREN,
        Kind.NUM,
        Kind.RPAREN,
        Kind.OP,
        Kind.LPAREN,
        Kind.NUM,
        Kind.RPAREN,
        Kind.RPAREN,
    ]
    assert show("5 🍎 + 3", "ru") == ["NUM(5=5)", "WORD(🍎)", "OP+", "NUM(3=3)"]
    assert show("* 5", "ru") == ["NUM(5=5)"]  # a markdown bullet
    assert show("3x $20", "en") == ["NUM(3=3)", "OP*", "NUM(20=20)"]
    assert show("250 000-ның 12 %-ы", "kk") == [
        "NUM(250 000=250000)",
        "OP*",
        "NUM(12 %-ы=3/25)",
    ]
    assert "OP*" not in show("250 000-ның үйі", "kk")  # no percent follows: not a product
