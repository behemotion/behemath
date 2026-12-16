from fractions import Fraction as F

import pytest

from behemath.kernel.claims import (
    Evidence,
    Verdict,
    Written,
    correction,
    fixed,
    judge,
    multiplies_by_100,
    parse_claim,
    read_suffix,
)
from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num
from behemath.kernel.trace import Trace


@pytest.mark.parametrize(
    ("text", "locale", "written"),
    [
        ("446 400", "ru", Written(F(446400), 0)),
        ("1,385.10", "en", Written(F(13851, 10), 2)),
        ("−3", "ru", Written(F(-3), 0)),
        ("+7", "en", Written(F(7), 0)),
        ("430 thousand", "en", Written(F(430), 0, 1000, "thousand", " ")),
        ("446,4 тыс", "ru", Written(F(2232, 5), 1, 1000, "тыс", " ")),
        ("2 млн", "kk", Written(F(2), 0, 10**6, "млн", " ")),
        ("5k", "en", Written(F(5), 0, 1000, "k", "")),
        ("12,5%", "ru", Written(F(25, 2), 1, percent=True)),
        ("12,5 %", "ru", Written(F(25, 2), 1, percent=True, percent_gap=" ")),
    ],
)
def test_parse_claim(text: str, locale: str, written: Written) -> None:
    assert parse_claim(text, locale) == written  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["", "abc", "5 apples", "1,5", "5 %%", ".5", "5 млн%"])
