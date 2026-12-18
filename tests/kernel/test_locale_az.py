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
from tests.kernel.test_check_review2 import codes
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
