from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.numbers import (
    Num,
    canonical,
    is_terminating,
    localized,
    parse_number,
    render,
    round_places,
    round_significant,
    scan_number,
    scan_suffix,
)
from tests.timing import budget


@pytest.mark.parametrize(
    ("text", "locale", "value"),
    [
        ("1385.1", "en", F(13851, 10)),
        ("1,385.1", "en", F(13851, 10)),
        ("12,345,678", "en", F(12345678)),
        ("1 385.1", "en", F(13851, 10)),
        ("1 385,1", "ru", F(13851, 10)),
        ("1 385,1", "ru", F(13851, 10)),
        ("1 385,1", "kk", F(13851, 10)),
        ("12 345 678", "ru", F(12345678)),
        ("0,1", "ru", F(1, 10)),
        ("0.1", "ru", F(1, 10)),
        ("1,385", "ru", F(1385, 1000)),
        ("-3", "en", F(-3)),
        ("−3,5", "ru", F(-7, 2)),
        ("+7", "en", F(7)),
        ("5 тыс", "ru", F(5000)),
        ("5тыс", "ru", F(5000)),
        ("2,5 млн", "ru", F(2_500_000)),
        ("3 млрд", "ru", F(3_000_000_000)),
        ("4 мың", "kk", F(4000)),
        ("7k", "en", F(7000)),
        ("7 K", "en", F(7000)),
        ("1.5 million", "en", F(1_500_000)),
        ("2 mln", "en", F(2_000_000)),
        ("2 bn", "en", F(2_000_000_000)),
        ("50%", "en", F(1, 2)),
        ("12,5%", "ru", F(1, 8)),
        ("  42  ", "en", F(42)),
    ],
)
def test_parse_number(text: str, locale: str, value: F) -> None:
    assert parse_number(text, locale) == Num(value, True)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "locale"),
    [
        ("", "en"),
        ("abc", "en"),
        ("1e", "en"),  # e-notation needs exponent digits (1e5 is read since 0.1.4)
        ("1,5", "en"),  # not three digits after an en comma
        ("1,38", "en"),
        ("1,3855", "en"),
        ("1.2.3", "en"),
        (".5", "en"),
        ("5 apples", "en"),
        ("1234 567", "ru"),  # a four-digit group cannot be followed by a grouped one
        ("12 34", "ru"),
        ("5 %", "en"),  # the percent sign must touch the number
        ("--5", "en"),
    ],
)
def test_parse_number_refuses(text: str, locale: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_number(text, locale)  # type: ignore[arg-type]
    assert caught.value.hint


def test_scan_number_stops_where_the_number_ends() -> None:
    assert scan_number("12 345 + 1", 0, "ru") == (F(12345), 6)
    assert scan_number("x = 1,5; 2", 4, "ru") == (F(3, 2), 7)
    assert scan_number("1, 5", 0, "ru") == (F(1), 1)  # comma + space is a separator
    assert scan_number("1, 5", 0, "en") == (F(1), 1)
    assert scan_number("7 2", 0, "ru") == (F(7), 1)  # one digit after the space: not a group
    assert scan_number("1 3856", 0, "ru") == (F(1), 1)  # four digits after the space


@pytest.mark.parametrize("locale", ["ru", "kk", "en"])
def test_comma_between_digits_in_a_call_is_refused(locale: str) -> None:
    with pytest.raises(InvalidInput, match="ambiguous comma") as caught:
        scan_number("1,5", 0, locale, in_call=True)  # type: ignore[arg-type]
    assert "max(1, 5)" in (caught.value.hint or "")
    with pytest.raises(InvalidInput, match="ambiguous comma"):
        scan_number("1,500", 0, locale, in_call=True)  # type: ignore[arg-type]


def test_scan_suffix() -> None:
    assert scan_suffix("5 тыс + 1", 1) == (F(1000), 5)
    assert scan_suffix("5 + 1", 1) == (F(1), 1)  # the space is not consumed
    assert scan_suffix("5k", 1) == (F(1000), 2)
    assert scan_suffix("5 km", 1) == (F(1), 1)  # `km` is not a scale word
    assert scan_suffix("5 k", 1, declared={"k"}) == (F(1), 1)
    assert scan_suffix("5%", 1) == (F(1, 100), 2)
    assert scan_suffix("5 млн%", 1) == (F(10_000), 6)


def test_is_terminating() -> None:
    assert is_terminating(F(3, 8)) and is_terminating(F(7)) and is_terminating(F(1, 20))
    assert not is_terminating(F(1, 3)) and not is_terminating(F(5, 14))


@pytest.mark.parametrize(
    ("value", "places", "mode", "out"),
    [
        (F(5, 2), 0, "half_up", F(3)),
        (F(-5, 2), 0, "half_up", F(-3)),
        (F(5, 2), 0, "half_even", F(2)),
        (F(7, 2), 0, "half_even", F(4)),
        (F(1, 3), 4, "half_up", F(3333, 10000)),
        (F(2, 3), 4, "half_up", F(6667, 10000)),
        (F(1005, 1000), 2, "half_up", F(101, 100)),
        (F(1005, 1000), 2, "half_even", F(100, 100)),
        (F(1234), 0, "half_up", F(1234)),
    ],
)
def test_round_places(value: F, places: int, mode: str, out: F) -> None:
    assert round_places(value, places, mode) == out  # type: ignore[arg-type]


def test_round_significant() -> None:
    assert round_significant(F(123456), 2, "half_up") == F(120000)
    assert round_significant(F(125, 100000), 2, "half_up") == F(13, 10000)
    assert round_significant(F(125, 100000), 2, "half_even") == F(12, 10000)
    assert round_significant(F(-987), 1, "half_up") == F(-1000)
    assert round_significant(F(0), 3, "half_up") == F(0)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (F(446400), "446400"),
        (F(3, 10), "0.3"),
        (F(-7, 2), "-3.5"),
        (F(0), "0"),
        (F(-0), "0"),
        (F(1, 8), "0.125"),
        (F(10**30), "1" + "0" * 30),
        (F(1, 10**12), "0.000000000001"),
    ],
)
def test_canonical(value: F, text: str) -> None:
    assert canonical(value) == text