def test_parse_claim_refuses(text: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_claim(text, "en")
    assert caught.value.hint


def test_claimed_and_tolerance() -> None:
    assert (
        parse_claim("430 thousand", "en").claimed,
        parse_claim("430 thousand", "en").tolerance,
    ) == (F(430000), F(500))
    assert parse_claim("446,4 тыс", "ru").tolerance == F(50)
    assert parse_claim("8,0", "ru").tolerance == F(1, 20)
    assert parse_claim("12,5%", "ru").claimed == F(25, 2)  # percentage points
    assert parse_claim("12,5%", "ru").tolerance == F(1, 20)


def test_read_suffix() -> None:
    assert read_suffix("5 тыс. руб", 1).end == 5
    assert read_suffix("5 km", 1).end == 1  # `km` is not a scale word
    assert read_suffix("25 %", 2).percent is True
    assert read_suffix("25  %", 2).percent is False  # two spaces: not attached
    suffix = read_suffix("7 млн%", 1)
    assert (suffix.scale, suffix.word, suffix.percent) == (10**6, "млн", True)


def test_fixed_keeps_the_written_places() -> None:
    assert fixed(F(2), 1, "half_up") == "2.0"
    assert fixed(F(10, 3), 2, "half_up") == "3.33"
    assert fixed(F(5, 2), 0, "half_even") == "2"
    assert fixed(F(-1, 100), 1, "half_up") == "0.0"


@pytest.mark.parametrize(
    ("text", "factor"),
    [
        ("45 / 180 * 100", True),
        ("100 * 45 / 180", True),
        ("(250 - 200) / 200 * 100", True),
        ("-45 / 180 * 100", True),
        ("45 / 180", False),
        ("45 / 180 * 100 + 0", False),
        ("45 / (180 * 100)", False),
    ],
)
def test_multiplies_by_100(text: str, factor: bool) -> None:
    assert multiplies_by_100(parse_expression(text, "en", Limits())) is factor


def verdict(
    value: F,
    text: str,
    locale: Locale = "en",
    evidence: Evidence = "none",
    trace: Trace | None = None,
) -> Verdict:
    return judge(
        Num(value),
        parse_claim(text, locale),
        locale,
        "half_up",
        evidence=evidence,
        trace=trace,
    )


def test_plain_results_within_half_a_unit() -> None:
    assert verdict(F(446400), "446 400", "ru").right is True
    assert verdict(F(10, 3), "3,33", "ru").right is True
    assert verdict(F(2, 3), "0,67", "ru").right is True
    assert verdict(F(2, 3), "0,7", "ru").right is False  # decision B: one digit after `=`
    assert verdict(F(25, 2), "13").right is True  # a tie is right both ways (inclusive)
    assert verdict(F(25, 2), "12").right is True
    assert verdict(F(5, 2), "3").reason == "rounding too coarse"
    v = verdict(F(10, 3), "3,4", "ru")
    assert (v.right, v.reading, v.claimed, v.correct, v.tolerance, v.suggested) == (
        False,
        "plain",
        F(17, 5),
        Num(F(10, 3)),
        F(1, 20),
        "3,3",
    )


def test_trailing_zeros_tighten_the_tolerance() -> None:
    assert verdict(F(806, 100), "8,1", "ru").right is True
    assert verdict(F(806, 100), "8,10", "ru").right is False


def test_acceptance_scaled_result_read_in_units() -> None:
    v = verdict(F(446400), "430 thousand")
    assert (v.right, v.reading, v.claimed, v.correct, v.tolerance, v.suggested) == (
        False,
        "units",
        F(430000),
        Num(F(446400)),
        F(500),
        "446 thousand",
    )
    assert verdict(F(446400), "446,4 тыс", "ru").right is True


def test_scaled_result_with_operands_already_in_the_scale() -> None:
    trace = Trace()
    v = verdict(F(2), "2 млн", "ru", trace=trace)
    assert (v.right, v.reading, v.correct) == (True, "scaled", Num(F(2_000_000)))
    assert [s.op for s in trace.steps] == ["multiply", "compare"]
    v = verdict(F(2), "2,1 млн", "ru")
    assert (v.right, v.reading, v.claimed, v.suggested) == (
        False,
        "scaled",
        F(2_100_000),
        "2,0 млн",
    )


def test_percent_results() -> None:
    trace = Trace()
    v = verdict(F(1, 4), "25%", trace=trace)
    assert (v.right, v.reading, v.claimed, v.correct) == (True, "percent", F(25), Num(F(25)))
    assert [(s.op, s.result) for s in trace.steps] == [
        ("multiply", Num(F(25))),
        ("compare", "right"),
    ]
    assert verdict(F(25), "25%", evidence="hundred").right is True
    v = verdict(F(1, 4), "26%")
    assert (v.right, v.suggested) == (False, "25%")
    assert verdict(F(1, 8), "12,5 %", "ru").right is True


def test_compare_step() -> None:
    trace = Trace()
    verdict(F(446400), "430 thousand", trace=trace)
    (step,) = trace.steps
    assert (step.op, step.inputs, step.result, step.note) == (
        "compare",
        (Num(F(446400)), Num(F(430000))),
        "wrong",
        "allowed difference 500",
    )


def test_inexact_value_keeps_its_flag() -> None:
    v = verdict(F(14142135623730950488, 10**19), "1,41", "ru")
    assert v.right is True
    assert (
        judge(
            Num(F(141, 100), False),
            parse_claim("1,41", "ru"),
            "ru",
            "half_up",
            evidence="none",
            trace=None,
        ).correct.exact
        is False
    )


def sentence(value: F, text: str, expression: str, locale: str) -> str:
    written = parse_claim(text, locale)  # type: ignore[arg-type]
    v = judge(Num(value), written, locale, "half_up", evidence="none", trace=None)  # type: ignore[arg-type]
    return correction(expression, text, written, v, locale, "half_up")  # type: ignore[arg-type]


def test_correction_sentences() -> None:
    assert sentence(F(446400), "430 thousand", "620 × 24 × 30", "en") == (
        "620 × 24 × 30 = 446.4 thousand, not 430 thousand; write 446 thousand."
    )
    assert sentence(F(8), "9", "5 + 3", "en") == "5 + 3 = 8, not 9."
    assert (
        sentence(F(10, 3), "3,4", "10 / 3", "ru")
        == "10 / 3 ≈ 3,333333, а не 3,4; следует писать 3,3."
    )
    assert (
        sentence(F(2), "2,1 млн", "1,2 + 0,8", "ru")
        == "1,2 + 0,8 = 2 млн, а не 2,1 млн; следует писать 2,0 млн."
    )
    assert sentence(F(1, 4), "26%", "45 / 180", "kk") == "45 / 180 = 25%, 26% емес."
    assert sentence(F(1234), "1 200", "617 × 2", "kk") == "617 × 2 = 1 234, 1 200 емес."
