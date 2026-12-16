import contextlib
import time
from fractions import Fraction as F
from typing import Any

import pytest

from behemath.kernel.check import MAX_CALCULATIONS, Checked, Report, check_text
from behemath.kernel.errors import LimitExceeded
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def check(text: str, locale: str = "en", trace: Trace | None = None) -> Report:
    return check_text(text, locale, L, "half_up", trace)  # type: ignore[arg-type]


def brief(item: Checked) -> tuple[Any, ...]:
    v = item.verdict
    return (item.shape, item.expression, item.written, v.right, v.reading, v.correct.value)


def found(text: str, locale: str = "en") -> list[tuple[Any, ...]]:
    report = check(text, locale)
    return [brief(item) for item in report.checked]


def test_acceptance_case() -> None:
    text = "The warehouse holds 430 thousand (620 × 24 × 30) boxes."
    report = check(text)
    assert report.unchecked == []
    (item,) = report.checked
    assert brief(item) == (
        "parenthesized",
        "620 × 24 × 30",
        "430 thousand",
        False,
        "units",
        F(446400),
    )
    assert (item.start, item.end, item.result_start, item.result_end) == (20, 48, 20, 32)
    assert text[item.start : item.end] == "430 thousand (620 × 24 × 30)"
    assert (item.verdict.claimed, item.verdict.tolerance, item.verdict.suggested) == (
        F(430000),
        F(500),
        "446 thousand",
    )


def test_equals_shape_with_names_between_operands() -> None:
    text = "Завод А 199,1 + Завод Б 203,3 = 402,4 т"
    (item,) = check(text, "ru").checked
    assert brief(item) == ("equals", "199,1 + 203,3", "402,4", True, "plain", F(2012, 5))
    assert text[item.start : item.end] == "199,1 + Завод Б 203,3 = 402,4"
    assert found("Plant A 199.1 + Plant B 203.3 = 402.5") == [
        ("equals", "199.1 + 203.3", "402.5", False, "plain", F(2012, 5)),
    ]


def test_running_totals_and_equations() -> None:
    assert found("620 × 24 = 14 880 × 30 = 446 400", "ru") == [
        ("equals", "620 × 24", "14 880", True, "plain", F(14880)),
        ("equals", "14 880 × 30", "446 400", True, "plain", F(446400)),
    ]
    assert found("2 + 2 = 3 + 1, but 2 + 2 = 3 + 2") == [
        ("equals", "2 + 2", "3 + 1", True, "equation", F(4)),
        ("equals", "2 + 2", "3 + 2", False, "equation", F(4)),  # ruling 5: one equation
    ]


def test_percent_results() -> None:
    assert found("Доля: 45 / 180 = 25 %, рост (250 − 200) / 200 × 100 = 25%", "ru") == [
        ("equals", "45 / 180", "25 %", True, "percent", F(25)),
        ("equals", "(250 − 200) / 200 × 100", "25%", True, "percent", F(25)),
    ]
    assert found("Доля 45 / 180 = 25\u00a0%", "ru")[0][3] is True  # a no-break space before %
    assert found("The school spent 200 × 15% = 30 on books.") == [
        ("equals", "200 × 15%", "30", True, "plain", F(30)),
    ]


def test_scaled_results_both_ways() -> None:
    assert found("Выручка 1,2 + 0,8 = 2,1 млн, расходы 1 200 + 800 = 2 тыс.", "ru") == [
        ("equals", "1,2 + 0,8", "2,1 млн", False, "scaled", F(2_000_000)),
        ("equals", "1 200 + 800", "2 тыс.", True, "units", F(2000)),
    ]


def test_rounding_the_author_applied_is_right() -> None:
    # decision B: a rounding after `=` keeps at least two significant digits
    assert [r[3] for r in found("10 / 3 = 3,33; 2 / 3 = 0,7; 1 / 3 = 0,3; 10 / 3 = 3,4", "ru")] == [
        True,
        False,
        False,
        False,
    ]
    assert [r[3] for r in found("2 / 3 ≈ 0,7; 1 / 3 ≈ 0,3", "ru")] == [True, True]