def test_canonical_refuses_a_repeating_decimal() -> None:
    with pytest.raises(ValueError):
        canonical(F(1, 3))


@pytest.mark.parametrize(
    ("text", "locale", "out"),
    [
        ("446400", "ru", "446 400"),
        ("446400", "en", "446,400"),
        ("1385.1", "ru", "1 385,1"),
        ("1385.1", "kk", "1 385,1"),
        ("1385.1", "en", "1,385.1"),
        ("-1234567.891234", "en", "-1,234,567.891234"),
        ("999", "ru", "999"),
        ("0.5", "ru", "0,5"),
        ("-0.5", "en", "-0.5"),
    ],
)
def test_localized(text: str, locale: str, out: str) -> None:
    assert localized(text, locale) == out  # type: ignore[arg-type]


def test_render() -> None:
    r = render(Num(F(446400)), "ru", None, "half_up")
    assert (r.value, r.exact, r.formatted) == ("446400", True, "446 400")
    r = render(Num(F(1, 3)), "en", None, "half_up")
    assert (r.value, r.exact) == ("0.333333", False)
    r = render(Num(F(1, 3)), "en", None, "half_up", default_places=4)
    assert r.value == "0.3333"
    r = render(Num(F(13851, 10)), "en", 0, "half_up")
    assert (r.value, r.exact, r.formatted) == ("1385", False, "1,385")
    r = render(Num(F(13851, 10)), "en", 3, "half_up")
    assert (r.value, r.exact) == ("1385.1", True)  # no digit was dropped
    r = render(Num(F(2), exact=False), "en", None, "half_up")
    assert (r.value, r.exact) == ("2", False)  # an inexact computation stays inexact


def test_one_grouping_mark_per_number() -> None:
    assert scan_number("1,385 678", 0, "en") == (F(1385), 5)
    assert scan_number("1 385 678", 0, "ru") == (F(1385), 5)
    assert scan_number("1 385 678", 0, "ru") == (F(1385678), 9)


def test_no_grouping_after_a_leading_zero() -> None:
    assert scan_number("0 123", 0, "ru") == (F(0), 1)
    assert scan_number("00 123", 0, "ru") == (F(0), 2)
    assert scan_number("012 345", 0, "ru") == (F(12), 3)


@pytest.mark.parametrize(
    ("text", "locale"),
    [
        ("1 385,678", "en"),
        ("0,123", "en"),
        ("1.5,3", "en"),
        ("1.5,3", "ru"),
        ("1,5,3", "ru"),
    ],
)
@pytest.mark.parametrize("in_call", [False, True])
def test_leftover_comma_between_digits_is_refused(text: str, locale: str, in_call: bool) -> None:
    with pytest.raises(InvalidInput, match="ambiguous comma") as caught:
        scan_number(text, 0, locale, in_call=in_call)  # type: ignore[arg-type]
    assert caught.value.hint


def test_ru_comma_stays_decimal_outside_a_call() -> None:
    assert scan_number("0,123", 0, "ru") == (F(123, 1000), 5)
    assert scan_number("1 385,678", 0, "ru") == (F(1385678, 1000), 9)


def test_long_literal_is_refused_and_huge_values_render() -> None:
    with pytest.raises(InvalidInput, match="number is too long") as caught:
        parse_number("1" * 5000, "en")
    assert caught.value.hint == "at most 2000 digits"
    with pytest.raises(InvalidInput, match="number is too long"):
        parse_number("0." + "1" * 5000, "en")
    assert len(canonical(F(10**50000))) == 50001
    assert canonical(F(1, 2**20000)).startswith("0.000")


def test_scan_suffix_offsets_survive_case_folding() -> None:
    assert scan_suffix("İ5 k", 2) == (F(1000), 4)


def _naive_strip(denominator: int) -> tuple[int, int, int]:
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    return denominator, twos, fives


def test_strip_matches_the_naive_reference() -> None:
    import random

    from behemath.kernel.numbers import _strip_twos_and_fives

    rng = random.Random(7)
    primes = [3, 7, 11, 13, 101]
    for _ in range(300):
        d = rng.randrange(1, 10 ** rng.randrange(1, 40))
        d *= 2 ** rng.randrange(0, 300) * 5 ** rng.randrange(0, 300)
        if rng.random() < 0.5:
            d *= rng.choice(primes) ** rng.randrange(0, 20)
        assert _strip_twos_and_fives(d) == _naive_strip(d)
    assert _strip_twos_and_fives(1) == (1, 0, 0)
    assert _strip_twos_and_fives(5**1000) == (1, 0, 1000)


@pytest.mark.parametrize(
    "text",
    ["1.000001 ^ 9999", "1.0000001 ^ 9999", "1 / (5 ^ 9999) ^ 14", "1 / (2 ^ 9999) ^ 33"],
)
def test_big_terminating_values_evaluate_and_render_fast(text: str) -> None:
    import time

    from behemath.kernel.expr.evaluate import evaluate
    from behemath.kernel.expr.parser import parse_expression
    from behemath.kernel.limits import Limits

    limits = Limits()
    started = time.monotonic()
    num = evaluate(parse_expression(text, "en", limits), text, {}, limits)
    rendered = render(num, "en", None, "half_up")
    assert rendered.exact and rendered.formatted
    assert time.monotonic() - started < budget(0.5)
