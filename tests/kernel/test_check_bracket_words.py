"""«number (calculation and other words)»: a unit after the last operand does not stop the
calculation from being judged; any other text in the parentheses makes it unchecked, never
dropped without a trace."""

from __future__ import annotations

import pytest

from tests.kernel.test_check_review2 import codes, run


@pytest.mark.parametrize(
    ("text", "locale", "verdicts"),
    [
        ("Gəlir 430 AZN (620 × 24 × 30 saat).", "az", "W"),
        ("Gəlir 446 400 AZN (620 × 24 × 30 saat).", "az", "R"),
        ("Gəlir 446,4 min AZN (620 × 24 × 30 saat).", "az", "R"),
        ("Выручка 446 400 руб. (620 × 24 × 30 дней).", "ru", "R"),
        ("Выручка 446 500 руб. (620 × 24 × 30 рабочих дней).", "ru", "W"),
        ("Revenue was 430 thousand (620 × 24 × 30 days).", "en", "W"),
        ("Revenue was 430 zillion (620 × 24 × 30 days).", "en", "U"),
    ],
)
def test_words_after_the_last_operand(text: str, locale: str, verdicts: str) -> None:
    assert codes(text, locale) == verdicts


@pytest.mark.parametrize(
    ("text", "locale"),
    [
        ("Выручка 430 (620 × 24 × 30, без НДС).", "ru"),
        ("Выручка 430 (в том числе за год 620 × 24 × 30).", "ru"),
        ("Revenue was 430 (at list prices, 620 × 24 × 30).", "en"),
        ("Revenue was 430 USD (620 × 24 × 30; see the annex).", "en"),
    ],
)
def test_other_text_in_the_parentheses_is_unchecked(text: str, locale: str) -> None:
    doc, code = run("check", text=text, locale=locale)
    assert (doc["count"], code) == (0, 0)
    (item,) = doc["unchecked"]
    assert item["shape"] == "parenthesized" and item["text"].startswith("430")
    assert item["text"].endswith(")") and "parentheses" in item["message"] and item["hint"]


@pytest.mark.parametrize(
    "text",
    [
        "Revenue was 430 (see the annex).",
        "Revenue was 430 (in 2026, 12 plants).",
        "Revenue was 430 (10-15 people, 3 shifts).",
        "Revenue was 430 (up from 400 on 14.12.2026).",
        "Table 3 (1 + 1)",
    ],
)
def test_parentheses_without_a_calculation_stay_silent(text: str) -> None:
    assert codes(text, "en") == ""


def test_an_equation_in_the_parentheses_is_judged_once() -> None:
    assert codes("Revenue was 430 (that is, 620 × 24 = 14 880 a month).", "en") == "R"


def test_a_statement_after_many_unclosed_parentheses_is_still_judged() -> None:
    assert codes("(a, " * 60 + "446 400 (620 × 24 × 30)", "ru") == "R"