def test_emphasis_currency_and_negative_results() -> None:
    assert found("Итого **446 400** (620 × 24 × 30), всего __8__ (5 + 3)", "ru") == [
        ("parenthesized", "620 × 24 × 30", "446 400", True, "plain", F(446400)),
        ("parenthesized", "5 + 3", "8", True, "plain", F(8)),
    ]
    assert found("$5 + $3 = $8; −7 (2 − 9); -5 + 3 = -2") == [
        ("equals", "5 + 3", "8", True, "plain", F(8)),
        ("parenthesized", "2 − 9", "−7", True, "plain", F(-7)),
        ("equals", "-5 + 3", "-2", True, "plain", F(-2)),
    ]


def test_what_is_not_a_calculation() -> None:
    assert found("10-15 = 5; x = 5 + 3; 5 + 3 = x; 8 = 8; 3 − 5 (1 + 1); 2 (7)") == []
    # ruling 12: a spaced dash between operands is a minus when that makes the line right
    assert found("5 – 3 = 2") == [("equals", "5 – 3", "2", True, "plain", F(2))]
    assert check("1. 5 + 3 = 8\n2) 14.12.2026, 10:30").unchecked == []
    assert found("1. 5 + 3 = 8") == [("equals", "5 + 3", "8", True, "plain", F(8))]


def test_unchecked_is_reported_with_a_reason() -> None:
    report = check(
        "pages 10–15 + 5 × 2 = 25; 1,5 + 2 = 3,5; 1 / 0 = 5; 5 + 3 = 8 100 times; 5 + 3 = 8–10"
    )
    assert report.checked == []
    assert [(u.text, u.message) for u in report.unchecked] == [
        ("10–15 + 5 × 2 = 25", "the start of the calculation cannot be read"),  # ruling 21
        ("1,5 + 2 = 3,5", "ambiguous comma"),
        ("1 / 0 = 5", "division by zero"),
        ("5 + 3 = 8 100", "`8 100` could be one number or two"),
        ("5 + 3 = 8–10", "the result is one end of a range"),
    ]
    assert all(u.hint for u in report.unchecked)


def test_trace() -> None:
    trace = Trace()
    check("430 thousand (620 × 24 × 30); 1 / 0 = 5", trace=trace)
    assert [(s.op, s.result) for s in trace.steps] == [
        ("multiply", Num(F(14880))),
        ("multiply", Num(F(446400))),
        ("compare", "wrong"),
        ("skip", "unchecked"),
    ]
    assert trace.steps[-1].note == "division by zero"


def test_text_limit() -> None:
    assert len(check("5 + 3 = 8" + " " * 199_991).checked) == 1  # 200 000 characters: allowed
    with pytest.raises(LimitExceeded, match="too long"):
        check("x" * 200_001)
    with pytest.raises(LimitExceeded, match="too many calculations"):
        check("1 + 1 = 2. " * (MAX_CALCULATIONS + 1))


@pytest.mark.parametrize(
    "text",
    [
        "12 + 30 = 42; " * 4_999,  # the most calculations allowed, all judged
        "1 + 1 = 2. " * 18_000,  # too many: refused
        "(" * 100_000 + "1" + ")" * 99_999,
        "1 + " * 49_998 + "1 = 2",  # one expression far over the expression limit
        "2 (1 + 1) " * 19_000,
        "(1 + (2 = 3) " * 15_000,
        "+ " * 99_999 + "x",
        "1 = " * 49_999 + "1",
        "1" + " 000" * 49_999,
        ("Plant A 199,1 + Plant B 203,3 = 402,4 т, " * 4_000)[:199_999],
    ],
)
def test_linear_time_on_the_largest_texts(text: str) -> None:
    assert len(text) <= 200_000
    started = time.perf_counter()
    with contextlib.suppress(LimitExceeded):
        check(text, "ru", Trace())
    assert time.perf_counter() - started < budget(2.0)


# --- the review's reproductions (review-report.md) -------------------------------------------


def outcome(text: str, locale: str = "ru") -> list[tuple[str, str]]:
    """(verdict, passage) for each found calculation in text order."""
    report = check(text, locale)
    items = [
        (c.start, "right" if c.verdict.right else "wrong", text[c.start : c.end])
        for c in report.checked
    ]
    items += [(u.start, "unchecked", text[u.start : u.end]) for u in report.unchecked]
    return [(verdict, passage) for _, verdict, passage in sorted(items)]


