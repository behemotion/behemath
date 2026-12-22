"""Azerbaijani (`az`): a locale like `ru` and `kk` — `1 385,1` — with its own correction
sentences and the words its texts write (`milyon`, `faiz`, `250 000-in 12 %-i`, `təxminən`)."""

from __future__ import annotations

from fractions import Fraction as F
from typing import get_args

import pytest
from pydantic import ValidationError

from behemath import config
from behemath.config import ConfigError, load_settings
from behemath.kernel import numbers
from behemath.kernel.numbers import localized, scan_number
from behemath.operations.common import CommonArgs
from tests.kernel.test_check_review2 import codes, run
from tests.kernel.test_claims import sentence
from tests.kernel.test_textscan import show


def test_az_is_a_locale_everywhere() -> None:
    assert "az" in get_args(numbers.Locale) and "az" in get_args(config.Locale)
    assert CommonArgs(locale="az").locale == "az"
    with pytest.raises(ValidationError):
        CommonArgs(locale="az-AZ")  # type: ignore[arg-type]
    assert load_settings(env={"BEHEMATH_LOCALE": "az"}).locale == "az"
    with pytest.raises(ConfigError, match="az"):
        load_settings(env={"BEHEMATH_LOCALE": "de"})  # the message lists az among the locales


def test_az_writes_and_reads_numbers_as_ru_and_kk_do() -> None:
    assert localized("1385.1", "az") == "1 385,1"
    assert localized("-1234567", "az") == "-1 234 567"
    assert scan_number("1 385,1", 0, "az") == (F(13851, 10), 7)
    assert scan_number("2,5", 0, "az") == (F(5, 2), 3)


def test_az_correction_sentences() -> None:
    assert sentence(F(8), "9", "5 + 3", "az") == "5 + 3 = 8, 9 deyil."
    assert sentence(F(1, 4), "26%", "45 / 180", "az") == "45 / 180 = 25%, 26% deyil."
    # a comma decimal must not sit next to the comma between the two numbers
    assert sentence(F(10, 3), "3,4", "10 / 3", "az") == "10 / 3 ≈ 3,333333; 3,4 deyil; 3,3 yazın."


@pytest.mark.parametrize(
    ("text", "verdicts"),
    [
        ("Cəmi: 150 000 + 75 000 = 225 000 manat.", "R"),
        ("Cəmi: 150 000 + 75 000 = 235 000 manat.", "W"),
        ("3 ədəd × 2 500 ₼ = 7 500 ₼", "R"),
        ("3 ədəd × 2 500 ₼ = 8 500 ₼", "W"),
        ("Gəlir 2,5 mlrd − 1,8 mlrd = 0,7 mlrd manat", "R"),
        ("1,2 milyon + 0,8 milyon = 2 milyon", "R"),
        ("1,2 milyon + 0,8 milyon = 2,1 milyon", "W"),
        ("Pay: 45 / 300 = 15 faiz", "R"),
        ("Pay: 45 / 300 = 16 faiz", "W"),
        ("18 % − 15 % = 3 faiz bəndi", "R"),
        ("10 / 3 = təxminən 3,3", "R"),
        ("İş günü 8 saat × 22 gün = 176 saat", "R"),
    ],
)
def test_az_texts_are_checked(text: str, verdicts: str) -> None:
    assert codes(text, "az") == verdicts


def test_az_genitive_reads_a_percent_of_a_number() -> None:
    """`250 000-in 12 %-i` is 12 % of 250 000, as kk's `250 000-ның 12 %-ы`."""
    assert show("250 000-in 12 %-i", "az") == ["NUM(250 000=250000)", "OP*", "NUM(12 %-i=3/25)"]
    assert codes("250 000-in 12 %-i = 30 000", "az") in ("R", "RU")
    assert codes("250 000-in 12 %-i = 35 000", "az") in ("W", "WU")
    assert "OP*" not in show("250 000-in evi", "az")  # no number follows: not a product


# --- `min` = thousand, in az only ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "verdicts"),
    [
        ("Gəlir 430 min AZN (620 × 24 × 30).", "W"),
        ("Gəlir 446,4 min AZN (620 × 24 × 30).", "R"),
        ("620 × 24 × 30 = 446,4 min AZN", "R"),
        ("620 × 24 × 30 = 430 min AZN", "W"),
        ("620 × 24 × 30 = 446,4min", "R"),
        ("200 min + 230 min = 430 min manat", "R"),
        ("200 min + 230 min = 440 min manat", "W"),
        ("1,2 mln + 300 min = 1,5 mln manat", "R"),
        ("2 mln 500 min + 1 = 5", "U"),  # a compound number is not guessed
        ("max(3; 5) = 5 və min(3; 5) = 3", "RR"),  # the function stays a function
    ],
)
def test_az_min_is_thousand(text: str, verdicts: str) -> None:
    assert codes(text, "az") == verdicts


@pytest.mark.parametrize("word", ["minə", "mində", "mindən", "minin", "minlik", "mindir"])
def test_az_min_with_an_ending(word: str) -> None:
    assert codes(f"620 × 24 × 30 = 446,4 {word}", "az") == "R"
    assert codes(f"620 × 24 × 30 = 430 {word}", "az") == "W"


@pytest.mark.parametrize("word", ["minimum", "minut", "mina", "minifutbol"])
def test_other_az_words_that_start_with_min_are_not_thousand(word: str) -> None:
    doc, _ = run("check", text=f"2 × 3 = 6 {word}", locale="az")
    assert doc["wrong"] == 0 and doc["calculations"][0]["value"] == "6"


def test_az_min_reports_the_value_in_full() -> None:
    doc, _ = run("check", text="Gəlir 430 min AZN (620 × 24 × 30).", locale="az")
    (item,) = doc["calculations"]
    assert (item["value"], item["correct"], item["right"]) == ("430000", "446400", False)
    assert item["suggested"] == "446 min"


@pytest.mark.parametrize("text", ["3 × 20 min = 60", "90 min / 60 = 1,5 saat"])
def test_az_min_that_fits_as_minutes_is_not_called_wrong(text: str) -> None:
    doc, _ = run("check", text=text, locale="az")
    assert doc["wrong"] == 0 and doc["calculations"] == []
    assert "minutes" in doc["unchecked"][0]["message"]


@pytest.mark.parametrize("locale", ["en", "ru", "kk"])
def test_min_is_minutes_outside_az(locale: str) -> None:
    assert codes("3 × 20 min = 60", locale) == "R"
    assert codes("620 × 24 × 30 = 446 min", locale) == "W"
    doc, _ = run("verify", expression="15000", claimed="15 min", locale=locale)
    assert doc["error"]["code"] == "invalid_input"


def test_az_min_in_verify() -> None:
    doc, _ = run("verify", expression="15000", claimed="15 min", locale="az")
    assert doc["right"] is True and doc["claimed"] == "15000"
    doc, _ = run("verify", expression="620 * 24 * 30", claimed="446,4 min", locale="az")
    assert doc["right"] is True
    doc, code = run("verify", expression="620 * 24 * 30", claimed="430 min", locale="az")
    assert (doc["right"], doc["correct"], code) == (False, "446400", 10)
    doc, _ = run("verify", expression="a * 2", vars={"a": 7500}, claimed="15 min", locale="az")
    assert doc["right"] is True