def verdicts(text: str, locale: str = "ru") -> list[str]:
    return [verdict for verdict, _ in outcome(text, locale)]


def reasons(text: str, locale: str = "ru") -> list[str]:
    return [u.message for u in check(text, locale).unchecked]


REPRODUCTIONS: list[tuple[str, str, list[str]]] = [
    # C1 / ruling 1: `:` is ambiguous; ⋅ and ∙ multiply
    ("12 : 4 + 1 = 4", "ru", ["unchecked"]),
    ("10 : 2 × 3 = 15", "ru", ["unchecked"]),
    ("10 : 2 = 5", "ru", ["unchecked"]),
    ("6 ⋅ 4 + 1 = 25", "ru", ["right"]),
    ("6 ∙ 4 = 24", "ru", ["right"]),
    ("6 ⋅ 4 + 1 = 26", "ru", ["wrong"]),
    ("√16 + 1 = 5", "ru", ["right"]),  # changed by fix-2 I1: `√` is read
    # C2 / ruling 2: implicit multiplication before `=`
    ("3 (2 + 1) = 9", "ru", ["right"]),
    ("2(3 + 4) = 14", "ru", ["right"]),
    ("(1 + 2) (3 + 4) = 21", "ru", ["right"]),
    ("(1 + 2)(3 + 4) = 21", "ru", ["right"]),
    ("2(3 + 4) = 15", "ru", ["wrong"]),
    ("3 (2 + 1) = 10", "ru", ["wrong"]),  # fix-1 C: implicit product, correct 9
    ("20 (4 × 5) = 20", "ru", ["wrong"]),
    ("Таблица 3 (2 + 1) = 10", "ru", ["unchecked"]),
    # C3 / ruling 3: a hyphen before `(` is a sign
    ("-(2 + 3) = -5", "ru", ["right"]),
    ("Итого: -(2 + 3) = -5", "ru", ["right"]),
    ("-(2 + 3) = 5", "ru", ["wrong"]),
    # C4 / ruling 4: functions
    ("sqrt(16) + 1 = 5", "en", ["right"]),
    ("sqrt(16) + 1 = 6", "en", ["wrong"]),
    ("sin(30) + 1 = 1,5", "ru", ["unchecked"]),
    # C5 / ruling 5: a right side that goes on is one equation; every chain link is judged
    ("2 × 3 = 6 + 1", "ru", ["wrong"]),
    ("2 × 3 = 6 + 1 = 7", "ru", ["right", "right"]),
    ("2 + 2 = 4 = 5", "ru", ["right", "wrong"]),
    ("4 = 2 + 2", "ru", ["right"]),
    # C6, C7 / ruling 6: compound scale forms
    ("Выручка 1,2 млн + 0,8 млн = 2 млн 100 тыс", "ru", ["unchecked"]),
    ("Итого 1 млн 200 тыс. + 800 тыс. = 2 млн", "ru", ["unchecked"]),
    ("Итого 2 тыс. 500 + 500 = 3 тыс.", "ru", ["unchecked"]),
    # C8 / ruling 7: a grouped number right after a name
    ("Цех 1 199,1 + Цех 2 203,3 = 402,4", "ru", ["right"]),
    ("Участок 2 150 + участок 3 250 = 400", "ru", ["right"]),
    ("Цех 1 199,1 + Цех 2 203,3 = 500", "ru", ["unchecked"]),
    ("Итого 1 200 + 800 = 2 000", "ru", ["right"]),
    ("Итого 1 200 + 800 = 1 000", "ru", ["wrong"]),  # fix-1 A: one name, grouped only
    ("Итого 1 200 + 800 = 2 100", "ru", ["wrong"]),
    # C9 / ruling 8: inflected and long scale words, percent words
    ("1 200 + 800 = 2 тысячи", "ru", ["right"]),
    ("1 500 000 + 700 000 = 2,2 миллиона", "ru", ["right"]),
    ("1 500 000 + 500 000 = 2 миллион", "kk", ["right"]),
    ("1 500 000 + 700 000 = 3 миллиона", "ru", ["wrong"]),
    ("2 000 + 1 000 = 3 thousands", "en", ["right"]),
    ("Доля: 30 / 120 = 25 процентов", "ru", ["right"]),
    ("Share: 30 / 120 = 25 percent", "en", ["right"]),
    ("Үлесі 30 / 120 = 25 пайыз", "kk", ["right"]),
    ("Доля: 30 / 120 = 20 процентов", "ru", ["wrong"]),
    ("1 + 0,5 = полтора", "ru", []),
    ("12 × 2 = 2 дюжины", "ru", ["unchecked"]),
    ("Revenue $1.2M + $0.8M = $2M", "en", ["right"]),
    ("Revenue $1.2M + $0.8M = $2M", "ru", ["right"]),
    ("1.2M + 0.8M = 2M", "ru", ["unchecked"]),
    # C10 – C12 / rulings 9, 10: percent
    ("120 + 10% = 132", "ru", ["right"]),
    ("1 000 + 12 % = 1 120", "ru", ["right"]),
    ("1000 − 15 % = 850", "ru", ["right"]),
    ("120 + 10% = 140", "ru", ["unchecked"]),
    ("45 / 30 × 100 − 100 = 50 %", "ru", ["right"]),
    ("100 − 30 / 120 × 100 = 75 %", "ru", ["right"]),
    ("25 + 25 = 50 %", "ru", ["unchecked"]),  # fix-1 B: no mark that the operands are percents
    # C13 / ruling 11: links and addresses
    ("https://example.com/a?x=10/5=3", "ru", []),
    ("https://example.com/2024/12/14?q=1+1=3", "ru", []),
    ("см. www.site.kz/1+1=3 и 2 + 2 = 5", "ru", ["wrong"]),
    ("пишите a1+1=3@mail.kz", "ru", []),
    # I1 / rulings 12–15
    ("10 / 3 ≈ 3,33", "ru", ["right"]),
    ("10 / 3 ≈ 3,5", "ru", ["wrong"]),
    ("10 / 3 ~ 3,33", "ru", ["right"]),
    ("100 – 20 = 80", "ru", ["right"]),
    ("100 — 20 = 80", "ru", ["right"]),
    ("100 – 20 = 70", "ru", ["unchecked"]),
    ("Рост –5 + 3 = –2", "ru", ["right"]),
    ("3 − 5 = –2", "ru", ["right"]),
    ("5² = 25", "ru", ["right"]),
    ("5² = 26", "ru", ["wrong"]),
    ("2 ** 10 = 1024", "ru", ["unchecked"]),
    ("2**3 + 1 = 9", "ru", ["unchecked"]),
    ("620 × 24 × 30 =\n446 400", "ru", ["right"]),
    ("2 + 3\n= 5", "ru", ["right"]),
    ("2 +\n3 = 5", "ru", ["right"]),
    ("2 +\n\n3 = 5", "ru", []),
    ("620 × 24 × 30 тонн в месяц = 446 400", "ru", ["right"]),
    ("620 × 24 × 30 тонн за весь этот месяц = 446 400", "ru", ["unchecked"]),
    ("620 × 24 × 30 = итого 446 400", "ru", ["unchecked"]),
    ("5кг + 3кг = 8кг", "ru", ["right"]),
    ("620т × 24ч × 30 = 446 400т", "ru", ["right"]),
    ("446 400 т (620 × 24 × 30)", "ru", ["right"]),
    ("Скорость 60 км/ч × 2 ч = 120 км", "ru", ["right"]),
    ("Плотность 2,5 т/м³ × 4 м³ = 10 т", "ru", ["right"]),
    ("20 % от 150 = 30", "ru", ["right"]),
    ("25 % от 120 = 35", "ru", ["wrong"]),
    ("20% of 150 = 30", "en", ["right"]),
    # I2 / ruling 17
    ("10–15 + 5 = 20", "ru", ["unchecked"]),
    ("14.12.2026 + 1 = 2", "ru", ["unchecked"]),
    ("5–7 + 2 = 9", "ru", ["unchecked"]),
    # I3 / ruling 16
    ("Таблица 3 (1 + 1)", "ru", []),
    ("в 2026 (1 + 1) году", "ru", []),
    ("Таблица 3 (120 + 80)", "ru", ["unchecked"]),
    ("Таблица 200 (120 + 80)", "ru", ["right"]),
    ("Итого 450 (400 + 46)", "ru", ["wrong"]),  # changed by fix-2 I2: a total word
    ("Итого 450,0 (400 + 46)", "ru", ["wrong"]),
    # Minor 5, 6
    ("| 120 + 80 | = 200", "ru", ["unchecked"]),
]


@pytest.mark.parametrize(("text", "locale", "expected"), REPRODUCTIONS)
def test_review_reproductions(text: str, locale: str, expected: list[str]) -> None:
    assert verdicts(text, locale) == expected


def test_unchecked_reasons() -> None:
    assert reasons("12 : 4 + 1 = 4") == ["`:` is ambiguous; write ÷ or /"]
    assert reasons("2 ** 10 = 1024") == ["`**` is ambiguous"]
    assert reasons("100 – 20 = 70") == ["dash may be a range"]
    assert reasons("Итого 2 тыс. 500 + 500 = 3 тыс.") == ["compound scale"]
    assert reasons("Цех 1 199,1 + Цех 2 203,3 = 500") == ["grouping is ambiguous after a name"]
    assert reasons("10–15 + 5 = 20") == ["the start of the calculation cannot be read"]


def test_positions_cover_the_whole_passage() -> None:
    assert outcome("1 385,1 × 2 = 2 770,2", "en") == [("unchecked", "1 385,1 × 2 = 2 770,2")]
    assert outcome("pages 10–15 + 5 × 2 = 25") == [("unchecked", "10–15 + 5 × 2 = 25")]
    assert outcome("2 × 3 = 6 + 1") == [("wrong", "2 × 3 = 6 + 1")]


def test_readings_are_recorded() -> None:
    (item,) = check("Цех 1 199,1 + Цех 2 203,3 = 402,4", "ru").checked
    assert item.assumed == "the first digit group belongs to the name"
    assert item.expression == "199,1 + 203,3"
    (item,) = check("120 + 10% = 132", "ru").checked
    assert item.assumed and "percent of" in item.assumed
    assert reasons("25 + 25 = 50 %") == ["cannot tell whether the operands are percentages"]
    (item,) = check("1 / 3 = 50 %", "ru").checked
    assert item.verdict.right is False and item.verdict.correct.value == F(100, 3)


def test_equation_judged_as_one() -> None:
    (item,) = check("2 × 3 = 6 + 1", "ru").checked
    v = item.verdict
    assert (item.expression, item.written, v.right, v.reading, v.claimed, v.correct.value) == (
        "2 × 3",
        "6 + 1",
        False,
        "equation",
        F(7),
        F(6),
    )


def test_suggestions_keep_the_authors_notation() -> None:
    def suggested(text: str, locale: str = "ru") -> str | None:
        return check(text, locale).checked[0].verdict.suggested

    assert suggested("620 × 24 × 30 = 430 тыс.") == "446 тыс."
    assert suggested("3 − 5 = −3") == "−2"
    assert suggested("10 / 3 = 3.34") == "3.33"
    assert suggested("620 × 24 × 30 = 446 401") == "446 400"
    assert suggested("620 × 24 × 30 = 446 401") == "446 400"
    assert suggested("620 × 24 × 30 = 446401") == "446400"


@pytest.mark.parametrize(
    "text",
    [
        "9 ^ 9999 = 1\n" * 4999,
        ((" × ".join(["9 ^ 9999"] * 12) + " = 1\n") * 1500)[:200_000],
        "10 ^ 5000 = 1\n" * 4999,
        "(99 ^ 9999 + 1) / (97 ^ 9999 + 1) = 1\n" * 5000,
    ],
)
def test_work_and_output_are_bounded(text: str) -> None:
    started = time.perf_counter()
    try:
        report = check(text[:200_000], "ru")
    except LimitExceeded as exc:
        assert exc.hint
    else:
        assert all(len(str(c.verdict.correct.value)) <= 1001 for c in report.checked)
    assert time.perf_counter() - started < budget(2.0)


def test_a_huge_value_is_not_shown() -> None:
    assert reasons("10 ^ 5000 = 1") == ["the result is too long to show"]


# --- self-check: realistic report lines judged by a careful reader (fix-1) -------------------

SELF_CHECK: list[tuple[str, str, list[str]]] = [
    ("ru", "Себестоимость партии: 1 250 шт. × 84,6 руб. = 105 750 руб.", ["right"]),
    (
        "ru",
        "Средний чек вырос с 1 840 до 2 070 ₽, т. е. на (2 070 − 1 840) / 1 840 = 12,5 %.",
        ["right"],
    ),
    ("ru", "План выполнен на 118 / 120 × 100 = 98,3 %.", ["right"]),
    ("ru", "Итого по филиалам: 312,4 + 287,9 + 401,2 = 1 001,5 млн руб.", ["right"]),
    ("ru", "Фонд оплаты труда — 46 чел. × 185 000 = 8 510 000 руб. в месяц.", ["right"]),
    ("ru", "Площадь склада 48 м × 25 м = 1 200 м².", ["right"]),
    ("ru", "Расход топлива: 9,2 л/100 км × 1 350 км = 124,2 л", ["right"]),
    ("ru", "Доля экспорта 2,7 / 11,4 = 23,7 %", ["right"]),
    ("ru", "Себестоимость снизилась на 15 %: 820 − 15 % = 697 руб.", ["right"]),
    ("ru", "Выручка за квартал 3 × 4,2 млн = 12,6 млн руб.", ["right"]),
    ("ru", "Скидка 7 % от 2 400 = 168 руб.", ["right"]),
    ("ru", "В 2025 году (по сравнению с 2024) рост составил 14 %.", []),
    ("ru", "Просрочка: 37 дней × 0,1 % × 500 000 = 18 500 руб.", ["right"]),
    ("ru", "Запас прочности: (1 450 − 1 100) / 1 450 = 0,24", ["right"]),
    ("ru", "Итог: 12 + 15 + 9 = 35 заявок.", ["wrong"]),
    ("ru", "Коэффициент 1,15 × 1,08 = 1,242", ["right"]),
    ("ru", "Пункт 3.2: 400 000 / 12 = 33 333,33 руб. в месяц", ["right"]),
    ("ru", "См. табл. 4 (данные за 2023–2024 гг.)", []),
    ("ru", "Средняя цена 15 000 000 / 12 500 = 1 200 тыс. руб. за тонну", ["right"]),
    ("ru", "Курс 1 USD = 470 ₸, значит 250 × 470 = 117 500 ₸", ["right"]),
    ("kk", "Жалпы шығын 1 200 000 + 350 000 = 1 550 000 теңге.", ["right"]),
    ("kk", "Өнім 45 тонна × 12 айлық = 540 тонна.", ["right"]),
    ("kk", "Үлесі 18 / 72 = 25 %.", ["right"]),
    ("kk", "Табыс 2,4 млрд − 1,9 млрд = 0,6 млрд теңге.", ["wrong"]),
    ("kk", "Жұмысшылар саны 120 + 35 = 155 адам.", ["right"]),
    ("kk", "Орташа жалақы 4 800 000 / 16 = 300 мың теңге.", ["right"]),
    ("kk", "Өсу қарқыны (560 − 500) / 500 × 100 = 12 %.", ["right"]),
    ("kk", "Бағасы 3 500 × 1,12 = 3 920 теңге.", ["right"]),
    ("kk", "2024 жылы 14 мектеп (оның 3-і жаңа) салынды.", []),
    ("kk", "Аудан 30 × 40 = 1 300 шаршы метр.", ["wrong"]),
    ("en", "Total cost: 1,250 units × $8.40 = $10,500.", ["right"]),
    ("en", "Margin = (52,000 − 39,000) / 52,000 = 25%.", ["right"]),
    ("en", "Headcount grew from 80 to 92, i.e. 92 / 80 − 1 = 15%.", ["right"]),
    ("en", "We shipped 3 × 1,200 = 3,600 boxes and 2 × 950 = 1,800 crates.", ["right", "wrong"]),
    (
        "en",
        "Monthly payment: 24,000 / 12 = 2,000; annual interest 24,000 × 5% = 1,250.",
        ["right", "wrong"],
    ),
    ("en", "Revenue was $4.2M in Q1 and $3.9M in Q2, $4.2M + $3.9M = $8.1M.", ["right"]),
    ("en", "See section 2.3 (pages 14-17) for details.", []),
    ("en", "Average speed = 340 km / 4 h = 85 km/h.", ["right"]),
    ("en", "Error rate 0.3% × 12,000 = 36 failed requests", ["right"]),
    ("en", "Utilisation 7.5 / 8 = 93.75%, close to the 95% target.", ["right"]),
]


@pytest.mark.parametrize(("locale", "text", "expected"), SELF_CHECK)
def test_self_check_lines(locale: str, text: str, expected: list[str]) -> None:
    assert verdicts(text, locale) == expected


def test_self_check_details() -> None:
    (item,) = check("План выполнен на 118 / 120 × 100 = 98,3 %.", "ru").checked
    assert item.assumed is None  # `× 100` written: the expected reading needs no note
    (item,) = check("Себестоимость снизилась на 15 %: 820 − 15 % = 697 руб.", "ru").checked
    assert item.assumed == "the `%` is read as a percent of the left side"


# --- fix-1 follow-up: A (grouping after names), B (percent readings), C, glued suffixes ------

FOLLOW_UP: list[tuple[str, str, list[str]]] = [
    # A
    ("Итого 1 200 + 800 = 2 000", "ru", ["right"]),
    ("Итого 1 200 + 800 = 1 000", "ru", ["wrong"]),
    ("Всего 2 500 + 1 500 = 4 000 шт.", "ru", ["right"]),
    ("Всего 2 500 + 1 500 = 1 500", "ru", ["wrong"]),
    ("Склад 1 250 + склад 2 300 = 550", "ru", ["right"]),
    ("Склад 1 250 + склад 2 300 = 3 550", "ru", ["right"]),
    ("Склад 1 250 + склад 2 300 = 900", "ru", ["unchecked"]),
    ("Plant 1 400 + Plant 2 600 = 1 000", "en", ["right"]),
    ("Total 1 400 + 600 = 1 000", "en", ["wrong"]),
    ("Цех 1 199,1 + 203,3 = 402,4", "ru", ["wrong"]),
    # B
    ("30 / 120 = 25 %", "ru", ["right"]),
    ("30 / 120 = 0,25 %", "ru", ["unchecked"]),  # changed by fix-2 ruling 3
    ("25 % + 25 % = 50 %", "ru", ["right"]),
    ("45 / 30 × 100 − 100 = 50 %", "ru", ["right"]),
    ("(30 / 120) × 100 = 25 %", "ru", ["right"]),
    ("12 % − 9 % = 3 %", "ru", ["right"]),
    ("12 − 9 = 3 %", "ru", ["unchecked"]),
    ("Margin 13 / 52 = 25%", "en", ["right"]),
    ("Margin 13 / 52 = 0.25%", "en", ["unchecked"]),  # changed by fix-2 ruling 3
    ("Growth 8 + 4 = 12 percent", "en", ["unchecked"]),
    # glued suffixes
    ("5G + 3G = 8G", "ru", ["right"]),
    ("5G + 3G = 9G", "ru", ["wrong"]),
    ("5G + 3D = 8G", "ru", ["unchecked"]),
    ("1st + 2nd = 3rd", "en", ["unchecked"]),
]


@pytest.mark.parametrize(("text", "locale", "expected"), FOLLOW_UP)
def test_follow_up(text: str, locale: str, expected: list[str]) -> None:
    assert verdicts(text, locale) == expected


def test_follow_up_details() -> None:
    (item,) = check("Итого 1 200 + 800 = 1 000", "ru").checked
    assert (item.verdict.correct.value, item.assumed) == (F(2000), None)
    (skip,) = check("30 / 120 = 0,25 %", "ru").unchecked  # changed by fix-2 ruling 3
    assert skip.message == "cannot tell whether the operands are percentages"
    (item,) = check("30 / 120 = 0,30 %", "ru").checked  # neither reading: the nearer one
    assert item.verdict.suggested == "0,25 %"
    (item,) = check("3 (2 + 1) = 10", "ru").checked
    assert item.verdict.correct.value == F(9)
